from app.service import in_range


def test_in_range_accepts_value_in_range():
    assert in_range(15, 10, 20) is True


def test_in_range_rejects_values_outside_range():
    assert in_range(21, 10, 20) is False
    assert in_range(9, 10, 20) is False
