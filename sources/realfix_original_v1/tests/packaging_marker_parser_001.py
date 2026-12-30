from packaging.markers import Marker


def test_second_clause():
    marker = Marker('python_version >= "3" and extra == "a_b"')
    assert str(marker) == 'python_version >= "3" and extra == "a-b"'


def test_parenthesised_group():
    marker = Marker('(extra == "Foo_Bar" or extra == "Baz") and python_version >= "3"')
    assert str(marker) == '(extra == "foo-bar" or extra == "baz") and python_version >= "3"'
