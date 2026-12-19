from app.service import is_valid_score


def test_is_valid_score_accepts_value_in_range():
    assert is_valid_score(50, 0, 100) is True


def test_is_valid_score_rejects_values_outside_range():
    assert is_valid_score(101, 0, 100) is False
    assert is_valid_score(-1, 0, 100) is False
