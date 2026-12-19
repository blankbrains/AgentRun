from app.service import sum_at_most


def test_sum_at_most_includes_values_equal_to_limit():
    assert sum_at_most([3, 6, 7, 15], 7) == 16


def test_sum_at_most_excludes_values_above_limit():
    assert sum_at_most([3, 6, 7, 15], 7) == 16
