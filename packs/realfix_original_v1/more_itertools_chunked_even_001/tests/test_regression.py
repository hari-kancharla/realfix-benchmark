from itertools import count

from more_itertools import chunked_even


def test_lookahead():
    for n in range(1, 5):
        k = 0

        def counted():
            for i in count():
                assert i <= n * k + n * n
                yield i

        chunks = chunked_even(counted(), n)
        while k < 2:
            assert next(chunks) == list(range(k * n, (k + 1) * n))
            k += 1
