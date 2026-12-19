from app.service import unique_stable


def test_unique_stable_preserves_first_seen_order():
    assert unique_stable([9, 7, 9, 8]) == [9, 7, 8]


def test_unique_stable_works_on_strings():
    assert unique_stable(["beta", "alpha", "beta", "gamma"]) == ["beta", "alpha", "gamma"]
