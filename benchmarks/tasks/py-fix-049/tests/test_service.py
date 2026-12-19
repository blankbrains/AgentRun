from app.service import distinct_in_order


def test_distinct_in_order_preserves_first_seen_order():
    assert distinct_in_order([2, 5, 2, 4, 5]) == [2, 5, 4]


def test_distinct_in_order_works_on_strings():
    assert distinct_in_order(["beta", "alpha", "beta", "gamma"]) == ["beta", "alpha", "gamma"]
