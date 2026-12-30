# Original-change cases

`packs/realfix_original_v1` holds 14 cases where `pr.diff` is the real upstream change
that brought the bug in, not a later fix run backwards. The reviewer sees what a reviewer
would have seen before the merge. They cover 16 of the 25 bugs in the pilot pack, because
two changes each carried two bugs. All 14 reach `verified` in certification (the buggy code
fails, the repair passes, three repeat runs agree, mutation kill rate 64% to 100%).

- `before/` and `after/`: the source tree on each side of the change.
- `tests/`: the project's tests at that change, plus `test_regression.py`, written for
  this pack from the assertions in the upstream fix's test.
- `reference.patch`: the upstream repair, adapted by hand where the old code differs.
- `origin_change.json`: the commits, and whether the change broke existing behaviour
  (`regression`) or added new code with the bug already in it.

These cases are **candidates**. They have no signed admission checklist and no
independent review. The tests and repairs were adapted, which the protocol's regression
policy does not yet cover.

The `reference-patch` control passes the tests on all 14. It is scored as a full success on
12, because the two cases that carry two bugs get a single finding from that control. The
bad, malformed, no-patch and keyword-stuffing controls pass none.

Rebuild and compare with `python scripts/build_original_pack.py --check`.

## Pilot cases left out

| Pilot case | Why |
|---|---|
| more_itertools_windowed_zero_size | The old behaviour was deliberate and tested, so no change brought in a bug |
| tomli_text_mode_load | The fix improves an error message after a planned API removal |
| idna_invalid_alabel | The problem dates to the library's first implementation |
| idna_non_ascii_bytes_encode | Same |
| idna_non_string_input | Same |
| installer_path_traversal | The upstream test calls a method the original change did not have |
| rich_table_padding_width | Could not pin the bug on a single change |
| attrs_frozen_error_message | The 2016 code did not certify on the current test image |
| more_itertools_split_before_empty | The test caught none of the mutants, too weak to keep |
