from app.service import sum_bounded


def test_sum_bounded_includes_values_equal_to_limit():
    assert sum_bounded([4, 9, 11, 13], 9) == 13


def test_sum_bounded_excludes_values_above_limit():
    assert sum_bounded([4, 9, 11, 13], 9) == 13
