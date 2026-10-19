"""Control provenance describes the imported harness, not the dataset checkout."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import arena
from scripts.evidence_identity import bind_control, digest, harness_identity
import test_verify_controls as fixtures
from test_verify_controls import fixture, manifest


def bind_fixture(directory):
    summary = json.loads((directory / "summary.json").read_text())
    files = {"module.py": "a" * 64}
    plan = {
        "schema": "realfix.control-plan/1",
        "pack_sha256": "a" * 64,
        "case_ids": ["case-a"],
        "reviewers": [
            {"reviewer": r["reviewer"], "model": r["model"]}
            for r in summary["controls"]
        ],
        "harness": {
            "source_files": files,
            "source_sha256": digest(files),
            "package_version": "fixture",
            "commit": None,
            "commit_basis": "unavailable",
            "checkout_dirty": None,
            "python_version": "3.11",
        },
        "control_sources": {
            "check_controls.py": "b" * 64,
            "evidence_identity.py": "c" * 64,
        },
    }
    summary.update(schema="realfix.controls/2", plan_sha256=digest(plan))
    (directory / "plan.json").write_text(
        json.dumps({"plan": plan, "sha256": digest(plan)})
    )
    for index, row in enumerate(summary["controls"]):
        row["binding_sha256"] = bind_control(
            directory / str(index), digest(plan), row["reviewer"], row["model"]
        )
    (directory / "summary.json").write_text(json.dumps(summary))


class IdentityTests(unittest.TestCase):
    def test_imported_harness_fingerprint_does_not_use_dataset_git_root(self):
        identity = harness_identity()
        self.assertEqual(identity["source_sha256"], digest(identity["source_files"]))
        self.assertTrue(identity["source_files"])
        if identity["commit_basis"] == "checkout":
            root = Path(arena.__file__).resolve().parent.parent
            expected = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=root, text=True
            ).strip()
            self.assertEqual(identity["commit"], expected)
        else:
            self.assertEqual(identity["commit_basis"], "installed_distribution")
            self.assertEqual(len(identity["commit"]), 40)

    def test_version_two_matrix_binds_each_saved_run_and_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            fixture(directory)
            bind_fixture(directory)
            before = manifest(directory)
            result = fixtures.VerifyControlsTests().verify(directory)
            self.assertTrue(result["eligible"], result)
            self.assertTrue(result["provenance_complete"])
            self.assertIsNotNone(result["harness"])
            self.assertEqual(manifest(directory), before)

    def test_altered_artifact_or_binding_cannot_keep_credit(self):
        for name in ["latest.json", "execution.json", "binding.json"]:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                fixture(directory)
                bind_fixture(directory)
                path = directory / "0" / name
                path.write_text(path.read_text() + "\n")
                result = fixtures.VerifyControlsTests().verify(directory)
                self.assertFalse(result["eligible"])
                self.assertEqual(len(result["controls"]), 5)
                self.assertEqual(result["controls"][0]["status"], "invalid")

    def test_rehashed_forged_harness_manifest_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            fixture(directory)
            bind_fixture(directory)
            path = directory / "plan.json"
            saved = json.loads(path.read_text())
            saved["plan"]["harness"]["source_sha256"] = "0" * 64
            saved["sha256"] = digest(saved["plan"])
            path.write_text(json.dumps(saved))
            summary = json.loads((directory / "summary.json").read_text())
            summary["plan_sha256"] = saved["sha256"]
            (directory / "summary.json").write_text(json.dumps(summary))
            with self.assertRaisesRegex(ValueError, "fingerprint"):
                fixtures.VerifyControlsTests().verify(directory)

    def test_legacy_matrix_stays_visible_without_invented_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            fixture(directory)
            result = fixtures.VerifyControlsTests().verify(directory)
            self.assertTrue(result["eligible"])
            self.assertFalse(result["provenance_complete"])
            self.assertIsNone(result["harness"])


class MetadataOwnershipTests(unittest.TestCase):
    def test_unrelated_imported_code_cannot_inherit_installed_commit(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            module = Path(tmp) / "arena/__init__.py"
            module.parent.mkdir()
            module.write_text("")
            with patch.object(arena, "__file__", str(module)):
                identity = harness_identity()
            self.assertIsNone(identity["commit"])
            self.assertEqual(identity["commit_basis"], "unavailable")
            self.assertEqual(identity["package_version"], "unknown")


class RequiredProvenanceTests(unittest.TestCase):
    def test_missing_or_invalid_control_source_manifest_is_refused(self):
        from scripts.evidence_identity import validate_plan

        for sources in [
            None,
            {},
            {"check_controls.py": "b" * 64},
            {"check_controls.py": "b" * 64, "evidence_identity.py": "unknown"},
        ]:
            with self.subTest(sources=sources), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                fixture(directory)
                bind_fixture(directory)
                saved = json.loads((directory / "plan.json").read_text())
                saved["plan"]["control_sources"] = sources
                saved["sha256"] = digest(saved["plan"])
                identities = [
                    (r["reviewer"], r["model"]) for r in saved["plan"]["reviewers"]
                ]
                with self.assertRaisesRegex(ValueError, "control source"):
                    validate_plan(saved, {"case-a"}, "a" * 64, identities)
