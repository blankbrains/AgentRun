from app.service import total_below_cap


def test_total_below_cap_includes_values_equal_to_limit():
    assert total_below_cap([2, 4, 8, 9], 8) == 14


def test_total_below_cap_excludes_values_above_limit():
    assert total_below_cap([2, 4, 8, 9], 8) == 14
