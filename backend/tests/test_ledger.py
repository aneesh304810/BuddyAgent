"""Money in and out for each linked card and bank account, and "you got your benefit" when a tracked card credit
posts on the statement."""

from datetime import date, datetime, timezone

import pytest

from buddy import benefits as bmod
from buddy import ledger
from buddy.memory import Memory
from buddy.money import Money
from buddy.plaid import SCHEMA_SQL as PLAID
from buddy.tools import ToolError

TODAY = date(2026, 11, 20)


@pytest.fixture
def m(tmp_path):
    memory = Memory(tmp_path / "b.db")
    Money(memory)
    memory.db.executescript(PLAID)
    memory.db.execute("INSERT INTO plaid_items (item_id, access_token, institution, added_at) VALUES "
                      "('i', 'x', 'American Express', 'x'), ('j', 'y', 'Chase', 'x')")
    memory.db.execute("INSERT INTO plaid_accounts (account_id, item_id, name, mask, type) VALUES "
                      "('a', 'i', 'Platinum Card', '1001', 'credit'), ('b', 'j', 'Total Checking', '5555', 'depository')")
    memory.db.commit()
    return memory


def _tx(m, n, day, amount, merchant, card):
    m.db.execute("INSERT INTO transactions (day, amount, currency, merchant, category, card, source, created_at) "
                 "VALUES (?, ?, 'USD', ?, 'other', ?, ?, ?)", (day, amount, merchant, card, f"plaid:i:{n}", day))


def test_money_in_and_out_by_account(m):
    _tx(m, 1, "2026-11-03", 250.0, "Delta", "1001")
    _tx(m, 2, "2026-11-05", -100.0, "Marriott Vacation Club", "1001")      # a refund
    _tx(m, 3, "2026-11-06", -50.0, "Platinum Resy Credit", "1001")          # a statement credit
    _tx(m, 4, "2026-11-07", 40.0, "Shell", "5555")                          # debit card
    _tx(m, 5, "2026-10-30", 999.0, "Last month", "1001")                    # not this month
    m.db.execute("INSERT INTO fin_transfers (source, day, amount, currency, name, kind, recipient, account) VALUES "
                 "('p1', '2026-11-10', 300, 'USD', 'AMEX EPAYMENT ending 1001', 'card_payment', 'American Express Platinum Card ••1001', '5555'), "
                 "('p2', '2026-11-11', 500, 'USD', 'Zelle to NEHA', 'person', 'Neha', '5555')")
    m.db.execute("INSERT INTO fin_income (source, day, amount, currency, name) VALUES ('w', '2026-11-15', 4000, 'USD', 'ACME PAYROLL')")
    m.db.commit()
    got = ledger.flow(m, "this_month", TODAY)
    card = next(a for a in got["accounts"] if a["type"] == "card")
    bank = next(a for a in got["accounts"] if a["type"] == "bank")
    assert card["account"] == "American Express Platinum Card ••1001"
    assert (card["charged"], card["refunds_and_credits"], card["payments_received"]) == (250.0, 150.0, 300.0)
    assert (card["money_out"], card["money_in"]) == (250.0, 450.0)
    assert (bank["debit_card_spending"], bank["transfers_out"], bank["card_bills_paid"], bank["money_out"]) == \
        (40.0, 500.0, 300.0, 840.0)
    assert got["income"] == 4000.0
    assert ledger.flow(m, "last_month", TODAY)["accounts"][0]["charged"] == 999.0
    with pytest.raises(ToolError):
        ledger.bounds("next_year", TODAY)


def test_nothing_linked_says_so(tmp_path):
    memory = Memory(tmp_path / "e.db")
    Money(memory)
    got = ledger.flow(memory, "this_month", TODAY)
    assert got["accounts"] == [] and "No card or bank account is linked yet" in got["note"]


def test_you_got_your_benefit_when_its_credit_posts(m, monkeypatch):
    monkeypatch.setattr(bmod, "local_now", lambda: datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc))
    b = bmod.Benefits(m)
    b.add("Resy credit", 100, "semiannual", card="Amex Platinum", merchant="resy")
    _tx(m, 1, "2026-08-02", -50.0, "PLATINUM RESY CREDIT", "Amex Platinum")
    m.db.commit()
    assert bmod.credited_news(m) == []          # the first look only notes what was already there
    _tx(m, 2, "2026-11-12", -50.0, "PLATINUM RESY CREDIT", "Amex Platinum")
    m.db.commit()
    said = bmod.credited_news(m)
    assert len(said) == 1 and "You got your Amex Platinum Resy credit: $50.00 credited on" in said[0]
    assert "That's all of it this period" in said[0]  # August's $50 and November's: the half-year's $100
    assert bmod.credited_news(m) == []          # said once
