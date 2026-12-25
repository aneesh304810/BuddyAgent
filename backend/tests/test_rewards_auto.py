"""Rewards without forms: points worked out from the cards, their earn rates and the bank feed."""

import asyncio
import json
from datetime import date, datetime, timezone

import pytest

from buddy import benefits as bmod
from buddy import cardapi, rewards
from buddy.benefits import Benefits
from buddy.finance import Finance
from buddy.memory import Memory
from buddy.money import Money
from buddy.plaid import Plaid
from buddy.rewards import Rewards, card_program
from buddy.tools import ToolError

TODAY = date(2026, 12, 24)
SRC = "https://creditcards.chase.com/x"      # the lookup keeps only what an issuer's own page says
AMEX = "https://www.americanexpress.com/plat"
CITI = "https://www.citi.com/double-cash"
SAPPHIRE = {"card_name": "Sapphire Preferred", "annual_fee": 95, "benefits": [], "perks": [{"name": "Purchase protection", "source": SRC}], "earn_rates": [
    {"category": "dining", "rate": 3, "unit": "points", "reward": "Ultimate Rewards points", "source": SRC},
    {"category": "travel booked through Chase Travel", "rate": 5, "unit": "points", "reward": "Ultimate Rewards points",
     "source": SRC},
    {"category": "all other purchases", "rate": 1, "unit": "points", "reward": "Ultimate Rewards points", "source": SRC}]}
PLATINUM = {"card_name": "Platinum", "annual_fee": 895, "benefits": [], "perks": [{"name": "Purchase protection", "source": AMEX}], "earn_rates": [
    {"category": "all other purchases", "rate": 1, "unit": "points", "reward": "MR points", "source": AMEX}]}
DOUBLE = {"card_name": "Double Cash", "annual_fee": 0, "benefits": [], "perks": [{"name": "Purchase protection", "source": CITI}], "earn_rates": [
    {"category": "everything else", "rate": 2, "unit": "percent", "reward": "cash back", "source": CITI}]}


@pytest.fixture
def mem(monkeypatch):
    now = lambda: datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)  # noqa: E731
    monkeypatch.setattr(rewards, "local_now", now)
    monkeypatch.setattr(bmod, "local_now", now)
    monkeypatch.delenv("BUDDY_POINT_CENTS", raising=False)
    m = Memory(":memory:")
    Plaid(m, env={})
    Money(m)
    Finance(m)
    m.db.execute("INSERT INTO plaid_items (item_id, access_token, institution, added_at, env) VALUES "
                 "('c','t','Chase','2026-01-01','production'), ('a','t','American Express','2026-01-01','production'), "
                 "('i','t','Citi','2026-01-01','production')")
    m.db.execute("INSERT INTO plaid_accounts (account_id, item_id, name, mask, type) VALUES "
                 "('c1','c','Sapphire Preferred','0457','credit'), ('a1','a','Platinum Card','9001','credit'), "
                 "('i1','i','Double Cash','7001','credit')")

    async def search(memory, card):
        low = card.lower()
        return SAPPHIRE if "sapphire" in low else DOUBLE if "double" in low else PLATINUM
    b = Benefits(m, search=search)
    for card in [c["card"] for c in b.connected_cards()]:
        asyncio.run(b.lookup(card))
    return m


def spend(memory, n, day, amount, card, category="shopping", merchant="Shop"):
    memory.db.execute(
        "INSERT INTO transactions (day, amount, currency, merchant, category, card, source, created_at) "
        "VALUES (?, ?, 'USD', ?, ?, ?, ?, ?)", (day, amount, merchant, category, card, f"t:{n}", day))


def test_a_cards_points_are_named_by_reward_then_cobrand_then_issuer():
    assert card_program("Platinum Card", "Membership Rewards points")[0] == "amex_mr"
    assert card_program("American Express Platinum Card", "MR points")[0] == "amex_mr"
    assert card_program("Chase Sapphire Preferred", "points")[:2] == ("chase_ur", "Chase Ultimate Rewards")
    assert card_program("Delta SkyMiles Gold American Express", "miles")[0] == "delta"      # the co-brand, not Amex
    assert card_program("United Explorer", "miles")[0] == "united"
    assert card_program("Store Card", "points") == ("store_card_points", "Store Card points", "other")


def test_points_are_worked_out_from_the_earn_rates_and_the_purchases_with_nothing_typed_in(mem):
    spend(mem, 1, "2026-06-10", 1000, "0457", "food")                 # dining: 3x
    spend(mem, 2, "2026-07-01", 2000, "0457")                         # everything else: 1x
    spend(mem, 3, "2026-07-02", 500, "0457", "travel")                # the 5x is portal-only: counted at 1x
    spend(mem, 4, "2026-07-05", -200, "0457", "food")                 # a return takes its points back
    spend(mem, 5, "2026-08-01", 95, "0457", "fees")                   # a fee earns nothing
    spend(mem, 6, "2026-08-10", 3000, "9001")                         # Amex: 1x
    spend(mem, 7, "2026-09-01", 1500, "7001")                         # cash back: 2%
    spend(mem, 8, "2025-01-01", 9000, "0457")                         # older than the window
    p = Rewards(mem).points(TODAY)
    by = {x["program"]: x for x in p["programs"]}
    ur = by["chase_ur"]
    assert ur["earned_year"] == 3000 + 2000 + 500 - 600 and ur["known"] is False and ur["estimate_now"] is None
    assert ur["value"] == 49.0 and ur["cards"][0]["points"] == 4900 and "Sapphire" in ur["cards"][0]["card"]
    assert by["amex_mr"]["earned_year"] == 3000
    assert p["cash_back"]["total"] == 30.0 and "Double Cash" in p["cash_back"]["cards"][0]["card"]
    assert p["from"] == "2026-06-10" and p["no_rates"] == [] and "aren't seen" in p["note"]


def test_a_known_balance_carries_itself_forward_from_the_purchases_after_it(mem):
    spend(mem, 1, "2026-11-01", 1000, "0457", "food")                 # before the balance was true
    spend(mem, 2, "2026-12-10", 400, "0457", "food")                  # after: 1,200 points
    r = Rewards(mem)
    r.set_balance("Chase points", 80000, as_of="2026-12-01", today=TODAY)
    ur = next(x for x in r.points(TODAY)["programs"] if x["program"] == "chase_ur")
    assert ur["known"] and ur["balance"] == 80000 and ur["earned_since"] == 1200 and ur["estimate_now"] == 81200
    assert ur["value"] == 812.0
    text = r.overview_text(TODAY)
    assert "Chase Ultimate Rewards: 80,000 as of Dec 1 (you told me), about 1,200 earned since, so about 81,200 now" in text
    assert "estimates from your cards' earn rates" in text
    assert r.balances()[0]["balance"] == 80000                        # the kept balance itself is never changed


def test_a_card_whose_rates_are_not_known_is_named_and_nothing_is_guessed(mem):
    mem.db.execute("INSERT INTO plaid_accounts (account_id, item_id, name, mask, type) VALUES "
                   "('c2','c','Mystery Rewards','3333','credit')")
    spend(mem, 1, "2026-10-01", 800, "3333")
    p = Rewards(mem).points(TODAY)
    assert any("Mystery" in n for n in p["no_rates"]) and p["programs"] == []
    assert "No earn rates known yet for" in Rewards(mem).overview_text(TODAY)


def test_advice_names_the_card_switch_worth_making_and_points_nobody_has_counted(mem):
    for n in range(6):                                                # eating out on the 1x Amex, not the 3x Sapphire
        spend(mem, n, f"2026-11-{5 + n:02d}", 300, "9001", "food")
    r = Rewards(mem)
    sw = r.switches(TODAY)
    assert len(sw) == 1 and sw[0]["kind"] == "dining" and "Sapphire" in sw[0]["better"] and "Platinum" in sw[0]["used"]
    assert sw[0]["spend"] == 1800 and sw[0]["lost"] == 36.0 and sw[0]["yearly"] == 146.0     # 2 points of 1 cent, a year
    tips = r.advice(TODAY)
    switch = next(t for t in tips if t["kind"] == "switch")
    assert "for eating out: it earns about 3% there, against 1% on" in switch["text"] and "$146 a year" in switch["text"]
    assert not any(t["kind"] == "balance" for t in tips)              # 1,800 points is too little to mention
    spend(mem, 50, "2026-10-01", 30000, "0457")
    tip = next(t for t in r.advice(TODAY) if t["kind"] == "balance")
    assert "earned about 30,000 Chase Ultimate Rewards in the last year (about $300)" in tip["text"]
    assert "Tell me the balance once" in tip["text"]
    r.set_balance("Chase points", 41000, today=TODAY)                 # once it is known, the nudge stops
    assert not any(t["kind"] == "balance" for t in r.advice(TODAY))
    r.set_value("Amex points", 3.5)                                   # they value Amex points highly: 1x is now 3.5%
    sw = r.switches(TODAY)                                            # so the Platinum is the right card after all
    assert not any("Sapphire" in g["better"] for g in sw)
    assert [(g["kind"], g["better_pct"]) for g in sw if "Platinum" in g["better"]] == [("other", 3.5)]


def catalog(memory, slug, name, **more):
    cardapi._ready(memory)
    data = {"slug": slug, "name": name, "issuers": {"name": "Chase"}, "reward_currency_name": "Ultimate Rewards", **more}
    memory.db.execute("INSERT INTO cardapi_cards (slug, name, issuer, issuer_slug, country, data, listed_at, detail_at) "
                      "VALUES (?, ?, 'Chase', 'chase', 'US', ?, '2026-12-01', '2026-12-01')", (slug, name, json.dumps(data)))
    card_id = next(c["id"] for c in Finance(memory).cards() if c["last4"] == "0457")
    memory.db.execute("INSERT INTO cardapi_matches (card_id, slug, score, status) VALUES (?, ?, 1, 'confirmed')",
                      (card_id, slug))


def test_a_new_cards_welcome_offer_comes_from_its_issuers_own_page(mem):
    spend(mem, 1, "2026-06-01", 50, "9001")                           # the feed was running long before
    spend(mem, 2, "2026-12-03", 400, "0457")                          # the Sapphire's first purchase
    r = Rewards(mem)
    assert r.bonus_suggestions(TODAY) == []                           # its page stated no offer when it was read

    async def search(memory, card):
        return {**SAPPHIRE, "welcome_offer": {"reward": "75,000 bonus points", "amount": 75000, "unit": "points",
                                              "spend": 5000, "months": 3, "source": SRC}}
    asyncio.run(Benefits(mem, search=search).lookup("Sapphire Preferred", fresh=True))
    got = r.bonus_suggestions(TODAY)
    assert len(got) == 1 and (got[0]["last4"], got[0]["target"], got[0]["deadline"]) == ("0457", 5000, "2027-03-03")
    assert got[0]["reward"] == "75,000 bonus points" and got[0]["page"] == SRC and len(got[0]["verified"]) == 10
    assert "The published welcome offer is 75,000 bonus points after $5,000 in 3 months" in got[0]["text"]
    assert "Your own offer may differ. Track it?" in got[0]["text"]
    said = asyncio.run(rewards.run_tool(mem, {"action": "bonus_track", "which": "0457"}))
    assert "Tracking it: spend $5,000 on Chase Sapphire Preferred by Mar 3, 2027 for 75,000 bonus points" in said
    assert "counting the purchases on the card ending 0457" in said    # linked by its last 4, with no statement row
    assert r.bonuses(TODAY)[0]["spent"] == 400 and r.bonus_suggestions(TODAY) == []


def test_a_new_cards_published_welcome_offer_is_proposed_and_tracked_only_after_a_yes(mem, monkeypatch):
    monkeypatch.setenv("BUDDY_CARDAPI", "on")                         # the outside catalog's match, while it is on
    mem.db.execute("INSERT INTO fin_cards (key, name, issuer, last4, updated_at) VALUES "
                   "('chase|0457', 'Sapphire Preferred', 'Chase', '0457', '2026-12-01')")
    catalog(mem, "sapphire-preferred", "Chase Sapphire Preferred", signup_bonus=75000, signup_min_spend=5000,
            signup_min_spend_months=3, last_verified="2026-12-10")
    spend(mem, 1, "2026-06-01", 50, "9001")                           # the feed was running long before
    spend(mem, 2, "2026-12-03", 400, "0457")                          # the Sapphire's first purchase
    r = Rewards(mem)
    got = r.bonus_suggestions(TODAY)
    assert len(got) == 1 and got[0]["last4"] == "0457" and got[0]["starts"] == "2026-12-03"
    assert got[0]["target"] == 5000 and got[0]["deadline"] == "2027-03-03" and got[0]["reward"] == "75,000 Ultimate Rewards"
    assert "looks new" in got[0]["text"] and "Your own offer may differ. Track it?" in got[0]["text"]
    assert r.bonuses(TODAY) == [] and "A welcome bonus to track?" in r.overview_text(TODAY)   # proposed, not tracked
    said = asyncio.run(rewards.run_tool(mem, {"action": "bonus_track", "which": "0457"}))
    assert "Tracking it: spend $5,000 on Sapphire Preferred by Mar 3, 2027 for 75,000 Ultimate Rewards" in said
    b = r.bonuses(TODAY)[0]
    assert b["last4"] == "0457" and b["spent"] == 400 and r.bonus_suggestions(TODAY) == []   # tracked: not proposed again
    with pytest.raises(ToolError, match="no welcome bonus proposed"):
        asyncio.run(rewards.run_tool(mem, {"action": "bonus_track", "which": "9001"}))


def test_an_old_card_or_a_young_feed_or_a_no_proposes_nothing(mem, monkeypatch):
    monkeypatch.setenv("BUDDY_CARDAPI", "on")
    mem.db.execute("INSERT INTO fin_cards (key, name, issuer, last4, updated_at) VALUES "
                   "('chase|0457', 'Sapphire Preferred', 'Chase', '0457', '2026-12-01')")
    catalog(mem, "sapphire-preferred", "Chase Sapphire Preferred", signup_bonus="75,000 points", signup_min_spend=5000,
            signup_min_spend_months=3)
    r = Rewards(mem)
    spend(mem, 1, "2026-12-03", 400, "0457")
    assert r.bonus_suggestions(TODAY) == []                           # the feed starts here: can't tell new from old
    spend(mem, 2, "2026-06-01", 50, "9001")
    assert r.bonus_suggestions(TODAY)[0]["reward"] == "75,000 points"
    spend(mem, 3, "2026-02-01", 20, "0457")                           # it was already in use last winter: not new
    assert r.bonus_suggestions(TODAY) == []
    mem.db.execute("DELETE FROM transactions WHERE source = 't:3'")
    assert "won't suggest" in r.bonus_skip("0457") and r.bonus_suggestions(TODAY) == []
    with pytest.raises(ToolError):
        r.bonus_skip("57")


def test_the_view_carries_it_all_for_the_page(mem):
    spend(mem, 1, "2026-10-01", 30000, "0457")
    v = Rewards(mem).view(TODAY)
    assert v["points"]["programs"][0]["program"] == "chase_ur" and v["suggestions"] == []
    assert any(a["kind"] == "balance" for a in v["advice"])
    json.dumps(v)                                                     # nothing in it that can't be sent to the page
