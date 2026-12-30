from more_itertools import split_after


def test_maxsplit():
    assert list(split_after([1], lambda x: x == 1, 1)) == [[1]]
