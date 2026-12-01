"""My portfolio (portfolio.py): the $100,000 Signals book as a portfolio (value, today, against the S&P 500,
positions, mix, closed trades), the strategy lab apart, and the Home card from kept prices only."""

from datetime import date, timedelta

import pytest

from buddy import portfolio, pricebook, pricestore, simbook, stratlab
from buddy.connectors.hub import ConnectorHub
from buddy.memory import Memory

TODAY = date(2026, 12, 1)  # a Tuesday: the latest close is Monday's


@pytest.fixture
def memory(tmp_path):
    m = Memory(tmp_path / "buddy.db")
    ConnectorHub(m)
    simbook._ready(m)
    stratlab._ready(m)
    yield m
    pricebook.close_all()


def prices(memory, symbol, closes):
    """closes: {day: close}."""
    pricestore.keep(memory, {symbol: [{"d": d.isoformat(), "o": c, "h": c, "l": c, "c": c, "v": 1}
                                      for d, c in closes.items()]}, "test")


def buy(memory, symbol, kind, shares, entry, opened, status="open", exit_=None, why=None):
    pricebook.run(memory, "INSERT INTO sim_trades (opened, symbol, category, side, entry, shares, stop, target, status, "
                          "closed, exit, why, ret) VALUES (?, ?, ?, 'long', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (opened.isoformat(), symbol, kind, entry, shares, entry * 0.93, entry * 1.14, status,
                   (opened + timedelta(days=5)).isoformat() if status == "closed" else None, exit_, why,
                   exit_ / entry - 1 if exit_ else None))


@pytest.fixture
def book(memory):
    opened = TODAY - timedelta(days=10)
    buy(memory, "MSFT", "stocks", 100, 100.0, opened)
    buy(memory, "QQQ", "etfs", 50, 200.0, opened)
    buy(memory, "AAPL", "stocks", 100, 100.0, opened - timedelta(days=20), "closed", 110.0, "reached the target")
    pricebook.run(memory, "INSERT INTO lab_trades (strategy, symbol, opened, entry, stop, target, shares, hold_days, why, "
                          "features, spy_entry, status) VALUES ('momentum', 'NVDA', ?, 100, 93, 114, 10, 28, 'x', '{}', "
                          "400, 'open')", ((TODAY - timedelta(days=3)).isoformat(),))
    fri, mon = date(2026, 11, 27), date(2026, 11, 30)
    prices(memory, "MSFT", {fri: 104.0, mon: 105.0})
    prices(memory, "QQQ", {fri: 208.0, mon: 210.0})
    prices(memory, "NVDA", {fri: 108.0, mon: 110.0})
    prices(memory, "SPY", {opened - timedelta(days=20): 400.0, fri: 410.0, mon: 412.0})
    return memory


def test_the_100000_as_a_portfolio(book):
    got = portfolio.view(book, TODAY, refresh=False)
    pot = got["pot"]
    assert pot["value"] == 102_000 and pot["cash"] == 81_000 and pot["invested"] == 21_000  # 1,000 made, 1,000 open
    assert pot["today"] == 200 and pot["change"] == 0.02 and pot["realised"] == 1_000 and pot["unrealised"] == 1_000
    assert pot["sp500_would_be"] == 103_000 and pot["vs_sp500"] == -1_000 and pot["as_of"] == "2026-11-30"
    msft = next(p for p in got["positions"] if p["symbol"] == "MSFT")
    assert (msft["value"], msft["gain"], msft["change"], msft["days"]) == (10_500, 500, 0.05, 10)
    assert [(m["part"], m["amount"]) for m in got["mix"]] == [("cash", 81_000), ("stocks", 10_500), ("etfs", 10_500)]
    assert got["closed"][0]["symbol"] == "AAPL" and got["closed"][0]["result"] == 1_000
    assert got["lab"]["open"] == 1 and got["lab"]["gain"] == 100 and "not part of your $100,000" in got["lab"]["note"]
    assert "Buddy never places a real order" in got["note"]


def test_the_home_card_never_waits(book):
    asked = []

    class Data:
        source_name = "test"

        def bars(self, market, symbols, days=21):
            asked.append(symbols)
            return {}
    card = portfolio.card(book, TODAY)
    assert card["value"] == 102_000 and card["positions"] == 2 and card["today"] == 200
    assert {t["symbol"] for t in card["top"]} == {"MSFT", "QQQ"}
    portfolio.view(book, TODAY, data=Data())  # the full page: everything kept is current, so nothing is fetched
    assert asked == []
    portfolio.view(book, TODAY + timedelta(days=7), data=Data())  # a week on: the old closes are refreshed
    assert asked and "MSFT" in asked[0] and "SPY" in asked[0]


def test_an_empty_portfolio_is_all_cash(memory):
    got = portfolio.view(memory, TODAY, refresh=False)
    assert got["pot"]["value"] == 100_000 and got["positions"] == [] and got["mix"][0] == {
        "part": "cash", "amount": 100_000, "share": 1.0}
