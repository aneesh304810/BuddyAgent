"""Strategy lab: well-known trading rules, each paper-traded every weekday, to see which hold up and to collect
the data a model needs.

The Signals book (simbook.py) waits for a Reddit spike or Intelligence evidence. The lab does not wait for
anything: each weekday it reads the daily prices of about a hundred large US stocks and funds and lets each
rule below open paper trades by itself. No AI decides a trade, and no real order is ever placed.

  trend       Trend following: the price is above its 50-day average, that is above the 200-day average, and
              today's close is the highest of the last 20 days.
  momentum    Momentum: the three strongest of the list over the last six months (leaving out the last week),
              each still above its 200-day average.
  dip         Buy the dip: a stock in a long-term rise (above its 200-day average) that has fallen hard in the
              short term (14-day RSI under 30). Held 10 days at most.
  breakout    Breakout: a new one-year high on at least one and a half times the usual volume.
  sectors     Sector rotation: the three strongest of the eleven sector funds over three months.
  insiders    Insider buying: a company on the recommended watchlist or yours whose insiders have been net
              buyers for three months, with the price above its 50-day average (needs the Finnhub key).

  Every trade   is $1,000 of pretend money, bought at that day's close. The stop is twice the average daily range
                below (never under 4% or over 12%), the target twice as far above, and it is sold after the
                rule's time limit if neither is reached. A rule opens at most three new trades a day and holds a
                symbol once at a time.
  Every close   keeps the result, the S&P 500 fund's move over the same days, and the figures the trade was
                opened on (RSI, distance from the averages, recent returns, volume, daily range), so a model can
                later learn which conditions went with the wins.

  History      so that a rule does not need months of live trades to be judged, every rule is also replayed over
               the past years of daily prices, day by day, seeing only what was known on each day. Those trades
               are kept apart and marked as history. One caution the page states: the list of companies is
               today's (those that failed or shrank are missing, which flatters the past).
  Your rules   a strategy document you upload becomes a rule here once you approve it (stratrules.py).

  Costs        every result shown has 0.2% taken off for buying and selling.
  The splits   a rule's history is also shown by the market when the trade opened (rising or falling), for the
               earlier 70% of the period against the latest 30%, and year by year, so one good stretch cannot
               carry it.
  The model    closed lab trades, live and replayed, are rows for the shared learning core (modeltrain.py, domain
               "lab"): did the trade make money after costs, given the figures it was opened on, the rule, and
               the market then. A model is used only if it passes the core's tests; then each new trade shows
               its odds. The rules keep trading either way, so the data keeps coming.

  Focus        up to five rules with the strongest ten-year replay (beat the market in both the earlier years and
               the latest stretch first, then by how much) trade; the rest are paused, their records kept. Chosen
               again at the start of each month, so luck in one month cannot keep a rule in.
  10-day       each focused rule with a longer holding time also runs as a 10-day version, so finished results
               come about three times sooner (more trades, a little more noise and cost per trade).
  Budget       the lab's money in open trades stays within $100,000, at most three funded picks a rule a day; when
               a trained model is in use, the picks with its best odds are funded first.
  Shadow picks every other pick of a trading rule (up to ten a rule a day) is tracked without money: opened and
               closed by the same stop, target and time, so the rule's record and the model's data grow several
               times faster. They are kept apart (lab_shadow) and never counted as money.
  More figures for the model, worked out from prices so the replay has them too: the strength of the sector
               fund the stock moves with most (and the stock against it), and the days since its last big-volume
               day (often earnings). Live trades also carry the week's news tone when that key is set.

Daily prices decide stops and targets, so a real fill could differ; taxes are not taken off. A rule is called
unproven until 30 of its trades have closed.
"""

import json
import math
import logging
from datetime import date

from .memory import Memory
from .tools import local_now

log = logging.getLogger("buddy.stratlab")

STAKE, A_DAY, PROVEN_AFTER = 1000.0, 3, 30
COST = 0.002  # buying and selling, taken off every result shown (0.2% of the trade)
STOP_MIN, STOP_MAX, STOP = 0.04, 0.12, 0.07
DAY_KEY, REPLAY_KEY = "stratlab:day", "stratlab:replay"
LAB_POT, SHADOW_A_DAY, FOCUS_N = 100_000.0, 10, 5
SHORT_HOLD, SHORT_SUFFIX, FOCUS_KEY = 10, "_10d", "stratlab:focus"
REPLAY_MONTHS, WINDOW = 120, 260  # how far back history is replayed; the days of prices a rule may look at
STRATEGIES = {  # key -> (name, the rule in words, what it reads, days held at most)
    "trend": ("Trend following", "Above the 50-day average, itself above the 200-day, at a 20-day high", "Price", 28),
    "momentum": ("Momentum", "The three strongest over six months, each above its 200-day average", "Price", 28),
    "dip": ("Buy the dip", "In a long-term rise but fallen hard in the short term (RSI under 30)", "Price", 10),
    "breakout": ("Breakout", "A new one-year high on at least 1.5 times the usual volume", "Price and volume", 28),
    "sectors": ("Sector rotation", "The three strongest sector funds over three months", "Sector funds", 28),
    "insiders": ("Insider buying", "Insiders net buyers for three months, price above its 50-day average",
                 "Company insiders' filings", 28),
}
SCHEMA = ["CREATE SEQUENCE IF NOT EXISTS lab_id",
          """CREATE TABLE IF NOT EXISTS lab_trades (
    id BIGINT PRIMARY KEY DEFAULT nextval('lab_id'), strategy VARCHAR, symbol VARCHAR, opened DATE, entry DOUBLE,
    stop DOUBLE, target DOUBLE, shares DOUBLE, hold_days INTEGER, why VARCHAR, features VARCHAR, spy_entry DOUBLE,
    status VARCHAR DEFAULT 'open', closed DATE, exit DOUBLE, ret DOUBLE, spy_ret DOUBLE, why_closed VARCHAR)""",
          "ALTER TABLE lab_trades ADD COLUMN IF NOT EXISTS backfilled BOOLEAN DEFAULT FALSE",
          "ALTER TABLE lab_trades ADD COLUMN IF NOT EXISTS regime VARCHAR DEFAULT ''",
          "CREATE SEQUENCE IF NOT EXISTS lab_shadow_id",
          """CREATE TABLE IF NOT EXISTS lab_shadow (
    id BIGINT PRIMARY KEY DEFAULT nextval('lab_shadow_id'), strategy VARCHAR, symbol VARCHAR, opened DATE,
    entry DOUBLE, stop DOUBLE, target DOUBLE, hold_days INTEGER, why VARCHAR, features VARCHAR, spy_entry DOUBLE,
    regime VARCHAR DEFAULT '', status VARCHAR DEFAULT 'open', closed DATE, exit DOUBLE, ret DOUBLE, spy_ret DOUBLE,
    why_closed VARCHAR)"""]
TABLES = ("lab_trades", "lab_shadow")


def _run(memory: Memory, sql: str, params: tuple = ()) -> list[dict]:
    from . import pricebook  # noqa: PLC0415
    return pricebook.run(memory, sql, params)


def _ready(memory: Memory) -> None:
    for statement in SCHEMA:
        _run(memory, statement)


def universe(memory: Memory | None = None) -> list[str]:
    """The built-in list of large US stocks and funds, plus the stock list chosen for the lab (benchmarks.py)."""
    from . import market_school  # noqa: PLC0415
    from .markets import US  # noqa: PLC0415
    extra = []
    if memory is not None:
        try:
            from . import benchmarks  # noqa: PLC0415
            extra = benchmarks.lab_symbols(memory)
        except Exception:
            log.info("lab: no chosen stock list", exc_info=True)
    try:  # the stocks the tracked investment firms bought (pros.py), so "Copy the pros" can be priced and replayed
        from . import pros  # noqa: PLC0415
        extra = list(extra) + (pros.symbols(memory) if memory is not None else [])
    except Exception:  # noqa: BLE001
        log.info("lab: the pros' stocks are unavailable", exc_info=True)
    return sorted(set(US) | set(market_school.SECTORS) | set(extra))


def figures(bars: list[dict]) -> dict | None:
    """The numbers every rule reads, from one symbol's daily prices. None without a year of them."""
    from .markets import atr, ema_series, rsi, sma  # noqa: PLC0415
    closes = [b["c"] for b in bars]
    if len(closes) < 252:
        return None
    recent = closes[-120:]  # MACD: the 12-day average less the 26-day, against its own 9-day average
    line = [a - b for a, b in zip(ema_series(recent, 12), ema_series(recent, 26))]
    macd = line[-1] - ema_series(line, 9)[-1]
    price, a50, a200 = closes[-1], sma(closes, 50), sma(closes, 200)
    a150, a200_before = sma(closes, 150), sma(closes[:-21], 200)  # the 200-day average a month ago
    box = closes[-21:-1]  # the 20 closes before today: the "box" a breakout leaves
    swing = atr(bars)
    jumps = sorted((b / a - 1 for a, b in zip(closes[-22:], closes[-21:]) if a), reverse=True)[:5]
    volumes = [b.get("v") or 0 for b in bars]
    usual = sum(volumes[-21:-1]) / 20
    run_sum = [0.0]
    for v in volumes:
        run_sum.append(run_sum[-1] + v)
    spike = 63  # days since a day on 3 times its usual volume (often earnings), 63 when none in three months
    for back in range(0, min(63, len(volumes) - 21)):
        i = len(volumes) - 1 - back
        before = (run_sum[i] - run_sum[i - 20]) / 20
        if before and volumes[i] >= 3 * before:
            spike = back
            break
    return {**_more(closes, volumes), "price": price, "rsi": round((rsi(closes) or [50.0])[-1], 1),
            "above_20": round(price / sma(closes, 20) - 1, 4),
            "above_50": round(price / a50 - 1, 4), "above_200": round(price / a200 - 1, 4),
            "avg50_above_200": a50 > a200, "ret_5": round(price / closes[-6] - 1, 4),
            "ret_252": round(price / closes[-252] - 1, 4), "below_high": round(price / max(closes[-252:]) - 1, 4),
            "ret_20": round(price / closes[-21] - 1, 4),
            "ret_63": round(price / closes[-64] - 1, 4), "ret_126": round(closes[-6] / closes[-127] - 1, 4),
            "lottery": round(sum(jumps) / len(jumps), 4) if jumps else None,
            "macd_hist": round(macd / price, 5) if price else None,
            "zscore_30": _zscore(closes[-30:]),
            "volume_trend": (round((sum(volumes[-63:]) / 63) / (sum(volumes[-252:]) / 252), 2)
                             if sum(volumes[-252:]) else None),
            "high_20": price >= max(closes[-20:]), "high_252": price >= max(closes[-252:]),
            "high_55": price >= max(closes[-55:]), "low_20": price <= min(closes[-20:]),
            "above_150": round(price / a150 - 1, 4), "avg150_above_200": a150 > a200, "avg50_above_150": a50 > a150,
            "avg200_rising": a200 > a200_before,
            "box_20": round((max(box) - min(box)) / max(box), 4) if max(box) else None,
            "above_box": round(price / max(box) - 1, 4) if max(box) else None,
            "volume_times": round(volumes[-1] / usual, 2) if usual else None, "spike_days": spike,
            "atr_pct": round(swing / price, 4) if swing else None}


def _more(closes: list[float], volumes: list[float]) -> dict:
    """Further figures from the same daily prices (the kinds used in published factor research): the classic
    twelve-months-less-one momentum, how steady the rise was, how calm or jumpy the price is now against its own
    usual, where it sits in its recent range, how deep its recent fall was, and how easily it trades."""
    price = closes[-1]
    daily = [b / a - 1 for a, b in zip(closes[-64:], closes[-63:]) if a]
    last20 = daily[-20:]
    spread = lambda xs: (sum((x - sum(xs) / len(xs)) ** 2 for x in xs) / len(xs)) ** 0.5 if xs else 0.0  # noqa: E731
    s20, s63 = spread(last20), spread(daily)
    mean63 = sum(daily) / len(daily) if daily else 0.0
    low, high = min(closes[-20:]), max(closes[-20:])
    mean20 = sum(closes[-20:]) / 20
    peak, fall = closes[-63], 0.0
    for c in closes[-63:]:
        peak = max(peak, c)
        fall = min(fall, c / peak - 1)
    months = [closes[-1 - 21 * i] / closes[-1 - 21 * (i + 1)] - 1 for i in range(11) if closes[-1 - 21 * (i + 1)]]
    traded = sum(c * v for c, v in zip(closes[-20:], volumes[-20:])) / 20
    return {"ret_1": round(price / closes[-2] - 1, 4) if closes[-2] else None,
            "ret_12_1": round(closes[-22] / closes[-252] - 1, 4) if closes[-252] else None,
            "above_low": round(price / min(closes[-252:]) - 1, 4) if min(closes[-252:]) else None,
            "months_up": round(sum(1 for m in months if m > 0) / len(months), 2) if months else None,
            "vol_20": round(s20 * 252 ** 0.5, 4),
            "vol_change": round(s20 / s63, 2) if s63 > 1e-9 else None,
            "range_20": round((price - low) / (high - low), 3) if high > low else None,
            "band_width": round(4 * spread(closes[-20:]) / mean20, 4) if mean20 else None,
            "up_days": round(sum(1 for d in last20 if d > 0) / len(last20), 2) if last20 else None,
            "skew_63": (round(sum((d - mean63) ** 3 for d in daily) / len(daily) / s63 ** 3, 3) if s63 > 1e-9 else None),
            "fall_63": round(fall, 4),
            "traded": round(math.log10(traded), 2) if traded > 0 else None}


def market_index(bars: dict) -> dict:
    """{symbol: {day: (beta, volatility)}} from daily returns: beta is how much the stock has moved with the S&P 500
    fund over the last 252 trading days it shares with it, volatility its yearly swing over the last 63. Worked out
    with running sums, so a whole history costs one pass per symbol."""
    spy = {b["d"]: b["c"] for b in bars.get("SPY") or []}
    out = {}
    for s, bs in bars.items():
        days, xs, ys = [], [], []
        for a, b in zip(bs, bs[1:]):
            if a["d"] in spy and b["d"] in spy and a["c"] and spy[a["d"]]:
                days.append(b["d"])
                xs.append(b["c"] / a["c"] - 1)
                ys.append(spy[b["d"]] / spy[a["d"]] - 1)
        sx, sy, sxy, syy, sxx = [0.0], [0.0], [0.0], [0.0], [0.0]
        for x, y in zip(xs, ys):
            sx.append(sx[-1] + x); sy.append(sy[-1] + y); sxy.append(sxy[-1] + x * y)  # noqa: E702
            syy.append(syy[-1] + y * y); sxx.append(sxx[-1] + x * x)  # noqa: E702
        got = {}
        for i in range(120, len(days) + 1):
            j, k = max(0, i - 252), max(0, i - 63)
            n, m = i - j, i - k
            var = (syy[i] - syy[j]) / n - ((sy[i] - sy[j]) / n) ** 2
            cov = (sxy[i] - sxy[j]) / n - ((sx[i] - sx[j]) / n) * ((sy[i] - sy[j]) / n)
            swing = max(0.0, (sxx[i] - sxx[k]) / m - ((sx[i] - sx[k]) / m) ** 2) ** 0.5 * 252 ** 0.5
            got[days[i - 1]] = (round(cov / var, 3) if var > 1e-12 else None, round(swing, 4))
        out[s] = got
    return out


def _with_market(f: dict, index: dict, symbol: str, day: str) -> dict:
    beta, swing = (index.get(symbol) or {}).get(day) or (None, None)
    return {**f, "beta": beta, "vol_63": swing}


def sector_map(bars: dict, first: bool = False) -> dict[str, str]:
    """{symbol: the sector fund its daily moves follow most closely} over a year of prices: the latest year, or
    (first=True, for the replay) its first year, so history never uses what came later."""
    from . import market_school  # noqa: PLC0415

    def moves(bs: list[dict]) -> dict[str, float]:
        bs = bs[:253] if first else bs[-253:]
        return {b["d"]: b["c"] / a["c"] - 1 for a, b in zip(bs, bs[1:]) if a["c"]}
    funds = {k: moves(bars[k]) for k in market_school.SECTORS if bars.get(k)}
    out = {}
    for sym, bs in bars.items():
        if sym in funds or sym == "SPY" or not bs:
            continue
        mine = moves(bs)
        best, score = None, -2.0
        for fund, theirs in funds.items():
            days = [d for d in mine if d in theirs]
            if len(days) < 60:
                continue
            xs, ys = [mine[d] for d in days], [theirs[d] for d in days]
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
            sxx, syy = sum((x - mx) ** 2 for x in xs), sum((y - my) ** 2 for y in ys)
            r = sxy / (sxx * syy) ** 0.5 if sxx > 0 and syy > 0 else -2.0
            if r > score:
                best, score = fund, r
        if best:
            out[sym] = best
    return out


def _with_sector(figs: dict, sectors: dict) -> dict:
    """The sector fund's three months against the S&P 500 fund, and the stock's against its sector fund."""
    spy = (figs.get("SPY") or {}).get("ret_63")
    for sym, f in figs.items():
        fund = sym if sym in sectors.values() else sectors.get(sym)
        mine = (figs.get(fund) or {}).get("ret_63") if fund else None
        if mine is not None and spy is not None:
            f["sector_63"] = round(mine - spy, 4)
            f["vs_sector_63"] = round(f["ret_63"] - mine, 4)
    return figs


def _with_rank(figs: dict) -> dict:
    """rs_rank: each stock's strength over the year, the latest three months counting double (the way trading
    books rank leaders), as a percentile 1-99 among the stocks Buddy watches that day. market_up: 1 when the S&P 500
    fund is above its 200-day average."""
    from . import market_school  # noqa: PLC0415
    funds = set(market_school.SECTORS) | set(market_school.INDEXES) | set(market_school.COMMODITIES) | {"SPY"}
    scored = sorted(((f["ret_63"] + f["ret_252"], s) for s, f in figs.items()
                     if s not in funds and f.get("ret_63") is not None and f.get("ret_252") is not None))
    n = len(scored)
    for i, (_, s) in enumerate(scored):
        figs[s]["rs_rank"] = max(1, min(99, round(100 * (i + 0.5) / n))) if n else None
    spy = (figs.get("SPY") or {}).get("above_200")
    for f in figs.values():
        f["market_up"] = None if spy is None else spy > 0
    return figs


def _zscore(closes: list[float]) -> float | None:
    """How far today's price is from its 30-day average, in units of its own usual spread (-1 is one below)."""
    mean = sum(closes) / len(closes)
    spread = (sum((c - mean) ** 2 for c in closes) / len(closes)) ** 0.5
    return round((closes[-1] - mean) / spread, 3) if spread > 1e-9 else None


def picks(strategy: str, figs: dict, extra: dict | None = None) -> list[tuple[str, str]]:
    """(symbol, why) for one rule, strongest first. `figs`: {symbol: figures}. `extra`: insiders' net buying."""
    from . import market_school  # noqa: PLC0415
    pct = lambda v: f"{v:+.1%}"  # noqa: E731
    if strategy == "trend":
        got = [(s, f) for s, f in figs.items() if f["above_50"] > 0 and f["avg50_above_200"] and f["high_20"]]
        got.sort(key=lambda x: -x[1]["ret_20"])
        return [(s, f"a 20-day high, {pct(f['above_50'])} above its 50-day average, which is above the 200-day")
                for s, f in got]
    if strategy == "momentum":
        got = sorted(((s, f) for s, f in figs.items() if f["above_200"] > 0), key=lambda x: -x[1]["ret_126"])[:3]
        return [(s, f"{pct(f['ret_126'])} over six months, among the three strongest, above its 200-day average")
                for s, f in got]
    if strategy == "dip":
        got = sorted(((s, f) for s, f in figs.items() if f["above_200"] > 0 and f["rsi"] < 30), key=lambda x: x[1]["rsi"])
        return [(s, f"RSI {f['rsi']:g} (fallen hard) while still {pct(f['above_200'])} above its 200-day average")
                for s, f in got]
    if strategy == "breakout":
        got = [(s, f) for s, f in figs.items() if f["high_252"] and (f["volume_times"] or 0) >= 1.5]
        got.sort(key=lambda x: -(x[1]["volume_times"] or 0))
        return [(s, f"a new one-year high on {f['volume_times']:g} times its usual volume") for s, f in got]
    if strategy == "sectors":
        got = sorted(((s, f) for s, f in figs.items() if s in market_school.SECTORS), key=lambda x: -x[1]["ret_63"])[:3]
        return [(s, f"{market_school.SECTORS[s]}: {pct(f['ret_63'])} over three months, among the three strongest "
                    "sectors") for s, f in got if f["ret_63"] > 0]
    if strategy == "insiders":
        got = sorted(((s, n) for s, n in (extra or {}).items() if n >= 20 and s in figs and figs[s]["above_50"] > 0),
                     key=lambda x: -x[1])
        return [(s, "insiders have been net buyers for three months, and the price is above its 50-day average")
                for s, _ in got]
    return []


def rules_in_use(memory: Memory, proposed: bool = False) -> dict:
    """Every rule that trades: the six built in, then the ones the owner added and approved. proposed: also the ones
    still waiting for approval, so they can be tested on past prices before anyone switches them on.
    {key: {"name", "rule", "reads", "hold", "custom": the added rule or None}}"""
    out = {k: {"name": n, "rule": r, "reads": reads, "hold": hold, "custom": None}
           for k, (n, r, reads, hold) in STRATEGIES.items()}
    try:
        from . import stratrules  # noqa: PLC0415
        for r in [r for r in stratrules.rules(memory) if r["status"] == "active" or (proposed and r["status"] == "proposed")]:
            out[r["key"]] = {"name": r["name"], "rule": r["in_words"], "reads": "Your document: " + (r["source"] or "pasted text"),
                             "hold": r["rule"]["hold_days"], "custom": r["rule"]}
    except Exception:
        log.info("lab: added rules unavailable", exc_info=True)
    for key in focus(memory) or []:  # each focused rule's 10-day version
        base = out.get(key)
        if base and base["hold"] > SHORT_HOLD:
            out[key + SHORT_SUFFIX] = {**base, "name": base["name"] + " (10-day)", "hold": SHORT_HOLD,
                                       "rule": base["rule"] + "; held 10 days at most", "base": key,
                                       "variant_of": key}
    return out


def focus(memory: Memory) -> list[str] | None:
    """The rules that trade now (None: no focus yet, every rule trades)."""
    try:
        return json.loads(memory.get(FOCUS_KEY) or "{}").get("keys") or None
    except ValueError:
        return None


def trading(memory: Memory, specs: dict | None = None) -> dict:
    """The rules in use that open trades now: the focused ones and their 10-day versions (all, with no focus)."""
    specs = specs if specs is not None else rules_in_use(memory)
    keys = focus(memory)
    return {k: v for k, v in specs.items() if not keys or k in keys or v.get("variant_of") in keys}


def choose_focus(memory: Memory, today: date | None = None, force: bool = False) -> dict:
    """Up to FOCUS_N rules with the strongest ten-year replay, chosen again at the start of each month: those that
    beat the market in both the earlier years and the latest stretch first, then by their result a trade against
    the market. Needs the replay (30 or more replayed trades a rule)."""
    today = today or local_now().date()
    try:
        state = json.loads(memory.get(FOCUS_KEY) or "{}")
    except ValueError:
        state = {}
    if not force and state.get("month") == today.strftime("%Y-%m"):
        return state
    _ready(memory)
    rows = _run(memory, "SELECT strategy, ret, spy_ret, closed, regime FROM lab_trades WHERE status = 'closed' AND "
                        "COALESCE(backfilled, FALSE) AND ret IS NOT NULL")
    scored = []
    for key, spec in rules_in_use(memory).items():
        if spec.get("variant_of"):
            continue
        mine = [r for r in rows if r["strategy"] == key]
        if len(mine) < PROVEN_AFTER:
            continue
        rec, split = _record(mine), _splits(mine)
        both = split.get("verdict", "").startswith("beat the market in both")
        scored.append((both, rec["average_vs_market"] if rec["average_vs_market"] is not None else -1.0, key))
    scored.sort(reverse=True)
    beat = [k for _, v, k in scored if v > 0][:FOCUS_N]  # rules whose replay beat the market after costs
    filled = [k for _, _, k in scored if k not in beat][:max(0, 4 - len(beat))]  # so the lab keeps learning
    state = {"keys": beat + filled, "filled": filled, "month": today.strftime("%Y-%m"),
             "chosen": today.isoformat(),
             "scores": {k: {"beat_both": b, "vs_market": v} for b, v, k in scored},
             "note": "" if scored else "no rule has been replayed yet: every rule trades until the replay is done"}
    memory.set(FOCUS_KEY, json.dumps(state))
    return state


def _picks(key: str, spec: dict, figs: dict, extra: dict | None) -> list[tuple[str, str]]:
    if spec["custom"]:
        from . import stratrules  # noqa: PLC0415
        return stratrules.picks(spec["custom"], figs)
    return picks(spec.get("base") or key, figs, extra)


def _regime(figs: dict) -> str:
    """The market when a trade opens, as known that day: rising when the S&P 500 fund is above its 200-day average."""
    spy = figs.get("SPY")
    return "" if not spy else "up" if spy["above_200"] > 0 else "down"


def features_of(strategy: str, features: dict, regime: str) -> dict:
    """A lab trade's figures for a model: the numbers it was opened on, which rule opened it, and the market then."""
    x = {k: float(v) for k, v in features.items() if isinstance(v, (int, float, bool)) and k != "model_p"}
    base = strategy[:-len(SHORT_SUFFIX)] if strategy.endswith(SHORT_SUFFIX) else strategy
    x["rule_" + base] = 1.0
    if base != strategy:
        x["short_hold"] = 1.0
    x["market_rising"] = 1.0 if regime == "up" else 0.0
    return x


def model_rows(memory: Memory, limit: int = 20000) -> list[dict]:
    """Closed lab trades (live and replayed) as rows for the learning core: did the trade make money after costs?"""
    _ready(memory)
    got = []
    for table in TABLES:  # funded and shadow picks alike: the same rule, the same stop, target and time
        got += _run(memory, f"SELECT closed, opened, strategy, ret, features, regime FROM {table} WHERE status = "
                            "'closed' AND ret IS NOT NULL ORDER BY closed DESC LIMIT ?", (limit,))
    got = sorted(got, key=lambda t: str(t["closed"]), reverse=True)[:limit]
    return [{"when": str(t["closed"]), "opened": str(t["opened"]),
             "x": features_of(t["strategy"], json.loads(t["features"] or "{}"), t["regime"] or ""),
             "y": int(t["ret"] - COST > 0), **({"regime": t["regime"]} if t["regime"] else {})} for t in reversed(got)]


def _target(price: float, stop_pct: float, spec: dict) -> float:
    """Twice as far above as the stop is below; a rule that lets winners run (let_run) has none it can reach."""
    if (spec.get("custom") or {}).get("let_run"):
        return round(price * 100, 4)
    return round(price * (1 + 2 * stop_pct), 4)


def _pros_line(memory: Memory):
    try:
        from . import pros  # noqa: PLC0415
        return pros.timeline(memory)
    except Exception:  # noqa: BLE001 - no 13F filings read yet
        log.info("lab: the pros' filings are unavailable", exc_info=True)
        return None


def _with_pros(figs: dict, day: str, line) -> dict:
    """pros_buying / pros_holding: how many of the tracked funds newly bought or added to (by a quarter or more) a
    stock in their latest 13F filed by that day, and how many hold it. Known only from each filing's date."""
    if line is None:
        return figs
    got = line(day)
    for s, f in figs.items():
        f["pros_buying"], f["pros_holding"] = got.get(s, (0, 0))
    return figs


def _stop_pct(f: dict) -> float:
    return max(STOP_MIN, min(2 * f["atr_pct"], STOP_MAX)) if f["atr_pct"] else STOP


def replay(memory: Memory, data=None, months: int = REPLAY_MONTHS, keys: list[str] | None = None,
           proposed: bool = False) -> dict:
    """Run the rules over past daily prices, one day at a time, each day seeing only the prices up to that day.
    Finished trades are kept, marked as history; a rule's earlier history is replaced. Returns counts per rule."""
    from . import stratrules  # noqa: PLC0415
    _ready(memory)
    if data is None:
        from .markets import Data  # noqa: PLC0415
        data = Data(memory)
    specs = {k: v for k, v in rules_in_use(memory, proposed).items() if (not keys or k in keys) and k != "insiders"}
    from . import pricestore  # noqa: PLC0415  the kept daily prices: only what is missing is downloaded
    bars = pricestore.fetch(memory, data, sorted(set(universe(memory)) | {"SPY"}), days=months * 31 + 420)
    spy = bars.get("SPY") or []
    if len(spy) < WINDOW + 30:
        return {"trades": {}, "note": "there is not enough price history to replay"}
    at = {s: {b["d"]: i for i, b in enumerate(bs)} for s, bs in bars.items()}
    spy_close = {b["d"]: b["c"] for b in spy}
    index = market_index(bars)
    sectors = sector_map(bars, first=True)
    pro_line = _pros_line(memory)
    held: dict[str, dict[str, dict]] = {k: {} for k in specs}
    done: list[tuple] = []
    for day in [b["d"] for b in spy][WINDOW:]:
        today = date.fromisoformat(day)
        figs, bar = {}, {}
        for s, bs in bars.items():
            i = at[s].get(day)
            if i is None or i + 1 < WINDOW:
                continue
            bar[s] = bs[i]
            f = figures(bs[i + 1 - WINDOW: i + 1])
            if f:
                figs[s] = _with_market(f, index, s, day)
        _with_sector(figs, sectors)
        _with_rank(figs)
        _with_pros(figs, day, pro_line)
        for key, spec in specs.items():
            for s, t in list(held[key].items()):
                b = bar.get(s)
                if not b:
                    continue
                end = None
                if b["l"] <= t["stop"]:
                    end = (t["stop"], "stopped out")
                elif b["h"] >= t["target"]:
                    end = (t["target"], "reached the target")
                elif spec["custom"] and spec["custom"]["sell"] and s in figs and stratrules.passes(figs[s], spec["custom"]["sell"]):
                    end = (b["c"], "the rule's sell condition")
                elif (today - t["opened"]).days >= spec["hold"]:
                    end = (b["c"], f"{spec['hold']} days were up")
                if end:
                    done.append((key, s, t["opened"].isoformat(), t["entry"], t["stop"], t["target"], round(STAKE / t["entry"], 4),
                                 spec["hold"], t["why"], json.dumps(t["features"]), t["spy"], day, round(end[0], 4),
                                 round(end[0] / t["entry"] - 1, 5),
                                 round(spy_close[day] / t["spy"] - 1, 5) if t["spy"] else None, end[1], t["regime"]))
                    del held[key][s]
            opened = 0
            for s, why in _picks(key, spec, figs, {}):
                if opened >= A_DAY:
                    break
                if s in held[key]:
                    continue
                f = figs[s]
                pct = _stop_pct(f)
                held[key][s] = {"opened": today, "regime": _regime(figs), "entry": f["price"],
                                "stop": round(f["price"] * (1 - pct), 4),
                                "target": _target(f["price"], pct, spec), "why": why,
                                "features": {k: v for k, v in f.items() if k != "price"}, "spy": spy_close.get(day)}
                opened += 1
    for key in specs:
        _run(memory, "DELETE FROM lab_trades WHERE backfilled AND strategy = ?", (key,))
    for row in done:
        _run(memory, "INSERT INTO lab_trades (strategy, symbol, opened, entry, stop, target, shares, hold_days, why, features, "
                     "spy_entry, closed, exit, ret, spy_ret, why_closed, regime, status, backfilled) VALUES (?, ?, ?, ?, ?, ?, "
                     "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'closed', TRUE)", row)
    counts = {k: sum(1 for r in done if r[0] == k) for k in specs}
    memory.set("modeltrain:fresh:lab", local_now().date().isoformat())  # the model learns the new history next week
    memory.set(REPLAY_KEY, json.dumps({"state": "done", "at": local_now().isoformat(timespec="minutes"), "months": months,
                                       "from": spy[WINDOW]["d"], "to": spy[-1]["d"], "trades": sum(counts.values())}))
    return {"trades": counts, "from": spy[WINDOW]["d"], "to": spy[-1]["d"]}


def replay_in_background(memory: Memory, keys: list[str] | None = None) -> str:
    """Start the replay without making the caller wait (it can take a minute or two). One at a time."""
    import threading  # noqa: PLC0415
    try:
        state = json.loads(memory.get(REPLAY_KEY) or "{}")
    except ValueError:
        state = {}
    if state.get("state") == "running":
        return "A replay is already running."
    memory.set(REPLAY_KEY, json.dumps({**state, "state": "running", "started": local_now().isoformat(timespec="minutes")}))

    def work():
        try:
            replay(memory, keys=keys)
        except Exception as e:
            log.exception("the history replay failed")
            memory.set(REPLAY_KEY, json.dumps({"state": "failed", "at": local_now().isoformat(timespec="minutes"),
                                               "why": f"{type(e).__name__}: {str(e)[:120]}"}))
    threading.Thread(target=work, name="lab-replay", daemon=True).start()
    return ("Replaying the rules over about ten years of past prices. This takes several minutes; refresh to see "
            "the result.")


def _insiders(memory: Memory, today: date) -> dict:
    """Net insider buying for the recommended watchlist and the owner's own symbols (at most 20 lookups)."""
    from . import finnhub  # noqa: PLC0415
    if not finnhub.configured():
        return {}
    symbols = []
    try:
        from . import watchpicks  # noqa: PLC0415
        symbols += sorted(watchpicks.symbols(memory))
        symbols += [r["symbol"] for r in memory.db.execute("SELECT symbol FROM mkt_watch WHERE market = 'us'")]
    except Exception:
        log.info("lab: no watchlists for the insiders rule", exc_info=True)
    out = {}
    for s in list(dict.fromkeys(symbols))[:20]:
        try:
            n = finnhub.insiders(memory, s, today=today)
            if n is not None:
                out[s] = float(n)
        except Exception:
            log.info("lab: insiders for %s unavailable", s)
    return out


def settle(memory: Memory, today: date, bars: dict, table: str = "lab_trades") -> int:
    """Walk each open trade (or shadow pick) through the days since it opened: stop, target, or its time limit.
    Returns closes."""
    assert table in TABLES
    spy = {b["d"]: b["c"] for b in bars.get("SPY") or []}
    closed = 0
    for t in _run(memory, f"SELECT * FROM {table} WHERE status = 'open'"):
        opened = str(t["opened"])
        rows = [b for b in bars.get(t["symbol"]) or [] if b["d"] > opened]
        done = None
        for b in rows:
            if b["l"] <= t["stop"]:  # both in one day: the stop is assumed first (the cautious reading)
                done = (b["d"], t["stop"], "stopped out")
            elif b["h"] >= t["target"]:
                done = (b["d"], t["target"], "reached the target")
            if done:
                break
        if not done and rows and (today - date.fromisoformat(opened)).days >= t["hold_days"]:
            done = (rows[-1]["d"], rows[-1]["c"], f"{t['hold_days']} days were up")
        if done:
            day, price, why = done
            _run(memory, f"UPDATE {table} SET status = 'closed', closed = ?, exit = ?, ret = ?, spy_ret = ?, "
                         "why_closed = ? WHERE id = ?",
                 (day, round(price, 4), round(price / t["entry"] - 1, 5),
                  round(spy[day] / t["spy_entry"] - 1, 5) if spy.get(day) and t["spy_entry"] else None, why, t["id"]))
            closed += 1
    return closed


def run(memory: Memory, today: date | None = None, data=None, insiders: dict | None = None) -> dict:
    """One weekday: close what reached its stop, target or time limit, then let each rule open its trades."""
    today = today or local_now().date()
    _ready(memory)
    real = data is None
    if data is None:
        from .markets import Data  # noqa: PLC0415
        data = Data(memory)
    before = focus(memory)
    chosen = choose_focus(memory, today)
    new = [k + SHORT_SUFFIX for k in chosen.get("keys") or [] if k not in (before or [])]
    if new and real:  # a newly focused rule's 10-day version: its ten-year replay, in the background
        replay_in_background(memory, new)
    held = _run(memory, "SELECT strategy, symbol FROM lab_trades WHERE status = 'open'") + \
        _run(memory, "SELECT strategy, symbol FROM lab_shadow WHERE status = 'open'")
    names = sorted(set(universe(memory)) | {h["symbol"] for h in held} | {"SPY"})
    from . import pricestore  # noqa: PLC0415
    bars = pricestore.fetch(memory, data, names, days=400, today=today)
    out = {"closed": settle(memory, today, bars), "opened": {}, "shadow_closed": settle(memory, today, bars, "lab_shadow")}
    figs = {s: f for s, f in ((s, figures(b)) for s, b in bars.items() if b) if f}
    if not figs:
        return {**out, "note": "no daily prices could be read"}
    index = market_index(bars)
    try:  # this week's company figures (earnings surprise, margins, debt): today's values only
        from . import fundamentals  # noqa: PLC0415
        company = fundamentals.latest(memory, today)
    except Exception:
        company = {}
    figs = {s: {**_with_market(f, index, s, bars[s][-1]["d"]), **company.get(s, {})} for s, f in figs.items()}
    _with_sector(figs, sector_map(bars))
    _with_rank(figs)
    _with_pros(figs, today.isoformat(), _pros_line(memory))
    specs = rules_in_use(memory)
    from . import stratrules  # noqa: PLC0415
    for table in TABLES:
        for t in _run(memory, f"SELECT id, strategy, symbol, entry, spy_entry FROM {table} WHERE status = 'open'"):
            sell = ((specs.get(t["strategy"]) or {}).get("custom") or {}).get("sell")
            f = figs.get(t["symbol"])
            if sell and f and stratrules.passes(f, sell):  # an added rule's own reason to sell, at today's close
                spy_now = (bars.get("SPY") or [{}])[-1].get("c")
                _run(memory, f"UPDATE {table} SET status = 'closed', closed = ?, exit = ?, ret = ?, spy_ret = ?, "
                             "why_closed = ? WHERE id = ?",
                     (today.isoformat(), f["price"], round(f["price"] / t["entry"] - 1, 5),
                      round(spy_now / t["spy_entry"] - 1, 5) if spy_now and t["spy_entry"] else None,
                      "the rule's sell condition", t["id"]))
                out["closed" if table == "lab_trades" else "shadow_closed"] += 1
    extra = _insiders(memory, today) if insiders is None else insiders
    spy = (bars.get("SPY") or [{}])[-1].get("c")
    have = {(h["strategy"], h["symbol"]) for h in _run(memory, "SELECT strategy, symbol FROM lab_trades WHERE "
                                                               "status = 'open'")}
    regime = _regime(figs)
    out["already_held"], out["picked"], out["shadowed"], out["tracked_already"] = 0, 0, 0, 0
    live = trading(memory, specs)
    tracked = {(h["strategy"], h["symbol"]) for h in _run(memory, "SELECT strategy, symbol FROM lab_shadow WHERE "
                                                                   "status = 'open'")}
    in_trades = _run(memory, "SELECT SUM(shares * entry) AS m FROM lab_trades WHERE status = 'open' AND NOT "
                             "COALESCE(backfilled, FALSE)")[0]["m"] or 0.0
    slots = max(0, int((LAB_POT - in_trades) // STAKE))  # the lab's money in open trades stays within $100,000
    tone = _news_tone(memory, today)
    try:
        from . import modeltrain  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        modeltrain = None
    order = {k: i for i, k in enumerate(live)}
    cands = []
    for key, spec in live.items():
        n = 0
        for symbol, why in _picks(key, spec, figs, extra):
            if n >= A_DAY + SHADOW_A_DAY:
                break
            out["picked"] += 1
            if (key, symbol) in have:
                out["already_held"] += 1  # the rule still picks it, and it is already an open trade
                continue
            if (key, symbol) in tracked:
                out["tracked_already"] += 1  # already tracked without money from an earlier day
                continue
            f = figs[symbol]
            kept = {k: v for k, v in f.items() if k != "price"}
            if tone(symbol) is not None:
                kept["news_tone"] = tone(symbol)
            try:  # a trained model's odds for this pick, when one has passed its test (modeltrain.py)
                m = modeltrain.predict(memory, "lab", features_of(key, kept, regime)) if modeltrain else None
            except Exception:
                m = None
            if m:
                kept["model_p"] = m["p"]
            cands.append({"key": key, "symbol": symbol, "why": why, "f": f, "kept": kept,
                          "p": m["p"] if m else None, "rank": n})
            n += 1
    if any(c["p"] is not None for c in cands):  # a model in use: its best odds are funded first
        cands.sort(key=lambda c: (-(c["p"] or 0.0), c["rank"], order[c["key"]]))
    else:  # otherwise each rule's strongest picks first, rule by rule
        cands.sort(key=lambda c: (c["rank"], order[c["key"]]))
    funded = {k: 0 for k in specs}
    shadowed = {k: 0 for k in specs}
    for c in cands:
        key, symbol, f = c["key"], c["symbol"], c["f"]
        stop_pct = _stop_pct(f)
        why = c["why"] + (f"; the trained model gives it a {c['p']:.0%} chance of making money" if c["p"] is not None
                          else "")
        row = (key, symbol, today.isoformat(), f["price"], round(f["price"] * (1 - stop_pct), 4),
               _target(f["price"], stop_pct, specs[key]), specs[key]["hold"], why, json.dumps(c["kept"]), spy, regime)
        if funded[key] < A_DAY and slots > 0:
            _run(memory, "INSERT INTO lab_trades (strategy, symbol, opened, entry, stop, target, hold_days, why, "
                         "features, spy_entry, regime, shares) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (*row, round(STAKE / f["price"], 4)))
            funded[key] += 1
            slots -= 1
        elif shadowed[key] < SHADOW_A_DAY:
            if funded[key] < A_DAY:
                out["budget_full"] = True  # it would have been funded: the $100,000 is in open trades
            _run(memory, "INSERT INTO lab_shadow (strategy, symbol, opened, entry, stop, target, hold_days, why, "
                         "features, spy_entry, regime) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", row)
            shadowed[key] += 1
            out["shadowed"] += 1
    out["opened"] = funded
    out["paused"] = [k for k in specs if k not in live]
    return out


def _news_tone(memory: Memory, today: date):
    """symbol -> this week's news tone (-1 to 1) when the news services have scored it, else None."""
    cache: dict[str, float | None] = {}

    def tone(symbol: str) -> float | None:
        if symbol not in cache:
            try:
                from . import newssent  # noqa: PLC0415
                got = newssent.recent(memory, symbol, 7, today)
                cache[symbol] = got["score"] if got else None
            except Exception:  # noqa: BLE001
                cache[symbol] = None
        return cache[symbol]
    return tone


def said(got: dict, open_now: int | None = None) -> str:
    """One plain line on what a run did, including why nothing opened when nothing did."""
    if got.get("note"):
        return got["note"]
    opened = sum(got.get("opened", {}).values())
    line = f"{opened} opened, {got.get('closed', 0)} closed"
    if got.get("shadowed"):
        line += f"; {got['shadowed']} more picks tracked without money"
    if got.get("budget_full"):
        line += f" (the lab's ${LAB_POT:,.0f} is all in open trades)"
    if not opened:
        if got.get("already_held"):
            line += (f". Nothing new: the rules' {got['already_held']} picks today are already open trades from an "
                     "earlier run. Each rule holds a symbol once at a time, so a second run on the same day opens nothing")
        elif not got.get("picked"):
            line += ". No stock or fund met any rule's conditions on the latest prices"
    return line + (f". {open_now} trades are open in all." if open_now is not None else ".")


def due(memory: Memory, now=None) -> bool:
    now = now or local_now()
    return now.weekday() < 5 and now.hour >= 8 and memory.get(DAY_KEY) != now.date().isoformat()


def _not_rules() -> list[dict]:
    from . import strategy_seeds  # noqa: PLC0415
    return strategy_seeds.NOT_RULES


def _record(rows: list[dict]) -> dict:
    """A record after costs: how many made money, the average result, and the average against the market."""
    net = [r["ret"] - COST for r in rows]
    against = [r["ret"] - COST - r["spy_ret"] for r in rows if r["spy_ret"] is not None]
    won = sum(1 for v in net if v > 0)
    return {"closed": len(rows), "won": won,
            "average_result": round(sum(net) / len(net), 4) if net else None,
            "average_vs_market": round(sum(against) / len(against), 4) if against else None,
            "profit": round(sum(STAKE * v for v in net), 2)}


def _splits(rows: list[dict]) -> dict:
    """History cut three ways, so one good stretch cannot carry a rule: by the market when the trade opened, the
    earlier 70% of the period against the latest 30% (which the rule was not picked on), and year by year."""
    if not rows:
        return {}
    rows = sorted(rows, key=lambda r: str(r["closed"]))
    cut = int(len(rows) * 0.7)
    earlier, latest = _record(rows[:cut]), _record(rows[cut:])
    years: dict[str, list] = {}
    for r in rows:
        years.setdefault(str(r["closed"])[:4], []).append(r)
    good = lambda rec: rec["closed"] >= 10 and (rec["average_vs_market"] or 0) > 0  # noqa: E731
    verdict = ("too few trades to say" if len(rows) < PROVEN_AFTER
               else "beat the market in both the earlier years and the latest stretch" if good(earlier) and good(latest)
               else "beat the market earlier but not in the latest stretch" if good(earlier)
               else "did not beat the market after costs")
    return {"rising_market": _record([r for r in rows if r.get("regime") == "up"]),
            "falling_market": _record([r for r in rows if r.get("regime") == "down"]),
            "earlier": earlier, "latest": latest,
            "by_year": [{"year": y, **_record(v)} for y, v in sorted(years.items())], "verdict": verdict}


IDEA_DAYS, IDEAS_SHOWN, IDEAS_KEY = 5, 12, "stratlab:ideas_told"


def ideas(memory: Memory, today: date | None = None, table: list[dict] | None = None) -> dict:
    """What the lab's rules picked in the last few days, one line per symbol, strongest first. A pick counts as
    backed only when the rule that made it beat the market after costs on at least 30 past trades; everything
    else is shown as unproven. An idea to look at, never an instruction: Buddy places no trade."""
    from datetime import timedelta  # noqa: PLC0415
    today = today or local_now().date()
    _ready(memory)
    table = table if table is not None else view(memory)["strategies"]
    rules = {s["key"]: s for s in table}
    rows = _run(memory, "SELECT * FROM lab_trades WHERE status = 'open' AND NOT COALESCE(backfilled, FALSE) AND opened >= ? "
                        "ORDER BY opened DESC, id DESC", ((today - timedelta(days=IDEA_DAYS)).isoformat(),))
    by: dict[str, dict] = {}
    for r in rows:
        spec = rules.get(r["strategy"])
        if not spec:
            continue
        past = spec.get("history") or {}
        backed = (past.get("closed") or 0) >= PROVEN_AFTER and (past.get("average_vs_market") or 0) > 0
        odds = json.loads(r["features"] or "{}").get("model_p")
        idea = by.setdefault(r["symbol"], {"symbol": r["symbol"], "since": str(r["opened"]), "price": r["entry"],
                                           "stop": r["stop"], "target": r["target"], "rules": [], "backed": 0, "odds": None})
        idea["since"] = min(idea["since"], str(r["opened"]))
        if not any(x["rule"] == spec["name"] for x in idea["rules"]):
            idea["rules"].append({"rule": spec["name"], "why": r["why"], "backed": backed,
                                  "record": (f"{past['average_vs_market']:+.1%} a trade against the market on "
                                             f"{past['closed']} past trades" if past.get("closed") else "no past record")})
            idea["backed"] += backed
        if odds is not None:
            idea["odds"] = max(idea["odds"] or 0.0, float(odds))
    out = []
    for idea in by.values():
        liked = idea["odds"] is not None and idea["odds"] >= 0.55
        idea["call"] = ("Stronger" if idea["backed"] >= 2 or (idea["backed"] == 1 and liked)
                        else "Worth a look" if idea["backed"] == 1 else "Unproven")
        idea["line"] = (f"{len(idea['rules'])} rule{'s' if len(idea['rules']) != 1 else ''} picked it"
                        + (f", {idea['backed']} with a record that beat the market" if idea["backed"] else ", none with a proven record")
                        + (f"; the model gives it {idea['odds']:.0%}" if idea["odds"] is not None else ""))
        out.append(idea)
    order = {"Stronger": 0, "Worth a look": 1, "Unproven": 2}
    out.sort(key=lambda i: (order[i["call"]], -i["backed"], -(i["odds"] or 0), i["symbol"]))
    return {"ideas": out[:IDEAS_SHOWN], "counts": {c: sum(1 for i in out if i["call"] == c) for c in order},
            "note": "Picked by the lab's rules from daily prices. Backed means the rule beat the market after costs on at "
                    "least 30 past trades, on today's list of companies, which flatters the past. An idea to look at, "
                    "not advice: Buddy places no trade."}


def message(memory: Memory, today: date | None = None) -> str:
    """One line about ideas that are new today and at least 'Stronger'. Told once a day at most; "" when none."""
    today = today or local_now().date()
    got = [i for i in ideas(memory, today)["ideas"] if i["call"] == "Stronger" and i["since"] == today.isoformat()]
    if not got or memory.get(IDEAS_KEY) == today.isoformat():
        return ""
    memory.set(IDEAS_KEY, today.isoformat())
    return ("🧪 The strategy lab's stronger ideas today: " + "; ".join(f"{i['symbol']} ({i['line']})" for i in got[:3])
            + ". Ideas from rules tested on paper, not advice. Details in Money, Invest, Overview.")


def view(memory: Memory) -> dict:
    """For the Trading tab: each rule with its live record and its record on past prices, the latest live trades,
    and the rules the owner added (proposed, active or paused)."""
    _ready(memory)
    closed = _run(memory, "SELECT strategy, backfilled, ret, spy_ret, closed, regime FROM lab_trades WHERE status = 'closed'")
    live = _run(memory, "SELECT * FROM lab_trades WHERE NOT COALESCE(backfilled, FALSE) ORDER BY opened DESC, id DESC LIMIT 400")
    table = []
    for key, spec in rules_in_use(memory).items():
        mine = [r for r in closed if r["strategy"] == key]
        now, past = _record([r for r in mine if not r["backfilled"]]), _record([r for r in mine if r["backfilled"]])
        table.append({"key": key, "name": spec["name"], "rule": spec["rule"], "reads": spec["reads"],
                      "hold_days": spec["hold"], "yours": bool(spec["custom"]),
                      "open": sum(1 for r in live if r["strategy"] == key and r["status"] == "open"), **now,
                      "history": {**past, **_splits([r for r in mine if r["backfilled"]])},
                      "says": ("Unproven: " + (f"{now['closed']} of {PROVEN_AFTER} closed trades" if now["closed"]
                                               else "no closed trades yet")) if now["closed"] < PROVEN_AFTER
                      else f"{now['won']} of {now['closed']} closed trades made money"})
    names = {k: v["name"] for k, v in rules_in_use(memory).items()}

    def trade(r: dict) -> dict:
        return {"strategy": names.get(r["strategy"], r["strategy"]), "symbol": r["symbol"],
                "opened": str(r["opened"]), "entry": r["entry"], "stop": r["stop"], "target": r["target"],
                "why": r["why"], "closed": str(r["closed"]) if r["closed"] else "", "exit": r["exit"],
                "change": r["ret"], "market_change": r["spy_ret"], "why_closed": r["why_closed"] or ""}
    try:
        from . import stratrules  # noqa: PLC0415
        added, fields = stratrules.rules(memory), stratrules.FIELDS
    except Exception:
        added, fields = [], {}
    try:
        replayed = json.loads(memory.get(REPLAY_KEY) or "{}")
    except ValueError:
        replayed = {}
    return {"strategies": table, "open": [trade(r) for r in live if r["status"] == "open"][:40],
            "closed": sorted((trade(r) for r in live if r["status"] == "closed"), key=lambda t: t["closed"],
                             reverse=True)[:40],
            "added": added, "fields": fields, "replay": replayed, "not_rules": _not_rules(),
            "history_note": "History is each rule replayed over past daily prices, seeing only what was known each day. "
                            "It uses today's list of companies, so those that failed or shrank are missing, which makes "
                            "the past look better than it was.",
            "note": f"Each trade is ${STAKE:,.0f} of pretend money, opened by rule every weekday morning with no AI "
                    f"deciding. Every result shown has {COST:.1%} taken off for the cost of buying and selling. Daily "
                    "closes decide stops and targets. Nothing real is bought."}
