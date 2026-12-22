"""
Expense summary and "settle up" for a group trip.

Every expense is split equally between the people in `split_between`.
Each person's balance = what they paid - their share of everything.
Positive balance: others owe them. Negative: they owe.

Settle-up uses a greedy match: the person who owes the most pays the person who is
owed the most, repeat. This keeps the number of payments small.
"""
from collections import defaultdict


def summarize(expenses: list, members: list[str], planned_total: float | None = None) -> dict:
    total = round(sum(e.amount for e in expenses), 2)
    by_category: dict[str, float] = defaultdict(float)
    balance: dict[str, float] = {m: 0.0 for m in members}

    for e in expenses:
        by_category[e.category] += e.amount
        people = [p for p in (e.split_between or members) if p] or [e.paid_by]
        share = e.amount / len(people)
        balance[e.paid_by] = balance.get(e.paid_by, 0.0) + e.amount
        for p in people:
            balance[p] = balance.get(p, 0.0) - share

    return {
        "total": total,
        "planned": round(planned_total, 2) if planned_total is not None else None,
        "remaining": round(planned_total - total, 2) if planned_total is not None else None,
        "by_category": {k: round(v, 2) for k, v in sorted(by_category.items(), key=lambda kv: -kv[1])},
        "balances": {k: round(v, 2) for k, v in balance.items()},
        "settle_up": settle_up(balance),
    }


def settle_up(balance: dict[str, float]) -> list[dict]:
    creditors = sorted([[p, b] for p, b in balance.items() if b > 0.005], key=lambda x: -x[1])
    debtors = sorted([[p, -b] for p, b in balance.items() if b < -0.005], key=lambda x: -x[1])
    payments = []
    i = j = 0
    while i < len(debtors) and j < len(creditors):
        amount = min(debtors[i][1], creditors[j][1])
        payments.append({"from": debtors[i][0], "to": creditors[j][0], "amount": round(amount, 2)})
        debtors[i][1] -= amount
        creditors[j][1] -= amount
        if debtors[i][1] < 0.005:
            i += 1
        if creditors[j][1] < 0.005:
            j += 1
    return payments
