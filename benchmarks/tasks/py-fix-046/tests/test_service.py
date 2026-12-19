from app.service import unique_items


def test_unique_items_preserves_first_seen_order():
    assert unique_items([3, 1, 2, 3, 1]) == [3, 1, 2]


def test_unique_items_works_on_strings():
    assert unique_items(["beta", "alpha", "beta", "gamma"]) == ["beta", "alpha", "gamma"]
