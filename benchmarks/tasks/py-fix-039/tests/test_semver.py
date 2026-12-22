import pytest

from app.parsing import parse_version
from app.semver import compare


def test_parse_version_fields():
    assert parse_version("1.2.10-alpha.1+build5") == (1, 2, 10, "alpha.1")
    with pytest.raises(ValueError):
        parse_version("1.2")


def test_compare_numeric_and_prerelease():
    assert compare("1.10.0", "1.9.0") == 1
    assert compare("1.0.0", "1.0.0") == 0
    assert compare("1.0.0-alpha", "1.0.0") == -1
    assert compare("1.0.0-alpha.10", "1.0.0-alpha.2") == 1
    assert compare("1.0.0+build5", "1.0.0") == 0
