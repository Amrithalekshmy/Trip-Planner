"""Expense totals, per-person balances and a greedy settle-up."""
from collections import defaultdict


def in_trip_currency(e) -> float:
    return e.amount * (e.rate or 1.0)


def summarize(expenses: list, members: list[str], planned_total: float | None = None) -> dict:
    total = round(sum(in_trip_currency(e) for e in expenses), 2)
    by_category: dict[str, float] = defaultdict(float)
    balance: dict[str, float] = {m: 0.0 for m in members}

    for e in expenses:
        amount = in_trip_currency(e)
        by_category[e.category] += amount
        people = [p for p in (e.split_between or members) if p] or [e.paid_by]
        share = amount / len(people)
        balance[e.paid_by] = balance.get(e.paid_by, 0.0) + amount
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
