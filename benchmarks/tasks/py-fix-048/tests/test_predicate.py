import pytest

from app.evaluator import evaluate


def test_precedence_and_parentheses():
    ctx1 = {"age": 20, "city": "New York", "vip": False}
    assert evaluate("age >= 18 and (city == 'New York' or vip == true)", ctx1) is True
    ctx2 = {"age": 17, "city": "New York", "vip": True}
    assert evaluate("age >= 18 and (city == 'New York' or vip == true)", ctx2) is False
    # and binds tighter than or: 10 > 5 or (10 > 5 and 0 > 5) -> True
    # (a flat left-to-right parser would evaluate (True or True) and False -> False)
    assert evaluate("a > 5 or b > 5 and c > 5", {"a": 10, "b": 10, "c": 0}) is True
    assert evaluate("a > 5 or b > 5 and c > 5", {"a": 1, "b": 10, "c": 1}) is False


def test_null_and_missing_semantics():
    assert evaluate("missing > 1", {}) is False
    assert evaluate("missing == null", {}) is True
    assert evaluate("not active == false", {"active": True}) is True


def test_invalid_expression_raises():
    with pytest.raises(ValueError):
        evaluate("age >= ", {})
    with pytest.raises(ValueError):
        evaluate("(age >= 18", {})
