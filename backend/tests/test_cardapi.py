"""CardAPI (cardapi.py): the owner's key, the whole catalog downloaded within the Free plan's budget (so CardAPI never
learns the owner's cards), 0% offers into the Debt & Interest engine, the owner's cards matched here and confirmed
once, the best new card for their real spending, and point values."""

import io
import json
import urllib.error
import urllib.parse
from datetime import date, timedelta

import pytest

from buddy import advisor, cardapi, card_optimizer, debt, finance, library
from buddy.memory import Memory
from buddy.money import Money
from buddy.tools import local_now

ENV = {"BUDDY_CARDAPI_KEY": "ck_test_123"}
AMEX = {"slug": "american-express", "name": "American Express", "country": "US", "logo_url": None}
CHASE = {"slug": "chase", "name": "Chase", "country": "US", "logo_url": None}
CITI = {"slug": "citi", "name": "Citi", "country": "US", "logo_url": None}


def rate(cats, mult, kind="points_per_dollar", base=False, **kw):
    return {"categories": cats, "rate_multiplier": mult, "rate_type": kind, "is_base_rate": base, "is_rotating": False,
            "cap_amount": None, "cap_period": None, "fallback_rate": None, **kw}


CARDS = [
    {"slug": "american-express-gold-card", "name": "American Express® Gold Card", "issuers": AMEX, "card_type": "personal",
     "annual_fee": 325, "reward_currency": "MR", "reward_currency_name": "Membership Rewards", "is_active": True,
     "product_url": "https://www.americanexpress.com/us/credit-cards/card/gold-card/",
     "affiliate_url": "https://aff.example/gold", "interest_rate_purchase": 21.24, "last_verified": "2026-11-20",
     "reward_rates": [rate(["dining"], 4), rate(["groceries"], 4, cap_amount=25000, cap_period="annual", fallback_rate=1),
                      rate(["airlines"], 3, booking_channel="direct", merchant=None), rate([], 1, base=True)],
     "statement_credits": [{"credit_name": "Dining credit", "credit_amount": 10, "credit_period": "monthly",
                            "eligible_merchants": "Grubhub, Cheesecake Factory", "enrollment_required": True}]},
    {"slug": "american-express-business-gold-card", "name": "American Express® Business Gold Card", "issuers": AMEX,
     "card_type": "business", "annual_fee": 375, "reward_currency": "MR", "is_active": True,
     "reward_rates": [rate([], 1, base=True)]},
    {"slug": "chase-freedom-unlimited", "name": "Chase Freedom Unlimited®", "issuers": CHASE, "card_type": "personal",
     "annual_fee": 0, "is_active": True, "interest_rate_purchase": 20.49, "interest_rate_balance_transfer": 20.49,
     "interest_rate_cash": 26.24, "intro_apr_purchase": 0, "intro_apr_purchase_months": 15,
     "intro_apr_balance_transfer": 0, "intro_apr_balance_transfer_months": 15, "balance_transfer_fee_percent": 5,
     "balance_transfer_fee_min": 5, "balance_transfer_fee_intro_percent": 3, "balance_transfer_fee_intro_months": 2,
     "product_url": "https://creditcards.chase.com/cash-back-credit-cards/freedom/unlimited", "last_verified": "2026-11-18",
     "reward_rates": [rate([], 1.5, "percent_cashback", base=True), rate(["dining"], 3, "percent_cashback"),
                      rate(["drugstores"], 3, "percent_cashback"),
                      rate(["travel"], 5, "percent_cashback", booking_channel="issuer_portal")]},
    {"slug": "citi-double-cash-card", "name": "Citi Double Cash® Card", "issuers": CITI, "card_type": "personal",
     "annual_fee": 0, "is_active": True, "interest_rate_purchase": 18.24, "intro_apr_balance_transfer": 0,
     "intro_apr_balance_transfer_months": 18, "balance_transfer_fee_percent": 5, "balance_transfer_fee_min": 5,
     "balance_transfer_fee_intro_percent": 3, "product_url": "https://www.citi.com/credit-cards/citi-double-cash-credit-card",
     "last_verified": "2026-11-10", "reward_rates": [rate([], 2, "percent_cashback", base=True)]},
    {"slug": "citi-custom-cash-card", "name": "Citi Custom Cash® Card", "issuers": CITI, "card_type": "personal",
     "annual_fee": 0, "is_active": True, "reward_rates": [rate([], 1, "percent_cashback", base=True),
                                                         rate(["dining"], 5, "percent_cashback", choice_group="top")]},
    {"slug": "some-secured-card", "name": "Some Secured Card", "issuers": CITI, "card_type": "secured", "annual_fee": 0,
     "is_active": True, "intro_apr_balance_transfer": 0, "intro_apr_balance_transfer_months": 6,
     "interest_rate_purchase": 28.0, "reward_rates": [rate([], 1, "percent_cashback", base=True)]},
]


class Fake:
    """CardAPI: the list without rates (details come one card at a time), point values, and a quota."""

    def __init__(self, quota_after=None):
        self.calls, self.quota_after = [], quota_after

    def __call__(self, url, data=None, headers=None):
        assert headers["Authorization"] == "Bearer ck_test_123" and url.startswith("https://api.cardapi.dev/v1/")
        self.calls.append(url)
        if self.quota_after is not None and len(self.calls) > self.quota_after:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {"Retry-After": "40000"},
                                         io.BytesIO(b'{"error": {"code": "rate_limited"}}'))
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.path == "/v1/cards":
            off, lim = int(q["offset"]), int(q["limit"])
            rows = [{k: v for k, v in c.items() if k not in ("reward_rates", "statement_credits")}
                    for c in CARDS[off:off + lim]]
            return json.dumps({"data": rows, "total": len(CARDS), "limit": lim, "offset": off}).encode()
        if u.path.startswith("/v1/cards/"):
            slug = urllib.parse.unquote(u.path.rsplit("/", 1)[1])
            hit = next((c for c in CARDS if c["slug"] == slug), None)
            if hit is None:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b"{}"))
            return json.dumps({"data": hit}).encode()
        if u.path == "/v1/reward-valuations":
            return json.dumps({"data": [{"currency_code": "MR", "currency_name": "Membership Rewards",
                                         "cpp_recommended": 2.0, "cpp_cash": 0.6}]}).encode()
        raise AssertionError(url)


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setenv("BUDDY_CARDAPI", "on")     # off by default (Buddy's own catalog): these are for when it's on


@pytest.fixture
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "LIB_DIR", tmp_path / "library")
    monkeypatch.setattr(cardapi, "PAGE", 2)
    monkeypatch.setattr(cardapi, "configured", lambda env=None: True)
    monkeypatch.setenv("BUDDY_CARDAPI_KEY", "ck_test_123")
    return Memory(":memory:")


def loaded(mem, fake=None, limit=40):
    fake = fake or Fake()
    cardapi.refresh(mem, ENV, fake, local_now().date(), limit)
    return fake


def owner_cards(mem):
    fin = finance.Finance(mem)
    gold = fin.card(name="Gold Card", issuer="American Express", last4="1004", source="told")
    fu = fin.card(name="Freedom Unlimited", issuer="Chase", last4="4242", source="told")
    return gold, fu


def test_the_whole_catalog_is_downloaded_within_the_budget_and_never_keeps_an_affiliate_link(mem):
    fake = loaded(mem)
    paths = [urllib.parse.urlparse(u).path for u in fake.calls]
    assert paths.count("/v1/cards") == 3 and paths.count("/v1/reward-valuations") == 1  # 6 cards, 2 a page
    assert sum(p.startswith("/v1/cards/") for p in paths) == 6
    st = cardapi.status(mem)
    assert st["cards"] == 6 and st["with_details"] == 6 and st["point_values"] == 1
    assert "affiliate_url" not in mem.db.execute("SELECT data FROM cardapi_cards WHERE slug = "
                                                 "'american-express-gold-card'").fetchone()["data"]
    again = Fake()
    cardapi.refresh(mem, ENV, again, local_now().date() + timedelta(days=1), 40)
    assert again.calls == []  # nothing due: the list weekly, details every 14 days, values monthly


def test_the_free_plan_budget_spreads_the_work_and_a_used_up_quota_stops_for_the_day(mem):
    day = local_now().date()
    fake = Fake()
    cardapi.refresh(mem, ENV, fake, day, 3)
    assert len(fake.calls) == 3 and cardapi.status(mem)["cards"] == 6  # the list first
    cardapi.refresh(mem, ENV, fake, day, 3)
    assert len(fake.calls) == 3  # today's budget is spent
    cardapi.refresh(mem, ENV, fake, day + timedelta(days=1), 3)
    assert len(fake.calls) == 6 and cardapi.status(mem)["with_details"] == 2  # two details, one call for values
    quota = Fake(quota_after=1)
    cardapi.refresh(mem, ENV, quota, day + timedelta(days=2), 40)
    assert len(quota.calls) == 2 and "quota is used up" in cardapi.status(mem)["status"]


def test_without_a_key_nothing_is_called(mem, monkeypatch):
    monkeypatch.setattr(cardapi, "configured", lambda env=None: False)
    fake = Fake()
    assert "not set up" in cardapi.refresh(mem, {}, fake)["status"] and fake.calls == []


def test_zero_percent_offers_go_to_the_debt_engine_never_secured_cards(mem):
    loaded(mem)
    bt = {o["product"]: o for o in debt.offers(mem, "balance_transfer", 50)}
    assert set(bt) == {"Chase Freedom Unlimited®", "Citi Double Cash® Card"}  # the secured card is left out
    fu = bt["Chase Freedom Unlimited®"]
    assert fu["source"] == "cardapi" and fu["intro_months"] == 15 and fu["fee_pct"] == 3 and fu["apr_high"] == 20.49
    assert fu["url"].startswith("https://creditcards.chase.com") and "may be higher" in fu["conditions"]
    assert [o["product"] for o in debt.offers(mem, "purchase")] == ["Chase Freedom Unlimited®"]
    loaded(mem, Fake(), 40)
    assert len(debt.offers(mem, "balance_transfer", 50)) == 2  # replaced, never doubled


def test_the_owners_cards_are_matched_here_and_confirmed_once(mem):
    gold, fu = owner_cards(mem)
    advisor.Advisor(mem).set_reward("Freedom Unlimited", "dining", 5)  # the owner's own word
    loaded(mem)
    ms = {m["card"]: m for m in cardapi.matches(mem)}
    assert ms["Gold Card"]["slug"] == "american-express-gold-card" and ms["Gold Card"]["status"] == "proposed"
    assert any(o["slug"] == "american-express-business-gold-card" for o in ms["Gold Card"]["others"])
    assert ms["Freedom Unlimited"]["slug"] == "chase-freedom-unlimited"
    cardapi.decide(mem, gold["id"], "yes")
    cardapi.decide(mem, fu["id"], "yes")
    saved = json.loads(mem.db.execute("SELECT data FROM fin_card_catalog WHERE card_key = ?",
                                      (finance_key("Gold Card"),)).fetchone()["data"])
    dining = next(r for r in saved["earn_rates"] if r["category"] == "dining")
    assert dining["cents"] == 2.0 and card_optimizer.rate_value(dining) == 8.0  # 4x at 2 cents a point
    assert next(r for r in saved["earn_rates"] if r["category"] == "groceries")["note"].startswith("up to $25,000")
    credit = saved["benefits"][0]
    assert credit["name"] == "Dining credit" and credit["period"] == "monthly" and credit["enrollment"]
    assert credit["statement_words"] == ["grubhub", "cheesecake", "factory"]
    rewards = {r["card"]: r["rates"] for r in advisor.Advisor(mem).rewards()}
    assert rewards["Gold Card"]["dining"] == 4 and rewards["Freedom Unlimited"]["dining"] == 5  # the owner's 5 stays
    assert "travel" not in rewards["Freedom Unlimited"]  # portal-only: not a plain rate
    debt.record_aprs(mem, fu["id"], [], "plaid")
    Money(mem).add_transaction(30.0, "USD", "INTEREST CHARGE", "other", ago(5), "4242", "t:i")
    finance.Finance(mem).card(name="Freedom Unlimited", issuer="Chase", last4="4242", statement_balance=2000,
                              statement_date=ago(6), source="told")
    acc = next(a for a in debt.accounts(mem) if a["name"] == "Freedom Unlimited")
    assert acc["published"]["purchase_apr"] == 20.49 and not acc["apr_known"]  # the card's rate is never theirs
    assert "published purchase rate is 20.49%; yours may differ" in debt.overview(mem)["need"][0]
    cardapi.decide(mem, gold["id"], "no")
    assert cardapi.published(mem, gold["id"]) is None


def finance_key(name):
    from buddy import benefits
    return benefits._key(name)


def ago(days):
    return (local_now().date() - timedelta(days=days)).isoformat()


def spend_a_year(mem):
    m = Money(mem)
    for i in range(12):
        d = ago(364 - i * 30)
        m.add_transaction(500, "USD", "Whole Foods", "groceries", d, "4242", f"g{i}")
        m.add_transaction(250, "USD", "Restaurant", "food", d, "4242", f"d{i}")
        m.add_transaction(5000 / 12, "USD", "Target", "shopping", d, "4242", f"s{i}")


def test_the_best_new_card_for_real_spending_over_the_owners_own_cards(mem):
    gold, fu = owner_cards(mem)
    loaded(mem)
    cardapi.decide(mem, fu["id"], "yes")
    cardapi.decide(mem, gold["id"], "no")  # not theirs: the Gold card is a candidate
    spend_a_year(mem)
    got = cardapi.best_new(mem)
    names = [c["card"] for c in got["cards"]]
    assert names[:2] == ["American Express® Gold Card", "Citi Double Cash® Card"]
    g = got["cards"][0]
    assert 225 <= g["extra_a_year"] <= 255 and g["annual_fee"] == 325 and g["points_valued_at_cents"] == 2.0
    assert g["where_it_wins"][0] == "groceries" and g["page"].startswith("https://www.americanexpress.com")
    assert "chase-freedom-unlimited" not in [c["slug"] for c in got["cards"]]  # already theirs
    mem.db.execute("UPDATE cardapi_matches SET status = 'proposed' WHERE card_id = ?", (fu["id"],))
    assert "chase-freedom-unlimited" not in [c["slug"] for c in cardapi.best_new(mem)["cards"]]  # likely theirs too
    assert all("aff" not in c["page"] for c in got["cards"])
    ops = debt.opportunities(mem)["opportunities"]
    assert any(o["key"] == "newcard:american-express-gold-card" for o in ops)
    finance.Finance(mem).card(name="Freedom Unlimited", issuer="Chase", last4="4242", statement_balance=3000,
                              statement_date=ago(4), apr=24.0, source="told")
    Money(mem).add_transaction(60.0, "USD", "INTEREST CHARGE", "other", ago(3), "4242", "t:int")
    assert cardapi.best_new(mem)["note"].startswith("You're paying interest")
    assert not any(o["key"].startswith("newcard:") for o in debt.opportunities(mem)["opportunities"])  # debt first


def test_the_tool(mem):
    loaded(mem)
    info = json.loads(cardapi.run_tool(mem, {"action": "card", "what": "double cash"}))
    assert info["name"] == "Citi Double Cash® Card" and info["earn_rates"][0]["rate"] == 2
    assert "never applies" in info["note"]
    st = json.loads(cardapi.run_tool(mem, {"action": "status"}))
    assert st["cards"] == 6 and st["offers_for_debt"] == 3
    with pytest.raises(Exception):
        cardapi.run_tool(mem, {"action": "card", "what": "nonexistent platinum unicorn"})


def test_a_removed_cards_match_is_deleted(mem):
    gold, _ = owner_cards(mem)
    loaded(mem)
    cardapi.decide(mem, gold["id"], "yes")
    finance.Finance(mem).forget("1004")
    debt.purge(mem)
    assert mem.db.execute("SELECT COUNT(*) FROM cardapi_matches WHERE card_id = ?", (gold["id"],)).fetchone()[0] == 0
