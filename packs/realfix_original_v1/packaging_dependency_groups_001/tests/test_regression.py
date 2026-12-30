import pytest

from packaging.dependency_groups import DependencyGroupResolver


@pytest.mark.parametrize("item", [{}, {"include-group": 5}])
def test_bad_group_keeps_failing(item):
    resolver = DependencyGroupResolver({"test": [item]})
    for _ in range(2):
        with pytest.raises(BaseException, match="malformed"):
            resolver.lookup("test")
