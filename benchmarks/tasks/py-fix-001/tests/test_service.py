from app.service import sum_within_limit


def test_sum_within_limit_includes_values_equal_to_limit():
    assert sum_within_limit([1, 5, 10, 12], 10) == 16


def test_sum_within_limit_excludes_values_above_limit():
    assert sum_within_limit([1, 5, 10, 12], 10) == 16
