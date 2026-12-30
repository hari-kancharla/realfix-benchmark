import pytest

from packaging.utils import (
    InvalidSdistFilename,
    InvalidWheelFilename,
    parse_sdist_filename,
    parse_wheel_filename,
)


def test_wheel_without_project_name():
    with pytest.raises(InvalidWheelFilename):
        parse_wheel_filename("-1.0-py3-none-any.whl")


def test_sdist_without_project_name():
    with pytest.raises(InvalidSdistFilename):
        parse_sdist_filename("-1.0.tar.gz")
