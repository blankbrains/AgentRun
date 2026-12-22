from app.aggregate import mean
from app.reports import summarize


def test_mean_ignores_none():
    assert mean([2, None, 4]) == 3.0
    assert mean([None, None]) == 0.0
    assert mean([]) == 0.0


def test_summarize_handles_missing_values():
    rows = [
        {"team": "a", "score": 10},
        {"team": "a", "score": None},
        {"team": "b", "score": 4},
        {"team": "c"},
    ]
    result = summarize(rows, "team", "score")
    assert result["a"] == {"count": 2, "sum": 10, "avg": 10.0}
    assert result["b"] == {"count": 1, "sum": 4, "avg": 4.0}
    assert result["c"] == {"count": 1, "sum": 0, "avg": 0.0}
