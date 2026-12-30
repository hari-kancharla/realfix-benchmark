from more_itertools import last


def test_last_with_dunder_set_to_none():
    class Opted:
        __reversed__ = None

        def __iter__(self):
            return iter([1])

    assert last(Opted()) == 1
