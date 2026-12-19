from app.service import dedupe_keep_order


def test_dedupe_keep_order_preserves_first_seen_order():
    assert dedupe_keep_order([5, 4, 5, 6, 4]) == [5, 4, 6]


def test_dedupe_keep_order_works_on_strings():
    assert dedupe_keep_order(["beta", "alpha", "beta", "gamma"]) == ["beta", "alpha", "gamma"]
