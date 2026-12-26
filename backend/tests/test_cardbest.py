"""Best cards for… (cardbest.py): lists from Buddy's own catalog, each ranked by code on one stated rule."""
import json
from datetime import date

import pytest

from buddy import benefits as bmod
from buddy import cardbest, cardbook, debt
from buddy.finance import Finance
from buddy.memory import Memory
from buddy.money import Money
from buddy.plaid import Plaid
from buddy.tools import ToolError

TODAY = date(2026, 12, 26)


@pytest.fixture
def mem():
    m = Memory(":memory:")
    Plaid(m, env={})
    Money(m)
    Finance(m)
    return m


def put(mem, issuer, name, facts, listed=None, site="lakesidecu.org"):
    url = f"https://www.{site}/" + name.lower().replace(" ", "-")
    for kind in ("earn_rates", "perks", "benefits"):
        for x in facts.get(kind, []):
            x.setdefault("source", url)
    if facts.get("welcome_offer"):
        facts["welcome_offer"].setdefault("source", url)
    cardbook._ready(mem)
    mem.db.execute("INSERT INTO cb_cards (slug, issuer, name, url, domain, listed, details, status, read_at, listed_at) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, 'read', '2026-12-25T09:00:00+00:00', '2026-12-01')",
                   (cardbook._slug(issuer, name), issuer, name, url, site,
                    json.dumps({"offered": "National", **(listed or {})}),
                    json.dumps(bmod.clean_catalog({"card_name": name, **facts}, [site]))))


def rate(category, r, unit="percent", reward="cash back", note=""):
    return {"category": category, "rate": r, "unit": unit, "reward": reward, "note": note}


def names(got):
    return [c["card"] for c in got["cards"]]


def test_a_few_words_mean_a_list_and_the_lists_are_named():
    assert [g["group"] for g in cardbest.lists()] == ["Money savers", "Rewards by spending", "Travel perks",
                                                      "Protections and bonuses"]
    assert sum(len(g["lists"]) for g in cardbest.lists()) == 19
    for said, key in (("lounge access", "lounge"), ("best card for groceries", "groceries"),
                      ("no foreign transaction fee", "no_foreign_fee"), ("travel insurance", "trip_insurance"),
                      ("sign up bonus", "welcome"), ("balance transfer", "balance_transfer"),
                      ("phone protection", "cell_phone"), ("gas", "gas"), ("flat_cash_back", "flat_cash_back"),
                      ("a card for eating out", "dining"), ("knitting", "")):
        assert cardbest.which(said) == key, said


def test_cash_back_and_no_foreign_fee_lists_keep_to_cards_with_no_annual_fee(mem):
    put(mem, "Citibank, N.A.", "Double Cash", {"annual_fee": 0, "foreign_fee_pct": 3,
                                              "earn_rates": [rate("all other purchases", 2)]})
    put(mem, "Wells Fargo Bank, National Association", "Wells Fargo Active Cash Card", {
        "annual_fee": 0, "foreign_fee_pct": 0, "earn_rates": [rate("everything", 2), rate("dining", 9, note="Only at Bistro")]})
    put(mem, "Capital One, National Association", "Quicksilver Rewards", {"annual_fee": 0, "foreign_fee_pct": 0,
                                                                         "earn_rates": [rate("all other purchases", 1.5)]})
    put(mem, "Capital One, National Association", "Fee Card", {"annual_fee": 95, "foreign_fee_pct": 0,
                                                               "earn_rates": [rate("all other purchases", 3)]})
    put(mem, "Town Credit Union", "Member Cash", {"annual_fee": 0, "foreign_fee_pct": 0,
                                                 "earn_rates": [rate("all other purchases", 2.5)]})
    put(mem, "Synchrony Financial", "Store Points Card", {"annual_fee": 0, "earn_rates": [
        rate("all other purchases", 4, "points", "Store Club points")]})                    # points aren't cash back
    flat = cardbest.best_for(mem, "flat cash back", today=TODAY)
    assert names(flat) == ["Citi Double Cash", "Wells Fargo Active Cash Card", "Capital One Quicksilver Rewards",
                           "Town Credit Union Member Cash"]                                 # members only: last
    assert flat["cards"][-1]["who"] == "members only" and flat["cards"][0]["why"].startswith("2% cash back")
    assert flat["cards"][0]["read_on"] == "2026-12-25" and flat["cards"][0]["page"].startswith("https://www.lakesidecu.org/")
    abroad = cardbest.best_for(mem, "no foreign transaction fee", today=TODAY)
    assert names(abroad)[:2] == ["Wells Fargo Active Cash Card", "Capital One Quicksilver Rewards"]
    assert all("No foreign transaction fee" in c["why"] for c in abroad["cards"]) and "Citi Double Cash" not in names(abroad)
    assert "issuer's own page wins" in abroad["note"]


def test_spending_lists_use_the_owners_own_spending_and_count_a_cap_up_to_its_limit(mem):
    mem.db.execute("INSERT INTO plaid_items (item_id, access_token, institution, added_at, env) VALUES "
                   "('i','t','Citi','2026-01-01','production')")
    mem.db.execute("INSERT INTO plaid_accounts (account_id, item_id, name, mask, type) VALUES ('i1','i','Card','7001','credit')")
    for n in range(12):                                                                     # $12,000 of groceries a year
        mem.db.execute("INSERT INTO transactions (day, amount, currency, merchant, category, card, source, created_at) "
                       "VALUES (?, 1000, 'USD', 'Market', 'groceries', '7001', ?, ?)",
                       (f"2026-{n + 1:02d}-10", f"t:{n}", f"2026-{n + 1:02d}-10"))
    put(mem, "American Express National Bank", "Blue Cash Preferred", {"annual_fee": 95, "earn_rates": [
        rate("groceries", 6, note="U.S. supermarkets, up to $6,000 a year, then 1%"), rate("all other purchases", 1)]})
    put(mem, "Capital One, National Association", "Savor Rewards", {"annual_fee": 0, "earn_rates": [
        rate("groceries", 3), rate("all other purchases", 1)]})
    put(mem, "Citibank, N.A.", "Custom Card", {"annual_fee": 0, "earn_rates": [
        rate("groceries", 5, note="Booked through the portal"), rate("all other purchases", 1)]})   # not its plain rate
    got = cardbest.best_for(mem, "groceries", today=TODAY)
    year = 12000 * 365 / 351                                                                # scaled to a year
    assert names(got) == ["American Express Blue Cash Preferred", "Capital One Savor Rewards"]
    top = got["cards"][0]
    assert top["on_your_spending"] == round(6000 * 0.06 + (year - 6000) * 0.01, 2)          # 6% to the cap, 1% after
    assert "6% cash back up to $6,000 a year" in top["why"] and "$95 annual fee" in top["why"]
    assert got["cards"][1]["on_your_spending"] == round(year * 0.03, 2) and "your own" in got["note"]
    with pytest.raises(ToolError, match="Which list"):
        cardbest.best_for(mem, "knitting", today=TODAY)


def test_perk_lists_put_the_full_benefit_first_and_leave_out_look_alikes(mem):
    perk = lambda name, what: {"name": name, "what": what}  # noqa: E731
    put(mem, "Capital One, National Association", "Venture X Rewards", {"annual_fee": 395, "perks": [
        perk("Lounge access", "Access to over 1,300 lounges worldwide with Priority Pass membership."),
        perk("Auto rental coverage", "Collision coverage when you decline the rental company's.")]})
    put(mem, "Capital One, National Association", "Venture X Rewards (NPSL)", {"annual_fee": 395, "perks": [
        perk("Lounge access", "Capital One Lounges.")]})                                    # the same card's other version
    put(mem, "JPMorgan Chase Bank, National Association", "United Explorer Card", {"annual_fee": 150, "perks": [
        perk("United Club passes", "Two one-time United Club passes a year."),
        perk("Free first checked bag", "First checked bag free for the cardholder and a companion.")]})
    put(mem, "JPMorgan Chase Bank, National Association", "Prime Visa", {"annual_fee": 0, "perks": [
        perk("Baggage delay insurance", "Coverage when checked bags are delayed."),
        perk("Travel discounts", "Hotel and rental car discounts.")]})
    put(mem, "Citibank, N.A.", "Fuel Card", {"annual_fee": 0, "perks": [perk("Fuel Rewards Gold status", "5 cents off a gallon.")]})
    put(mem, "JPMorgan Chase Bank, National Association", "IHG Traveler", {"annual_fee": 0, "perks": [
        perk("Silver Elite status", "IHG One Rewards Silver Elite status.")]})
    lounge = cardbest.best_for(mem, "lounge access", today=TODAY)
    assert names(lounge) == ["Capital One Venture X Rewards", "Chase United Explorer Card"]  # passes: in part, after
    assert [c["in_part"] for c in lounge["cards"]] == [False, True] and "in full" in lounge["how_ranked"]
    assert names(cardbest.best_for(mem, "checked bag", today=TODAY)) == ["Chase United Explorer Card"]   # not a delayed bag
    assert names(cardbest.best_for(mem, "hotel status", today=TODAY)) == ["Chase IHG Traveler"]          # not a fuel programme's
    assert names(cardbest.best_for(mem, "rental car", today=TODAY)) == ["Capital One Venture X Rewards"]  # not a discount
    assert names(cardbest.best_for(mem, "trip insurance", today=TODAY)) == ["Chase Prime Visa"]


def test_welcome_offers_are_put_in_dollars_and_the_0_percent_lists_come_from_the_offers_on_file(mem):
    offer = lambda reward, amount, unit, spend=3000: {"reward": reward, "amount": amount, "unit": unit,  # noqa: E731
                                                      "spend": spend, "months": 3}
    put(mem, "JPMorgan Chase Bank, National Association", "Sapphire Preferred", {
        "annual_fee": 95, "earn_rates": [rate("dining", 3, "points", "Ultimate Rewards points")],
        "welcome_offer": offer("75,000 points", 75000, "points", 5000)})
    put(mem, "American Express National Bank", "Hilton Honors Card", {
        "annual_fee": 0, "earn_rates": [rate("all other purchases", 3, "points", "Hilton Honors points")],
        "welcome_offer": offer("100,000 points", 100000, "points", 2000)})
    put(mem, "Capital One, National Association", "Quicksilver Rewards", {
        "annual_fee": 0, "earn_rates": [rate("all other purchases", 1.5)], "welcome_offer": offer("$200 cash bonus", 200, "dollars", 500)})
    put(mem, "Synchrony Financial", "Store Card", {
        "annual_fee": 0, "earn_rates": [rate("Gadget Barn", 5, "points", "Barn points", "Only at Gadget Barn")],
        "welcome_offer": offer("90,000 points", 90000, "points")})                           # points good at one store
    got = cardbest.best_for(mem, "welcome offers", today=TODAY)
    assert [(c["card"], c["worth"]) for c in got["cards"]] == [
        ("Chase Sapphire Preferred", 750.0), ("American Express Hilton Honors Card", 500.0),   # Hilton: half a cent
        ("Capital One Quicksilver Rewards", 200.0)]
    assert "after $5,000 in 3 months" in got["cards"][0]["why"] and "about $750 at 1¢ each" in got["cards"][0]["why"]
    none = cardbest.best_for(mem, "balance transfer", today=TODAY)
    assert none["cards"] == [] and "couldn't be loaded just now" in none["note"]
    debt._ready(mem)
    for issuer, product, months, fee, where in (
            ("Wells Fargo Bank, National Association", "Wells Fargo Reflect Card", 22, 5, "National"),
            ("Citibank, N.A.", "Citi Diamond Preferred", 21, 5, "National"),
            ("Bank Of America, National Association", "BankAmericard", 21, 4, "National"),
            ("Town Credit Union", "Platinum", 36, 0, "National"),                           # members only
            ("U.S. Bancorp", "Local Card", 30, 3, "One State/Territory")):                   # one state
        mem.db.execute("INSERT INTO fin_debt_offers (kind, issuer, product, intro_apr, intro_months, fee_pct, apr_low, "
                       "apr_high, annual_fee, conditions, source, url, as_of, created_at) VALUES ('balance_transfer', ?, ?, "
                       "0, ?, ?, 18, 28.24, 0, ?, 'cfpb', 'https://example.com/terms', '2025-12-31', '2026-12-01')",
                       (issuer, product, months, fee, f"Available: {where}"))
    bt = cardbest.best_for(mem, "longest 0% balance transfer", today=TODAY)
    assert names(bt) == ["Wells Fargo Reflect Card", "Bank of America BankAmericard", "Citi Diamond Preferred"]
    assert bt["cards"][0]["why"] == "0% for 22 months on balance transfers, 5% transfer fee; then up to 28.24%"
    assert bt["cards"][0]["from"] == "the federal survey of card plans, 2025-12-31"
    over = cardbest.overview(mem, today=TODAY)                                                # the top of every list
    tops = {l["key"]: l["top"]["card"] for g in over["groups"] for l in g["lists"]}
    assert tops["balance_transfer"] == "Wells Fargo Reflect Card" and tops["welcome"] == "Chase Sapphire Preferred"
