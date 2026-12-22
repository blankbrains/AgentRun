import pytest

from app.timeparse import parse_duration


def test_parse_duration_mixed_units():
    assert parse_duration("1h30m") == 5400


def test_parse_duration_days_and_whitespace():
    assert parse_duration(" 2d ") == 172800


def test_parse_duration_rejects_bad_input():
    for bad in ("", "   ", "90", "1h2h", "5x", "1m30"):
        with pytest.raises(ValueError):
            parse_duration(bad)
