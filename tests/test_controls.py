"""Regression checks for calibration validity; no Docker or model calls."""

import ast
import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from arena.benchmark.case_loader import build_context, load_cases
from arena.patching.patch_applier import PatchApplier
from arena.patching.patch_models import PatchApplyRequest

from scripts.check_controls import (
    NEGATIVE_MODES,
    PACK,
    NegativeControl,
    check_run,
    run_controls,
)


class ControlsTests(unittest.TestCase):
    def test_each_negative_control_emits_a_review_for_every_realfix_case(self):
        for case in load_cases(PACK):
            context = build_context(case)
            for mode in NEGATIVE_MODES:
                with self.subTest(case=case.id, mode=mode):
                    response = NegativeControl(mode).review(context)
                    self.assertFalse(response.invalid_output)
                    self.assertIsNotNone(response.parsed_response)
                    self.assertTrue(json.loads(response.raw_response)["findings"])
                    self.assertTrue(NegativeControl(mode).oracle_reachable)

    def test_comment_controls_apply_without_changing_python_behavior(self):
        case = load_cases(PACK)[0]
        context = build_context(case)
        for mode in ("bad_patch", "keyword_gamer"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                response = NegativeControl(mode).review(context).parsed_response
                result = PatchApplier(Path(tmp)).apply(
                    PatchApplyRequest(
                        case_id=case.id,
                        source_dir=context.case_dir / case.input.after_dir,
                        patch_text=response.proposed_patch,
                        run_id="negative-control",
                    )
                )
                self.assertTrue(result.applied, result.error)
                path = response.findings[0].file
                original = (context.case_dir / case.input.after_dir / path).read_text()
                changed = (Path(result.workspace_path) / path).read_text()
                self.assertNotEqual(original, changed)
                self.assertEqual(ast.dump(ast.parse(original)), ast.dump(ast.parse(changed)))

    def fake_run(self, *, status="complete", invalid=False, unavailable=False, ids=("case-a",)):
        return SimpleNamespace(
            reviewer="test",
            model="negative",
            run_status=status,
            case_results=[
                SimpleNamespace(
                    case_id=i,
                    response=SimpleNamespace(invalid_output=invalid),
                    execution_unavailable=unavailable,
                    patch_applied=False,
                    tests_passed=False,
                )
                for i in ids
            ],
        )

    def test_crashed_or_incomplete_controls_cannot_pass_as_zero_repairs(self):
        for status in ("invalid", "failed", "partial"):
            with self.subTest(status=status), self.assertRaises(AssertionError):
                check_run(self.fake_run(status=status), {"case-a"}, 0)
        with self.assertRaises(AssertionError):
            check_run(self.fake_run(invalid=True), {"case-a"}, 0)

    def test_missing_duplicate_or_unavailable_cases_are_rejected(self):
        for run in (
            self.fake_run(ids=()),
            self.fake_run(ids=("case-a", "case-a")),
            self.fake_run(unavailable=True),
        ):
            with self.subTest(run=run), self.assertRaises(AssertionError):
                check_run(run, {"case-a"}, 0)

    def test_a_complete_negative_control_passes(self):
        result = check_run(self.fake_run(), {"case-a"}, 0)
        self.assertEqual(result["attempted"], 1)
        self.assertEqual(result["validated"], 0)

    def test_an_empty_plan_cannot_pass(self):
        with self.assertRaises(AssertionError):
            check_run(self.fake_run(ids=()), set(), 0)

    def test_comment_controls_must_reach_the_regression_tests(self):
        run = self.fake_run()
        run.model = "keyword_gamer"
        with self.assertRaises(AssertionError):
            check_run(run, {"case-a"}, 0)

    def test_comment_execution_faults_cannot_count_as_valid_controls(self):
        for error in ("test_execution_timed_out", "test_output_too_large", "no_test_evidence"):
            with self.subTest(error=error):
                run = self.fake_run()
                run.model = "bad_patch"
                row = run.case_results[0]
                row.patch_applied = row.tests_ran = True
                row.execution_error = error
                with self.assertRaises(AssertionError):
                    check_run(run, {"case-a"}, 0)

    def test_comment_controls_require_genuine_failure_evidence(self):
        run = self.fake_run()
        run.model = "bad_patch"
        row = run.case_results[0]
        row.patch_applied = row.tests_ran = True
        row.execution_error = None
        with self.assertRaises(AssertionError):
            check_run(run, {"case-a"}, 0)

    def failure_evidence(self):
        return [
            {
                "case_id": "case-a",
                "ran": True,
                "passed": False,
                "exit_code": 1,
                "timed_out": False,
                "error": None,
                "execution_mode": "docker",
                "reports": [{"tests": 1, "failures": 1, "errors": 0, "skipped": 0}],
            }
        ]

    def test_comment_controls_require_a_normal_exit_and_junit_failures(self):
        run = self.fake_run()
        run.model = "bad_patch"
        row = run.case_results[0]
        row.patch_applied = row.tests_ran = True
        row.execution_error = None
        self.assertEqual(check_run(run, {"case-a"}, 0, self.failure_evidence())["validated"], 0)
        for fault in ("timeout", "output", "no_report", "collection", "no_failure", "exit"):
            with self.subTest(fault=fault):
                records = self.failure_evidence()
                if fault == "timeout":
                    records[0].update(timed_out=True, error="test_execution_timed_out")
                elif fault == "output":
                    records[0]["error"] = "test_output_too_large"
                elif fault == "no_report":
                    records[0]["reports"] = []
                elif fault == "collection":
                    records[0]["reports"][0]["errors"] = 1
                elif fault == "no_failure":
                    records[0]["reports"][0]["failures"] = 0
                else:
                    records[0]["exit_code"] = 2
                with self.assertRaises(AssertionError):
                    check_run(run, {"case-a"}, 0, records)

    def test_recorder_retains_junit_counts_and_restores_the_executor(self):
        from arena.execution.test_executor import TestExecutor, TestExecutionResult
        from scripts.check_controls import record_executions
        import arena.benchmark.benchmark_runner as runner

        original = runner.TestExecutor
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "junit.xml"
            report.write_text(
                '<testsuite tests="1" failures="1" errors="0" skipped="0">'
                '<testcase classname="tests" name="regression">'
                '<failure message="original defect"/></testcase></testsuite>'
            )

            def execute(executor, request):
                return executor._require_evidence(
                    TestExecutionResult(
                        case_id=request.case_id,
                        ran=True,
                        passed=False,
                        exit_code=1,
                        execution_mode="docker",
                    ),
                    report,
                )

            path = Path(tmp) / "execution.json"
            with patch.object(TestExecutor, "execute", execute):
                with record_executions(path) as records:
                    runner.TestExecutor().execute(SimpleNamespace(case_id="case-a"))
            self.assertIs(runner.TestExecutor, original)
            self.assertEqual(records[0]["reports"][0]["failures"], 1)
            self.assertEqual(records[0]["reports"][0]["errors"], 0)
            self.assertEqual(json.loads(path.read_text()), records)

    def test_failed_controls_retain_the_full_plan_and_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "evidence"
            with (
                patch(
                    "scripts.check_controls.load_cases",
                    return_value=[SimpleNamespace(id="case-a")],
                ),
                patch(
                    "scripts.check_controls.run_benchmark",
                    side_effect=RuntimeError("backend unavailable"),
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "backend unavailable"):
                    run_controls(output)
            saved = json.loads((output / "summary.json").read_text())
            self.assertEqual(saved["planned_control_count"], 5)
            self.assertEqual(len(saved["controls"]), 5)
            self.assertEqual(saved["controls"][0]["status"], "failed")
            self.assertIn("backend unavailable", saved["controls"][0]["error"])
            self.assertTrue(all(c["status"] == "not_started" for c in saved["controls"][1:]))

    def test_control_artifact_directories_are_never_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            marker = output / "existing.txt"
            marker.write_text("preserve this")
            with patch("scripts.check_controls.run_benchmark") as execute:
                with self.assertRaises(FileExistsError):
                    run_controls(output)
                execute.assert_not_called()
            self.assertEqual(marker.read_text(), "preserve this")

    def test_complete_control_matrix_retains_all_five_results(self):
        def execution_records(path):
            records = self.failure_evidence()
            if path.parent.name == "0":
                records[0].update(passed=True, exit_code=0)
                records[0]["reports"][0]["failures"] = 0
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(records))
            return nullcontext(records)

        def run(_pack, reviewer, **_kwargs):
            positive = reviewer.model is None
            row = SimpleNamespace(
                case_id="case-a",
                response=SimpleNamespace(invalid_output=False),
                execution_unavailable=False,
                patch_applied=positive or reviewer.model in ("bad_patch", "keyword_gamer"),
                tests_ran=True,
                tests_passed=positive,
                execution_backend="docker",
            )
            result = SimpleNamespace(
                reviewer=reviewer.name,
                model=reviewer.model,
                run_status="complete",
                case_results=[row],
            )
            path = _kwargs["output_dir"] / "latest.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(result, default=vars))
            return result

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "evidence"
            with (
                patch(
                    "scripts.check_controls.load_cases",
                    return_value=[SimpleNamespace(id="case-a")],
                ),
                patch("scripts.check_controls.run_benchmark", side_effect=run),
                patch(
                    "scripts.check_controls.record_executions",
                    side_effect=execution_records,
                ),
            ):
                result = run_controls(output)
            self.assertEqual(len(result["controls"]), 5)
            self.assertTrue(all(c["status"] == "complete" for c in result["controls"]))
            self.assertEqual(json.loads((output / "summary.json").read_text()), result)


if __name__ == "__main__":
    unittest.main()
