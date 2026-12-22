from app.jsonlookup import get_path
from app.tokens import split_path


def test_split_path_handles_index_and_escaped_dot():
    assert split_path("a.b[1].c") == ["a", "b", 1, "c"]
    assert split_path("x\\.y") == ["x.y"]


def test_get_path_resolves_and_falls_back():
    data = {"a": {"b": [10, {"c": 5}]}, "x.y": 1}
    assert get_path(data, "a.b[1].c") == 5
    assert get_path(data, "x\\.y") == 1
    assert get_path(data, "a.missing", "fallback") == "fallback"
    assert get_path(data, "a.b[9]", None) is None
    assert get_path(data, "a.b[0].c", None) is None
