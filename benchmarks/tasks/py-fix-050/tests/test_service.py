from app.service import unique_preserve


def test_unique_preserve_preserves_first_seen_order():
    assert unique_preserve([8, 6, 7, 8]) == [8, 6, 7]


def test_unique_preserve_works_on_strings():
    assert unique_preserve(["beta", "alpha", "beta", "gamma"]) == ["beta", "alpha", "gamma"]
