"""The payoff plan (payoff.py): when a card charges interest, the 0% cards anyone can apply for, everyday changes in
dollars, the loan and cash checks, the month-by-month schedule and the monthly on-track check. All code, no model."""
import json
from datetime import timedelta

import pytest

from buddy import debt, finance, library, payoff
from buddy.memory import Memory
from buddy.money import Money
from buddy.plaid import Plaid
from buddy.tools import local_now

TODAY = local_now().date()


def ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


@pytest.fixture
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "LIB_DIR", tmp_path / "library")
    m = Memory(":memory:")
    Plaid(m, env={})
    Money(m)
    return m


def card(mem, name, issuer, last4, balance, apr, minimum=None):
    return finance.Finance(mem).card(name=name, issuer=issuer, last4=last4, statement_date=ago(5), statement_balance=balance,
                                     credit_limit=15000, minimum_due=minimum if minimum is not None else round(balance * 0.025),
                                     apr=apr, source="told")


def charged(mem, last4, amount=150.0, merchant="INTEREST CHARGE ON PURCHASES", days=6, category="other"):
    Money(mem).add_transaction(amount, "USD", merchant, category, ago(days), last4, f"t:{merchant}:{last4}:{days}")


def offer(mem, issuer, product, months, fee_pct, where="National", source="cfpb", yours=0, apr=0.0, high=27.99):
    debt._ready(mem)
    mem.db.execute(
        "INSERT INTO fin_debt_offers (kind, issuer, product, intro_apr, intro_months, fee_pct, apr_low, apr_high, annual_fee, "
        "conditions, source, url, as_of, yours, created_at) VALUES ('balance_transfer', ?, ?, ?, ?, ?, 18.0, ?, 0, ?, ?, "
        "'https://example.com/terms', '2025-12-31', ?, ?)",
        (issuer, product, apr, months, fee_pct, high, f"Available: {where}", source, yours, ago(0)))


def carrying(mem):
    card(mem, "Freedom Unlimited", "JPMorgan Chase Bank", "4242", 8400.0, 27.24, 210)
    card(mem, "Double Cash", "Citibank", "7001", 0.0, 22.0, 0)
    charged(mem, "4242", 188.0)
    for back in (10, 40, 70):
        charged(mem, "4242", 900.0, "Market", back, "groceries")
    charged(mem, "7001", 60.0, "Bookshop", 300, "shopping")                                    # a long history


def test_only_offers_anyone_can_apply_for_are_suggested(mem):
    open_ = lambda issuer, product, where="National", **kw: payoff.open_to_all(  # noqa: E731
        mem, {"issuer": issuer, "product": product, "conditions": f"Available: {where}", "source": "cfpb", **kw})
    assert open_("Wells Fargo Bank, National Association", "Wells Fargo Reflect Card")
    assert not open_("Maui County Federal Credit Union", "Visa Platinum")                    # members only
    assert not open_("Navy Federal Credit Union", "Platinum")
    assert not open_("Capital One, National Association", "Teamsters Direct Mail - Upmarket")  # a mailing, a union
    assert not open_("Bank Of America, National Association", "NEA Rate Smart Card")          # an association's card
    assert not open_("U.S. Bancorp", "USB Shield", "One State/Territory")                     # one state
    assert not open_("Town Bank", "Platinum")                                                  # not a large issuer
    assert open_("Town Bank", "Platinum", yours=1)                                             # an offer made to them
    assert payoff.card_label("Capital One, National Association", "Venture X Rewards") == "Capital One Venture X Rewards"
    assert payoff.card_label("Wells Fargo Bank, National Association", "Wells Fargo Reflect Card") == "Wells Fargo Reflect Card"
    assert payoff.card_label("Capital One, National Association", "Discover it® Cash Back") == "Discover it Cash Back (Capital One)"


def test_the_best_transfers_skip_the_same_bank_a_card_they_hold_and_show_what_clears_it_in_time(mem):
    carrying(mem)
    offer(mem, "JPMorgan Chase Bank, National Association", "Slate Edge", 18, 3)             # their card's own bank
    offer(mem, "Citibank, N.A.", "Citi Double Cash", 18, 3)                                    # a card they hold
    offer(mem, "Citibank, N.A.", "Citi Diamond Preferred", 15, 3)
    offer(mem, "Citibank, N.A.", "Citi Simplicity", 12, 3)                                     # the same bank's second best
    offer(mem, "Bank Of America, National Association", "BankAmericard", 18, 4)
    offer(mem, "Wells Fargo Bank, National Association", "Wells Fargo Reflect Card", 22, 5)
    offer(mem, "Town Credit Union", "Platinum", 24, 0)                                         # members only
    got = payoff.transfers(mem, TODAY)
    assert [b["from_card"] for b in got] == ["Freedom Unlimited"]
    best = got[0]["best"]
    assert [x["card"] for x in best] == ["Bank of America BankAmericard", "Citi Diamond Preferred", "Wells Fargo Reflect Card"]
    top = best[0]
    assert top["fee"] == 336.0 and top["months_at"] == 18 and top["saves"] > 1500
    assert top["pay_a_month_to_clear_in_time"] == round((8400 + 336) / 18, 2)                  # the fee is owed too
    assert best[0]["saves"] >= best[1]["saves"] and top["source"] == "the federal survey of card plans"
    assert best[2]["months_at"] == 22 and best[2]["pay_a_month_to_clear_in_time"] < top["pay_a_month_to_clear_in_time"]


def test_everyday_changes_come_in_dollars_with_how_they_were_worked_out(mem):
    carrying(mem)
    charged(mem, "4242", 40.0, "LATE FEE", 80, "fees")
    by = {t["key"].split(":")[0]: t for t in payoff.tricks(mem, TODAY)}
    spent = by["purchases"]                                                                    # $900 a month went on it
    assert spent["saves_a_year"] == round(900 * debt.monthly_rate(27.24) * 12, 2)
    assert "Double Cash" in spent["do"] and "no interest-free days" in spent["how"]
    assert by["pay_earlier"]["saves_a_year"] > 20 and "15 days" in by["pay_earlier"]["how"]
    assert by["late_fees"]["saves_a_year"] == 40.0 and by["ask"]["saves_a_year"] > 100
    assert [t["saves_a_year"] for t in payoff.tricks(mem, TODAY)] == sorted((t["saves_a_year"] for t in by.values()),
                                                                           reverse=True)


def test_a_loan_and_cash_are_set_against_the_cards_rate(mem):
    carrying(mem)
    assert "No loan rate" in payoff.loan_check(mem, TODAY)["note"]
    mem.set(debt.FED_KEY, json.dumps({"personal_24m": {"rate": 11.6, "as_of": "2026-08-01"}}))
    loan = payoff.loan_check(mem, TODAY)
    assert loan["rate"] == 11.6 and loan["months"] == 24 and loan["worth_it"] and loan["saves"] > 1000
    assert "national average" in loan["basis"] and "your credit" in loan["caution"]
    assert "No checking or savings account" in payoff.cash_check(mem, TODAY)["note"]
    mem.db.execute("INSERT INTO plaid_items (item_id, access_token, institution, added_at, env) VALUES "
                   "('b','t','Big Bank','2026-01-01','production')")
    for aid, bal in (("c1", 3000.0), ("s1", 4700.0)):
        mem.db.execute("INSERT INTO plaid_accounts (account_id, item_id, name, mask, type, subtype) VALUES "
                       "(?, 'b', 'Account', '1111', 'depository', 'savings')", (aid,))
        mem.db.execute("INSERT INTO bank_accounts (id, name, institution, currency, balance, available, balance_date, "
                       "synced_at) VALUES (?, 'Account', 'Big Bank', 'USD', ?, ?, ?, ?)", ("plaid:" + aid, bal, bal, ago(1), ago(1)))
    cash = payoff.cash_check(mem, TODAY)                                                       # $900 a month is spent
    assert cash["cash_in_linked_accounts"] == 7700.0 and cash["cushion_left_alone"] == 2700.0
    assert cash["above_the_cushion"] == 5000.0 and cash["saves_a_year"] == round(5000 * 27.24 / 100, 2)
    assert cash["could_go_to"] == [{"card": "Freedom Unlimited", "amount": 5000.0, "rate": 27.24}]
    assert cash["each_1000_saves_a_year"] == 272.4 and "your call" in cash["caution"]


def test_the_month_by_month_plan_and_the_monthly_check_against_it(mem):
    carrying(mem)
    offer(mem, "Bank Of America, National Association", "BankAmericard", 18, 4)
    got = payoff.months(mem, TODAY)
    assert not got["yours"] and "haven't told me" in got["said"] and got["as_things_are"]["months"] == 24
    assert got["first_months"][0]["pay"] == [{"to": "Freedom Unlimited", "amount": got["monthly"]}]
    moved = got["with_the_best_transfer"]
    assert moved["fee"] == 336.0 and moved["saves"] > 1500 and moved["interest_and_fees"] < got["as_things_are"]["interest"]
    assert payoff.on_track(mem, TODAY) == {}                                                   # no amount of theirs: no check
    debt.set_budget(mem, 700)                                                                  # their amount: the path is kept
    assert payoff.months(mem, TODAY)["yours"] and "first check comes next month" in payoff.on_track(mem, TODAY)["note"]
    assert payoff.monthly_line(mem, TODAY) is None
    later = debt.add_months(TODAY.replace(day=10), 2)                                          # two months on, nothing paid
    check = payoff.on_track(mem, later)
    assert check["state"] == "behind" and check["owed_now"] == 8400.0 and check["by"] > 300
    line = payoff.monthly_line(mem, later)
    assert line.startswith("📉 Payoff check") and "behind" in line
    assert payoff.monthly_line(mem, later) is None                                             # once a month


def test_the_whole_plan_puts_the_biggest_saving_first_and_says_when_nothing_charges_interest(mem):
    assert payoff.plan(mem, TODAY)["paying_interest"] is False
    carrying(mem)
    offer(mem, "Bank Of America, National Association", "BankAmericard", 18, 4)
    got = payoff.plan(mem, TODAY)
    assert got["paying_interest"] and got["picture"]["owed_at_interest"] == 8400.0
    assert got["picture"]["average_rate"] == 27.24 and got["picture"]["interest_this_month"] > 150
    assert got["steps"][0]["what"] == "Move Freedom Unlimited's $8,400 to a 0% card"
    assert "BankAmericard" in got["steps"][0]["do"] and "clears it before the 0% ends" in got["steps"][0]["do"]
    assert {s["per"] for s in got["steps"]} <= {"a year", "over the payoff"} and "hard inquiry" in got["note"]
    said = json.loads(debt.run_tool(mem, {"action": "payoff_plan"}))                           # the same from chat
    assert said["steps"] == got["steps"]
    lost = Memory(":memory:")
    Plaid(lost, env={})
    Money(lost)
    finance.Finance(lost).card(name="Mystery", issuer="Bank", last4="9", statement_date=ago(5), statement_balance=900.0,
                               credit_limit=2000, minimum_due=30, source="told")
    charged(lost, "9", 20.0)
    need = payoff.plan(lost, TODAY)                                                            # a rate it doesn't know
    assert need["paying_interest"] is False and "interest rate isn't known" in need["need"][0]


def test_offers_are_loaded_the_moment_they_are_asked_for_not_left_for_the_next_day(mem, monkeypatch):
    from buddy import gateway
    carrying(mem)
    calls = []
    CSV = ("Institution Name,Product Name,Secured Card,Balance Transfer Offered?,Transfer APR median,"
           "Median Length of Balance Transfer APR,Balance Transfer Fee (%),Purchase APR min,Purchase APR max,Annual Fee,"
           "Availability of Credit Card Plan,Website for Consumer,Report Date\n"
           "Bank Of America National Association,BankAmericard,No,Yes,0,18,0.04,0.16,0.2674,0,National,"
           "https://www.bankofamerica.com/x,2025-12-31\n").encode()

    def fetch(url, data=None, headers=None):
        calls.append(url)
        return (b'<a href="https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_2025-12-31.csv">Data</a>'
                if url == debt.CFPB_PAGE else CSV)
    mem.set(debt.CFPB_KEY, json.dumps({"tried": TODAY.isoformat(), "status": "couldn't reach the CFPB (OSError)"}))
    assert debt.ensure_offers(mem, fetch, TODAY).get("status") != "loaded" and calls == []   # switched off in tests
    monkeypatch.setenv("BUDDY_DEBT_OFFERS_NOW", "1")
    gateway._recent.clear()
    got = debt.ensure_offers(mem, fetch, TODAY)                # this morning's failed try doesn't hold it back
    assert got["status"] == "loaded" and got["rows"] == 1 and len(calls) == 2 and debt.offers_loaded(mem)
    debt.ensure_offers(mem, fetch, TODAY)
    assert len(calls) == 2                                     # on file now: nothing fetched again
    said = json.loads(debt.run_tool(mem, {"action": "offers"}))
    assert said["offers"][0]["anyone_can_apply"] and said["for_your_cards"][0]["from_card"] == "Freedom Unlimited"
    assert "say those first" in said["note"]
    down = Memory(":memory:")
    Plaid(down, env={})
    Money(down)

    def broken(url, data=None, headers=None):
        calls.append("x")
        raise OSError("down")
    gateway._recent.clear()
    debt.ensure_offers(down, broken, TODAY)
    debt.ensure_offers(down, broken, TODAY)                    # a failed try isn't repeated within the hour
    assert calls.count("x") == 1
    empty = json.loads(debt.run_tool(down, {"action": "offers"}))
    assert empty["offers"] == [] and "couldn't be loaded just now" in empty["note"]


def test_with_no_plan_it_says_why(mem):
    card(mem, "Quiet Card", "Citibank", "5555", 1200.0, 22.0, 35)        # owes money, no interest charge seen
    got = payoff.plan(mem, TODAY)
    assert got["paying_interest"] is False and got["owing"] == [
        {"name": "Quiet Card", "balance": 1200.0, "rate": 22.0, "you_said": ""}]
    assert "I look for an interest charge" in got["note"] and "tap it here" in got["note"]


def feed(mem, last4, merchant, raw, detail="", category="fees", amount=455.12, days=6):
    """A line as the bank feed stores it: the cleaned name, the bank's own text, and the feed's label."""
    Money(mem).add_transaction(amount, "USD", merchant, category, ago(days), last4, f"plaid:{merchant}:{raw}:{days}",
                               detail=detail, raw=raw)


@pytest.mark.parametrize("merchant, raw, detail, category", [
    ("Chase", "INTEREST CHARGE ON PURCHASES", "Interest charge", "fees"),          # the bank named as the merchant
    ("American Express", "Interest Charge on Pay Over Time Purchases", "", "other"),  # no label from the feed
    ("Chase", "PURCHASE FINANCE CHARGE", "", "other"),
    ("Chase", "", "Interest charge", "fees"),                                      # only the feed's label says so
])
def test_interest_is_recognised_from_the_banks_own_text(mem, merchant, raw, detail, category):
    card(mem, "Freedom Unlimited", "JPMorgan Chase Bank", "4242", 20670.0, 27.49, 520)
    feed(mem, "4242", merchant, raw, detail, category)
    got = payoff.plan(mem, TODAY)
    assert got["paying_interest"] is True
    on = got["picture"]["on"][0]
    assert on["name"] == "Freedom Unlimited" and on["because"] == "an interest charge in the last two months" and not on["assumed"]
    assert debt.accounts(mem, TODAY)[0]["interest_last_month"] == 455.12
    # the interest line is not counted as something bought on the card
    assert payoff._monthly_purchases(mem, debt.accounts(mem, TODAY)[0], TODAY) == 0.0


def test_interest_the_bank_paid_is_not_a_charge(mem):
    card(mem, "Freedom Unlimited", "JPMorgan Chase Bank", "4242", 900.0, 27.49, 35)
    feed(mem, "4242", "Chase", "INTEREST EARNED", "", "other", 3.10)
    assert payoff.plan(mem, TODAY)["paying_interest"] is False


def test_the_owner_can_say_a_card_carries_a_balance(mem):
    card(mem, "Quiet Card", "Citibank", "5555", 1200.0, 22.0, 35)
    assert payoff.plan(mem, TODAY)["paying_interest"] is False
    assert debt.run_tool(mem, {"action": "carries", "card": "Quiet Card"}) == \
        "Noted: Quiet Card carries a balance that is charged interest."
    got = payoff.plan(mem, TODAY)
    assert got["paying_interest"] is True and got["picture"]["on"] == [
        {"name": "Quiet Card", "balance": 1200.0, "rate": 22.0, "because": "you said so", "assumed": False}]
    assert "paid in full" in debt.run_tool(mem, {"action": "carries", "card": "Quiet Card", "carrying": "no"})
    after = payoff.plan(mem, TODAY)
    assert after["paying_interest"] is False and after["owing"][0]["you_said"] == "you pay it in full"
    assert "go by Quiet Card's statements" in debt.run_tool(mem, {"action": "carries", "card": "Quiet Card", "carrying": "forget"})
    assert payoff.plan(mem, TODAY)["owing"][0]["you_said"] == ""
    with pytest.raises(Exception):
        debt.run_tool(mem, {"action": "carries", "card": "No Such Card"})


def test_a_payment_far_below_the_statement_means_a_balance_is_carried(mem):
    c = card(mem, "Freedom Unlimited", "JPMorgan Chase Bank", "4242", 20670.0, 27.49, 520)
    cid = finance.Finance(mem).cards()[0]["id"]
    debt.note_payment(mem, cid, 20310.0, 700.0, ago(20), ago(35))
    got = payoff.plan(mem, TODAY)
    on = got["picture"]["on"][0]
    assert got["paying_interest"] is True and on["assumed"] is True
    assert on["because"] == ("its last payment ($700) was far less than its last statement ($20,310), so it is taken as "
                             "carrying a balance")
    debt.set_carrying(mem, "Freedom Unlimited", False)                    # the owner knows better
    assert payoff.plan(mem, TODAY)["paying_interest"] is False
    debt.set_carrying(mem, "Freedom Unlimited", None)
    debt.note_payment(mem, cid, 20310.0, 20310.0, ago(20), ago(35))       # paid in full
    assert payoff.plan(mem, TODAY)["paying_interest"] is False
    debt.note_payment(mem, cid, 20310.0, 6000.0, ago(20), ago(35))        # a big part paid: not taken as carrying
    assert payoff.plan(mem, TODAY)["paying_interest"] is False
    debt.note_payment(mem, cid, 300.0, 20.0, ago(20), ago(35))            # a small statement says nothing
    assert payoff.plan(mem, TODAY)["paying_interest"] is False
    debt.note_payment(mem, cid, 20310.0, None)                            # the feed stopped saying
    assert json.loads(mem.get(debt.PAYMENTS_KEY)) == {}
    assert c
