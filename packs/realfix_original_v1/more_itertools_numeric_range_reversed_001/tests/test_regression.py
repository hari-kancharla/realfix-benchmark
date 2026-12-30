from more_itertools import numeric_range


def test_reversed_of_nothing():
    assert list(reversed(numeric_range(0))) == []
