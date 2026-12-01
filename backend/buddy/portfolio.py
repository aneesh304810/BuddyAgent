"""My portfolio: the owner's $100,000 of pretend money (the Signals book) as a portfolio, with the strategy lab's
paper trades shown apart (the lab has no pot: $1,000 on every pick, so it is never added into the $100,000).

  value      what the $100,000 is worth now (closed results plus open positions at the latest daily close), the
             change since the close before, and the same money in the S&P 500 fund since the first trade
  positions  each open buy: shares, bought at, now, gain or loss, stop and target, days held, why it was bought
  mix        cash against invested, and the invested money by kind (stocks, funds, crypto...)
  closed     the closed buys with their result and why they closed
  lab        the lab's open trades at the latest close and its closed record, on their own

Prices are the daily closes Buddy keeps (pricestore.py). The full page refreshes the ones that are missing or old
(only ticker symbols go to the price service); the Home card reads only what is kept, so it never waits. Pretend
money only: Buddy never places a real order. No AI model is used.
"""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta

from .memory import Memory
from .tools import local_now

log = logging.getLogger(__name__)

CARD_KEY = "portfolio:card"


def _run(memory: Memory, sql: str, params: tuple = ()) -> list[dict]:
    from . import pricebook  # noqa: PLC0415
    return pricebook.run(memory, sql, params)


def _day(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _closes(memory: Memory, symbols: list[str], today: date) -> dict[str, list[dict]]:
    """Each symbol's kept daily closes over the last three weeks, oldest first, one a day."""
    if not symbols:
        return {}
    marks = ", ".join("?" for _ in symbols)
    try:
        rows = _run(memory, f"SELECT symbol, CAST(day AS VARCHAR) AS d, c FROM daily_prices WHERE symbol IN ({marks}) "
                            "AND day >= ? ORDER BY day", (*symbols, (today - timedelta(days=21)).isoformat()))
    except Exception:  # noqa: BLE001 - nothing kept yet
        return {}
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        out.setdefault(r["symbol"], {})[r["d"]] = r["c"]
    return {s: [{"d": d, "c": c} for d, c in sorted(v.items())] for s, v in out.items()}


def _last_weekday(today: date) -> date:
    d = today - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def _refresh(memory: Memory, symbols: list[str], today: date, data=None) -> None:
    """Fetch the daily prices that are missing or older than the last weekday's close, and keep them."""
    have = _closes(memory, symbols, today)
    want = [s for s in symbols if not have.get(s) or have[s][-1]["d"] < _last_weekday(today).isoformat()]
    if not want:
        return
    try:
        from . import pricestore  # noqa: PLC0415
        from .markets import Data  # noqa: PLC0415
        data = data or Data(memory)
        got = data.bars("us", want, days=21)
        pricestore.keep(memory, {s: b for s, b in got.items() if b}, pricestore.source_of(data))
    except Exception as e:  # noqa: BLE001 - offline: the kept prices stand
        log.info("portfolio prices: %s", type(e).__name__)


def _spy_on(memory: Memory, day: date) -> float | None:
    try:
        row = _run(memory, "SELECT c FROM daily_prices WHERE symbol = 'SPY' AND day <= ? ORDER BY day DESC LIMIT 1",
                   (day.isoformat(),))
    except Exception:  # noqa: BLE001
        return None
    return row[0]["c"] if row else None


def view(memory: Memory, today: date | None = None, refresh: bool = True, data=None) -> dict:
    from . import simbook, stratlab  # noqa: PLC0415
    today = today or local_now().date()
    simbook._ready(memory)
    stratlab._ready(memory)
    sig = _run(memory, "SELECT id, opened, closed, symbol, category, side, entry, shares, stop, target, exit, ret, why, "
                       "status FROM sim_trades WHERE side = 'long' AND status IN ('open', 'closed') ORDER BY opened")
    lab = _run(memory, "SELECT strategy, symbol, opened, closed, entry, shares, stop, target, exit, ret, why, why_closed, "
                       "status FROM lab_trades WHERE status IN ('open', 'closed') AND NOT COALESCE(backfilled, FALSE)")
    held = [r for r in sig if r["status"] == "open"]
    lab_open = [r for r in lab if r["status"] == "open"]
    symbols = sorted({r["symbol"] for r in held + lab_open} | {"SPY"})
    if refresh:
        _refresh(memory, symbols, today, data)
    closes = _closes(memory, symbols, today)
    last = {s: b[-1]["c"] for s, b in closes.items() if b}
    before = {s: b[-2]["c"] for s, b in closes.items() if len(b) >= 2}
    as_of = max((b[-1]["d"] for b in closes.values() if b), default="")

    positions, invested, value_open, day_change, unpriced = [], 0.0, 0.0, 0.0, 0
    for r in held:
        cost = r["shares"] * r["entry"]
        now = last.get(r["symbol"])
        invested += cost
        if now is None:
            unpriced += 1
            value_open += cost
        else:
            value_open += r["shares"] * now
            if before.get(r["symbol"]) and _day(r["opened"]).isoformat() < closes[r["symbol"]][-1]["d"]:
                day_change += r["shares"] * (now - before[r["symbol"]])
        positions.append({
            "symbol": r["symbol"], "kind": r["category"] or "stocks", "shares": round(r["shares"], 4),
            "bought_at": r["entry"], "now": now, "cost": round(cost, 2),
            "value": round(r["shares"] * now, 2) if now is not None else None,
            "gain": round(r["shares"] * (now - r["entry"]), 2) if now is not None else None,
            "change": round(now / r["entry"] - 1, 4) if now is not None else None,
            "stop": r["stop"], "target": r["target"], "opened": str(r["opened"]),
            "days": (today - _day(r["opened"])).days, "rule": "Buddy's buy signal"})
    positions.sort(key=lambda p: -(p["value"] or p["cost"]))
    closed = [r for r in sig if r["status"] == "closed" and r["exit"] is not None]
    realised = sum(r["shares"] * (r["exit"] - r["entry"]) for r in closed)
    cash = simbook.START + realised - invested
    value = cash + value_open
    pot = {"started_with": simbook.START, "value": round(value, 2), "cash": round(cash, 2),
           "invested": round(value_open, 2), "change": round(value / simbook.START - 1, 4),
           "today": round(day_change, 2), "realised": round(realised, 2),
           "unrealised": round(value_open - invested, 2), "unpriced": unpriced, "as_of": as_of}
    first = min((_day(r["opened"]) for r in sig), default=None)
    spy_then, spy_now = (_spy_on(memory, first) if first else None), last.get("SPY")
    if spy_then and spy_now:
        pot["since"] = first.isoformat()
        pot["sp500_would_be"] = round(simbook.START * spy_now / spy_then, 2)
        pot["vs_sp500"] = round(value - pot["sp500_would_be"], 2)
    kinds: dict[str, float] = {}
    for p in positions:
        kinds[p["kind"]] = kinds.get(p["kind"], 0.0) + (p["value"] or p["cost"])
    mix = [{"part": "cash", "amount": round(cash, 2)}] + [
        {"part": k, "amount": round(v, 2)} for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])]
    total = sum(m["amount"] for m in mix) or 1.0
    for m in mix:
        m["share"] = round(m["amount"] / total, 4)
    closed_rows = [{"symbol": r["symbol"], "opened": str(r["opened"]), "closed": str(r["closed"]),
                    "bought_at": r["entry"], "sold_at": r["exit"], "shares": round(r["shares"], 4),
                    "result": round(r["shares"] * (r["exit"] - r["entry"]), 2), "change": r["ret"],
                    "why_closed": r["why"] or ""} for r in sorted(closed, key=lambda r: str(r["closed"]), reverse=True)]

    names = {k: v["name"] for k, v in stratlab.rules_in_use(memory).items()}
    lab_rows = []
    for r in lab_open:
        now = last.get(r["symbol"])
        lab_rows.append({"symbol": r["symbol"], "rule": names.get(r["strategy"], r["strategy"]),
                         "opened": str(r["opened"]), "bought_at": r["entry"], "now": now,
                         "gain": round(r["shares"] * (now - r["entry"]), 2) if now is not None else None,
                         "change": round(now / r["entry"] - 1, 4) if now is not None else None})
    lab_rows.sort(key=lambda p: -(p["change"] if p["change"] is not None else -9))
    lab_done = [r for r in lab if r["status"] == "closed" and r["ret"] is not None]
    lab_view = {"open": len(lab_open), "in_trades": round(sum(r["shares"] * r["entry"] for r in lab_open), 2),
                "gain": round(sum(p["gain"] or 0 for p in lab_rows), 2), "positions": lab_rows[:60],
                "closed": len(lab_done), "closed_result": round(sum(stratlab.STAKE * (r["ret"] - stratlab.COST)
                                                                    for r in lab_done), 2),
                "note": f"The strategy lab is not part of your ${simbook.START:,.0f}: it puts ${stratlab.STAKE:,.0f} "
                        "on every pick with no pot, so its money is never added in."}
    out = {"pot": pot, "positions": positions, "mix": mix, "closed": closed_rows[:60], "lab": lab_view,
           "as_of": as_of, "note": "Pretend money: nothing real is bought or sold, and Buddy never places a real "
                                   "order. Positions are valued at the latest daily close."}
    memory.set(CARD_KEY, json.dumps(card_of(out)))
    return out


def card_of(full: dict) -> dict:
    """The Home card: the value, the change today and since the start, against the S&P 500, and the biggest
    positions."""
    pot = full["pot"]
    top = sorted((p for p in full["positions"] if p["change"] is not None), key=lambda p: -abs(p["gain"] or 0))[:3]
    return {"value": pot["value"], "started_with": pot["started_with"], "change": pot["change"], "today": pot["today"],
            "vs_sp500": pot.get("vs_sp500"), "positions": len(full["positions"]), "cash": pot["cash"],
            "top": [{"symbol": p["symbol"], "change": p["change"]} for p in top], "as_of": pot["as_of"]}


def card(memory: Memory, today: date | None = None) -> dict:
    """For Home: worked out from the kept prices only, so it never waits on a price service."""
    try:
        return card_of(view(memory, today, refresh=False))
    except Exception:  # noqa: BLE001 - the card is a convenience: the last one worked out stands
        log.info("portfolio card failed", exc_info=True)
        try:
            return json.loads(memory.get(CARD_KEY) or "{}")
        except ValueError:
            return {}
