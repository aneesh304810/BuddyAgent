"""What the owner's card app shows (credits with use, perks, offers), and a catalog match that no longer hides a
card's benefits."""

import asyncio
import json
from datetime import date, datetime, timezone

import pytest

from buddy import benefits as bmod
from buddy import cardapi, cardapp
from buddy.benefits import Benefits, clean_catalog, needs_lookup
from buddy.memory import Memory
from buddy.money import Money
from buddy.plaid import Plaid
from buddy.tools import ToolError

TODAY = date(2026, 12, 25)
SRC = "https://www.americanexpress.com/us/credit-cards/card/platinum/"
PUBLIC = {"card_name": "Platinum Card", "annual_fee": 895, "benefits": [
    {"name": "Digital Entertainment Credit", "amount": 25, "period": "monthly", "merchant": "disney", "kind": "streaming",
     "statement_words": ["digital entertainment"], "enrollment": True, "source": SRC}],
    "perks": [{"name": f"Perk {n}", "what": f"What perk {n} gives.", "source": SRC} for n in range(1, 21)]
    + [{"name": "Fine Hotels + Resorts Program", "source": SRC}],
    "earn_rates": [{"category": "all other purchases", "rate": 1, "unit": "points", "reward": "MR points", "source": SRC}]}
CREDITS = [
    {"name": "Digital Entertainment Credit", "amount": 25, "period": "monthly", "used": 0, "used_year": 138},
    {"name": "lululemon Credit", "amount": 75, "period": "quarterly", "merchant": "lululemon", "enrollment": True, "used": 0,
     "used_year": 0},
    {"name": "Airbnb Experiences Credit", "amount": 250, "period": "annual", "merchant": "airbnb", "status": "Not unlocked",
     "note": "Book a prepaid Airbnb Luxe stay through Amex Travel first"},
    {"name": "SoulCycle At-Home Bike Credit", "amount": 300, "period": "once", "ends": "2027-02-01"},
    {"name": "Global Entry fee credit", "amount": 120, "period": "every 4 years"},        # not a period Buddy tracks
]
PERKS = [{"name": "Fine Hotels + Resorts Program", "what": "Extras such as 4pm late check-out when booked through Amex Travel."},
         {"name": "Trip Delay Insurance", "what": "Help when a covered reason delays a round trip paid with the card by 6 hours."}]
OFFERS = [{"merchant": "Nordstrom", "text": "Spend $200 or more, earn $50 back", "spend": 200, "back": 50, "expires": "2026-12-31"},
          {"merchant": "Bose.com", "text": "Spend $300 or more, earn $75 back", "spend": 300, "back": 75, "expires": "2026-12-31"},
          {"merchant": "American Express", "text": "Spend $4,500+, earn 4,500 Membership Rewards points, up to 3 times",
           "spend": 4500, "points": 4500, "times": 3}]


@pytest.fixture
def b(monkeypatch):
    now = lambda: datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)  # noqa: E731
    monkeypatch.setattr(bmod, "local_now", now)
    monkeypatch.setattr(cardapp, "local_now", now)
    m = Memory(":memory:")
    Plaid(m, env={})
    Money(m)
    m.db.execute("INSERT INTO plaid_items (item_id, access_token, institution, added_at, env) VALUES "
                 "('a','t','American Express','2026-01-01','production')")
    m.db.execute("INSERT INTO plaid_accounts (account_id, item_id, name, mask, type) VALUES "
                 "('a1','a','Platinum Card','9001','credit')")
    calls = []

    async def search(memory, card):
        calls.append(card)
        return json.loads(json.dumps(PUBLIC))
    got = Benefits(m, search=search)
    got.calls = calls
    return got


def card_of(b):
    return next(c for c in b.dashboard(TODAY)["cards"] if "Platinum" in c["card"])


def test_every_perk_is_kept_with_its_description():
    got = clean_catalog(PUBLIC)
    assert len(got["perks"]) == 21 and got["perks"][0] == {"name": "Perk 1", "source": SRC, "what": "What perk 1 gives."}
    assert "what" not in got["perks"][-1]


def test_a_catalog_match_alone_no_longer_counts_as_looked_up(b, monkeypatch):
    monkeypatch.setenv("BUDDY_CARDAPI", "on")               # the outside catalog, while the owner has it on
    card = b.connected_cards()[0]["card"]
    matched = {"version": bmod.CATALOG_VERSION, "card_name": card, "annual_fee": 895, "benefits": [], "perks": [],
               "from": "cardapi", "earn_rates": [{"category": "everything else", "rate": 1, "unit": "points",
                                                 "reward": "Membership Rewards", "cents": 1.6, "source": "https://cardapi.dev"}]}
    b.memory.db.execute("INSERT INTO fin_card_catalog (card_key, card_name, data, sources, checked_at) VALUES (?, ?, ?, '[]', ?)",
                        (bmod._key(card), card, json.dumps(matched), datetime.now(timezone.utc).isoformat()))
    assert needs_lookup(b.cached(card)) and card_of(b)["credits"] == [] and card_of(b)["from_catalog"]
    got = asyncio.run(b.lookup(card))                       # used to answer "saved lookup" with no credits or perks
    assert b.calls == [card] and got["from"] == "issuer website" and len(got["perks"]) == 21
    saved = b.cached(card)
    looked_up = datetime.now(timezone.utc).date().isoformat()   # the day it ran, whatever day that is
    assert saved["looked_up"] == looked_up and saved["from"] == "cardapi" and saved["earn_rates"][0]["cents"] == 1.6
    assert asyncio.run(b.lookup(card))["from"] == "saved lookup" and len(b.calls) == 1
    c = card_of(b)
    assert c["credits"][0]["name"] == "Digital Entertainment Credit" and c["perk_details"][0]["what"] == "What perk 1 gives."
    monkeypatch.delenv("BUDDY_CARDAPI")                     # switched off: the issuer's own page wins from then on
    again = asyncio.run(b.lookup(card, fresh=True))
    assert "from" not in b.cached(card) and again["earn_rates"][0]["reward"] == "MR points"
    assert "cents" not in again["earn_rates"][0]


def test_saved_cards_never_read_on_the_issuers_site_are_caught_up_once(b):
    card = b.connected_cards()[0]["card"]
    b.memory.db.execute("INSERT INTO fin_card_catalog (card_key, card_name, data, sources, checked_at) VALUES (?, ?, ?, '[]', ?)",
                        (bmod._key(card), card, json.dumps({"version": bmod.CATALOG_VERSION, "benefits": [], "perks": [],
                                                            "earn_rates": [], "from": "cardapi"}),
                         datetime.now(timezone.utc).isoformat()))
    asyncio.run(b.recheck(TODAY))
    assert len(b.calls) == 1 and not needs_lookup(b.cached(card))
    asyncio.run(b.recheck(TODAY))
    assert len(b.calls) == 1                                 # done: not looked up again

    async def nothing(memory, name):
        b.calls.append(name)
        return None
    b.search = nothing
    b.memory.db.execute("UPDATE fin_card_catalog SET data = ?", (json.dumps({"version": bmod.CATALOG_VERSION, "benefits": [],
                                                                             "perks": [], "earn_rates": []}),))
    b.memory.set(f"benefits:lookup_tried:{bmod._key(card)}", "2026-10-01")      # last tried long enough ago
    asyncio.run(b.recheck(TODAY))
    asyncio.run(b.recheck(TODAY))
    assert len(b.calls) == 2                                 # a page that can't be read is tried once, not every day


def test_the_card_apps_screens_fill_in_credits_use_perks_and_offers(b):
    said = cardapp.import_app(b, "my Platinum", CREDITS, PERKS, OFFERS, "2026-12-25", TODAY)
    assert "4 credits (4 newly tracked" in said and "$138 of use" in said and "2 perks" in said and "3 offers" in said
    c = card_of(b)
    by = {x["name"]: x for x in c["credits"]}
    assert set(by) == {"Digital Entertainment Credit", "lululemon Credit", "Airbnb Experiences Credit",
                       "SoulCycle At-Home Bike Credit"} and all(x["tracked"] for x in by.values())
    ent = by["Digital Entertainment Credit"]
    assert (ent["used"], ent["left"], ent["used_this_year"]) == (0, 25, 138)       # none this month, $138 this year
    assert by["lululemon Credit"]["enrollment"] and by["lululemon Credit"]["left"] == 75
    assert by["Airbnb Experiences Credit"]["note"].startswith("Not unlocked; Book a prepaid Airbnb Luxe stay")
    assert by["SoulCycle At-Home Bike Credit"]["note"] == "Ends Feb 1, 2027"
    assert [p["name"] for p in c["perk_details"]] == ["Fine Hotels + Resorts Program", "Trip Delay Insurance"]
    assert c["perk_details"][0]["what"].startswith("Extras such as 4pm") and c["app_seen"] == "2026-12-25"
    assert [(o["merchant"], o["days_left"]) for o in c["offers"]] == [("Bose.com", 6), ("Nordstrom", 6), ("American Express", None)]


def test_sharing_the_same_screens_again_counts_nothing_twice(b):
    cardapp.import_app(b, "Platinum", CREDITS, PERKS, OFFERS, "2026-12-25", TODAY)
    said = cardapp.import_app(b, "Platinum", CREDITS, PERKS, OFFERS, "2026-12-25", TODAY)
    assert "newly tracked" not in said and "of use" not in said
    c = card_of(b)
    assert len(c["credits"]) == 4 and len(c["offers"]) == 3 and len(c["perk_details"]) == 2
    assert next(x for x in c["credits"] if x["name"].startswith("Digital"))["used_this_year"] == 138


def test_the_apps_count_only_tops_up_what_buddy_already_knows(b):
    cardapp.import_app(b, "Platinum", [{"name": "lululemon Credit", "amount": 75, "period": "quarterly", "merchant": "lululemon"}],
                       today=TODAY)
    b.mark_used("lululemon", 30, "told Buddy")
    cardapp.import_app(b, "Platinum", [{"name": "lululemon Credit", "amount": 75, "period": "quarterly", "used": 50}], today=TODAY)
    lulu = card_of(b)["credits"][0]
    assert (lulu["used"], lulu["left"]) == (50, 25)          # 30 + the 20 the app knew of, not 30 + 50


def test_a_refresh_of_the_public_list_keeps_what_the_app_showed(b):
    cardapp.import_app(b, "Platinum", CREDITS, PERKS, OFFERS, "2026-12-25", TODAY)
    card = b.connected_cards()[0]["card"]
    asyncio.run(b.lookup(card, fresh=True))
    c = card_of(b)
    names = [x["name"] for x in c["credits"]]
    assert "Airbnb Experiences Credit" in names and names.count("Digital Entertainment Credit") == 1
    perks = {p["name"]: p for p in c["perk_details"]}
    assert len(perks) == 22 and perks["Fine Hotels + Resorts Program"]["what"].startswith("Extras such as 4pm")
    assert "Trip Delay Insurance" in perks and c["app_seen"] == "2026-12-25"


def test_an_added_offer_about_to_end_is_said_twice_and_cleared_after(b):
    cardapp.import_app(b, "Platinum", offers=OFFERS + [{"merchant": "Saks", "text": "Spend $250, earn $50 back",
                                                         "expires": "2026-12-31", "added": False}], today=TODAY)
    m = b.memory
    assert cardapp.offer_alerts(m, TODAY) == []                                   # 6 days left: not yet
    soon = cardapp.offer_alerts(m, date(2026, 12, 28))
    assert sorted(a["text"].split(": ")[1].split(",")[0] for a in soon) == ["Bose.com", "Nordstrom"]   # not the unadded Saks
    assert "ends in 3 days" in soon[0]["text"] and "Only if you were going to buy there anyway" in soon[0]["text"]
    for a in soon:
        cardapp.told_offer(m, a)
    assert cardapp.offer_alerts(m, date(2026, 12, 28)) == []
    assert {a["mark"] for a in cardapp.offer_alerts(m, date(2026, 12, 31))} == {"d1"}
    assert [o["merchant"] for o in cardapp.offers(m, today=date(2027, 1, 5))] == ["American Express"]   # ended ones hidden
    cardapp.offer_alerts(m, date(2027, 2, 5))
    assert m.db.execute("SELECT COUNT(*) AS n FROM fin_card_offers").fetchone()["n"] == 1                # and then deleted


def test_import_refuses_what_it_cannot_save(b):
    with pytest.raises(ToolError, match="Which card"):
        cardapp.import_app(b, "", CREDITS, today=TODAY)
    with pytest.raises(ToolError, match="Nothing to save"):
        cardapp.import_app(b, "Platinum", today=TODAY)
    with pytest.raises(ToolError, match="couldn't save any"):
        cardapp.import_app(b, "Platinum", [{"name": "Mystery credit"}], today=TODAY)


def test_the_tool_saves_the_screens_in_one_call(b):
    said = asyncio.run(bmod.run_tool_async(b, {"action": "import", "card": "Platinum", "as_of": "2026-12-25",
                                               "credits": CREDITS[:2], "perks": PERKS, "offers": OFFERS[:1]}))
    assert "Saved for" in said and "2 credits" in said and "1 offer" in said


def test_the_catalogs_perks_are_added_to_the_saved_ones_when_its_plan_carries_them():
    old = [{"name": "Trip Delay Insurance", "source": SRC, "what": "kept"}]
    cat = {"card_perks": [{"perk_name": "Centurion Lounge access", "description": "Entry to Centurion Lounges."},
                          {"perk_name": "trip delay insurance"}], "benefits": [{"name": "Leaders Club Sterling Status"}, "junk"]}
    got = cardapi._perks(old, cat)
    assert [p["name"] for p in got] == ["Trip Delay Insurance", "Centurion Lounge access", "Leaders Club Sterling Status"]
    assert got[0]["what"] == "kept" and got[1]["what"] == "Entry to Centurion Lounges."
    assert cardapi._perks(old, {}) == old                    # the free plan sends none: what is saved stays


def test_a_card_whose_saved_facts_have_no_fee_takes_it_from_buddys_own_catalog(b):
    from buddy import cardbook  # noqa: PLC0415
    card = b.connected_cards()[0]["card"]                   # "American Express Platinum Card"
    saved = {"version": bmod.CATALOG_VERSION, "card_name": card, "benefits": [], "perks": [], "earn_rates": []}
    b.memory.db.execute("INSERT INTO fin_card_catalog (card_key, card_name, data, sources, checked_at) VALUES (?, ?, ?, '[]', ?)",
                        (bmod._key(card), card, json.dumps(saved), datetime.now(timezone.utc).isoformat()))
    assert b.dashboard(TODAY)["totals"]["fees"] == 0        # nothing says what it costs yet
    cardbook._ready(b.memory)
    for name, fee in (("The Platinum Card®", 895), ("Delta SkyMiles® Platinum American Express Card", 350)):
        b.memory.db.execute(
            "INSERT INTO cb_cards (slug, issuer, name, url, domain, listed, details, status, read_at, listed_at) VALUES "
            "(?, 'American Express National Bank', ?, 'https://www.americanexpress.com/x', 'americanexpress.com', '{}', ?, "
            "'read', '2026-12-20T09:00:00+00:00', '2026-12-01')",
            (cardbook._slug("American Express National Bank", name), name, json.dumps({"annual_fee": fee})))
    assert b.dashboard(TODAY)["totals"]["fees"] == 895 and card_of(b)["annual_fee"] == 895
