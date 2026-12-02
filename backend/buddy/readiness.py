"""Ready for real money? Buddy's paper trading checked by code, rule by rule, against the tests a strategy should
pass before anyone risks real money on it. Buddy never places a real order: this says what the paper record shows,
never what to do.

Trades are judged only once they have run their course (opened at least their holding time ago). Before that a
trade can close only at its stop or its target, and the stop is half as far away, so early closes are mostly
losses while the winners are still open: judging every closed trade early makes a rule look worse than it is, and
judging the open ones makes it look better.

Each strategy-lab rule, and the Signals book (the owner's $100,000 pretend pot), must pass every test:
  finished   30 or more trades that ran their course
  money      made money on average after the 0.2% costs
  market     beat the S&P 500 fund over the same days, after costs
  both       10 or more finished trades opened in a rising market and 10 in a falling one (the S&P 500 fund above or
             below its 200-day average that day), beating the S&P 500 in each
  time       finished trades spread over three months or more
  replay     (lab rules) its ten-year replay beat the market in both the earlier years and the latest stretch, and
             the live record is no more than 2 points a trade behind the replay's

The fast track (lab rules), weaker evidence than all six, shown as its own verdict: the ten-year replay beat the
market in both stretches and in both rising and falling markets (10 or more replayed trades each), and the live
picks agree: 30 or more finished over six weeks or more, beating the S&P 500 after costs, no more than 2 points a
trade behind the replay. Live picks are the rule's funded trades and its shadow picks (the same stop, target and
time, tracked without money).
The trained model (modeltrain.py) is shown on its own: it only adds odds to a rule's picks, and is used only after
passing its own tests. Everything here is public market figures and pretend money; no AI model is used.
"""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta

from .memory import Memory
from .tools import local_now

log = logging.getLogger(__name__)

FINISHED, EACH_MARKET, SPAN_DAYS, REPLAY_GAP, FAST_DAYS = 30, 10, 91, 0.02, 42


def _run(memory: Memory, sql: str, params: tuple = ()) -> list[dict]:
    from . import pricebook  # noqa: PLC0415
    return pricebook.run(memory, sql, params)


def _day(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _pct(v: float | None) -> str:
    return "–" if v is None else f"{v * 100:+.1f}%"


def _how_closed(rows: list[dict], field: str) -> dict:
    out = {"stop": 0, "target": 0, "time": 0, "sell": 0}
    for r in rows:
        why = r.get(field) or ""
        out["stop" if "stopped" in why else "target" if "target" in why else "time" if "days were up" in why
            else "sell"] += 1
    return out


def _spy(memory: Memory) -> list[dict]:
    """The S&P 500 fund's stored daily closes, oldest first (one a day, whichever source has it)."""
    try:
        rows = _run(memory, "SELECT CAST(day AS VARCHAR) AS d, c FROM daily_prices WHERE symbol = 'SPY' ORDER BY day")
    except Exception:  # noqa: BLE001 - no prices stored yet
        return []
    seen: dict[str, float] = {}
    for r in rows:
        seen.setdefault(r["d"], r["c"])
    return [{"d": d, "c": c} for d, c in sorted(seen.items())]


def _regimes(spy: list[dict]):
    """A function: day -> 'up' / 'down' / '' (the S&P 500 fund above or below its 200-day average, as known then)."""
    days = [b["d"] for b in spy]
    closes = [b["c"] for b in spy]

    def at(day: date) -> str:
        from bisect import bisect_right  # noqa: PLC0415
        i = bisect_right(days, day.isoformat())
        if i < 200:
            return ""
        return "up" if closes[i - 1] > sum(closes[i - 200:i]) / 200 else "down"
    return at


def _tests(rec: dict, up: dict, down: dict, span: int) -> list[dict]:
    n, avg, vs = rec["closed"], rec["average_result"], rec["average_vs_market"]
    both = up["closed"] >= EACH_MARKET and down["closed"] >= EACH_MARKET and \
        (up["average_vs_market"] or 0) > 0 and (down["average_vs_market"] or 0) > 0
    return [
        {"test": f"{FINISHED} or more finished trades", "ok": n >= FINISHED, "shows": f"{n} of {FINISHED}"},
        {"test": "Made money after costs", "ok": bool(n) and (avg or 0) > 0,
         "shows": f"{_pct(avg)} a trade on average" if n else "no finished trades yet"},
        {"test": "Beat the S&P 500 after costs", "ok": vs is not None and vs > 0,
         "shows": f"{_pct(vs)} a trade against the S&P 500" if vs is not None else "no finished trades yet"},
        {"test": "Held up in rising and falling markets", "ok": both,
         "shows": f"rising: {up['closed']} trades, {_pct(up['average_vs_market'])} vs the S&P 500; falling: "
                  f"{down['closed']} trades, {_pct(down['average_vs_market'])}"},
        {"test": "Over three months or more", "ok": span >= SPAN_DAYS, "shows": f"{span} days of finished trades"},
    ]


def _lab(memory: Memory, today: date) -> tuple[list[dict], dict]:
    from . import stratlab  # noqa: PLC0415
    stratlab._ready(memory)
    rows = _run(memory, "SELECT strategy, opened, closed, ret, spy_ret, why_closed, regime, hold_days, status, shares, "
                        "entry, COALESCE(backfilled, FALSE) AS backfilled FROM lab_trades WHERE status IN "
                        "('open', 'closed')")
    shadow = _run(memory, "SELECT strategy, opened, closed, ret, spy_ret, why_closed, regime, hold_days, status "
                          "FROM lab_shadow WHERE status IN ('open', 'closed')")
    specs = stratlab.rules_in_use(memory)
    trading = stratlab.trading(memory, specs)
    out = []
    for key, spec in specs.items():
        mine = [r for r in rows if r["strategy"] == key]
        live = [r for r in mine if not r["backfilled"]]
        tracked = [r for r in shadow if r["strategy"] == key]

        def split(group):
            closed = [r for r in group if r["status"] == "closed" and r["ret"] is not None]
            ran = [(today - _day(r["opened"])).days >= (r["hold_days"] or spec["hold"]) for r in closed]
            return [r for r, d in zip(closed, ran) if d], [r for r, d in zip(closed, ran) if not d]
        funded_done, early = split(live)
        shadow_done, shadow_early = split(tracked)
        finished = funded_done + shadow_done
        rec = stratlab._record(finished)
        up = stratlab._record([r for r in finished if r["regime"] == "up"])
        down = stratlab._record([r for r in finished if r["regime"] == "down"])
        span = (max(_day(r["opened"]) for r in finished) - min(_day(r["opened"]) for r in finished)).days \
            if finished else 0
        history = [r for r in mine if r["backfilled"] and r["status"] == "closed" and r["ret"] is not None]
        past, past_rec = (stratlab._splits(history) if history else {}), stratlab._record(history)
        verdict = past.get("verdict") or "not replayed yet"
        close_enough = rec["average_vs_market"] is not None and past_rec["average_vs_market"] is not None and \
            rec["average_vs_market"] >= past_rec["average_vs_market"] - REPLAY_GAP
        replay_ok = verdict.startswith("beat the market in both")
        tests = _tests(rec, up, down, span) + [{
            "test": "Live trades match the ten-year replay",
            "ok": replay_ok and close_enough,
            "shows": f"replay: {verdict} ({past_rec['closed']} trades, {_pct(past_rec['average_vs_market'])} a trade "
                     f"vs the S&P 500); live: {_pct(rec['average_vs_market'])}" if history else verdict}]
        p_up, p_down = past.get("rising_market") or {}, past.get("falling_market") or {}
        vs = rec["average_vs_market"]
        fast = [
            {"test": "Ten-year replay beat the market, earlier and lately", "ok": replay_ok,
             "shows": f"{verdict} ({past_rec['closed']} trades)" if history else verdict},
            {"test": "Replay held up in rising and falling markets",
             "ok": (p_up.get("closed") or 0) >= EACH_MARKET and (p_down.get("closed") or 0) >= EACH_MARKET and
             (p_up.get("average_vs_market") or 0) > 0 and (p_down.get("average_vs_market") or 0) > 0,
             "shows": f"rising: {p_up.get('closed') or 0} trades, {_pct(p_up.get('average_vs_market'))}; falling: "
                      f"{p_down.get('closed') or 0} trades, {_pct(p_down.get('average_vs_market'))}"},
            {"test": f"{FINISHED} or more finished live picks", "ok": rec["closed"] >= FINISHED,
             "shows": f"{rec['closed']} of {FINISHED} ({len(funded_done)} with money, {len(shadow_done)} tracked)"},
            {"test": "Over six weeks or more", "ok": span >= FAST_DAYS, "shows": f"{span} days of finished picks"},
            {"test": "Live picks beat the S&P 500 after costs", "ok": vs is not None and vs > 0,
             "shows": f"{_pct(vs)} a pick" if vs is not None else "none finished yet"},
            {"test": "Live picks not worse than the replay", "ok": close_enough,
             "shows": f"live {_pct(vs)} against the replay's {_pct(past_rec['average_vs_market'])} a trade"},
        ]
        out.append({"key": key, "name": spec["name"], "yours": bool(spec["custom"]), "hold_days": spec["hold"],
                    "finished": rec, "open": sum(1 for r in live if r["status"] == "open"),
                    "funded_finished": len(funded_done), "shadow_finished": len(shadow_done),
                    "shadow_open": sum(1 for r in tracked if r["status"] == "open"),
                    "trading": key in trading, "variant_of": spec.get("variant_of") or "",
                    "waiting": {"closed": len(early) + len(shadow_early), **_how_closed(early + shadow_early,
                                                                                        "why_closed")},
                    "tests": tests, "passed": sum(t["ok"] for t in tests), "of": len(tests),
                    "ready": all(t["ok"] for t in tests), "missing": [t["test"] for t in tests if not t["ok"]],
                    "fast": {"tests": fast, "passed": sum(t["ok"] for t in fast), "of": len(fast),
                             "ready": all(t["ok"] for t in fast), "missing": [t["test"] for t in fast if not t["ok"]]}})
    live_open = [r for r in rows if not r["backfilled"] and r["status"] == "open"]
    money = {"open": len(live_open), "in_open_trades": round(sum((r["shares"] or 0) * (r["entry"] or 0)
                                                                 for r in live_open), 2),
             "stake": stratlab.STAKE}
    return out, money


def _signals(memory: Memory, today: date, spy: list[dict], regime) -> dict:
    from . import simbook, stratlab  # noqa: PLC0415
    simbook._ready(memory)
    rows = _run(memory, "SELECT opened, closed, side, ret, spy_ret, why, shares, entry, status, symbol, spy_entry "
                        "FROM sim_trades WHERE status IN ('open', 'closed') ORDER BY opened")
    longs = [r for r in rows if r["side"] == "long"]
    closed = [r for r in longs if r["status"] == "closed" and r["ret"] is not None]
    finished = [{**r, "regime": regime(_day(r["opened"]))} for r in closed
                if (today - _day(r["opened"])).days >= simbook.HOLD_DAYS]
    rec = stratlab._record(finished)
    up = stratlab._record([r for r in finished if r["regime"] == "up"])
    down = stratlab._record([r for r in finished if r["regime"] == "down"])
    span = (max(_day(r["opened"]) for r in finished) - min(_day(r["opened"]) for r in finished)).days \
        if finished else 0
    tests = _tests(rec, up, down, span)
    book = simbook.money(memory)
    held = [r for r in longs if r["status"] == "open"]
    last = _last_closes(memory, sorted({r["symbol"] for r in held}), today)
    open_gain = sum(r["shares"] * (last[r["symbol"]] - r["entry"]) for r in held if last.get(r["symbol"]))
    pot = {"started_with": simbook.START, "now": round(book["equity"] + open_gain, 2),
           "cash": book["cash"], "in_trades": round(sum(r["shares"] * r["entry"] for r in held), 2),
           "unpriced": sum(1 for r in held if not last.get(r["symbol"]))}
    pot["change"] = round(pot["now"] / simbook.START - 1, 4)
    if rows and spy:
        first = _day(rows[0]["opened"])
        then = next((b["c"] for b in reversed(spy) if b["d"] <= first.isoformat()), None) or rows[0].get("spy_entry")
        if then:
            pot["since"] = first.isoformat()
            pot["sp500_would_be"] = round(simbook.START * spy[-1]["c"] / then, 2)
            pot["vs_sp500"] = round(pot["now"] - pot["sp500_would_be"], 2)
    return {"name": "Signals book", "finished": rec, "pot": pot,
            "waiting": {"closed": len(closed) - len(finished)},
            "avoid_calls": {"closed": sum(1 for r in rows if r["side"] == "avoid" and r["status"] == "closed"),
                            "right": sum(1 for r in rows if r["side"] == "avoid" and r["status"] == "closed"
                                         and (r["ret"] or 0) < 0)},
            "tests": tests, "passed": sum(t["ok"] for t in tests), "of": len(tests),
            "ready": all(t["ok"] for t in tests), "missing": [t["test"] for t in tests if not t["ok"]]}


def _last_closes(memory: Memory, symbols: list[str], today: date) -> dict[str, float]:
    if not symbols:
        return {}
    marks = ", ".join("?" for _ in symbols)
    try:
        rows = _run(memory, f"SELECT symbol, CAST(day AS VARCHAR) AS d, c FROM daily_prices WHERE symbol IN ({marks}) "
                            "AND day >= ? ORDER BY day", (*symbols, (today - timedelta(days=10)).isoformat()))
    except Exception:  # noqa: BLE001
        return {}
    return {r["symbol"]: r["c"] for r in rows}  # the latest day wins


PLAIN = (  # a model's failed test, in plain words (the test names are sandbox_jobs/train_model.py's)
    ("unseen calls", "too few trades it never saw to test it on"),
    ("its odds beat always saying the average", "its odds were no better than always guessing the usual win rate"),
    ("or more calls it liked", "it liked too few trades to judge"),
    ("were right 5 points more often", "the trades it liked did not win clearly more often (5 points) than trades "
                                       "overall"),
    ("its odds mean what they say", "its odds did not match what happened (off by more than 10 points)"),
    ("more accurate than the simple rule", "it was not better than the simple rule 'what is rising keeps rising'"),
    ("tested in rising and falling markets", "too few trades in rising or in falling markets to test it in both"),
    ("held up in both", "the trades it liked did not hold up in both rising and falling markets"),
    ("later periods", "it did not hold up in enough later periods"),
)


def _plain(test: str) -> str:
    return next((words for key, words in PLAIN if key in test), test)


def _models(memory: Memory) -> list[dict]:
    try:
        from . import modeltrain  # noqa: PLC0415
        domains = modeltrain.status(memory)["domains"]
    except Exception:  # noqa: BLE001
        log.info("readiness: model status unavailable", exc_info=True)
        return []
    out = []
    for name in ("strategy lab trades", "investing signals"):
        d = domains.get(name) or {}
        last, live = d.get("last_run") or {}, d.get("live") or {}
        if d.get("model_in_use"):
            holding = live.get("liked", 0) < 20 or (live.get("right_when_liked") or 0) > (live.get("right_overall") or 0)
            says = ("In use: it passed every test on trades it never saw" + (
                f"; since then the trades it liked were right {live['right_when_liked']:.0%} of the time against "
                f"{live['right_overall']:.0%} overall" if live.get("liked") else "; too few new trades to re-check yet")
                + ("." if holding else ", so it is about to be retired."))
            ok = holding
        elif last:
            failed = [_plain(k) for k, v in (last.get("checks") or {}).items() if not v]
            says = (f"Trained on {last.get('on')} and tested on trades it never saw; not used, so it has no say in any "
                    "trade. " + (f"It failed {len(failed)} test{'s' if len(failed) != 1 else ''}: " +
                                 "; ".join(failed) + "." if failed else f"Result: {last.get('status') or 'not passed'}.")
                    + f" It is trained again once {modeltrain.RETRAIN_NEW} more trades have been judged.")
            ok = False
        else:
            says = (f"Not trained yet: {d.get('rows', 0)} of {d.get('needed', 200)} judged trades, with "
                    f"{d.get('needed_of_each', 30)} of each outcome.")
            ok = False
        out.append({"name": name, "in_use": bool(d.get("model_in_use")), "ok": ok, "says": says})
    return out


def check(memory: Memory, today: date | None = None) -> dict:
    """The whole check: each lab rule, the Signals book's $100,000, the models, and one plain verdict."""
    today = today or local_now().date()
    spy = _spy(memory)
    rules, lab_money = _lab(memory, today)
    signals = _signals(memory, today, spy, _regimes(spy))
    models = _models(memory)
    ready = [r["name"] for r in rules if r["ready"]] + (["the Signals book"] if signals["ready"] else [])
    fast = [r["name"] for r in rules if r["fast"]["ready"] and not r["ready"]]
    every = rules + [signals]
    closest = max(every, key=lambda r: (r["passed"], r["finished"]["closed"])) if every else None
    if ready:
        verdict = (f"On paper, {', '.join(ready)} {'meets' if len(ready) == 1 else 'meet'} every test. Paper trades "
                   "leave out slippage, taxes and the pull to break the rules, so a paper record is not a promise. "
                   "Buddy never places a real order: any real trade is your decision, through your own broker.")
    elif fast:
        verdict = (f"On the fast track: {', '.join(fast)} passed (a ten-year replay that beat the market, and six "
                   "weeks or more of live picks that agree with it). That is weaker evidence than all six tests: if "
                   "you try it with real money, start small. Buddy never places a real order.")
    else:
        verdict = "Not ready for real money: no rule has passed every test yet."
        if not any(r["finished"]["closed"] for r in every):
            verdict += " No paper trade has run its full course yet (most rules hold a trade up to 28 days)."
        elif closest:
            verdict += (f" Closest: {closest['name']}, {closest['passed']} of {closest['of']} tests "
                        f"(still needs: {', '.join(t[0].lower() + t[1:] for t in closest['missing'])}).")
        lab_fast = [r for r in rules if r["trading"]]
        if lab_fast:
            near = max(lab_fast, key=lambda r: (r["fast"]["passed"], r["finished"]["closed"]))
            verdict += (f" Nearest the fast track: {near['name']}, {near['fast']['passed']} of {near['fast']['of']}.")
    waiting = sum(r["waiting"]["closed"] for r in rules)
    stops = sum(r["waiting"]["stop"] for r in rules)
    notes = []
    if waiting:
        notes.append(f"{waiting} of the lab's closed trades and tracked picks were opened less than their holding time ago ({stops} at "
                     "their stop). They are left out until their full time has passed: early on, a trade can close "
                     "only at its stop or its target, and the stop is half as far away, so early closes are mostly "
                     "losses while the winners are still open.")
    pot = signals["pot"]
    if lab_money["in_open_trades"] > pot["started_with"]:
        notes.append(f"You started with ${pot['started_with']:,.0f}: that is the Signals book's pot. The strategy lab "
                     f"has no pot: it puts ${lab_money['stake']:,.0f} on every pick, and has "
                     f"${lab_money['in_open_trades']:,.0f} in {lab_money['open']} open trades now, so a "
                     f"${pot['started_with']:,.0f} account could not hold them all. Judge the lab by its result a "
                     "trade; following it for real would need a rule for which picks to take.")
    if signals["avoid_calls"]["closed"]:
        notes.append(f"The Signals book's {signals['avoid_calls']['closed']} closed avoid calls hold no money: "
                     f"{signals['avoid_calls']['right']} were right (the price fell). They are not counted here.")
    try:
        from . import stratlab  # noqa: PLC0415
        focus = json.loads(memory.get(stratlab.FOCUS_KEY) or "{}")
    except (ValueError, ImportError):
        focus = {}
    try:
        replay_span = json.loads(memory.get("stratlab:replay") or "{}")
    except ValueError:
        replay_span = {}
    return {"verdict": verdict, "ready": ready, "fast_track": fast, "focus": focus, "rules": rules,
            "replay": {k: replay_span.get(k) for k in ("from", "to", "trades", "state")}, "signals": signals, "lab_money": lab_money,
            "models": models, "notes": notes, "as_of": today.isoformat(),
            "how": "Worked out by Buddy's code from the paper trades, after 0.2% costs, against the S&P 500 fund over "
                   "the same days. A trade counts once it has run its course. No AI model is used. Buddy never "
                   "places a real order."}
