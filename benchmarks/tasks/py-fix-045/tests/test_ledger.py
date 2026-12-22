import pytest

from app.ledger import Ledger
from app.money import format_cents, to_cents


def test_money_converts_cents_exactly():
    assert to_cents(19.99) == 1999
    assert to_cents("0.01") == 1
    assert to_cents(2.675) == 268
    assert format_cents(1230) == "12.30"
    assert format_cents(-5) == "-0.05"


def test_ledger_balances_and_overdraft_is_atomic():
    ledger = Ledger()
    out = ledger.apply([
        {"account": "a", "amount": 19.99, "type": "deposit"},
        {"account": "a", "amount": 0.01, "type": "deposit"},
    ])
    assert out == {"a": 2000}

    with pytest.raises(ValueError):
        ledger.apply([
            {"account": "a", "amount": 5.00, "type": "withdraw"},
            {"account": "a", "amount": 100.00, "type": "withdraw"},
        ])
    # failed batch must not partially apply
    assert ledger.balances == {"a": 2000}
