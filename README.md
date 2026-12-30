# RealFix

Real bug fixes from real Python projects, turned into code review cases that actually run.

[![CI](https://github.com/hari-kancharla/realfix-benchmark/actions/workflows/ci.yml/badge.svg)](https://github.com/hari-kancharla/realfix-benchmark/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Each case takes a real, merged bug fix and shows it backwards: the reviewer sees a diff
that puts the bug back in and has to catch it. The project's own unmodified test suite
decides whether a suggested repair works, so a case passes or fails on real behaviour,
not on anyone's opinion. This is the dataset for
[Code Review Arena](https://github.com/hari-kancharla/code-review-arena), which runs and
scores the reviewers.

## What is in it

`packs/realfix_pilot_v1` holds **25 cases** from eight projects:

| Project | Cases |
|---|---:|
| pypa/packaging | 9 |
| more-itertools | 6 |
| kjd/idna | 4 |
| pypa/installer | 2 |
| tomli, attrs, click, rich | 1 each |

Each case directory has `before/` (fixed code), `after/` (buggy code), `pr.diff` (the
fix, reversed) and `tests/` (the upstream suite at the fixed commit). The full case list
is in [`docs/admission/`](docs/admission/).

## Original-change cases

`packs/realfix_original_v1` has 14 further cases built from the change that actually
brought each bug in, so the diff does not contain the fix. They are candidates awaiting
review. See [original changes](docs/original-changes.md).

## How a case is verified

Nothing is asserted by hand. On every push, CI:

- **rebuilds every case from upstream** at its pinned commits and fails unless the
  result is byte-for-byte identical to what is committed;
- **runs the tests in a pinned Docker image** with networking off, three times, and
  requires the same verdict each time;
- **runs controls**: the reference fix must repair every case, while bad, malformed,
  missing and keyword-stuffing patches must repair none;
- **re-checks the saved control evidence** against the pack checksum and the exact
  harness code that produced it.

Every case also records mutation kill rates and the date its fix became public, so
results can be split by a model's training cutoff.

## Quick start

```bash
pip install -r requirements-harness.txt      # Code Review Arena, pinned by commit
python -m unittest discover -s tests         # control gate tests, no Docker needed
docker/realfix_pilot/build.sh                # build the realfix-pilot:2 test image
python scripts/rebuild_pack.py --check       # rebuild all 25 cases and compare
arena validate packs/realfix_pilot_v1
arena certify-pack packs/realfix_pilot_v1 --limit 25 --determinism-runs 3
python scripts/check_controls.py             # run the five controls through Docker
python scripts/verify_controls.py runs/controls-<timestamp>   # recheck saved evidence
```

## Status

- All 25 cases pass CI certification and have a signed admission checklist. They are
  accepted at the **provisional** level; a second, independent reviewer is the next step.
- 25 cases is a methodology pilot, not a leaderboard. It cannot rank reviewers with
  confidence.
- Selection leans toward small fixes in small, dependency-free libraries, because a case
  must run offline with no plugins or submodules.
- The controls are calibration from the case metadata, not results for any AI reviewer.

More: [benchmark protocol](docs/benchmark-protocol-v0.1.md),
[evaluation plan](docs/evaluation-plan.md),
batch reports [1](docs/batch-01-report.md), [2](docs/batch-02-report.md),
[3](docs/batch-03-report.md).

## Related repositories

- [code-review-arena](https://github.com/hari-kancharla/code-review-arena): the harness
  that runs and scores reviewers on these cases.
- [validation-integrity](https://github.com/hari-kancharla/validation-integrity): a study
  of whether a change's own passing tests make reviewers approve wrong code.

## Citation

```bibtex
@misc{kancharla2026realfix,
  author       = {Kancharla, Hari},
  title        = {RealFix: Execution-Verified Historical Code Review Cases},
  year         = {2026},
  howpublished = {\url{https://github.com/hari-kancharla/realfix-benchmark}}
}
```

## License

The code and case metadata here are MIT. The vendored upstream source and tests keep
their own licenses; full texts are in `packs/realfix_pilot_v1/licenses/` and the
details are in [`LICENSES/README.md`](LICENSES/README.md).
