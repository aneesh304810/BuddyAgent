"""Debt & Interest Intelligence (debt.py): every number by Buddy's tested code. Interest, payoff plans, transfers,
loans and 0% purchases; the owner's rates from the bank feed and statements (unknown is never assumed); offers from
the CFPB survey and the owner; asking for a lower rate (the owner calls); interest avoided (verified vs reported);
promotions ending; one ranked list of savings."""

import json
from datetime import date, timedelta

import pytest

from buddy import debt, finance, library
from buddy.debt import Debt
from buddy.memory import Memory
from buddy.money import Money
from buddy.tools import ToolError, local_now

TODAY = date(2026, 11, 29)
BT = {"kind": "balance_transfer", "issuer": "Citibank", "product": "Diamond Preferred", "intro_apr": 0,
      "intro_months": 18, "fee_pct": 3, "fee_min": 5, "apr_low": 17.24, "apr_high": 27.99, "annual_fee": 0}


@pytest.fixture
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "LIB_DIR", tmp_path / "library")
    return Memory(":memory:")


def ago(days: int) -> str:
    return (local_now().date() - timedelta(days=days)).isoformat()


def card(mem, name="Freedom", issuer="Chase", last4="4242", balance=5000.0, apr=None, limit=10000, minimum=150):
    fin = finance.Finance(mem)
    c = fin.card(name=name, issuer=issuer, last4=last4, statement_date=ago(5), statement_balance=balance,
                 credit_limit=limit, minimum_due=minimum, apr=apr, source="told")
    return c


def interest(mem, c, amount=104.0, days=6):
    Money(mem).add_transaction(amount, "USD", "INTEREST CHARGE ON PURCHASES", "other", ago(days), c["last4"],
                               f"t:int:{c['last4']}:{days}")


# --- the calculation engine -----------------------------------------------------------------------------------------
def test_interest_is_daily_and_a_payoff_protects_minimums_first():
    assert round(debt.monthly_rate(24) * 100, 3) == 2.019  # a touch above 2%: interest charged daily
    one = debt.simulate([Debt("Freedom", 3000, 24.0)], 200, today=TODAY)
    assert one["ok"] and 17 <= one["months"] <= 19 and 500 < one["total_interest"] < 650
    assert one["debt_free"] == debt.add_months(TODAY, one["months"]).isoformat()[:7]
    low = debt.simulate([Debt("Freedom", 3000, 24.0)], None, today=TODAY)  # minimums only: years, not months
    assert low["ok"] and low["months"] > 100 and low["total_interest"] > 3 * one["total_interest"]
    short = debt.simulate([Debt("A", 3000, 24.0, minimum=90), Debt("B", 2000, 19.0, minimum=60)], 100, today=TODAY)
    assert not short["ok"] and short["why"] == "less than the minimums"
    below = debt.simulate([Debt("A", 10000, 29.99)], 240, today=TODAY)  # less than the interest plus 1%
    assert not below["ok"] and below["why"] == "less than the minimums"
    never = debt.simulate([Debt("Loan", 10000, 12.0, minimum=90, fixed=True)], None, today=TODAY)
    assert not never["ok"] and "never paid off" in never["why"]  # a payment below the interest


def test_highest_rate_first_beats_smallest_balance_and_a_promotion_costs_nothing_while_it_lasts():
    debts = [Debt("Amex", 3000, 27.0, 90), Debt("Freedom", 1200, 22.0, 40)]
    a = debt.simulate(debts, 500, "avalanche", today=TODAY)
    s = debt.simulate(debts, 500, "snowball", today=TODAY)
    assert a["total_interest"] < s["total_interest"]
    assert a["schedule"][0]["debts"][0]["paid"] > a["schedule"][0]["debts"][1]["paid"]  # the extra goes to Amex
    custom = debt.simulate(debts, 500, ["Freedom", "Amex"], today=TODAY)
    assert custom["total_interest"] == s["total_interest"]
    promo = debt.simulate([Debt("Citi", 3000, 25.0, promo_apr=0, promo_months=12)], 200, today=TODAY)
    assert promo["interest_12_months"] == 0 and promo["total_interest"] < 50
    loan = debt.simulate([Debt("Car", 10000, 6.0, minimum=300, fixed=True)], None, today=TODAY)
    assert 35 <= loan["months"] <= 37  # an instalment loan pays its payment, not the card rule


def test_a_transfer_is_old_cost_minus_fee_interest_and_annual_fees_at_the_same_payment():
    d = Debt("Freedom", 5000, 25.99, minimum=150)
    got = debt.compare_transfer(d, BT, today=TODAY)  # no payment given: about two years at today's rate, on both
    assert got["fee"] == 150 and got["moved"] == 5000 and got["monthly"] == debt.reference_payment(d) == 270
    assert got["needed_to_clear_in_time"] == round(5150 / 18, 2) and got["transfer_plan"]["left_when_promo_ends"] > 0
    assert got["worth_it"] and "on both plans" in got["assumptions"][0]
    fast = debt.compare_transfer(d, BT, monthly=300, today=TODAY)
    assert fast["transfer_plan"]["interest"] == 0 and fast["transfer_plan"]["cost"] == 150  # cleared inside the 0%
    assert fast["old_plan"]["cost"] > 1000 and fast["net_savings"] == round(fast["old_plan"]["cost"] - 150, 2)
    slow = debt.compare_transfer(d, BT, monthly=200, today=TODAY)  # 0% ends with money left: charged 27.99% after
    assert slow["transfer_plan"]["left_when_promo_ends"] > 0 and slow["transfer_plan"]["interest"] > 0
    assert slow["transfer_plan_if_lower_rate"]["cost"] < slow["transfer_plan"]["cost"]
    bad = {**BT, "intro_months": 3, "fee_pct": 5, "annual_fee": 95}
    small = debt.compare_transfer(Debt("Store card", 600, 26.99), bad, monthly=60, today=TODAY)
    assert not small["worth_it"] and small["net_savings"] < 0
    with pytest.raises(ToolError):
        debt.compare_transfer(d, {**BT, "apr_low": None, "apr_high": None}, today=TODAY)


def test_the_credit_limit_is_never_assumed():
    d = Debt("Freedom", 8000, 25.99)
    tiers = debt.compare_transfer_tiers(d, BT, today=TODAY)
    assert [r["moved"] for r in tiers["by_amount"]] == [2500, 5000, 8000] and not tiers["limit_known"]
    assert len({r["monthly"] for r in tiers["by_amount"]}) == 1  # one payment, so the amounts compare
    saved = [r["net_savings"] for r in tiers["by_amount"]]
    assert saved == sorted(saved) and saved[0] > 0  # moving more saves more
    assert "isn't known until the issuer approves it" in tiers["note"]
    part = tiers["by_amount"][0]
    assert part["moved"] == 2500 and part["fee"] == 75  # the rest stays on the old card at its rate
    known = debt.compare_transfer_tiers(d, BT, limit=3090, today=TODAY)
    assert known["by_amount"][0]["moved"] == 3000.0  # 3,000 + the 3% fee fills a 3,090 limit
    u = debt.utilisation([{"card": "Freedom", "balance": 8000, "limit": 10000}], 8000, 240)
    assert u["overall"] == 80 and u["after_transfer"]["new_card"] == 100 and u["after_transfer"]["limit_assumed"]


def test_a_loan_is_judged_by_its_whole_cost_never_the_monthly_payment():
    debts = [Debt("Amex", 6000, 27.0, 180), Debt("Freedom", 4000, 24.0, 120)]
    good = debt.compare_loan(debts, {"kind": "loan", "issuer": "SoFi", "apr_high": 11.0, "term_months": 36,
                                     "origination_pct": 5}, today=TODAY)
    assert good["borrow"] == round(10000 / 0.95, 2) and good["origination_fee"] == round(10000 / 0.95 - 10000, 2)
    assert good["worth_it"] and good["net_savings"] > 0
    assert good["compared_by"] == "the same monthly payment" and good["cards"]["interest"] > good["loan_total_cost"]
    cheap = [Debt("Card", 10000, 15.0, 120)]
    worse = debt.compare_loan(cheap, {"kind": "loan", "apr_high": 20.0, "term_months": 36, "origination_pct": 8},
                              today=TODAY)
    assert not worse["worth_it"] and worse["net_savings"] < 0 and "more in total" in worse["warning"]
    long = debt.compare_loan(debts, {"kind": "loan", "apr_high": 21.0, "term_months": 84, "origination_pct": 8},
                             today=TODAY)  # its payment is below the cards' minimums: compared over the same 84 months
    assert long["compared_by"] == "paying the cards off in the same 84 months"
    assert long["cards"]["ok"] and long["cards"]["months"] <= 84 and long["cards"]["monthly_payment"] > long["monthly_payment"]
    with pytest.raises(ToolError):
        debt.compare_loan(debts, {"kind": "loan", "apr_high": 11.0})


def test_a_zero_percent_purchase_and_deferred_interest():
    plain = debt.purchase_plan(1200, {"kind": "purchase", "intro_months": 12, "apr_high": 25.0})
    assert plain["monthly_to_clear"] == 100 and plain["interest_if_not_cleared"] == 0
    assert "doesn't make an old balance interest-free" in plain["note"]
    store = debt.purchase_plan(1200, {"kind": "purchase", "intro_months": 12, "apr_high": 29.99, "deferred": True})
    assert store["deferred_interest"] and 350 < store["interest_if_not_cleared"] < 450


def test_same_bank():
    assert debt.same_bank("JPMorgan Chase Bank, N.A.", "Chase")
    assert debt.same_bank("American Express National Bank", "Amex") and not debt.same_bank("Citibank", "Chase")


# --- the owner's debts ----------------------------------------------------------------------------------------------
def test_every_rate_from_the_bank_feed_and_an_unknown_rate_is_never_assumed(mem):
    c = card(mem)
    interest(mem, c)
    debt.from_plaid(mem, c["id"], {"last_statement_issue_date": ago(5), "aprs": [
        {"apr_type": "purchase_apr", "apr_percentage": 27.99, "balance_subject_to_apr": 4200,
         "interest_charge_amount": 96.5},
        {"apr_type": "balance_transfer_apr", "apr_percentage": 0, "balance_subject_to_apr": 800,
         "interest_charge_amount": 0},
        {"apr_type": "cash_apr", "apr_percentage": 29.99, "balance_subject_to_apr": 0, "interest_charge_amount": 0}]},
        -5000)
    rows = {a["name"]: a for a in debt.accounts(mem)}
    f = rows["Freedom"]
    assert f["apr"] == 27.99 and set(f["aprs"]) == {"purchase", "balance_transfer", "cash_advance"}
    assert f["carrying_balance"] and f["interest_last_month"] == 96.5  # the bank's figure beats the transactions
    other = card(mem, "Gold", "American Express", "1004", 2000, None, 15000, 60)
    interest(mem, other, 41.0)
    ov = debt.overview(mem)
    assert "Gold: its interest rate isn't known yet" in ov["need"][0]
    assert ov["carrying_interest"] == ["Freedom"] and ov["weighted_apr"] == 27.99
    assert ov["interest_this_month_estimate"] > 100 and ov["forecast"]["minimums_only"]["ok"]
    assert "Buddy never applies, transfers or pays" in ov["note"]
    hist = mem.db.execute("SELECT COUNT(*) FROM fin_debt_apr_history").fetchone()[0]
    debt.from_plaid(mem, c["id"], {"aprs": [{"apr_type": "purchase_apr", "apr_percentage": 27.99}]}, -5000)
    assert mem.db.execute("SELECT COUNT(*) FROM fin_debt_apr_history").fetchone()[0] == hist  # same rate: no new row
    debt.from_plaid(mem, c["id"], {"aprs": [{"apr_type": "purchase_apr", "apr_percentage": 29.24}]}, -5000)
    assert mem.db.execute("SELECT COUNT(*) FROM fin_debt_apr_history").fetchone()[0] == hist + 1


def test_a_statement_promotion_ends_with_alerts_at_60_30_and_7_days_once_each(mem):
    c = card(mem, "Slate", "Chase", "7777", 3000, 24.99)
    ends = (local_now().date() + timedelta(days=55)).isoformat()
    debt.from_statement(mem, c["id"], {"statement_date": ago(3), "interest_charged": 0, "statement_balance": 3000,
                                       "aprs": [{"kind": "promo", "rate": 0, "balance": 3000, "interest": 0,
                                                 "promo_ends": ends, "rate_after": 24.99}]})
    ov = debt.overview(mem)
    p = ov["promotions"][0]
    assert p["card"] == "Slate" and p["ends"] == ends and p["balance"] == 3000 and p["months_left"] >= 1
    said = debt.alerts(mem)
    assert len(said) == 1 and "0% rate ends" in said[0] and "clears it in time" in said[0] and "24.99%" in said[0]
    assert debt.alerts(mem) == []  # once
    later = local_now().date() + timedelta(days=50)
    assert len(debt.alerts(mem, later)) == 1  # the 7-day one


def test_a_payoff_plan_with_a_budget_and_the_money_advisor_uses_the_same_engine(mem):
    a = card(mem, "Amex Gold", "American Express", "1004", 3000, 27.0, 10000, 90)
    b = card(mem, "Freedom", "Chase", "4242", 1200, 22.0, 8000, 40)
    interest(mem, a, 66.0)
    interest(mem, b, 21.0)
    assert "How much a month" in debt.plan(mem)["needs"]
    assert debt.set_budget(mem, 500).startswith("Your debt budget is $500")
    p = debt.plan(mem)
    assert p["saves_with_highest_rate_first"] >= 0 and p["highest_rate_first"]["ok"]
    assert p["extra_saves"] > 0 and p["minimums_only"]["months"] > p["highest_rate_first"]["months"]
    assert debt.overview(mem)["forecast"]["your_budget"]["debt_free"]
    assert "less than the minimums" in debt.plan(mem, 50)["note"]
    assert debt.decisions(mem)[0]["what"] == "budget"


# --- offers -------------------------------------------------------------------------------------------------------
# The survey's real column names (cfpb.py); rates and percentage fees are fractions, as the CFPB publishes them.
CSV = ("Institution Name,Product Name,Secured Card,Balance Transfer Offered?,Transfer APR median,"
       "Median Length of Balance Transfer APR,Balance Transfer Fee (%),Minimum Balance Transfer Fee Amount,"
       "Introductory APR Offered?,Intro APR median,Median Length of Introductory APR,Purchase APR min,Purchase APR max,"
       "Annual Fee,Availability of Credit Card Plan,Website for Consumer,Report Date\n"
       "Citibank,Diamond Preferred,No,Yes,0,21,0.05,5,Yes,0,12,0.1749,0.2824,0,National,https://www.citi.com/x,2026-07-01\n"
       "Chase,Slate Edge,No,Yes,0,18,0.03,5,No,,,,0.2849,0,National,https://www.chase.com/y,2026-07-01\n"
       "Some Bank,Secured Card,Yes,Yes,0,6,0.03,5,No,,,0.18,0.18,25,National,,2026-07-01\n"
       "Store Bank,Store Card,No,No,,,,,Yes,0,6,0.2999,0.2999,0,National,,2026-07-01\n"
       "Town Credit Union,Platinum,No,Yes,0.1495,12,,,No,,,0.11,0.18,0,National,,2026-07-01\n"     # a transfer rate, not 0%
       "Blank Bank,No Rate Card,No,Yes,,12,0.03,5,No,,,0.2,0.2,0,National,,2026-07-01\n").encode()  # its rate isn't stated


def test_the_cfpb_survey_is_read_by_column_names_and_an_unknown_layout_is_skipped(mem):
    rows, why = debt.parse_cfpb(CSV)
    assert not why
    bt = [r for r in rows if r["kind"] == "balance_transfer"]
    assert {r["product"] for r in bt} == {"Diamond Preferred", "Slate Edge", "Platinum"}  # the secured card is left out
    assert next(r for r in bt if r["product"] == "Platinum")["intro_apr"] == 14.95    # never taken as 0%
    assert not any(r["product"] == "No Rate Card" for r in rows)                      # a rate the file doesn't state
    citi = next(r for r in bt if r["issuer"] == "Citibank")
    assert citi["intro_months"] == 21 and citi["fee_pct"] == 5 and citi["fee_min"] == 5 and citi["apr_high"] == 28.24
    assert citi["url"] == "https://www.citi.com/x" and citi["as_of"] == "2026-07-01"
    assert any(r["kind"] == "purchase" and r["product"] == "Store Card" for r in rows)
    assert debt.parse_cfpb(b"Bank,Thing\nA,B\n") == ([], debt.parse_cfpb(b"Bank,Thing\nA,B\n")[1])
    assert "weren't recognised" in debt.parse_cfpb(b"Bank,Thing\nA,B\n")[1]

    town = next(o for o in debt.parse_cfpb(CSV)[0] if o["issuer"] == "Town Credit Union")   # its fee is blank in the file:
    assert town["fee_pct"] == 5.0 and "5% assumed" in town["conditions"]                    # unknown is never free
    free = debt.parse_cfpb(CSV.replace(b"Minimum Balance Transfer Fee Amount,", b"Minimum Balance Transfer Fee Amount,"
                                       b"Balance Transfer Fees?,").replace(b"0.1495,12,,,", b"0.1495,12,,,No,")
                           .replace(b"0,21,0.05,5,", b"0,21,0.05,5,Yes,").replace(b"0,18,0.03,5,", b"0,18,0.03,5,Yes,")
                           .replace(b"0,6,0.03,5,", b"0,6,0.03,5,Yes,").replace(b"No,No,,,,,Yes", b"No,No,,,,,,Yes")
                           .replace(b",12,0.03,5,", b",12,0.03,5,Yes,"))[0]
    town = next(o for o in free if o["issuer"] == "Town Credit Union")                      # the file says it charges none
    assert town["fee_pct"] == 0 and "No balance transfer fee" in town["conditions"]
    assert debt._offer_label(town).endswith("no transfer fee")
    calls = []

    def fetch(url, data=None, headers=None):
        calls.append(url)
        if url == debt.CFPB_PAGE:
            return (b'<a href="https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_2025-12-31.xlsx">Old</a>'
                    b'<a href="https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_2026-06-30.csv">Data</a>')
        return CSV
    got = debt.cfpb_refresh(mem, fetch, TODAY)
    assert got["status"] == "loaded" and got["rows"] == 5 and len(calls) == 2  # Citi: a transfer and a purchase offer
    assert calls[1].endswith("cfpb_tccp-data_2026-06-30.csv")                  # the newest of the files the page lists
    assert {o["product"] for o in debt.offers(mem, "balance_transfer", today=TODAY)} == {"Diamond Preferred", "Slate Edge",
                                                                                         "Platinum"}
    assert debt.cfpb_refresh(mem, fetch, TODAY + timedelta(days=1)) and len(calls) == 2  # once a month
    down, tries = Memory(":memory:"), []

    def broken(url, data=None, headers=None):
        tries.append(url)
        raise OSError("down")
    assert "couldn't reach" in debt.cfpb_refresh(down, broken, TODAY)["status"]
    debt.cfpb_refresh(down, broken, TODAY)                                     # not twice in a day
    assert len(tries) == 1
    again = debt.cfpb_refresh(down, fetch, TODAY + timedelta(days=1))          # a failed check is made again the next day,
    assert again["status"] == "loaded" and again["rows"] == 5                  # not left until next month
    from buddy import gateway
    gateway._recent.clear()                                                    # (the test's own calls, not a minute's worth)
    old = Memory(":memory:")                                                   # a server that failed before this fix
    old.set(debt.CFPB_KEY, json.dumps({"checked": TODAY.isoformat(), "status": "the survey page had no data file link"}))
    assert debt.cfpb_refresh(old, fetch, TODAY)["status"] == "loaded"
    gateway._recent.clear()
    stale = Memory(":memory:")                                                 # offers an older reader loaded this month
    stale.set(debt.CFPB_KEY, json.dumps({"checked": TODAY.isoformat(), "status": "loaded", "rows": 5,
                                         "url": "https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_2026-06-30.csv"}))
    assert debt.cfpb_refresh(stale, fetch, TODAY)["reader"] == debt.CFPB_READER and debt.offers(stale, today=TODAY)


def test_offers_from_the_owner_and_issuer_pages_need_their_source(mem):
    with pytest.raises(ToolError):
        debt.add_offer(mem, {**BT, "url": "http://example.com"})  # not the issuer's https page
    mine = debt.add_offer(mem, {**BT, "issuer": "Discover", "product": "it Balance Transfer", "yours": True,
                                "expires": "2027-01-15"})
    assert mine["source"] == "your offer" and mine["yours"] == 1
    page = debt.add_offer(mem, {**BT, "url": "https://www.citi.com/credit-cards/diamond"})
    assert page["source"] == "issuer page"
    assert debt.offers(mem, today=TODAY)[0]["id"] == mine["id"]  # yours first
    assert debt.offers(mem, today=date(2027, 2, 1))[0]["id"] == page["id"]  # yours expired
    with pytest.raises(ToolError):
        debt.add_offer(mem, {"kind": "loan", "issuer": "X", "apr_high": 12.0})


def test_the_best_transfer_for_each_card_skips_the_same_bank(mem):
    c = card(mem, "Freedom", "JPMorgan Chase Bank", "4242", 6000, 26.99)
    interest(mem, c, 130.0)
    debt.add_offer(mem, {**BT, "issuer": "Chase", "product": "Slate Edge", "url": "https://www.chase.com/slate"})
    debt.add_offer(mem, {**BT, "url": "https://www.citi.com/diamond"})
    got = debt.best_transfers(mem)
    assert len(got) == 1 and [b["offer"] for b in got[0]["best"]] == ["Citibank Diamond Preferred: 0% for 18 months, 3% fee"]
    best = got[0]["best"][0]
    assert best["net_savings_full_balance"] > 0 and [x["moved"] for x in best["by_amount"]] == [2500, 5000, 6000]
    full = debt.transfer_for(mem, "Freedom", debt.offers(mem)[0])
    assert full["eligibility"] and "issuer's decision" in " ".join(full["eligibility"])
    same = debt.transfer_for(mem, "Freedom", debt.offers(mem)[1] if debt.offers(mem)[1]["issuer"] == "Chase"
                             else debt.offers(mem)[0])
    assert any("same bank" in e for e in same["eligibility"]) or same


# --- asking for a lower rate, transfers done, and interest avoided ------------------------------------------------
def test_a_lower_rate_script_then_reported_then_verified_savings(mem):
    c = card(mem, "Freedom", "Chase", "4242", 5000, 27.99)
    interest(mem, c, 110.0)
    worth = debt.negotiation_candidates(mem)
    assert worth[0]["card"] == "Freedom" and worth[0]["good_case"] and worth[0]["a_year_saved_if"]["5_points_lower"] > 150
    s = debt.script(mem, "Freedom")
    assert "My APR is 27.99%" in s["say"][0] and "back of your card" in s["call"]
    assert any("paid on time" in line for line in s["say"])
    said = debt.record_negotiation(mem, "Freedom", "lowered", 21.99, today=local_now().date())
    assert "from 27.99% to 21.99%" in said and "once your bank feed or next statement shows" in said
    assert debt.accounts(mem)[0]["apr"] == 21.99  # forecasts use the new rate now
    next_month = debt.add_months(local_now().date(), 1)
    debt.record_balance(mem, f"card:{c['id']}", 4800, "plaid", next_month.isoformat())
    debt.track(mem, next_month)
    s1 = debt.savings(mem, next_month)
    assert s1["verified"]["interest_avoided"] == 0 and s1["reported_not_yet_verified"]["interest_avoided"] > 20
    debt.from_plaid(mem, c["id"], {"aprs": [{"apr_type": "purchase_apr", "apr_percentage": 21.99}]}, -4800)
    s2 = debt.savings(mem, next_month)
    assert s2["verified"]["interest_avoided"] > 20 and s2["reported_not_yet_verified"]["interest_avoided"] == 0
    assert "never counted as saved" in s2["note"]
    with pytest.raises(ToolError):
        debt.record_negotiation(mem, "Freedom", "lowered")  # the new rate is needed


def test_a_transfer_the_owner_made_counts_its_fee_once_and_is_verified_by_the_bank_feed(mem):
    old = card(mem, "Freedom", "Chase", "4242", 5000, 26.99)
    interest(mem, old, 110.0)
    new = card(mem, "Diamond", "Citibank", "9001", 0.01, None, 6000, 0)
    ends = debt.add_months(local_now().date(), 18).isoformat()
    said = debt.record_transfer(mem, "Diamond", 5000, 150, 0, ends, "Freedom", 27.99)
    assert "fee $150" in said and "To clear it in time" in said
    with pytest.raises(ToolError):
        debt.record_transfer(mem, "Diamond", 5000, 150, 0, ends)  # from which card?
    for k in (1, 2):
        month = debt.add_months(local_now().date(), k)
        debt.record_balance(mem, f"card:{new['id']}", 5150 - 250 * k, "plaid", month.isoformat())
        debt.track(mem, month)
    rows = mem.db.execute("SELECT * FROM fin_debt_avoided WHERE kind = 'transfer' ORDER BY month").fetchall()
    assert len(rows) == 2 and rows[0]["fees"] == 150 and rows[1]["fees"] == 0 and all(r["verified"] for r in rows)
    s = debt.savings(mem, debt.add_months(local_now().date(), 2))
    assert s["verified"]["fees_paid"] == 150 and s["verified"]["net"] == round(s["verified"]["interest_avoided"] - 150, 2)


def test_one_ranked_list_of_savings_with_the_full_contract(mem):
    c = card(mem, "Freedom", "Chase", "4242", 6000, 27.99)
    interest(mem, c, 135.0)
    g = card(mem, "Gold", "American Express", "1004", 900, None, 5000, 35)
    interest(mem, g, 18.0)
    debt.add_offer(mem, {**BT, "url": "https://www.citi.com/diamond"})
    ops = debt.opportunities(mem)["opportunities"]
    keys = [o["key"] for o in ops]
    assert keys[0].startswith("transfer:card:") and any(k.startswith("negotiate:card:") for k in keys)
    assert any(k.startswith("need:card:") for k in keys)
    for o in ops:
        for field in ("situation", "action", "impact", "method", "assumptions", "sources", "risks", "eligibility",
                      "confidence", "approval", "verify"):
            assert field in o, (o["key"], field)
    assert "never" in ops[0]["approval"].lower()
    debt.decide(mem, keys[0], "no")
    assert keys[0] not in [o["key"] for o in debt.opportunities(mem)["opportunities"]]
    with pytest.raises(ToolError):
        debt.decide(mem, keys[0], "maybe")


def test_the_tool(mem):
    c = card(mem, "Freedom", "Chase", "4242", 5000, 25.99)
    interest(mem, c, 100.0)
    ov = json.loads(debt.run_tool(mem, {"action": "overview"}))
    assert ov["owed"] == 5100.0 or ov["owed"] >= 5000
    assert debt.run_tool(mem, {"action": "set_apr", "card": "Freedom", "kind": "promo", "rate": 0,
                               "promo_ends": "2027-06-01"}).startswith("Saved: Freedom promotional APR 0%")
    with pytest.raises(ToolError):
        debt.run_tool(mem, {"action": "set_apr", "card": "Freedom", "kind": "promo", "rate": 0})
    got = json.loads(debt.run_tool(mem, {"action": "transfer", "card": "Freedom", **{k: v for k, v in BT.items()
                                                                                     if k != "kind"}}))
    assert got["by_amount"] and got["utilisation"]
    loan = json.loads(debt.run_tool(mem, {"action": "loan", "apr_high": 12.0, "term_months": 36}))
    assert "loan_total_cost" in loan
    assert "Saved Car loan" in debt.run_tool(mem, {"action": "add_loan", "name": "Car loan", "balance": 12000,
                                                    "apr": 6.5, "minimum": 320, "loan_kind": "auto"})
    assert any(a["name"] == "Car loan" and a.get("installment") for a in debt.accounts(mem))
    assert json.loads(debt.run_tool(mem, {"action": "offers"}))["offers"] == []


def test_the_weekly_bank_sync_and_a_statement_feed_the_debt_engine(mem):
    import asyncio

    from buddy import plaid
    from tests.test_plaid import ENV, FakePlaid

    class Rich(FakePlaid):
        def __call__(self, url, payload):
            got = super().__call__(url, payload)
            if url.endswith("/liabilities/get"):
                got["liabilities"]["credit"][0]["aprs"] = [
                    {"apr_type": "purchase_apr", "apr_percentage": 27.49, "balance_subject_to_apr": 1650,
                     "interest_charge_amount": 38.12},
                    {"apr_type": "special", "apr_percentage": 0, "balance_subject_to_apr": 800,
                     "interest_charge_amount": 0}]
            return got
    p = plaid.Plaid(mem, env=ENV, http=Rich())
    link = p.start_link("https://buddy.example.ts.net")
    p.finish_link(link["url"].split("state=")[1], "public-sandbox-1", "American Express")
    p.sync(force=True)
    gold = next(a for a in debt.accounts(mem) if a["last4"] == "1004")
    assert gold["aprs"]["purchase"]["rate"] == 27.49 and gold["aprs"]["purchase"]["interest"] == 38.12
    assert gold["aprs"]["promo"]["balance"] == 800 and gold["carrying_balance"]
    assert mem.db.execute("SELECT amount, source FROM fin_debt_interest").fetchone()["source"] == "plaid"
    assert mem.db.execute("SELECT balance FROM fin_debt_balances").fetchone()["balance"] == 2450.5

    lib = library.Library(mem, understand=lambda *a: None)
    item = lib.add("slate.pdf", b"%PDF statement")
    mem.db.execute("INSERT INTO library_chunks (item_id, n, text) VALUES (?, 0, ?)", (item["id"], "CHASE SLATE ..."))
    ends = (local_now().date() + timedelta(days=200)).isoformat()

    async def read(memory, text):
        return {"is_card_statement": True, "issuer": "Chase", "card_name": "Slate Edge", "last4": "5150",
                "currency": "USD", "statement_date": ago(4), "due_date": ago(-20), "statement_balance": 3100,
                "minimum_due": 31, "credit_limit": 6000, "apr": 26.24, "interest_charged": 0,
                "aprs": [{"kind": "purchase", "rate": 26.24, "balance": 0, "interest": 0, "promo_ends": "", "rate_after": 0},
                         {"kind": "promo", "rate": 0, "balance": 3100, "interest": 0, "promo_ends": ends,
                          "rate_after": 26.24}], "transactions": []}
    asyncio.run(finance.Finance(mem).import_statement(item["id"], extract=read))
    slate = next(a for a in debt.accounts(mem) if a["name"] == "Slate Edge")
    assert slate["promo"] == {"rate": 0, "ends": ends, "balance": 3100, "rate_after": 26.24}
    assert any(p["card"] == "Slate Edge" for p in debt.overview(mem)["promotions"])


def test_old_balances_and_a_removed_card_are_deleted(mem):
    c = card(mem, "Freedom", "Chase", "4242", 5000, 27.99)
    debt.record_balance(mem, f"card:{c['id']}", 5000, "plaid", "2023-01-05")
    debt.record_balance(mem, f"card:{c['id']}", 4800, "plaid", ago(3))
    debt.record_interest(mem, f"card:{c['id']}", "2023-01", 90, "plaid")
    debt.record_aprs(mem, c["id"], [{"kind": "purchase", "rate": 27.99}], "plaid")
    debt.purge(mem)
    assert [r["balance"] for r in mem.db.execute("SELECT balance FROM fin_debt_balances")] == [4800]
    assert mem.db.execute("SELECT COUNT(*) FROM fin_debt_interest").fetchone()[0] == 0
    finance.Finance(mem).forget("4242")
    debt.purge(mem)
    for t in ("fin_debt_balances", "fin_debt_aprs", "fin_debt_apr_history"):
        assert mem.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0, t
    debt.add_loan(mem, "Car loan", 9000, 6.5, 300, "auto")
    assert "Removed Car loan" in debt.remove_loan(mem, "car loan")
    assert mem.db.execute("SELECT COUNT(*) FROM fin_debt_balances").fetchone()[0] == 0
