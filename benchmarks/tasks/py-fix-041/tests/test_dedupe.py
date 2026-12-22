from app.dedupe import dedupe_latest
from app.normalize import key_of


def test_key_of_normalizes_case_and_space():
    assert key_of({"id": "  AbC "}, "id") == "abc"


def test_dedupe_latest_keeps_last_and_orders_by_last_occurrence():
    items = [
        {"id": "A", "v": 1},
        {"id": "b", "v": 2},
        {"id": " a ", "v": 3},
    ]
    assert dedupe_latest(items, "id") == [
        {"id": "b", "v": 2},
        {"id": " a ", "v": 3},
    ]
