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
    with pytest.raises(ToolError, match="Card intelligence answers: overview, cards, benefits, unused"):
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


def test_the_overview_is_every_card_at_once_with_suggestions_ranked_by_what_they_are_worth(mem):
    got = ask(mem, "overview", TODAY)
    t = got["data"]["totals"]
    assert (t["cards"], t["annual_fees"], t["credits_a_year"], t["credits_used_this_year"], t["credits_left_now"]) == (
        3, 990, 350, 0, 25)
    assert t["benefits"] == 5 and t["cash_back_a_year"] == 48.0 and t["rewards_earned_a_year"] == 84.0   # $36 points + $48
    assert t["points_held_value"] == 520.0 and (t["bonuses_open"], t["bonus_left_to_spend"]) == (1, 4000.0)
    assert t["missed_30_days"] == 6.0 and t["given_back_a_year"] == 84.0 and t["owed"] == 0 and t["interest_a_month"] == 0
    assert [a["what"] for a in got["data"]["attention"]] == ["credit", "offer", "points", "welcome bonus"]
    s = got["data"]["suggestions"]
    kinds = [x["kind"] for x in s]
    assert kinds[:2] == ["credits_ending", "bonus_short"]                             # what is urgent, first
    assert s[0]["title"] == "Use $25 of credits before they reset" and s[0]["worth"] == 25 and s[0]["see"] == "coming_up"
    assert "the first on Dec 31: Digital Entertainment Credit $25" in s[0]["text"]
    rest = [x for x in s if not x["urgent"]]
    assert [x["worth"] for x in rest if x["worth"]] == sorted((x["worth"] for x in rest if x["worth"]), reverse=True)
    fee = next(x for x in s if x["kind"] == "fee" and x["card"] == "American Express Platinum Card")
    assert fee["title"] == "American Express Platinum Card costs $859 more than it gave back" and fee["worth"] == 859.0
    assert "Its $895 fee against $0 of credits used and about $36 of rewards." in fee["text"]
    assert "ask the issuer about a lower-fee version" in fee["text"]
    enroll = next(x for x in s if x["kind"] == "enroll")
    assert enroll["title"] == "1 credit worth $300 a year needs enrolling first"
    assert "Digital Entertainment Credit (American Express Platinum Card)" in enroll["text"]
    switch = next(x for x in s if x["kind"] == "switch")
    assert switch["title"] == "Use Chase Sapphire Preferred for eating out" and switch["worth"] == 73.0
    assert "against 1% on American Express Platinum Card" in switch["text"] and switch["see"] == "missed"
    unused = next(x for x in s if x["kind"] == "credits_unused")
    assert unused["title"] == "$300 of this year's credits haven't been used"
    lapse = next(x for x in s if x["kind"] == "points_lapsing")
    assert lapse["title"] == "12,000 Delta SkyMiles lapse on Jan 10" and lapse["worth"] == 120.0
    assert all(x["title"] and x["text"] and x["see"] for x in s) and "interest" not in kinds
    p = got["data"]["points"]
    assert [(x["name"], x["known"], x["points"], x["value"]) for x in p["programs"]] == [
        ("Delta SkyMiles", True, 52000.0, 520.0), ("Amex Membership Rewards", False, 3600, 36.0)]
    assert got["data"]["bonuses"][0]["card"].startswith("Chase Sapphire Preferred")
    assert any("estimates" in n for n in got["notes"])


def test_perks_that_must_be_switched_on_are_named_once(mem):
    b = Benefits(mem)
    row = mem.db.execute("SELECT card_key, data FROM fin_card_catalog WHERE card_key LIKE '%platinum%'").fetchone()
    data = json.loads(row["data"])
    data["perks"] += [{"name": "Priority Pass Select", "what": "Lounge visits after you enroll with the issuer.", "source": AMEX},
                      {"name": "Hilton Honors Gold status", "what": "Enrollment required.", "source": AMEX}]
    mem.db.execute("UPDATE fin_card_catalog SET data = ? WHERE card_key = ?", (json.dumps(data), row["card_key"]))
    s = next(x for x in ask(mem, "overview", TODAY)["data"]["suggestions"] if x["kind"] == "perks_enroll")
    assert s["title"] == "2 perks you have to switch on once" and s["worth"] is None
    assert "Priority Pass Select (American Express Platinum Card); Hilton Honors Gold status" in s["text"]
    assert b.dashboard(TODAY)["cards"]


def test_new_cards_come_from_what_the_owner_pays_and_owes(mem):
    SAV, FEE = "https://www.capitalone.com/savor/", "https://www.lakesidecu.org/elite"
    rate = lambda cat, r, src: {"category": cat, "rate": r, "unit": "percent", "reward": "cash back", "source": src}  # noqa: E731
    cardbook._ready(mem)
    for issuer, name, url, fee, rates in (
            ("Capital One, National Association", "Savor Rewards", SAV, 0, [rate("dining", 4, SAV)]),
            ("Lakeside Credit Union", "Dining Elite", FEE, 20, [rate("dining", 6, FEE)])):
        mem.db.execute(
            "INSERT INTO cb_cards (slug, issuer, name, url, domain, listed, details, status, read_at, listed_at) VALUES "
            "(?, ?, ?, ?, ?, '{}', ?, 'read', '2026-12-20T09:00:00+00:00', '2026-12-01')",
            (cardbook._slug(issuer, name), issuer, name, url, cardbook.site_of(url),
             json.dumps(bmod.clean_catalog({"card_name": name, "annual_fee": fee, "earn_rates": rates},
                                           [cardbook.site_of(url)]))))
    got = ask(mem, "new_cards", TODAY)
    d = got["data"]
    assert d["because"] == [
        "You pay $990 a year in annual fees; your cards gave back about $84 in credits used and rewards earned.",
        "No interest is being paid on your cards, so rewards and fees are what a new card can improve."]
    # a card anyone can apply for comes before a members-only one (a credit union's), even when that adds more
    assert [(c["card"], c["kind"]) for c in d["cards"]] == [("Savor Rewards", "rewards"), ("Dining Elite", "rewards")]
    savor, elite = d["cards"]
    assert elite["extra_a_year"] > savor["extra_a_year"] and elite["annual_fee"] == 20 and savor["annual_fee"] == 0
    assert elite["why"].startswith("Earns about $") and "more than the best of your cards on eating out" in elite["why"]
    assert ". After its $20 annual fee, about $" in elite["why"] and elite["why"].endswith("a year better. Note: members only.")
    assert elite["who"] == "members only" and savor["who"] == ""
    assert savor["why"].endswith("on eating out, with no annual fee.") and savor["page"] == SAV
    assert savor["read_on"] == "2026-12-20"
    mem.db.execute("UPDATE cb_cards SET details = ? WHERE name = 'Savor Rewards'", (json.dumps(bmod.clean_catalog(
        {"card_name": "Savor", "annual_fee": 0, "earn_rates": [rate("dining", 3.2, SAV)]}, ["capitalone.com"])),))
    few = ask(mem, "new_cards", TODAY)                                 # $7 a year isn't worth a new account
    assert [c["card"] for c in few["data"]["cards"]] == ["Dining Elite"]
    mem.db.execute("UPDATE cb_cards SET details = ? WHERE name = 'Savor Rewards'", (json.dumps(bmod.clean_catalog(
        {"card_name": "Savor", "annual_fee": 0, "earn_rates": [rate("dining", 4, SAV)]}, ["capitalone.com"])),))
    assert d["catalog"] == {"cards": 2, "read": 2} and any("Buddy never applies" in n for n in got["notes"])
    top = next(x for x in ask(mem, "overview", TODAY)["data"]["suggestions"] if x["kind"] == "new_card")
    assert top["title"].startswith("A new card could add about $") and top["text"].startswith("Savor Rewards: ")

    from buddy import debt                                              # a card that carries interest: that comes first
    debt._ready(mem)
    card_id = mem.db.execute(
        "INSERT INTO fin_cards (key, name, issuer, last4, statement_date, statement_balance, minimum_due, credit_limit, "
        "apr, updated_at) VALUES ('citi|7001', 'Double Cash', 'Citi', '7001', '2026-12-20', 4000, 120, 10000, 24.99, "
        "'2026-12-20')").lastrowid
    debt.record_interest(mem, f"card:{card_id}", "2026-11", 80, "statement")
    debt.record_interest(mem, f"card:{card_id}", "2026-12", 82, "statement")
    for issuer, product in (("Discover Bank", "Discover it"), ("Capital One, National Association", "Union Plus Direct Mail")):
        mem.db.execute(
            "INSERT INTO fin_debt_offers (kind, issuer, product, intro_apr, intro_months, fee_pct, apr_low, apr_high, "
            "conditions, source, url, as_of, created_at) VALUES ('balance_transfer', ?, ?, 0, 18, 3, 18, 27, "
            "'Available: National', 'cfpb', 'https://www.discover.com/x', '2026-06-30', '2026-12-01')", (issuer, product))
    got = ask(mem, "new_cards", TODAY)
    assert any(line.startswith("You carry a balance on 1 card at about 24.99%: about $") for line in got["data"]["because"])
    first = got["data"]["cards"][0]
    assert first["kind"] == "transfer" and first["saves"] > 0 and first["why"].startswith(
        "Moving Double Cash's $4,000 from 24.99%: 0% for 18 months, a $120 transfer fee. Paying $")
    assert "clears it in time and saves about $" in first["why"]
    moves = [c["card"] for c in got["data"]["cards"] if c["kind"] == "transfer"]   # the payoff plan's picks:
    assert len(moves) == 1 and "Discover" in moves[0]                              # never a union or mail-only card
    over = ask(mem, "overview", TODAY)["data"]
    assert over["suggestions"][0]["kind"] in ("credits_ending", "interest", "bonus_short")
    interest = next(x for x in over["suggestions"] if x["kind"] == "interest")
    assert interest["urgent"] and "Paying it down beats any card's rewards." in interest["text"] and interest["see"] == "payoff"
    assert not any(x["kind"] == "new_card" for x in over["suggestions"]) and over["totals"]["owed"] == 4000


def test_which_card_to_use_comes_from_where_the_money_goes_and_the_card_used_there_now(mem):
    spend(mem, 900, "2026-12-01", 120, "0457", "food", "Cafe")        # some dining already on the right card
    spend(mem, 901, "2026-12-02", 500, "9001", "transfer", "PAYMENT THANK YOU")   # not a purchase
    got = ask(mem, "spending_plan", TODAY)
    kinds = {k["kind"]: k for k in got["data"]["kinds"]}
    assert list(kinds) == ["dining", "other"]                          # most money first
    dining = kinds["dining"]
    assert dining["label"] == "Dining" and dining["spend_a_year"] == round(3720 * 365 / 354, 2)
    assert dining["use"] == {"card": "Chase Sapphire Preferred", "last4": "0457", "worth_pct": 3.0, "rate": "3x"}
    assert dining["using"] == {"card": "American Express Platinum Card", "last4": "9001", "worth_pct": 1.0, "share": 97}
    assert not dining["already_best"] and dining["extra_a_year"] == round(3600 * 0.02 * 365 / 354, 2)
    other = kinds["other"]
    assert other["use"]["card"] == "Citi Double Cash" and other["use"]["rate"] == "2%" and other["already_best"]
    assert other["extra_a_year"] == 0 and got["data"]["extra_a_year"] == dining["extra_a_year"] and got["data"]["days"] == 354
    wallet = {w["card"]: w["use_for"] for w in got["data"]["wallet"]}
    assert wallet == {"Chase Sapphire Preferred": ["eating out"], "Citi Double Cash": ["everyday purchases"],
                      "American Express Platinum Card": []}
    assert any(n.startswith("American Express Platinum Card: not your best card for any kind of spending") for n in got["notes"])
    assert ask(mem, "overview", TODAY)["data"]["spending_plan"]["kinds"][0]["kind"] == "dining"
    empty = Memory(":memory:")
    assert ask(empty, "spending_plan", TODAY)["data"]["kinds"] == []
