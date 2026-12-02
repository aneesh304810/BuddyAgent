"""Ready for real money? (readiness.py): rules are judged only on trades that ran their course, after costs, against
the S&P 500, in rising and falling markets, over time and against their replay; the owner's $100,000 pot is shown
against the S&P 500; one plain verdict, never an order."""

from datetime import date, timedelta

import pytest

from buddy import pricebook, readiness, simbook, stratlab
from buddy.connectors.hub import ConnectorHub
from buddy.memory import Memory

TODAY = date(2026, 12, 1)


@pytest.fixture
def memory(tmp_path):
    m = Memory(tmp_path / "buddy.db")
    ConnectorHub(m)
    stratlab._ready(m)
    simbook._ready(m)
    yield m
    pricebook.close_all()


def lab(memory, strategy, opened, ret, spy_ret, regime, status="closed", why="28 days were up", backfilled=False):
    pricebook.run(memory, "INSERT INTO lab_trades (strategy, symbol, opened, entry, stop, target, shares, hold_days, "
                          "why, features, spy_entry, closed, exit, ret, spy_ret, why_closed, regime, status, backfilled) "
                          "VALUES (?, 'AAPL', ?, 100, 93, 114, 10, 28, 'x', '{}', 400, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (strategy, opened.isoformat(), opened.isoformat() if status == "closed" else None,
                   100 * (1 + ret) if status == "closed" else None, ret if status == "closed" else None,
                   spy_ret if status == "closed" else None, why if status == "closed" else None, regime, status,
                   backfilled))


def spy_prices(memory, days=420):
    start = TODAY - timedelta(days=days)
    bars = [{"d": (start + timedelta(days=i)).isoformat(), "o": 400 + i * 0.1, "h": 401 + i * 0.1,
             "l": 399 + i * 0.1, "c": 400 + i * 0.1, "v": 1} for i in range(days + 1)]
    from buddy import pricestore
    pricestore.keep(memory, {"SPY": bars}, "test")


def rule(got, key):
    return next(r for r in got["rules"] if r["key"] == key)


def test_nothing_yet_is_not_ready(memory):
    got = readiness.check(memory, TODAY)
    assert got["verdict"].startswith("Not ready for real money")
    assert all(not r["ready"] for r in got["rules"]) and got["signals"]["pot"]["started_with"] == 100_000
    assert "never places a real order" in got["how"]


def test_a_rule_that_passes_everything_on_paper(memory):
    for i in range(40):  # live: finished, beating the market in both kinds of market, over five months
        lab(memory, "momentum", TODAY - timedelta(days=40 + i * 4), 0.05, 0.01, "up" if i % 2 else "down")
    got = rule(readiness.check(memory, TODAY), "momentum")
    assert got["finished"]["closed"] == 40 and got["passed"] == 5
    assert got["missing"] == ["Live trades match the five-year replay"]  # not replayed yet
    for i in range(40):  # its replay: beat the market earlier and in the latest stretch
        lab(memory, "momentum", date(2021, 1, 4) + timedelta(days=i * 30), 0.04, 0.01, "up" if i % 2 else "down",
            backfilled=True)
    full = readiness.check(memory, TODAY)
    assert rule(full, "momentum")["ready"] and full["ready"] == ["Momentum"]
    assert full["verdict"].startswith("On paper, Momentum meets every test") and "your own broker" in full["verdict"]


def test_early_closes_wait_and_losses_fail(memory):
    for i in range(12):  # opened last week, stopped out: not judged yet
        lab(memory, "trend", TODAY - timedelta(days=5), -0.07, 0.0, "up", why="stopped out")
    for i in range(35):  # finished, but behind the S&P 500
        lab(memory, "dip", TODAY - timedelta(days=30 + i * 3), 0.01, 0.03, "up")
    got = readiness.check(memory, TODAY)
    trend, dip = rule(got, "trend"), rule(got, "dip")
    assert trend["finished"]["closed"] == 0 and trend["waiting"] == {"closed": 12, "stop": 12, "target": 0, "time": 0,
                                                                     "sell": 0}
    assert "12 of the lab's closed trades and tracked picks were opened less than their holding time ago (12 at their stop)" in \
        " ".join(got["notes"])
    assert not dip["ready"] and "Beat the S&P 500 after costs" in dip["missing"]
    assert "Held up in rising and falling markets" in dip["missing"]  # no falling-market trades
    assert got["verdict"].startswith("Not ready") and "Closest: Buy the dip" in got["verdict"]


def test_the_100000_and_what_the_lab_holds(memory):
    spy_prices(memory)
    for i in range(120):  # the lab: $1,000 a pick, no pot
        lab(memory, "breakout", TODAY - timedelta(days=i % 20), 0, 0, "up", status="open")
    opened = TODAY - timedelta(days=60)
    pricebook.run(memory, "INSERT INTO sim_trades (opened, symbol, category, side, entry, shares, stop, target, status, "
                          "closed, exit, why, ret, spy_entry, spy_ret) VALUES (?, 'MSFT', 'stocks', 'long', 100, 100, 93, "
                          "114, 'closed', ?, 110, 'reached the target', 0.1, 400, 0.02)",
                  (opened.isoformat(), (opened + timedelta(days=10)).isoformat()))
    for ret in (-0.05, 0.04):  # avoid calls: no money in them
        pricebook.run(memory, "INSERT INTO sim_trades (opened, symbol, category, side, entry, shares, stop, target, "
                              "status, closed, exit, why, ret) VALUES (?, 'X', 'stocks', 'avoid', 100, 0, 107, 93, "
                              "'closed', ?, 100, 'x', ?)", (opened.isoformat(), opened.isoformat(), ret))
    got = readiness.check(memory, TODAY)
    pot = got["signals"]["pot"]
    assert pot["now"] == 101_000 and pot["change"] == 0.01  # $1,000 made on the one closed buy
    assert pot["since"] == opened.isoformat() and pot["sp500_would_be"] > 100_000
    assert got["lab_money"] == {"open": 120, "in_open_trades": 120_000, "stake": 1000.0}
    notes = " ".join(got["notes"])
    assert "a $100,000 account could not hold them all" in notes
    assert "2 closed avoid calls hold no money: 1 were right" in notes
    assert got["signals"]["finished"]["closed"] == 1 and got["signals"]["missing"][0] == "30 or more finished trades"


def test_a_failed_model_is_said_in_plain_words(memory, monkeypatch):
    from buddy import modeltrain
    monkeypatch.setattr(modeltrain, "status", lambda m: {"domains": {"strategy lab trades": {
        "model_in_use": False, "last_run": {"on": "2026-11-16", "status": "rejected", "checks": {
            "40 or more unseen calls": True, "its odds beat always saying the average": False,
            "the calls it liked were right 5 points more often": False, "the calls it liked held up in both": False}}},
        "investing signals": {"model_in_use": False, "rows": 6, "needed": 200, "needed_of_each": 30}}})
    lab, signals = readiness.check(memory, TODAY)["models"]
    assert lab["says"].startswith("Trained on 2026-11-16 and tested on trades it never saw; not used")
    assert "It failed 3 tests: its odds were no better than always guessing the usual win rate; the trades it " \
           "liked did not win clearly more often" in lab["says"]
    assert "did not hold up in both rising and falling markets." in lab["says"] and "50 more trades" in lab["says"]
    assert signals["says"] == "Not trained yet: 6 of 200 judged trades, with 30 of each outcome."


def shadow(memory, strategy, opened, ret, spy_ret, regime):
    pricebook.run(memory, "INSERT INTO lab_shadow (strategy, symbol, opened, entry, stop, target, hold_days, why, features, "
                          "spy_entry, regime, status, closed, exit, ret, spy_ret, why_closed) VALUES (?, 'MSFT', ?, 100, "
                          "93, 114, 28, 'x', '{}', 400, ?, 'closed', ?, ?, ?, ?, '28 days were up')",
                  (strategy, opened.isoformat(), regime, opened.isoformat(), 100 * (1 + ret), ret, spy_ret))


def test_the_fast_track(memory):
    for i in range(40):  # the five-year replay: beat the market earlier and lately, rising and falling
        lab(memory, "momentum", date(2022, 1, 3) + timedelta(days=30 * i), 0.04, 0.01, "up" if i % 2 else "down",
            backfilled=True)
    for i in range(36):  # eight weeks of live picks: 18 with money, 18 tracked, all past their 28 days
        opened = TODAY - timedelta(days=40 + i * 2)
        if i % 2:
            lab(memory, "momentum", opened, 0.035, 0.01, "up" if i % 4 == 1 else "down")
        else:
            shadow(memory, "momentum", opened, 0.035, 0.01, "up" if i % 4 == 0 else "down")
    got = readiness.check(memory, TODAY)
    m = rule(got, "momentum")
    assert m["fast"]["ready"] and not m["ready"] and m["missing"] == ["Over three months or more"]
    assert m["funded_finished"] == 18 and m["shadow_finished"] == 18
    assert "36 of 30 (18 with money, 18 tracked)" in m["fast"]["tests"][2]["shows"]
    assert got["fast_track"] == ["Momentum"] and got["verdict"].startswith("On the fast track: Momentum passed")
    assert "start small" in got["verdict"] and "never places a real order" in got["verdict"]
