from app.service import score_allowed


def test_score_allowed_accepts_value_in_range():
    assert score_allowed(62, 50, 75) is True


def test_score_allowed_rejects_values_outside_range():
    assert score_allowed(76, 50, 75) is False
    assert score_allowed(49, 50, 75) is False
