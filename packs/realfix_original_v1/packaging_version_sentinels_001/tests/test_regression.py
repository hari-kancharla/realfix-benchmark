from packaging._structures import Infinity, NegativeInfinity


def test_compared_with_itself():
    for value in (Infinity, NegativeInfinity):
        assert not value < value
        assert value <= value
        assert not value > value
        assert value >= value
