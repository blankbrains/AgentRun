import pytest

from app.graph import topo_sort


def test_topo_sort_dependencies_before_dependents():
    graph = {"c": ["a", "b"], "a": ["b"], "b": []}
    assert topo_sort(graph) == ["b", "a", "c"]


def test_topo_sort_is_lexicographically_deterministic():
    graph = {"c": ["a"], "b": [], "a": []}
    assert topo_sort(graph) == ["a", "b", "c"]
    graph2 = {"d": ["a"], "b": [], "a": []}
    assert topo_sort(graph2) == ["a", "b", "d"]


def test_topo_sort_detects_cycle_and_unknown_dependency():
    with pytest.raises(ValueError) as exc:
        topo_sort({"a": ["b"], "b": ["a"]})
    assert "a" in str(exc.value) and "b" in str(exc.value)
    with pytest.raises(ValueError):
        topo_sort({"a": ["missing"]})
