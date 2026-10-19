"""Bind dataset controls to the imported harness and exact saved artifacts."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import re
import subprocess
import tempfile
from pathlib import Path

import arena
from arena.benchmark.pack_hash import pack_checksum, stored_checksum

ROOT = Path(__file__).resolve().parents[1]


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=path.parent, prefix=".evidence-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def harness_identity():
    module_root = Path(arena.__file__).resolve().parent
    files = {
        str(path.relative_to(module_root)): file_hash(path)
        for path in sorted(module_root.rglob("*.py"))
        if "__pycache__" not in path.parts
    }
    if not files:
        raise ValueError("cannot fingerprint the imported harness source")
    commit = None
    dirty = None
    origin = "unavailable"
    checkout = module_root.parent
    if (checkout / ".git").exists():
        try:
            commit = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=checkout, text=True, timeout=10
            ).strip()
            dirty = bool(
                subprocess.check_output(
                    ["git", "status", "--porcelain", "--", "arena"],
                    cwd=checkout,
                    text=True,
                    timeout=10,
                ).strip()
            )
            origin = "checkout"
        except (OSError, subprocess.SubprocessError):
            commit = None
    try:
        distribution = importlib.metadata.distribution("codereview-arena")
        owns_module = Path(distribution.locate_file("arena")).resolve() == module_root
        version = distribution.version if owns_module else "unknown"
        direct = json.loads(distribution.read_text("direct_url.json") or "{}")
        installed = direct.get("vcs_info", {}).get("commit_id")
        if (
            commit is None
            and owns_module
            and isinstance(installed, str)
            and re.fullmatch("[a-f0-9]{40}", installed)
        ):
            commit = installed
            origin = "installed_distribution"
    except (importlib.metadata.PackageNotFoundError, ValueError, TypeError):
        version = "unknown"
    return {
        "source_sha256": digest(files),
        "source_files": files,
        "package_version": version,
        "commit": commit,
        "commit_basis": origin,
        "checkout_dirty": dirty,
        "python_version": platform.python_version(),
    }


def control_sources():
    return {
        name: file_hash(ROOT / "scripts" / name)
        for name in ("check_controls.py", "evidence_identity.py")
    }


def build_plan(pack, case_ids, reviewers):
    checksum = pack_checksum(pack)
    if stored_checksum(pack) != checksum:
        raise ValueError("control pack differs from its stored admission checksum")
    return {
        "schema": "realfix.control-plan/1",
        "pack_sha256": checksum,
        "case_ids": sorted(case_ids),
        "reviewers": [{"reviewer": r.name, "model": r.model} for r in reviewers],
        "harness": harness_identity(),
        "control_sources": control_sources(),
    }


def assert_current_plan(plan, pack):
    if (
        pack_checksum(pack) != plan["pack_sha256"]
        or harness_identity() != plan["harness"]
        or control_sources() != plan["control_sources"]
    ):
        raise ValueError("dataset, harness or control source changed during collection")


def bind_control(directory, plan_sha256, reviewer, model):
    document = {
        "schema": "realfix.control-binding/1",
        "plan_sha256": plan_sha256,
        "reviewer": reviewer,
        "model": model,
        "run_sha256": file_hash(directory / "latest.json"),
        "execution_sha256": file_hash(directory / "execution.json"),
    }
    write_json(directory / "binding.json", document)
    return file_hash(directory / "binding.json")


def validate_plan(document, expected_ids, checksum, identities):
    if not isinstance(document, dict) or digest(document.get("plan")) != document.get(
        "sha256"
    ):
        raise ValueError("control plan digest mismatch")
    plan = document["plan"]
    if (
        plan.get("schema") != "realfix.control-plan/1"
        or plan.get("pack_sha256") != checksum
        or plan.get("case_ids") != sorted(expected_ids)
        or plan.get("reviewers")
        != [{"reviewer": name, "model": model} for name, model in identities]
    ):
        raise ValueError("control plan population or dataset differs from admission")
    harness = plan.get("harness", {})
    files = harness.get("source_files")
    if (
        not isinstance(files, dict)
        or not files
        or digest(files) != harness.get("source_sha256")
    ):
        raise ValueError("harness source fingerprint is invalid")
    if any(
        not isinstance(path, str)
        or not isinstance(sha, str)
        or not re.fullmatch("[a-f0-9]{64}", sha)
        for path, sha in files.items()
    ):
        raise ValueError("harness source manifest is invalid")
    sources = plan.get("control_sources")
    if (
        not isinstance(sources, dict)
        or set(sources) != {"check_controls.py", "evidence_identity.py"}
        or any(
            not isinstance(value, str) or not re.fullmatch("[a-f0-9]{64}", value)
            for value in sources.values()
        )
    ):
        raise ValueError("control source manifest is missing or invalid")
    if harness.get("commit_basis") not in {
        "checkout",
        "installed_distribution",
        "unavailable",
    }:
        raise ValueError("harness commit basis is missing or invalid")
    commit = harness.get("commit")
    if (harness["commit_basis"] == "unavailable") != (commit is None) or (
        commit is not None
        and (not isinstance(commit, str) or not re.fullmatch("[a-f0-9]{40}", commit))
    ):
        raise ValueError("harness commit identity is invalid")
    if (
        not isinstance(harness.get("package_version"), str)
        or not isinstance(harness.get("python_version"), str)
        or type(harness.get("checkout_dirty")) not in {bool, type(None)}
    ):
        raise ValueError("harness runtime identity is missing or invalid")
    return plan
