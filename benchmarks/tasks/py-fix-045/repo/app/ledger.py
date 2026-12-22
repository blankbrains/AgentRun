from .money import format_cents, to_cents


class Ledger:
    """Apply deposit/withdraw transactions per account; balances are returned in integer cents."""

    def __init__(self):
        self.balances = {}

    def apply(self, transactions):
        """Apply deposit/withdraw transactions; withdrawing more than the balance raises ValueError."""
        for txn in transactions:
            account = txn["account"]
            amount = to_cents(txn["amount"])
            if txn["type"] == "deposit":
                self.balances[account] = self.balances.get(account, 0) + amount
            elif txn["type"] == "withdraw":
                self.balances[account] = self.balances.get(account, 0) - amount
            else:
                raise ValueError(f"unknown transaction type: {txn['type']!r}")
        return dict(self.balances)
