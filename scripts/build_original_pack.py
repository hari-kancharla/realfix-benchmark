#!/usr/bin/env python3
"""Build RealFix Original v1: each case shows the change that brought a bug in.

Unlike the pilot pack, where a later fix is reversed, `pr.diff` here is the real
upstream change (source files only) between `base` and `head`. The reference
patch and the regression test live under sources/realfix_original_v1/.
"""

from __future__ import annotations

import argparse
import filecmp
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml
from arena.benchmark.pack_hash import write_checksum

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "sources" / "realfix_original_v1"
PILOT = ROOT / "packs" / "realfix_pilot_v1"
PACK = ROOT / "packs" / "realfix_original_v1"
IMAGE = "realfix-original:1"


class _NoAliases(yaml.SafeDumper):
    def ignore_aliases(self, data: object) -> bool:
        return True


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


def export(repo: Path, commit: str, subdir: str, dest: Path, skip: str | None = None) -> None:
    """Write the tracked files under `subdir` at `commit` into `dest`, keeping paths."""
    listing = git(repo, "ls-tree", "-r", commit, "--", subdir)
    for line in listing.splitlines():
        meta, path = line.split("\t", 1)
        mode, kind, blob = meta.split()
        if kind != "blob" or mode == "120000" or (skip and path.startswith(skip + "/")):
            continue
        target = dest / path
        target.parent.mkdir(parents=True, exist_ok=True)
        data = subprocess.run(
            ["git", "-C", str(repo), "cat-file", "blob", blob], check=True, capture_output=True
        ).stdout
        target.write_bytes(data)
        target.chmod(0o755 if mode == "100755" else 0o644)


def changed_ranges(patch: str) -> dict[str, list[dict[str, int]]]:
    """Lines of the buggy tree that the reference patch touches, per file."""
    ranges: dict[str, list[dict[str, int]]] = {}
    path, line, start, end = "", 0, 0, 0

    def flush() -> None:
        nonlocal start
        if start:
            ranges.setdefault(path, []).append({"start": start, "end": end})
            start = 0

    for row in patch.splitlines():
        if row.startswith("+++ b/"):
            flush()
            path = row[6:]
        elif row.startswith("@@"):
            flush()
            line = int(re.match(r"@@ -(\d+)", row)[1])
        elif row.startswith(("---", "diff ", "index ")):
            continue
        elif row.startswith(("-", "+")):
            anchor = line if row[0] == "-" else max(line - 1, 1)
            start = start or anchor
            end = max(anchor, start)
            line += row[0] == "-"
        else:
            flush()
            line += 1
    flush()
    return ranges


def build_case(case: dict, repo: Path, out: Path) -> None:
    cid, base, head, src = case["id"], case["base"], case["head"], case["source_dir"]
    git(repo, "merge-base", "--is-ancestor", base, head)
    tests = case["tests_dir"]
    nested = tests if tests.startswith(src + "/") else None
    root = out / cid
    export(repo, base, src, root / "before", nested)
    export(repo, head, src, root / "after", nested)
    with tempfile.TemporaryDirectory() as tmp:
        export(repo, head, tests, Path(tmp))
        shutil.copytree(Path(tmp) / tests, root / "tests")
    shutil.copy(SOURCES / "tests" / f"{cid}.py", root / "tests" / "test_regression.py")

    exclude = [f":(exclude){nested}"] if nested else []
    diff = git(repo, "diff", "--no-renames", "--no-color", "--no-ext-diff", "--full-index",
               "--unified=3", base, head, "--", src, *exclude)
    (root / "pr.diff").write_text(diff)
    patch = (SOURCES / "reference" / f"{cid}.patch").read_text()
    (root / "reference.patch").write_text(patch)

    ranges = changed_ranges(patch)
    bugs, described, fix_dates = [], [], []
    for number, pilot_id in enumerate(case["bugs_from"], 1):
        pilot = yaml.safe_load((PILOT / pilot_id / "case.yaml").read_text())
        bug = pilot["ground_truth"]["bugs"][0]
        path = next(iter(ranges))
        bug.update(id=f"bug-{number}", files=[{"path": path, "line_ranges": ranges[path]}])
        # Words that the real change itself shows would give the answer away.
        for old, new in case.get("reword", {}).items():
            bug["concepts"] = [new if c == old else c for c in bug["concepts"]]
            bug["acceptable_fix_keywords"] = [new if c == old else c for c in bug["acceptable_fix_keywords"]]
        bugs.append(bug)
        described.append(pilot)
        fix_dates.append(str(pilot["origin"]["public_fix_date"]))
    document = {
        "id": cid,
        "title": "; ".join(p["title"] for p in described),
        "category": described[0]["category"],
        "severity": described[0]["severity"],
        "stack": ["python"],
        "description": " ".join(p["description"] for p in described),
        "input": {"diff": "pr.diff", "before_dir": "before", "after_dir": "after", "tests_dir": "tests"},
        "ground_truth": {"bugs": bugs, "acceptable_findings": []},
        "scoring": described[0]["scoring"],
        "metrics": described[0]["metrics"],
        "execution": {
            "run_tests": True,
            "run_static_analysis": False,
            "test_command": "pytest " + " ".join(f"tests/{n}" for n in case["test_files"])
            + " -q -p no:hypothesispytest",
            "static_analysis_command": None,
            "docker_image": IMAGE,
            "timeout_seconds": 120,
        },
        "validation": described[0]["validation"],
        "origin": {
            "kind": "derived_public",
            "source_label": case["source_label"],
            "public_fix_date": max(fix_dates),
            "public_fix_date_basis": "git_author_date",
        },
    }
    (root / "case.yaml").write_text(yaml.dump(document, Dumper=_NoAliases, sort_keys=True, width=90))
    record = {key: case[key] for key in ("base", "head", "head_subject", "kind", "source_label", "bugs_from")}
    record["mode"] = "original_change"
    (root / "origin_change.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")


def build(dest: Path) -> None:
    cases = yaml.safe_load((SOURCES / "cases.yaml").read_text())["cases"]
    dest.mkdir(parents=True)
    (dest / "licenses").mkdir()
    notices = [
        "# Third-party notices - RealFix Original v1\n",
        "Source and test files are vendored from the projects below under their own licenses.\n",
    ]
    with tempfile.TemporaryDirectory() as tmp:
        clones: dict[str, Path] = {}
        for case in cases:
            url = case["repo_url"]
            if url not in clones:
                clones[url] = Path(tmp) / str(len(clones))
                subprocess.run(["git", "clone", "--quiet", url, str(clones[url])], check=True)
            repo = clones[url]
            build_case(case, repo, dest)
            used = []
            for repo_path, name in case["licenses"]:
                # Only the license files that existed at that commit apply.
                if not git(repo, "ls-tree", case["head"], "--", repo_path):
                    continue
                text = git(repo, "show", f"{case['head']}:{repo_path}")
                target = dest / "licenses" / name
                if target.exists() and target.read_text() != text:
                    target = target.with_name(f"{target.stem}-{case['head'][:7]}.txt")
                target.write_text(text)
                used.append(f"licenses/{target.name}")
            if not used:
                raise ValueError(f"{case['id']}: no license file at {case['head']}")
            notices.append(
                f"- `{case['id']}`: {url}, `{case['base']}` to `{case['head']}`, "
                f"license text in {', '.join(used)}\n"
            )
    manifest = {
        "version": "realfix_original_v1",
        "name": "RealFix Original v1",
        "default_docker_image": IMAGE,
        "cases": [c["id"] for c in cases],
    }
    (dest / "manifest.yaml").write_text(yaml.safe_dump(manifest, sort_keys=True))
    (dest / "THIRD_PARTY_NOTICES.md").write_text("\n".join(notices))
    write_checksum(dest)


def differences(left: Path, right: Path) -> list[str]:
    names = {p.relative_to(left) for p in left.rglob("*") if p.is_file()}
    other = {p.relative_to(right) for p in right.rglob("*") if p.is_file()}
    changed = [n for n in names & other if not filecmp.cmp(left / n, right / n, shallow=False)]
    return sorted(str(n) for n in [*(names ^ other), *changed])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="rebuild and compare, write nothing")
    args = parser.parse_args()
    if not args.check:
        if PACK.exists():
            parser.exit(1, f"{PACK} already exists; remove it or use --check\n")
        build(PACK)
        return
    with tempfile.TemporaryDirectory() as tmp:
        build(Path(tmp) / "pack")
        changed = differences(PACK, Path(tmp) / "pack")
    if changed:
        parser.exit(1, "rebuild differs: " + ", ".join(changed[:20]) + "\n")
    print("byte_identical")


if __name__ == "__main__":
    main()
