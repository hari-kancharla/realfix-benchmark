"""Saved control evidence is recomputed; failures never shrink the matrix."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.verify_controls import verify_controls
from scripts.check_controls import NEGATIVE_MODES


def manifest(directory):
    return {
        str(p.relative_to(directory)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in directory.rglob("*")
        if p.is_file()
    }


def fixture(directory):
    identities = [
        ("reference-patch", None),
        *(("realfix-control", mode) for mode in NEGATIVE_MODES),
    ]
    summary = {
        "schema": "realfix.controls/1",
        "planned_case_count": 1,
        "planned_control_count": 5,
        "controls": [],
    }
    for index, (reviewer, model) in enumerate(identities):
        positive = index == 0
        summary["controls"].append(
            {
                "reviewer": reviewer,
                "model": model,
                "status": "complete",
                "validated": 999,
                "artifact_root": "/do/not/read",
            }
        )
        path = directory / str(index)
        path.mkdir()
        run = {
            "run_id": "control-run",
            "benchmark_set": "realfix",
            "reviewer": reviewer,
            "model": model,
            "started_at": "2026-10-19T00:00:00Z",
            "completed_at": "2026-10-19T00:00:01Z",
            "metadata": {
                "prompt_version": "test",
                "benchmark_version": "test",
                "pack_checksum": "a" * 64,
                "snapshot_integrity_verified": True,
            },
            "mode": "full",
            "run_status": "complete",
            "case_results": [
                {
                    "case_id": "case-a",
                    "title": "Fixture",
                    "category": "correctness",
                    "severity": "high",
                    "ground_truth_summary": "Fixture",
                    "response": {"raw_response": "{}", "invalid_output": False},
                    "scored_findings": [],
                    "breakdown": {},
                    "score": 0,
                    "bug_found": False,
                    "correct_file": False,
                    "correct_line": False,
                    "line_match": "none",
                    "false_positive_count": 0,
                    "execution_unavailable": False,
                    "patch_applied": positive or model in ["bad_patch", "keyword_gamer"],
                    "tests_ran": True,
                    "tests_passed": positive,
                    "execution_backend": "docker",
                }
            ],
            "total_score": 0,
            "bugs_found": 0,
            "correct_files": 0,
            "correct_lines": 0,
            "false_positives": 0,
            "total_cost": 0,
            "total_latency_ms": 0,
        }
        (path / "latest.json").write_text(json.dumps(run))
        records = [
            {
                "case_id": "case-a",
                "ran": True,
                "passed": positive,
                "exit_code": 0 if positive else 1,
                "timed_out": False,
                "error": None,
                "execution_mode": "docker",
                "reports": [
                    {"tests": 2, "failures": 0 if positive else 1, "errors": 0, "skipped": 0}
                ],
            }
        ]
        (path / "execution.json").write_text(json.dumps(records))
    (directory / "summary.json").write_text(json.dumps(summary))


class VerifyControlsTests(unittest.TestCase):
    def verify(self, directory):
        with (
            patch(
                "scripts.verify_controls.load_cases", return_value=[SimpleNamespace(id="case-a")]
            ),
            patch("scripts.verify_controls.pack_checksum", return_value="a" * 64),
            patch("scripts.verify_controls.stored_checksum", return_value="a" * 64),
        ):
            return verify_controls(directory)

    def test_scores_are_recomputed_and_source_evidence_is_never_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            fixture(directory)
            before = manifest(directory)
            result = self.verify(directory)
            self.assertTrue(result["eligible"], result)
            self.assertEqual([c["validated"] for c in result["controls"]], [1, 0, 0, 0, 0])
            self.assertEqual(manifest(directory), before)

    def test_missing_tampered_or_failed_control_stays_in_full_population(self):
        for fault in ["missing", "wrong_pack", "failed", "symlink", "timeout"]:
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                fixture(directory)
                target = directory / "0/latest.json"
                if fault == "missing":
                    target.unlink()
                elif fault == "wrong_pack":
                    run = json.loads(target.read_text())
                    run["metadata"]["pack_checksum"] = "b" * 64
                    target.write_text(json.dumps(run))
                elif fault == "failed":
                    plan = json.loads((directory / "summary.json").read_text())
                    plan["controls"][0]["status"] = "failed"
                    (directory / "summary.json").write_text(json.dumps(plan))
                elif fault == "symlink":
                    original = directory / "original.json"
                    target.rename(original)
                    target.symlink_to(original)
                else:
                    target = directory / "0/execution.json"
                    records = json.loads(target.read_text())
                    records[0]["timed_out"] = True
                    target.write_text(json.dumps(records))
                before = manifest(directory)
                result = self.verify(directory)
                self.assertFalse(result["eligible"])
                self.assertEqual(len(result["controls"]), 5)
                self.assertEqual(result["controls"][0]["status"], "invalid")
                self.assertEqual(result["controls"][0]["validated"], None)
                self.assertEqual(manifest(directory), before)


class AmbiguousArtifactTests(unittest.TestCase):
    def test_duplicate_or_nonfinite_json_is_rejected(self):
        from scripts.verify_controls import read_artifact

        for body in [
            '{"spent":7,"spent":0}',
            '{"value":NaN}',
            '{"value":Infinity}',
            '{"value":1e999}',
            '{"value":-1e999}',
        ]:
            with self.subTest(body=body), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "artifact.json"
                path.write_text(body)
                with self.assertRaises(ValueError):
                    read_artifact(path)
