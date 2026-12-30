import pytest

from packaging.utils import InvalidName, canonicalize_name, is_normalized_name


@pytest.mark.parametrize("name", ["hi\n", "h\ni"])
def test_name_with_newline(name):
    with pytest.raises(InvalidName):
        canonicalize_name(name, validate=True)


@pytest.mark.parametrize("name", ["a--b", "1--1"])
def test_collapsed_form(name):
    assert not is_normalized_name(name)
