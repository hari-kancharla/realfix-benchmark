"""Recheck a complete saved control matrix without executing code or containers."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

from arena.benchmark.case_loader import load_cases
from arena.benchmark.pack_hash import pack_checksum, stored_checksum
from arena.core.models import RunResult

try:
    from scripts.check_controls import NEGATIVE_MODES, PACK, check_run
    from scripts.evidence_identity import validate_plan
except ModuleNotFoundError:
    from check_controls import NEGATIVE_MODES, PACK, check_run
    from evidence_identity import validate_plan

MAX_BYTES = 64 * 1024 * 1024


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field in saved control evidence")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("non-finite number in saved control evidence")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite number in saved control evidence")
    return number


def read_artifact(path: Path):
    if path.is_symlink():
        raise ValueError("control artifacts cannot be symlinks")
    with path.open("rb") as handle:
        body = handle.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("control artifact exceeds size limit")
    return json.loads(
        body,
        object_pairs_hook=_unique_fields,
        parse_constant=_reject_constant,
        parse_float=_finite_float,
    ), hashlib.sha256(body).hexdigest()


def verify_controls(directory: Path, pack: Path = PACK) -> dict:
    """Retain every planned control, including failed and missing evidence."""
    expected_ids = {case.id for case in load_cases(pack)}
    checksum = pack_checksum(pack)
    if not expected_ids or stored_checksum(pack) != checksum:
        raise ValueError("the admitted pack is empty or differs from its stored checksum")
    summary, summary_hash = read_artifact(directory / "summary.json")
    identities = [
        ("reference-patch", None),
        *(("realfix-control", mode) for mode in NEGATIVE_MODES),
    ]
    if not isinstance(summary, dict) or summary.get("schema") not in {
        "realfix.controls/1",
        "realfix.controls/2",
    }:
        raise ValueError("unsupported control plan")
    bound = summary["schema"] == "realfix.controls/2"
    plan = None
    if bound:
        document, _ = read_artifact(directory / "plan.json")
        plan = validate_plan(document, expected_ids, checksum, identities)
        if document["sha256"] != summary.get("plan_sha256"):
            raise ValueError("summary differs from the frozen control plan")
    if (
        type(summary.get("planned_case_count")) is not int
        or type(summary.get("planned_control_count")) is not int
        or summary["planned_case_count"] != len(expected_ids)
        or summary["planned_control_count"] != len(identities)
    ):
        raise ValueError("saved control population differs from the admitted pack")
    controls = summary.get("controls")
    if not isinstance(controls, list) or len(controls) != len(identities):
        raise ValueError("saved control plan must retain all five controls")
    results = []
    for index, (reviewer, model) in enumerate(identities):
        result = {
            "reviewer": reviewer,
            "model": model,
            "planned_cases": len(expected_ids),
            "status": "invalid",
            "validated": None,
        }
        results.append(result)
        try:
            entry = controls[index]
            if (
                not isinstance(entry, dict)
                or (entry.get("reviewer"), entry.get("model")) != (reviewer, model)
                or entry.get("status") != "complete"
            ):
                raise ValueError("control was not completed in the saved plan")
            # Fixed relative locations: never follow artifact_root from a summary.
            control_dir = directory / str(index)
            if control_dir.is_symlink():
                raise ValueError("control directories cannot be symlinks")
            document, run_hash = read_artifact(control_dir / "latest.json")
            records, execution_hash = read_artifact(control_dir / "execution.json")
            if bound:
                binding, binding_hash = read_artifact(control_dir / "binding.json")
                if binding_hash != entry.get("binding_sha256") or binding != {
                    "schema": "realfix.control-binding/1",
                    "plan_sha256": summary["plan_sha256"],
                    "reviewer": reviewer,
                    "model": model,
                    "run_sha256": run_hash,
                    "execution_sha256": execution_hash,
                }:
                    raise ValueError("saved control artifacts differ from their evidence binding")
            if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
                raise ValueError("saved execution evidence must be a list of outcomes")
            run = RunResult.model_validate(document)
            if (
                (run.reviewer, run.model) != (reviewer, model)
                or run.mode != "full"
                or run.metadata.pack_checksum != checksum
                or run.metadata.snapshot_integrity_verified is not True
            ):
                raise ValueError("saved run identity or dataset binding differs from the plan")
            checked = check_run(run, expected_ids, len(expected_ids) if index == 0 else 0, records)
            result.update(
                checked, status="verified", run_sha256=run_hash, execution_sha256=execution_hash
            )
        except (OSError, ValueError, AssertionError, KeyError, TypeError, AttributeError) as error:
            result["reason"] = str(error)
    return {
        "schema": "realfix.control-verification/1",
        "eligible": all(result["status"] == "verified" for result in results),
        "pack_sha256": checksum,
        "summary_sha256": summary_hash,
        "planned_case_count": len(expected_ids),
        "planned_control_count": len(identities),
        "controls": results,
        "provenance_complete": bound and all(result["status"] == "verified" for result in results),
        "harness": plan["harness"] if plan is not None else None,
        "scope": "Recomputed from saved local evidence; no execution or authenticated provenance is claimed.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        report = verify_controls(args.directory)
    except (OSError, ValueError, TypeError) as error:
        print(json.dumps({"eligible": False, "error": str(error)}))
        return 1
    print(json.dumps(report, indent=2))
    return 0 if report["eligible"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
