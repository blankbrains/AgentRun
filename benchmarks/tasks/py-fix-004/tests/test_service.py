from app.service import accumulate_up_to


def test_accumulate_up_to_includes_values_equal_to_limit():
    assert accumulate_up_to([10, 20, 25], 20) == 30


def test_accumulate_up_to_excludes_values_above_limit():
    assert accumulate_up_to([10, 20, 25], 20) == 30
