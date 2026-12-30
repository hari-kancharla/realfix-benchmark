import pytest

from packaging.licenses import InvalidLicenseExpression, canonicalize_license_expression


@pytest.mark.parametrize("text", ["()", "( ) or mit", "mit and ( )"])
def test_bare_brackets(text):
    with pytest.raises(InvalidLicenseExpression):
        canonicalize_license_expression(text)
