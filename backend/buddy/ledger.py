"""Money in and money out for each card and bank account, from what the bank feed (Plaid) and the rest of Buddy keep
in the encrypted database: on a card, what was charged against what came back (refunds, statement credits) and the
payments it received; on a bank account, what left it (debit-card spending, transfers, card bills paid). Deposits and
pay are shown as one total, since the feed's income lines don't say which account they went to. Code only.

  flow(memory, period)  -> {"period", "start", "end", "accounts": [...], "income", "note"}
"""

from __future__ import annotations

from datetime import date, timedelta

from .memory import Memory
from .tools import ToolError, local_now

PERIODS = ("this_month", "last_month")


def bounds(period: str, today: date | None = None) -> tuple[date, date]:
    today = today or local_now().date()
    first = today.replace(day=1)
    if period == "last_month":
        end = first - timedelta(days=1)
        return end.replace(day=1), end
    if period == "this_month":
        return first, today
    raise ToolError("this_month or last_month.")


def _sum(memory: Memory, sql: str, args: tuple) -> float:
    try:
        return round(float(memory.db.execute(sql, args).fetchone()[0] or 0), 2)
    except Exception:  # noqa: BLE001 - a table that isn't there yet (no bank feed)
        return 0.0


def flow(memory: Memory, period: str = "this_month", today: date | None = None) -> dict:
    from .money import Money  # noqa: PLC0415  (its tables)
    Money(memory)
    start, end = bounds(period, today)
    a, b = start.isoformat(), end.isoformat()
    try:
        accounts = [dict(r) for r in memory.db.execute(
            "SELECT a.name, a.mask, a.type, a.subtype, i.institution FROM plaid_accounts a LEFT JOIN plaid_items i "
            "ON i.item_id = a.item_id WHERE a.type IN ('credit', 'depository') ORDER BY a.type, a.name")]
    except Exception:  # noqa: BLE001 - no bank feed linked
        accounts = []
    out = []
    for acc in accounts:
        mask = (acc["mask"] or "")[-4:]
        if not mask:
            continue
        like = f"%{mask}"
        charged = _sum(memory, "SELECT SUM(amount) FROM transactions WHERE amount > 0 AND card LIKE ? AND day BETWEEN ? "
                               "AND ?", (like, a, b))
        back = _sum(memory, "SELECT -SUM(amount) FROM transactions WHERE amount < 0 AND card LIKE ? AND day BETWEEN ? "
                            "AND ?", (like, a, b))
        row = {"account": f"{acc['institution'] + ' ' if acc.get('institution') else ''}{acc['name']} ••{mask}",
               "type": "card" if acc["type"] == "credit" else "bank"}
        if acc["type"] == "credit":
            paid_in = _sum(memory, "SELECT SUM(amount) FROM fin_transfers WHERE kind = 'card_payment' AND recipient LIKE ? "
                                   "AND day BETWEEN ? AND ?", (f"%{mask}%", a, b))
            row |= {"charged": charged, "refunds_and_credits": back, "payments_received": paid_in,
                    "money_out": charged, "money_in": round(back + paid_in, 2)}
        else:
            moved = _sum(memory, "SELECT SUM(amount) FROM fin_transfers WHERE kind != 'card_payment' AND account LIKE ? "
                                 "AND day BETWEEN ? AND ?", (like, a, b))
            bills = _sum(memory, "SELECT SUM(amount) FROM fin_transfers WHERE kind = 'card_payment' AND account LIKE ? "
                                 "AND day BETWEEN ? AND ?", (like, a, b))
            row |= {"debit_card_spending": charged, "transfers_out": moved, "card_bills_paid": bills,
                    "refunds": back, "money_out": round(charged + moved + bills, 2), "money_in": back}
        out.append(row)
    income = _sum(memory, "SELECT SUM(amount) FROM fin_income WHERE day BETWEEN ? AND ?", (a, b))
    return {"period": period, "start": a, "end": b, "accounts": out, "income": income,
            "note": ("From the bank feed (Plaid, read-only) and the rest of what Buddy keeps. Deposits and pay are one "
                     "total: the feed doesn't say which account they went to. A card or account that isn't linked "
                     "isn't here.") if out else
                    "No card or bank account is linked yet: link them in Profile > Connections (Plaid, read-only)."}


TOOL = {
    "name": "accounts_in_out",
    "description": "Money in and money out for each linked card and bank account (this_month or last_month): on a "
    "card, charged, refunds and credits, payments received; on a bank account, debit-card spending, transfers out, "
    "card bills paid; and deposits and pay in total. Say only what this returns.",
    "input_schema": {"type": "object", "properties": {"period": {"type": "string", "enum": list(PERIODS)}},
                     "additionalProperties": False},
}


def run_tool(memory: Memory, args: dict) -> str:
    import json  # noqa: PLC0415
    return json.dumps(flow(memory, str(args.get("period") or "this_month")))
