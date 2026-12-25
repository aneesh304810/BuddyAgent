"""Card intelligence (cardintel.py): one read-only service that answers every card question from what Buddy
already keeps, in one shape, with what is an estimate said."""

import asyncio
import json
from datetime import date, datetime, timezone

import pytest

from buddy import benefits as bmod
from buddy import cardapp, cardbook, cardintel, rewards
from buddy.benefits import Benefits
from buddy.cardintel import ask
from buddy.finance import Finance
from buddy.memory import Memory
from buddy.money import Money
from buddy.plaid import Plaid
from buddy.rewards import Rewards
from buddy.tools import ToolError

TODAY = date(2026, 12, 24)
CHASE = "https://creditcards.chase.com/x"
AMEX = "https://www.americanexpress.com/plat"
CITI = "https://www.citi.com/double-cash"
SAPPHIRE = {"card_name": "Sapphire Preferred", "annual_fee": 95, "benefits": [
    {"name": "Hotel credit", "amount": 50, "period": "annual", "merchant": "chase travel", "kind": "hotel",
     "statement_words": ["hotel"], "source": CHASE}],
    "perks": [{"name": "Trip delay insurance", "what": "Help when a trip is delayed.", "source": CHASE}], "earn_rates": [
    {"category": "dining", "rate": 3, "unit": "points", "reward": "Ultimate Rewards points", "source": CHASE},
    {"category": "all other purchases", "rate": 1, "unit": "points", "reward": "Ultimate Rewards points", "source": CHASE}]}
PLATINUM = {"card_name": "Platinum", "annual_fee": 895, "benefits": [
    {"name": "Digital Entertainment Credit", "amount": 25, "period": "monthly", "merchant": "disney", "kind": "streaming",
     "statement_words": ["digital entertainment"], "enrollment": True, "source": AMEX}],
    "perks": [{"name": "Centurion Lounge access", "what": "Entry to the issuer's airport lounges.", "source": AMEX}],
    "earn_rates": [{"category": "all other purchases", "rate": 1, "unit": "points", "reward": "MR points", "source": AMEX}]}
DOUBLE = {"card_name": "Double Cash", "annual_fee": 0, "benefits": [],
          "perks": [{"name": "Purchase protection", "source": CITI}], "earn_rates": [
    {"category": "everything else", "rate": 2, "unit": "percent", "reward": "cash back", "source": CITI}]}


def spend(memory, n, day, amount, card, category="shopping", merchant="Shop"):
    memory.db.execute(
        "INSERT INTO transactions (day, amount, currency, merchant, category, card, source, created_at) "
        "VALUES (?, ?, 'USD', ?, ?, ?, ?, ?)", (day, amount, merchant, category, card, f"t:{n}", day))


@pytest.fixture
def mem(monkeypatch):
    now = lambda: datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)  # noqa: E731
    for mod in (rewards, bmod, cardapp, cardbook, cardintel):
        monkeypatch.setattr(mod, "local_now", now)
    for name in ("BUDDY_POINT_CENTS", "BUDDY_CARDAPI"):
        monkeypatch.delenv(name, raising=False)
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
        return json.loads(json.dumps(SAPPHIRE if "sapphire" in low else DOUBLE if "double" in low else PLATINUM))
    b = Benefits(m, search=search)
    for card in [c["card"] for c in b.connected_cards()]:
        asyncio.run(b.lookup(card))
    b.add_from_catalog("American Express Platinum Card")              # the entertainment credit, tracked
    for n in range(1, 13):                                            # a year of dining on the Platinum, shopping on Citi
        spend(m, n, f"2026-{n:02d}-05", 300, "9001", "food", "Bistro")
        spend(m, 100 + n, f"2026-{n:02d}-07", 200, "7001")
    cardapp.import_app(b, "American Express Platinum Card", offers=[
        {"merchant": "Nordstrom", "text": "Spend $200 or more, earn $50 back", "spend": 200, "back": 50,
         "expires": "2026-12-31", "added": True}], today=TODAY)
    r = Rewards(m)
    r.set_balance("Delta", 52000, expires="2027-01-10", expiring=12000, today=TODAY)
    r.bonus_add("Sapphire Preferred 0457", 4000, "2027-01-15", None, "2026-11-01", "75,000 points", today=TODAY)
    m.db.commit()
    return m


def test_every_answer_has_one_shape_and_the_service_changes_nothing(mem):
    before = mem.db.total_changes
    for request in cardintel.REQUESTS:
        args = {"benefits": {"card": "platinum"}, "best_card": {"spending": "dining"},
                "compare": {"cards": ["Sapphire Preferred", "Double Cash"]}, "catalog": {"query": "sapphire"}}.get(request, {})
        got = ask(mem, request, TODAY, **args)
        assert set(got) == {"request", "as_of", "data", "notes"} and got["as_of"] == "2026-12-24", request
        assert got["request"] == request and isinstance(got["notes"], list) and got["data"] not in (None, ""), request
        json.dumps(got)                                               # plain data: any agent or page can take it
    assert mem.db.total_changes == before                             # read-only
    with pytest.raises(ToolError, match="Card intelligence answers: cards, benefits, unused"):
        ask(mem, "apply_for_card", TODAY)
    said = json.loads(cardintel.run_tool(mem, {"request": "cards"}))
    assert said["request"] == "cards" and len(said["data"]) == 3


def test_the_owners_cards_their_benefits_and_what_is_left_unused(mem):
    cards = {c["card"]: c for c in ask(mem, "cards", TODAY)["data"]}
    assert set(cards) == {"American Express Platinum Card", "Chase Sapphire Preferred", "Citi Double Cash"}
    plat = cards["American Express Platinum Card"]
    assert (plat["last4"], plat["annual_fee"], plat["credits"], plat["credits_tracked"], plat["perks"], plat["offers"]) == (
        "9001", 895, 1, 1, 1, 1)
    assert cards["Chase Sapphire Preferred"]["credits_tracked"] == 0
    got = ask(mem, "benefits", TODAY, card="my platinum")
    d = got["data"]
    assert d["card"] == "American Express Platinum Card" and d["credits"][0]["name"] == "Digital Entertainment Credit"
    assert (d["credits"][0]["left"], d["credits"][0]["ends"], d["credits"][0]["tracked"]) == (25, "2026-12-31", True)
    assert d["perks"][0]["what"] == "Entry to the issuer's airport lounges." and d["offers"][0]["merchant"] == "Nordstrom"
    assert d["sources"] == [AMEX] and d["card_app_seen"] and not got["notes"]
    assert ask(mem, "benefits", TODAY, card="0457")["data"]["card"] == "Chase Sapphire Preferred"   # by its last 4
    sapphire = ask(mem, "benefits", TODAY, card="sapphire")
    assert any("not tracked" in n or "aren't tracked" in n or "Credits not tracked" in n for n in sapphire["notes"])
    assert any("only known once the owner shares those screens" in n for n in sapphire["notes"])
    with pytest.raises(ToolError, match="Which card\\? The owner's cards: .*Citi Double Cash"):
        ask(mem, "benefits", TODAY, card="venture")
    unused = ask(mem, "unused", TODAY)
    assert [(u["card"], u["credit"], u["left"], u["days_left"]) for u in unused["data"]] == [
        ("American Express Platinum Card", "Digital Entertainment Credit", 25, 7)]
    assert unused["data"][0]["enrollment"] and unused["notes"] == ["1 published credit aren't tracked, so their use isn't known."]


def test_what_runs_out_soon_is_one_list_of_credits_offers_points_and_bonuses(mem):
    got = ask(mem, "expiring", TODAY, days=30)["data"]
    assert [(x["what"], x["days_left"]) for x in got] == [("credit", 7), ("offer", 7), ("points", 17), ("welcome bonus", 22)]
    assert got[1]["name"] == "Nordstrom: Spend $200 or more, earn $50 back" and got[1]["card"] == "American Express Platinum Card"
    assert got[2]["name"] == "12,000 Delta SkyMiles" and got[2]["worth"] == 120.0 and got[2]["ends"] == "2027-01-10"
    assert got[3]["card"].startswith("Chase Sapphire Preferred") and "75,000 points" in got[3]["name"]
    assert [x["what"] for x in ask(mem, "expiring", TODAY, days=10)["data"]] == ["credit", "offer"]


def test_the_best_card_points_and_whether_a_card_earns_its_fee(mem):
    best = ask(mem, "best_card", TODAY, spending="dinner at a restaurant")
    assert best["data"]["kind"] == "dining" and best["data"]["best"]["card"] == "Chase Sapphire Preferred"
    assert best["data"]["best"]["value"] == 3.0 and any("welcome bonus is open on Chase Sapphire Preferred" in n
                                                         for n in best["notes"])
    other = ask(mem, "best_card", TODAY, spending="a new sofa")["data"]
    assert other["kind"] == "other" and other["best"]["card"] == "Citi Double Cash" and other["best"]["value"] == 2.0
    points = ask(mem, "points", TODAY)
    amex = next(p for p in points["data"]["programs"] if "Membership Rewards" in p["name"])
    assert amex["earned_year"] == 3600 and points["data"]["cash_back"]["total"] == 48.0 and "estimate" in " ".join(points["notes"]).lower()
    port = ask(mem, "portfolio", TODAY)
    by = {c["card"]: c for c in port["data"]["cards"]}
    plat = by["American Express Platinum Card"]
    assert (plat["annual_fee"], plat["credits_a_year"], plat["rewards_earned_12_months"]) == (895, 300, 36.0)
    assert plat["net_after_fee"] == -859.0 and plat["verdict"] == "costs $859 more than it gave back"
    assert by["Citi Double Cash"]["verdict"] == "gives back more than its fee"
    assert port["data"]["cards"][0]["card"] == "American Express Platinum Card"      # the one that costs most, first
    assert port["data"]["total_fees"] == 990 and any("Perks with no dollar amount" in n for n in port["notes"])
    advice = ask(mem, "advice", TODAY)["data"]
    assert advice and all("text" in a for a in advice)


def test_offers_partners_and_cards_from_buddys_own_catalog(mem):
    offers = ask(mem, "offers", TODAY)
    assert [(o["merchant"], o["back"], o["days_left"]) for o in offers["data"]] == [("Nordstrom", 50, 7)]
    assert "last shared" in offers["notes"][0]
    partners = ask(mem, "partners", TODAY, program="amex points")["data"]
    assert list(partners["partners"]) == ["Amex Membership Rewards"] and "Delta SkyMiles" in partners["partners"][
        "Amex Membership Rewards"]
    back = ask(mem, "partners", TODAY, program="delta")["data"]["partners"]         # which card points reach Delta
    assert "Amex Membership Rewards" in back and all(v == ["Delta SkyMiles"] for v in back.values())
    VENTURE = "https://www.capitalone.com/credit-cards/venture-x/"
    cardbook._ready(mem)
    mem.db.execute(
        "INSERT INTO cb_cards (slug, issuer, name, url, domain, listed, details, status, read_at, listed_at) VALUES "
        "('capital-one-venture-x', 'Capital One, National Association', 'Venture X Rewards', ?, 'capitalone.com', ?, ?, "
        "'read', '2026-12-20T09:00:00+00:00', '2026-12-01')",
        (VENTURE, json.dumps({"annual_fee": 395, "apr_low": 19.99, "apr_high": 29.99}), json.dumps(bmod.clean_catalog({
            "card_name": "Venture X", "annual_fee": 395, "benefits": [
                {"name": "Travel credit", "amount": 300, "period": "annual", "source": VENTURE}], "perks": [],
            "earn_rates": [{"category": "all other purchases", "rate": 2, "unit": "miles", "reward": "miles", "source": VENTURE}]}))))
    got = ask(mem, "compare", TODAY, cards=["Venture X", "Sapphire Preferred", "Nonesuch Card"])
    assert [c["card"] for c in got["data"]] == ["Venture X Rewards", "Sapphire Preferred"]
    assert got["data"][0]["in_catalog"] == "read" and got["data"][0]["read_on"] == "2026-12-20"
    assert got["data"][1]["in_catalog"] == "the owner's own card" and got["data"][1]["annual_fee"] == 95
    assert got["notes"] == ['Nonesuch Card: not in Buddy\'s own catalog yet (say "add Nonesuch Card to my card catalog").']
    with pytest.raises(ToolError, match="two to five"):
        ask(mem, "compare", TODAY, cards=["Venture X"])
    cat = ask(mem, "catalog", TODAY, query="venture")["data"]
    assert cat["found"][0]["card"] == "Venture X Rewards" and cat["catalog"]["read"] == 1
    assert ask(mem, "catalog", TODAY, card="venture x")["data"]["credits"][0]["name"] == "Travel credit"
    st = ask(mem, "status", TODAY)["data"]
    assert (st["cards"], st["cards_with_benefits"], st["cards_app_seen"], st["bank_feed_through"]) == (3, 3, 1, "2026-12-07")
    assert st["catalog"]["cards"] == 1
