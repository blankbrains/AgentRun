from app.service import is_within_bounds


def test_is_within_bounds_accepts_value_in_range():
    assert is_within_bounds(3, 1, 5) is True


def test_is_within_bounds_rejects_values_outside_range():
    assert is_within_bounds(6, 1, 5) is False
    assert is_within_bounds(0, 1, 5) is False
