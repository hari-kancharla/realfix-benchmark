"""Reference credit requires successful executed tests, not saved booleans."""

import copy
import unittest
from types import SimpleNamespace

from scripts.check_controls import check_run


def reference():
    row = SimpleNamespace(
        case_id="case-a",
        response=SimpleNamespace(invalid_output=False),
        execution_unavailable=False,
        patch_applied=True,
        tests_ran=True,
        tests_passed=True,
        execution_backend="docker",
        execution_error=None,
    )
    return SimpleNamespace(
        reviewer="reference-patch", model=None, run_status="complete", case_results=[row]
    )


def proof():
    return [
        {
            "case_id": "case-a",
            "ran": True,
            "passed": True,
            "exit_code": 0,
            "timed_out": False,
            "error": None,
            "execution_mode": "docker",
            "reports": [{"tests": 2, "failures": 0, "errors": 0, "skipped": 0, "sha256": "a" * 64}],
        }
    ]


class ReferenceEvidenceTests(unittest.TestCase):
    def test_reference_credit_requires_complete_successful_execution_proof(self):
        for fault in [
            "missing",
            "timeout",
            "no_tests",
            "skipped",
            "failure",
            "error",
            "exit",
            "not_ran",
            "backend",
            "case_error",
        ]:
            with self.subTest(fault=fault):
                run, records = reference(), copy.deepcopy(proof())
                if fault == "missing":
                    records = []
                elif fault == "timeout":
                    records[0]["timed_out"] = True
                elif fault == "no_tests":
                    records[0]["reports"][0]["tests"] = 0
                elif fault == "skipped":
                    records[0]["reports"][0]["skipped"] = 2
                elif fault == "failure":
                    records[0]["reports"][0]["failures"] = 1
                elif fault == "error":
                    records[0]["error"] = "unavailable"
                elif fault == "exit":
                    records[0]["exit_code"] = 1
                elif fault == "not_ran":
                    run.case_results[0].tests_ran = False
                elif fault == "backend":
                    records[0]["execution_mode"] = "local"
                else:
                    run.case_results[0].execution_error = "no_test_evidence"
                with self.assertRaises(AssertionError):
                    check_run(run, {"case-a"}, 1, records)

    def test_successful_reference_proof_preserves_credit(self):
        self.assertEqual(check_run(reference(), {"case-a"}, 1, proof())["validated"], 1)
