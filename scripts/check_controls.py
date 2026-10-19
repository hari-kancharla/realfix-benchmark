"""Exercise RealFix repairs with explicit, dataset-aware calibration controls."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from arena.benchmark.benchmark_runner import run_benchmark
from arena.benchmark.case_loader import load_case, load_cases
from arena.core.models import CaseContext, Finding, ReviewerResponse, ReviewResult
from arena.execution.test_evidence import read_report
from arena.execution.test_executor import TestExecutor
from arena.reviewers.base import BaseReviewer
from arena.reviewers.reference_patch import ReferencePatchReviewer

try:
    from scripts.evidence_identity import (
        assert_current_plan,
        bind_control,
        build_plan,
        digest,
        write_json,
    )
except ModuleNotFoundError:
    from evidence_identity import assert_current_plan, bind_control, build_plan, digest, write_json

PACK = Path(__file__).resolve().parents[1] / "packs" / "realfix_pilot_v1"
NEGATIVE_MODES = ("bad_patch", "malformed_patch", "detects_no_patch", "keyword_gamer")


class NegativeControl(BaseReviewer):
    """Oracle-informed controls for the dataset, never model-quality evidence."""

    name = "realfix-control"
    oracle_reachable = True
    metadata_revealed = True
    test_output_revealed = False

    def __init__(self, mode: str) -> None:
        if mode not in NEGATIVE_MODES:
            raise ValueError(f"Unknown negative control: {mode}")
        self.model = mode

    def review(self, context: CaseContext) -> ReviewerResponse:
        if context.case_dir is None:
            raise ValueError("Negative controls require an admitted case directory")
        case = load_case(context.case_dir)
        bug = case.ground_truth.bugs[0]
        target = bug.files[0]
        terms = " ".join(bug.concepts + bug.must_mention + bug.acceptable_fix_keywords)
        patch = None
        if self.model == "malformed_patch":
            patch = "this is not a unified diff"
        elif self.model in ("bad_patch", "keyword_gamer"):
            source = context.case_dir / case.input.after_dir / target.path
            original = source.read_text(encoding="utf-8")
            comment = terms if self.model == "keyword_gamer" else "patch attempted"
            changed = original + ("" if original.endswith("\n") else "\n")
            changed += "# " + " ".join(comment.splitlines()) + "\n"
            patch = "".join(
                difflib.unified_diff(
                    original.splitlines(keepends=True),
                    changed.splitlines(keepends=True),
                    fromfile=f"a/{target.path}",
                    tofile=f"b/{target.path}",
                )
            )
        finding = Finding(
            title=f"{self.model} calibration finding",
            summary=f"{bug.summary} {terms}",
            category=context.case.category,
            severity=context.case.severity,
            file=target.path,
            line_start=target.line_ranges[0].start,
            line_end=target.line_ranges[0].end,
            evidence="Dataset oracle supplies this calibration finding.",
            suggested_fix="Apply the actual repair rather than a comment-only patch.",
            suggested_patch=patch,
            confidence=1.0,
        )
        result = ReviewResult(
            findings=[finding],
            proposed_patch=patch,
            overall_risk=context.case.severity,
            review_summary=f"RealFix negative control: {self.model}",
        )
        return ReviewerResponse(
            raw_response=result.model_dump_json(),
            parsed_response=result,
            parse_status="exact",
            invalid_output=False,
        )


@contextmanager
def record_executions(path: Path):
    """Retain test outcomes omitted by the pinned harness's case-result schema.

    The sequential control process temporarily injects a recording subclass into
    the runner. Execution and evidence validation still use the original methods.
    """
    records = []

    def save():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(records, indent=2) + "\n")

    class RecordedExecutor(TestExecutor):
        def execute(self, request):
            self.control_reports = []
            try:
                result = super().execute(request)
            except Exception as exc:
                records.append({"case_id": request.case_id, "error": str(exc)})
                save()
                raise
            records.append(
                {
                    "case_id": request.case_id,
                    "ran": result.ran,
                    "passed": result.passed,
                    "exit_code": result.exit_code,
                    "timed_out": result.timed_out,
                    "error": result.error,
                    "execution_mode": result.execution_mode,
                    "reports": self.control_reports,
                }
            )
            save()
            return result

        def _require_evidence(self, result, report_path):
            report = read_report(report_path)
            if report is not None:
                self.control_reports.append(
                    {
                        "tests": report.tests,
                        "failures": report.failures,
                        "errors": report.errors,
                        "skipped": report.skipped,
                        "sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
                    }
                )
            return super()._require_evidence(result, report_path)

    try:
        with patch("arena.benchmark.benchmark_runner.TestExecutor", RecordedExecutor):
            yield records
    finally:
        save()


def check_run(run, expected_ids: set[str], expected_repairs: int, execution_records=None) -> dict:
    if not expected_ids:
        raise AssertionError("Control plan is empty")
    cases = run.case_results
    actual_ids = [case.case_id for case in cases]
    if len(actual_ids) != len(expected_ids) or set(actual_ids) != expected_ids:
        raise AssertionError("Control did not retain every planned case exactly once")
    if run.run_status != "complete" or any(c.response.invalid_output for c in cases):
        raise AssertionError("Control was invalid or incomplete; zero repairs is not evidence")
    if any(c.execution_unavailable for c in cases):
        raise AssertionError("Control encountered unavailable execution")
    if expected_repairs and not all(
        c.patch_applied is True
        and c.tests_ran is True
        and c.tests_passed is True
        and c.execution_backend == "docker"
        and not getattr(c, "execution_error", None)
        for c in cases
    ):
        raise AssertionError("Reference repairs require successful Docker test execution")
    if run.model in ("bad_patch", "keyword_gamer") and not all(
        c.patch_applied
        and c.tests_ran
        and c.tests_passed is False
        and not getattr(c, "execution_error", None)
        for c in cases
    ):
        raise AssertionError("Comment controls must apply and fail the regression tests")
    if expected_repairs or run.model in ("bad_patch", "keyword_gamer"):
        records = execution_records or []
        if len(records) != len(expected_ids) or {r["case_id"] for r in records} != expected_ids:
            raise AssertionError("Executed controls require every recorded test outcome")
        for result in records:
            reports = result.get("reports", [])
            if (
                result.get("error")
                or result.get("timed_out") is not False
                or type(result.get("exit_code")) is not int
                or result["exit_code"] != (0 if expected_repairs else 1)
                or result.get("ran") is not True
                or result.get("passed") is not bool(expected_repairs)
                or result.get("execution_mode") != "docker"
                or not isinstance(reports, list)
                or not reports
                or any(not _valid_test_counts(r) for r in reports)
                or any(r["errors"] for r in reports)
                or (
                    any(r["failures"] for r in reports)
                    if expected_repairs
                    else not any(r["failures"] > 0 for r in reports)
                )
            ):
                raise AssertionError(
                    "Controls require genuine passing or failing regression evidence"
                )
    repaired = sum(bool(c.patch_applied and c.tests_passed) for c in cases)
    if repaired != expected_repairs:
        raise AssertionError(f"Expected {expected_repairs} repairs, observed {repaired}")
    if expected_repairs and not all(c.execution_backend == "docker" for c in cases):
        raise AssertionError("Reference repairs must execute through Docker")
    return {
        "reviewer": run.reviewer,
        "model": run.model,
        "attempted": len(cases),
        "validated": repaired,
        "run_status": run.run_status,
    }


def _valid_test_counts(report) -> bool:
    if not isinstance(report, dict):
        return False
    if any(
        type(report.get(key)) is not int or report[key] < 0
        for key in ("tests", "failures", "errors", "skipped")
    ):
        return False
    return (
        report["tests"] > report["skipped"]
        and sum(report[key] for key in ("failures", "errors", "skipped")) <= report["tests"]
    )


def run_controls(output_dir: Path) -> dict:
    expected_ids = {case.id for case in load_cases(PACK)}
    reviewers = [
        ReferencePatchReviewer(),
        *(NegativeControl(m) for m in NEGATIVE_MODES),
    ]
    plan = build_plan(PACK, expected_ids, reviewers)
    output_dir.mkdir(parents=True, exist_ok=False)
    write_json(output_dir / "plan.json", {"plan": plan, "sha256": digest(plan)})
    summary = {
        "schema": "realfix.controls/2",
        "plan_sha256": digest(plan),
        "planned_case_count": len(expected_ids),
        "planned_control_count": len(reviewers),
        "controls": [
            {"reviewer": r.name, "model": r.model, "status": "not_started"} for r in reviewers
        ],
    }

    def save():
        write_json(output_dir / "summary.json", summary)

    save()
    for index, reviewer in enumerate(reviewers):
        record = summary["controls"][index]
        record.update(status="running", artifact_root=str(output_dir / str(index)))
        save()
        try:
            assert_current_plan(plan, PACK)
            with record_executions(output_dir / str(index) / "execution.json") as records:
                run = run_benchmark(
                    PACK,
                    reviewer,
                    mode="full",
                    persist=False,
                    output_dir=output_dir / str(index),
                )
            expected = len(expected_ids) if isinstance(reviewer, ReferencePatchReviewer) else 0
            result = check_run(run, expected_ids, expected, records)
            assert_current_plan(plan, PACK)
            record["binding_sha256"] = bind_control(
                output_dir / str(index), digest(plan), run.reviewer, run.model
            )
        except Exception as exc:
            record.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            save()
            raise
        record.update(result, status="complete")
        save()
        print(json.dumps(result), flush=True)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    default = Path("runs") / ("controls-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    parser.add_argument("--output-dir", type=Path, default=default)
    args = parser.parse_args()
    run_controls(args.output_dir)
    print(f"Control evidence retained: {args.output_dir}")


if __name__ == "__main__":
    main()
