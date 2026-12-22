from app.merge import deep_merge
from app.normalize import merge_all


def test_deep_merge_semantics():
    base = {"a": {"x": 1, "y": 2}, "tags": ["a"], "keep": "yes"}
    merged = deep_merge(base, {"a": {"y": 3}, "tags": ["b"], "keep": None})
    assert merged == {"a": {"x": 1, "y": 3}, "tags": ["b"], "keep": "yes"}
    assert base == {"a": {"x": 1, "y": 2}, "tags": ["a"], "keep": "yes"}


def test_merge_all_later_wins():
    assert merge_all({"a": 1}, {"a": 2, "b": 1}, {"a": 3}) == {"a": 3, "b": 1}
