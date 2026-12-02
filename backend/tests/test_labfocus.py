"""The lab, made to learn faster: focus on the rules with the strongest replay (the rest paused), 10-day versions,
shadow picks tracked without money, a $100,000 budget with the model's best odds funded first, and figures the
replay has too (the sector fund a stock moves with, days since a big-volume day)."""

import json
from datetime import date, timedelta

import pytest

from buddy import modeltrain, pricebook, stratlab
from buddy.connectors.hub import ConnectorHub
from buddy.memory import Memory

DAY = date(2026, 11, 16)


@pytest.fixture
def memory(tmp_path):
    m = Memory(tmp_path / "buddy.db")
    ConnectorHub(m)
    stratlab._ready(m)
    yield m
    pricebook.close_all()


def series(closes, volume=1000, last_volume=None, volumes=None):
    start = DAY - timedelta(days=len(closes))
    out = [{"d": (start + timedelta(days=i + 1)).isoformat(), "o": c, "h": c * 1.005, "l": c * 0.995, "c": c,
            "v": (volumes[i] if volumes else volume)} for i, c in enumerate(closes)]
    if last_volume:
        out[-1]["v"] = last_volume
    return out


def rising(n=300, start=100.0, step=0.3):
    return [start + step * i for i in range(n)]


def wiggle(n, seed, start=100.0):
    """Prices with their own day-to-day pattern (a small fixed pseudo-random walk)."""
    x, out, p = seed, [], start
    for _ in range(n):
        x = (x * 1103515245 + 12345) % 2 ** 31
        p *= 1 + ((x % 2001) - 1000) / 50_000
        out.append(round(p, 4))
    return out


class Data:
    def __init__(self, bars):
        self.all = bars

    def bars(self, market, symbols, days=200):
        return {s: self.all[s] for s in symbols if s in self.all}


def history(memory, strategy, n, ret, spy_ret):
    for i in range(n):
        day = (date(2022, 1, 3) + timedelta(days=20 * i)).isoformat()
        pricebook.run(memory, "INSERT INTO lab_trades (strategy, symbol, opened, entry, stop, target, shares, "
                              "hold_days, why, features, spy_entry, closed, exit, ret, spy_ret, why_closed, regime, "
                              "status, backfilled) VALUES (?, 'AAPL', ?, 100, 95, 110, 10, 28, 'x', '{}', 400, ?, 101, ?, "
                              "?, 'x', ?, 'closed', TRUE)", (strategy, day, day, ret, spy_ret, "up" if i % 2 else "down"))


def test_figures_the_replay_has_too():
    vols = [1000] * 300
    vols[-6] = 5000  # a big-volume day five trading days ago
    assert stratlab.figures(series(rising(), volumes=vols))["spike_days"] == 5
    assert stratlab.figures(series(rising()))["spike_days"] == 63  # none in three months
    tech, energy = wiggle(300, 7), wiggle(300, 99)
    bars = {"XLK": series(tech), "XLE": series(energy), "AAPL": series([c * 2 for c in tech]), "SPY": series(rising())}
    sectors = stratlab.sector_map(bars)
    assert sectors == {"AAPL": "XLK"}
    figs = {s: stratlab.figures(b) for s, b in bars.items()}
    stratlab._with_sector(figs, sectors)
    assert figs["AAPL"]["sector_63"] == round(figs["XLK"]["ret_63"] - figs["SPY"]["ret_63"], 4)
    assert figs["AAPL"]["vs_sector_63"] == 0.0  # it moves exactly with its sector fund
    x = stratlab.features_of("momentum_10d", {"rsi": 50.0}, "up")
    assert x["rule_momentum"] == 1.0 and x["short_hold"] == 1.0 and "rule_momentum_10d" not in x


def test_focus_on_the_strongest_replays_and_pause_the_rest(memory):
    history(memory, "momentum", 40, 0.05, 0.01)   # beat the market, earlier and lately
    history(memory, "dip", 40, 0.03, 0.01)
    history(memory, "trend", 40, 0.0, 0.02)       # behind the market
    history(memory, "breakout", 10, 0.09, 0.0)    # too few replayed trades to rank
    got = stratlab.choose_focus(memory, DAY, force=True)
    assert got["keys"] == ["momentum", "dip", "trend"] and got["scores"]["momentum"]["beat_both"]
    assert got["filled"] == ["trend"]  # behind the market: only there to make up four
    specs = stratlab.rules_in_use(memory)
    assert specs["momentum_10d"]["hold"] == 10 and specs["momentum_10d"]["base"] == "momentum"
    assert "dip_10d" not in specs  # already held 10 days at most
    assert set(stratlab.trading(memory)) == {"momentum", "dip", "trend", "momentum_10d", "trend_10d"}
    assert stratlab.choose_focus(memory, DAY + timedelta(days=3)) == got  # kept for the month
    bars = {"AAPL": series(rising(), last_volume=2000), "SPY": series([100.0] * 300)}
    out = stratlab.run(memory, DAY, Data(bars), insiders={})
    assert out["opened"]["breakout"] == 0 and "breakout" in out["paused"] and "sectors" in out["paused"]
    assert out["opened"]["momentum"] == 1 and out["opened"]["momentum_10d"] == 1 and out["opened"]["trend"] == 1
    ten = pricebook.run(memory, "SELECT hold_days FROM lab_trades WHERE strategy = 'momentum_10d'")[0]
    assert ten["hold_days"] == 10


def test_the_100000_budget_and_shadow_picks(memory):
    for i in range(99):  # $99,000 already in open trades
        pricebook.run(memory, "INSERT INTO lab_trades (strategy, symbol, opened, entry, stop, target, shares, hold_days, "
                              "why, features, spy_entry, status) VALUES ('sectors', ?, ?, 100, 93, 114, 10, 28, 'x', "
                              "'{}', 400, 'open')", (f"Q{i}", DAY.isoformat()))
    bars = {"AAPL": series(rising(), last_volume=2000), "SPY": series([100.0] * 300)}
    out = stratlab.run(memory, DAY, Data(bars), insiders={})
    assert sum(out["opened"].values()) == 1 and out["opened"]["trend"] == 1  # one slot: the first rule's pick
    assert out["shadowed"] == 2 and out["budget_full"]  # breakout's and momentum's AAPL, tracked without money
    assert "2 more picks tracked without money" in stratlab.said(out) and "$100,000 is all in open trades" in \
        stratlab.said(out)
    again = stratlab.run(memory, DAY, Data(bars), insiders={})
    assert again["shadowed"] == 0 and again["tracked_already"] == 2  # one at a time, like funded trades
    pick = pricebook.run(memory, "SELECT * FROM lab_shadow WHERE strategy = 'breakout'")[0]
    nxt = (DAY + timedelta(days=1)).isoformat()
    bars["AAPL"].append({"d": nxt, "o": pick["entry"], "h": pick["target"] + 1, "l": pick["entry"],
                         "c": pick["target"], "v": 1000})
    bars["SPY"].append({"d": nxt, "o": 100, "h": 101, "l": 99, "c": 100.5, "v": 1000})
    assert stratlab.settle(memory, DAY + timedelta(days=2), bars, "lab_shadow") == 2
    rows = stratlab.model_rows(memory)
    assert any(r["x"].get("rule_breakout") for r in rows)  # shadow picks teach the model too
    money = pricebook.run(memory, "SELECT COUNT(*) AS n FROM lab_trades WHERE status = 'open'")[0]["n"]
    assert money == 100  # 99 plus the one funded today: closing shadow picks never touches the money


def test_a_model_in_use_funds_its_best_odds_first(memory, monkeypatch):
    for i in range(99):
        pricebook.run(memory, "INSERT INTO lab_trades (strategy, symbol, opened, entry, stop, target, shares, hold_days, "
                              "why, features, spy_entry, status) VALUES ('sectors', ?, ?, 100, 93, 114, 10, 28, 'x', "
                              "'{}', 400, 'open')", (f"Q{i}", DAY.isoformat()))
    monkeypatch.setattr(modeltrain, "predict", lambda m, d, x: {"p": 0.9 if x.get("rule_breakout") else 0.52})
    bars = {"AAPL": series(rising(), last_volume=2000), "SPY": series([100.0] * 300)}
    out = stratlab.run(memory, DAY, Data(bars), insiders={})
    assert out["opened"]["breakout"] == 1 and out["opened"]["trend"] == 0
    funded = pricebook.run(memory, "SELECT why, features FROM lab_trades WHERE strategy = 'breakout'")[0]
    assert "90% chance of making money" in funded["why"] and json.loads(funded["features"])["model_p"] == 0.9
