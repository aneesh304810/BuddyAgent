"""CardAPI (cardapi.dev): the owner's own key to a catalog of US credit cards (published rates, fees, intro offers,
earn rates, statement credits, point values). OFF unless the owner turns it on (BUDDY_CARDAPI=on, with the key):
Buddy keeps its own catalog, collected from public sources (cardbook.py), and while CardAPI is off nothing here is
called and nothing it saved earlier is used (matches, point values, published rates, 0% offers). When on, it is
used four ways, with every match and every number worked out here:

  0% offers      cards with an intro balance-transfer or purchase rate become offers in the Debt & Interest engine
                 (debt.py, source "cardapi"), beside the CFPB survey and the owner's own offers
  your cards     each of the owner's cards is matched to the catalog on this server; once the owner confirms a match,
                 its published earn rates, annual fee and credits fill the card optimizer and the money advisor, and
                 its published rates (purchase range, cash advance, penalty) are shown beside the owner's own. A
                 published rate is never taken as the owner's own rate: that stays the statement's or the bank's
  best new card  catalog cards ranked by what they'd add a year on the owner's real spending (by kind, last 12
                 months) over the best of their own cards, minus the annual fee; shown only to the owner, with the
                 issuer's own page (never an affiliate link). While a card carries interest, that comes first
  point values   CardAPI's recommended cents per point for each reward currency, instead of a flat 1 cent

Privacy: the whole catalog is downloaded (a page of cards at a time, then each card's details), so CardAPI never
learns which cards the owner has, what they spend or what they owe: it sees catalog requests with the owner's key.

Budget (the Free plan: 100 calls a day, 3,000 a month): at most DAILY_CALLS a day, the list once a week, each card's
details every DETAIL_DAYS days, point values once a month. A used-up quota (HTTP 429) stops for the day.
"""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.parse
from datetime import date, datetime, timedelta, timezone

from .memory import Memory
from .tools import ToolError, local_now

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS cardapi_cards (
    slug TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    issuer TEXT NOT NULL DEFAULT '',
    issuer_slug TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '',
    data TEXT NOT NULL,                 -- the card as CardAPI returned it (no affiliate link kept)
    listed_at TEXT NOT NULL,            -- last seen in the list
    detail_at TEXT                      -- last full details
);
CREATE TABLE IF NOT EXISTS cardapi_matches (
    card_id INTEGER PRIMARY KEY,        -- fin_cards.id
    slug TEXT NOT NULL,
    score REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'proposed', -- proposed | confirmed | rejected
    others TEXT NOT NULL DEFAULT '[]',  -- other close catalog cards, to pick from
    decided_at TEXT
);
"""
STATE_KEY = "cardapi:state"
VALUES_KEY = "cardapi:valuations"
DAILY_CALLS = 60            # of the Free plan's 100 a day, leaving room
LIST_DAYS = 7
DETAIL_DAYS = 14
VALUES_DAYS = 30
PAGE = 100
DROP = ("affiliate_url", "referral_bonus_url", "referral_bonus_amount", "churning_notes")
NAME_NOISE = {"card", "credit", "the", "from", "visa", "mastercard", "signature", "world", "infinite", "rewards",
              "card®", "®", "™", "american", "express", "amex", "chase", "citi", "capital", "one", "bank", "of",
              "america", "discover", "wells", "fargo", "us", "u.s.", "barclays", "synchrony", "®card"}
MATCH_AT = 0.6              # share of the owner's card-name words found in the catalog name
NOT_ADVICE = ("From CardAPI's catalog of published terms (issuers change them; the issuer's own page wins). Approval, "
              "limits and rates are the issuer's decision. Buddy never applies for a card.")


def _ready(memory: Memory) -> None:
    memory.db.executescript(SCHEMA)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def switched_on(env=None) -> bool:
    """The owner turned CardAPI on. Off by default: Buddy's own catalog (cardbook.py) is used instead."""
    return str((env or os.environ).get("BUDDY_CARDAPI", "")).strip().lower() in ("on", "1", "yes", "true")


def configured(env=None) -> bool:
    from . import gateway  # noqa: PLC0415
    return switched_on(env) and bool(gateway._secret(env, "BUDDY_CARDAPI_KEY"))


def retire(memory: Memory) -> int:
    """While CardAPI is off: the 0% offers it put in the debt engine are taken out (they'd go stale unrefreshed).
    The downloaded catalog and the matches stay, unused, so turning it back on picks up where it was."""
    if switched_on():
        return 0
    try:
        n = memory.db.execute("DELETE FROM fin_debt_offers WHERE source = 'cardapi'").rowcount
        memory.db.commit()
        return n
    except Exception:  # noqa: BLE001 - no debt table yet
        return 0


def country() -> str:
    c = (os.getenv("BUDDY_CARDAPI_COUNTRY") or "US").upper()[:2]
    return c if c in ("US", "CA") else "US"


def _state(memory: Memory) -> dict:
    try:
        return json.loads(memory.get(STATE_KEY) or "{}")
    except ValueError:
        return {}


def _save_state(memory: Memory, state: dict) -> None:
    memory.set(STATE_KEY, json.dumps(state))


class Budget:
    """Calls left today; a used-up quota stops the round."""

    def __init__(self, memory: Memory, today: date, limit: int = DAILY_CALLS):
        self.memory, self.state = memory, _state(memory)
        if self.state.get("day") != today.isoformat():
            self.state.update(day=today.isoformat(), used=0, stopped="")
        self.limit = limit

    def left(self) -> int:
        return 0 if self.state.get("stopped") else max(0, self.limit - int(self.state.get("used") or 0))

    def spend(self) -> None:
        self.state["used"] = int(self.state.get("used") or 0) + 1

    def stop(self, why: str) -> None:
        self.state["stopped"] = why
        self.state["status"] = why

    def save(self) -> None:
        _save_state(self.memory, self.state)


def _get(memory: Memory, budget: Budget, path: str, env=None, fetch=None):
    from . import gateway  # noqa: PLC0415
    if budget.left() <= 0:
        return None
    budget.spend()
    try:
        return gateway.call(memory, "cardapi", path, env=env, fetch=fetch, purpose="card catalog")
    except gateway.ConnectError as e:
        if e.status == 429:
            budget.stop("CardAPI's daily or monthly quota is used up: Buddy tries again tomorrow")
        elif e.status in (401, 403):
            budget.stop("CardAPI refused the key: check it (sudo bash /opt/buddy/deploy/set.sh BUDDY_CARDAPI_KEY)")
        elif e.status == 404:
            return {}
        else:
            budget.stop(f"CardAPI didn't answer ({e.status or 'no connection'}): Buddy tries again tomorrow")
        return None


def _keep(memory: Memory, card: dict, detail: bool) -> None:
    card = {k: v for k, v in card.items() if k not in DROP}
    issuer = card.get("issuers") or {}
    old = memory.db.execute("SELECT data, detail_at FROM cardapi_cards WHERE slug = ?", (card["slug"],)).fetchone()
    if old and not detail:  # a list row: keep the details already fetched
        merged = {**json.loads(old["data"]), **{k: v for k, v in card.items() if v is not None}}
        card, detail_at = merged, old["detail_at"]
    else:
        detail_at = _now() if detail or "reward_rates" in card else (old["detail_at"] if old else None)
    memory.db.execute(
        "INSERT OR REPLACE INTO cardapi_cards (slug, name, issuer, issuer_slug, country, data, listed_at, detail_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (card["slug"], str(card.get("name") or card["slug"])[:120], str(issuer.get("name") or "")[:60],
         str(issuer.get("slug") or "")[:40], str(issuer.get("country") or "")[:2], json.dumps(card), _now(), detail_at))


def refresh(memory: Memory, env=None, fetch=None, today: date | None = None, limit: int = DAILY_CALLS) -> dict:
    """One day's round within the budget: the list (weekly), details (oldest first, the owner's matched cards
    first), point values (monthly); then offers, matches and the owner's confirmed cards are rebuilt from the
    catalog on this server."""
    _ready(memory)
    today = today or local_now().date()
    state = _state(memory)
    if not configured(env):
        state["status"] = "not set up: sudo bash /opt/buddy/deploy/set.sh BUDDY_CARDAPI_KEY"
        _save_state(memory, state)
        return state
    budget = Budget(memory, today, limit)
    st = budget.state
    db = memory.db
    # 1. the list, a page a call, once a week
    if not st.get("listed") or st["listed"] < (today - timedelta(days=LIST_DAYS)).isoformat():
        offset = int(st.get("offset") or 0)
        if offset == 0:
            st["pass_started"] = _now()
        while budget.left() > 0:
            q = urllib.parse.urlencode({"country": country(), "limit": PAGE, "offset": offset})
            got = _get(memory, budget, f"/v1/cards?{q}", env, fetch)
            if got is None:
                break
            rows = got.get("data") or []
            for c in rows:
                if isinstance(c, dict) and c.get("slug"):
                    _keep(memory, c, detail=False)
            db.commit()
            offset += len(rows)
            if not rows or offset >= int(got.get("total") or 0):
                st["listed"], st["offset"] = today.isoformat(), 0
                if st.get("pass_started"):  # cards gone from the catalog
                    db.execute("DELETE FROM cardapi_cards WHERE listed_at < ?", (st["pass_started"],))
                    db.commit()
                break
            st["offset"] = offset
    # 2. details, oldest first, the owner's matched cards first
    stale = (datetime.now(timezone.utc) - timedelta(days=DETAIL_DAYS)).isoformat()
    todo = [r["slug"] for r in db.execute(
        "SELECT c.slug FROM cardapi_cards c LEFT JOIN cardapi_matches m ON m.slug = c.slug AND m.status != 'rejected' "
        "WHERE c.detail_at IS NULL OR c.detail_at < ? ORDER BY m.slug IS NULL, c.detail_at IS NOT NULL, c.detail_at",
        (stale,))]
    for slug in todo:
        if budget.left() <= 1:  # one kept for the point values
            break
        got = _get(memory, budget, f"/v1/cards/{urllib.parse.quote(slug)}", env, fetch)
        if got is None:
            break
        if got == {}:  # not in the catalog any more
            db.execute("DELETE FROM cardapi_cards WHERE slug = ?", (slug,))
            db.commit()
            continue
        card = got.get("data") if isinstance(got, dict) else None
        if isinstance(card, dict) and card.get("slug"):
            _keep(memory, card, detail=True)
            db.commit()
    # 3. point values, monthly
    vals = values(memory)
    if (not vals.get("at") or vals["at"] < (today - timedelta(days=VALUES_DAYS)).isoformat()) and budget.left() > 0:
        got = _get(memory, budget, "/v1/reward-valuations", env, fetch)
        if got is not None:
            rows = got.get("data") or []
            memory.set(VALUES_KEY, json.dumps({"at": today.isoformat(), "by": {
                str(v.get("currency_code") or ""): {"name": v.get("currency_name"), "cents": v.get("cpp_recommended"),
                                                    "cash": v.get("cpp_cash")}
                for v in rows if isinstance(v, dict) and v.get("currency_code") and v.get("cpp_recommended")}}))
    if not budget.state.get("stopped"):
        n = db.execute("SELECT COUNT(*), SUM(detail_at IS NOT NULL) FROM cardapi_cards").fetchone()
        budget.state["status"] = f"{n[0]} cards in the catalog, {n[1] or 0} with full details"
    budget.save()
    offers_to_debt(memory)
    propose_matches(memory)
    for r in db.execute("SELECT card_id FROM cardapi_matches WHERE status = 'confirmed'").fetchall():
        apply_match(memory, r["card_id"])
    return budget.state


def _card(memory: Memory, slug: str) -> dict | None:
    r = memory.db.execute("SELECT data FROM cardapi_cards WHERE slug = ?", (slug,)).fetchone()
    return json.loads(r["data"]) if r else None


def _personal(c: dict) -> bool:
    return c.get("is_active", True) and not c.get("is_discontinued") and \
        (c.get("card_type") or "personal") in ("personal", "student")


def _page(c: dict) -> str:
    for k in ("product_url", "source_url", "tc_url"):
        u = str(c.get(k) or "")
        if u.startswith("https://"):
            return u
    return ""


# --- 1. 0% offers for the Debt & Interest engine -------------------------------------------------------------------
def offers_to_debt(memory: Memory) -> int:
    """Every catalog card with an intro balance-transfer or purchase rate, as offers (source cardapi), replacing
    the last set. The rate after is the catalog's published one; issuers set it by credit, so it may be higher."""
    from . import debt  # noqa: PLC0415
    _ready(memory)
    debt._ready(memory)
    db = memory.db
    db.execute("DELETE FROM fin_debt_offers WHERE source = 'cardapi'")
    n = 0
    for r in db.execute("SELECT data FROM cardapi_cards").fetchall():
        c = json.loads(r["data"])
        if not _personal(c) or c.get("card_type") == "secured":
            continue
        issuer = (c.get("issuers") or {}).get("name") or ""
        as_of = str(c.get("last_verified") or c.get("updated_at") or "")[:10]
        note = "The rate after is the catalog's published rate; the issuer sets yours by credit, so it may be higher."
        if (c.get("annual_fee_waived_first_year")):
            note += " The annual fee is waived the first year."
        common = (issuer[:60], str(c.get("name") or "")[:80], c.get("annual_fee_year2") if c.get("annual_fee_year2")
                  is not None else c.get("annual_fee"), "cardapi", _page(c)[:300], as_of, _now())
        months = c.get("intro_apr_balance_transfer_months")
        after = c.get("interest_rate_balance_transfer") or c.get("interest_rate_purchase")
        if months and months > 0 and after:
            fee = c.get("balance_transfer_fee_intro_percent") if c.get("balance_transfer_fee_intro_percent") is not None \
                else c.get("balance_transfer_fee_percent")
            db.execute("INSERT INTO fin_debt_offers (kind, issuer, product, intro_apr, intro_months, fee_pct, fee_min, "
                       "apr_low, apr_high, annual_fee, conditions, source, url, as_of, created_at) VALUES "
                       "('balance_transfer', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (common[0], common[1], c.get("intro_apr_balance_transfer") or 0, int(months), fee,
                        c.get("balance_transfer_fee_min"), after, after, common[2], note, *common[3:]))
            n += 1
        months = c.get("intro_apr_purchase_months")
        after = c.get("interest_rate_purchase")
        if months and months > 0 and after:
            db.execute("INSERT INTO fin_debt_offers (kind, issuer, product, intro_apr, intro_months, apr_low, apr_high, "
                       "annual_fee, conditions, source, url, as_of, created_at) VALUES "
                       "('purchase', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (common[0], common[1], c.get("intro_apr_purchase") or 0, int(months), after, after, common[2],
                        note, *common[3:]))
            n += 1
    db.commit()
    return n


# --- 2. the owner's cards: matched here, confirmed once --------------------------------------------------------------
def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", str(text or "").lower().replace("®", " ").replace("™", " "))
            if w not in NAME_NOISE and len(w) > 1}


def candidates(memory: Memory, name: str, issuer: str = "", k: int = 3) -> list[dict]:
    """Catalog cards whose name holds the owner's card name's words (issuer must agree when both are known)."""
    from .debt import same_bank  # noqa: PLC0415
    _ready(memory)
    want = _words(name)
    if not want:
        return []
    out = []
    for r in memory.db.execute("SELECT slug, name, issuer FROM cardapi_cards").fetchall():
        if issuer and r["issuer"] and not same_bank(issuer, r["issuer"]) and not same_bank(name, r["issuer"]):
            continue
        have = _words(r["name"])
        if not have:
            continue
        score = len(want & have) / len(want) - 0.05 * len(have - want)  # extra words ("Preferred" vs "Reserve") cost
        if score >= MATCH_AT - 0.1:
            out.append({"slug": r["slug"], "name": r["name"], "issuer": r["issuer"], "score": round(score, 3)})
    return sorted(out, key=lambda x: -x["score"])[:k]


def propose_matches(memory: Memory) -> int:
    """A proposed match for each of the owner's cards that has none yet (never one they rejected)."""
    from .finance import Finance  # noqa: PLC0415
    _ready(memory)
    n = 0
    for c in Finance(memory).cards():
        if memory.db.execute("SELECT 1 FROM cardapi_matches WHERE card_id = ?", (c["id"],)).fetchone():
            continue
        found = candidates(memory, c["name"], c["issuer"])
        if found and found[0]["score"] >= MATCH_AT:
            memory.db.execute("INSERT INTO cardapi_matches (card_id, slug, score, others) VALUES (?, ?, ?, ?)",
                              (c["id"], found[0]["slug"], found[0]["score"], json.dumps(found[1:])))
            n += 1
    memory.db.commit()
    return n


def matches(memory: Memory) -> list[dict]:
    from .finance import Finance  # noqa: PLC0415
    if not switched_on():
        return []
    _ready(memory)
    cards = {c["id"]: c for c in Finance(memory).cards()}
    out = []
    for m in memory.db.execute("SELECT * FROM cardapi_matches ORDER BY status, card_id").fetchall():
        c, cat = cards.get(m["card_id"]), _card(memory, m["slug"])
        if not c or not cat:
            continue
        out.append({"card_id": m["card_id"], "card": c["name"], "last4": c["last4"], "slug": m["slug"],
                    "catalog_name": cat.get("name"), "issuer": (cat.get("issuers") or {}).get("name"),
                    "status": m["status"], "score": m["score"], "others": json.loads(m["others"] or "[]"),
                    "page": _page(cat)})
    return out


def decide(memory: Memory, card_id: int, answer: str, slug: str = "") -> dict:
    """The owner's word on a match: yes (or another catalog card's slug), or no."""
    _ready(memory)
    row = memory.db.execute("SELECT * FROM cardapi_matches WHERE card_id = ?", (card_id,)).fetchone()
    if slug and not _card(memory, slug):
        raise ToolError("That card isn't in the catalog.")
    if row is None and not slug:
        raise ToolError("No match proposed for that card yet.")
    if answer not in ("yes", "no"):
        raise ToolError("yes or no?")
    status = "confirmed" if answer == "yes" else "rejected"
    memory.db.execute("INSERT OR REPLACE INTO cardapi_matches (card_id, slug, score, status, others, decided_at) "
                      "VALUES (?, ?, ?, ?, ?, ?)",
                      (card_id, slug or row["slug"], 1.0 if slug else row["score"], status,
                       row["others"] if row else "[]", _now()))
    memory.db.commit()
    if status == "confirmed":
        apply_match(memory, card_id)
    return {"card_id": card_id, "status": status, "slug": slug or row["slug"]}


def cents_for(memory: Memory, card: dict) -> float | None:
    """Cents a point is worth for this card's reward currency (CardAPI's recommended value); None for cash back."""
    code = str(card.get("reward_currency") or "")
    if not code:
        return None
    hit = values(memory).get("by", {}).get(code)
    return float(hit["cents"]) if hit and hit.get("cents") else None


def values(memory: Memory) -> dict:
    if not switched_on():
        return {}
    try:
        return json.loads(memory.get(VALUES_KEY) or "{}")
    except ValueError:
        return {}


def earn_rates(c: dict, cents: float | None = None) -> list[dict]:
    """The catalog card's earn rates in the shape the card optimizer reads (benefits.py's earn_rates): category
    words, rate, unit, reward, a note that marks limits (portal, one merchant, caps, rotating, a choice)."""
    out = []
    for r in c.get("reward_rates") or []:
        cats = [str(x).replace("-", " ") for x in (r.get("categories") or []) if x]
        label = "everything else" if r.get("is_base_rate") or cats == ["other"] or not cats else " and ".join(cats)
        notes = []
        if r.get("merchant"):
            notes.append(f"only at {r['merchant']}")
        if r.get("booking_channel") == "issuer_portal":
            notes.append("booked through the issuer's portal")
        if r.get("cap_amount"):
            notes.append(f"up to ${r['cap_amount']:,.0f} {r.get('cap_period') or ''} spend (caps)".strip())
        if r.get("is_rotating"):
            notes.append("rotating quarterly categories")
        if r.get("choice_group"):
            notes.append("a category you choose (selected)")
        percent = r.get("rate_type") == "percent_cashback"
        out.append({"category": label[:80], "rate": float(r.get("rate_multiplier") or 0),
                    "unit": "percent" if percent else "points",
                    "reward": "cash back" if percent else (c.get("reward_currency_name") or "points")[:40],
                    "note": "; ".join(notes)[:120], "source": _page(c) or "https://cardapi.dev",
                    **({"cents": cents} if cents and not percent else {})})
    return [r for r in out if r["rate"] > 0][:20]


def _perks(old: list[dict], cat: dict) -> list[dict]:
    """The card's perks: what is already saved (the issuer's site, the owner's card app), plus the catalog's own
    when the plan carries them (card_perks and benefits are left out of the free plan's answers). None is cut."""
    out, seen = list(old), {str(p.get("name") or "").lower() for p in old}
    for p in (cat.get("card_perks") or []) + (cat.get("benefits") or []):
        if not isinstance(p, dict):
            continue
        name = str(p.get("perk_name") or p.get("benefit_name") or p.get("name") or "")[:100]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        what = " ".join(str(p.get("description") or p.get("perk_description") or p.get("notes") or "").split())[:240]
        out.append({"name": name, "source": _page(cat) or "https://cardapi.dev", **({"what": what} if what else {})})
    return out[:80]


def apply_match(memory: Memory, card_id: int) -> bool:
    """A confirmed match fills the card optimizer's lookup (earn rates with point values, annual fee, credits) and
    the money advisor's reward rates (never over rates the owner set themselves)."""
    from . import advisor, benefits  # noqa: PLC0415
    from .finance import Finance  # noqa: PLC0415
    m = memory.db.execute("SELECT * FROM cardapi_matches WHERE card_id = ? AND status = 'confirmed'",
                          (card_id,)).fetchone()
    card = next((c for c in Finance(memory).cards() if c["id"] == card_id), None)
    cat = _card(memory, m["slug"]) if m else None
    if not (m and card and cat):
        return False
    cents = cents_for(memory, cat)
    rates = earn_rates(cat, cents)
    benefits.Benefits(memory)  # its tables
    advisor.Advisor(memory)  # and fin_rewards
    key = benefits._key(card["name"])
    old = memory.db.execute("SELECT data FROM fin_card_catalog WHERE card_key = ?", (key,)).fetchone()
    old = json.loads(old["data"]) if old else {}
    credits = [{"name": str(s.get("credit_name"))[:80], "amount": round(float(s.get("credit_amount") or 0), 2),
                "period": {"month": "monthly", "monthly": "monthly", "quarter": "quarterly", "quarterly": "quarterly",
                           "semiannual": "semiannual", "semi-annual": "semiannual", "year": "annual", "annual": "annual",
                           "yearly": "annual", "once": "once"}.get(str(s.get("credit_period") or "").lower(), ""),
                "resets": "calendar", "merchant": str(s.get("eligible_merchants") or "")[:60].lower(),
                "enrollment": bool(s.get("enrollment_required")), "note": str(s.get("notes") or "")[:160], "kind": "",
                "statement_words": [w for w in re.findall(r"[a-z]{3,}", str(s.get("eligible_merchants") or "").lower())
                                    if w not in ("and", "the", "credit", "card")][:3],
                "source": _page(cat) or "https://cardapi.dev"}
               for s in cat.get("statement_credits") or [] if s.get("credit_name") and s.get("credit_amount")]
    credits = [x for x in credits if x["period"]]
    data = {**old, "version": benefits.CATALOG_VERSION, "card_name": cat.get("name") or card["name"],
            "annual_fee": cat.get("annual_fee_year2") if cat.get("annual_fee_year2") is not None else cat.get("annual_fee"),
            "earn_rates": rates or old.get("earn_rates", []),
            "benefits": credits or old.get("benefits", []),
            "perks": _perks(old.get("perks") or [], cat),
            "as_of_note": f"CardAPI catalog, verified {str(cat.get('last_verified') or '')[:10]}", "from": "cardapi"}
    memory.db.execute("INSERT OR REPLACE INTO fin_card_catalog (card_key, card_name, data, sources, checked_at) "
                      "VALUES (?, ?, ?, ?, ?)", (key, data["card_name"], json.dumps(data),
                                                 json.dumps(sorted({r["source"] for r in rates}) or ["https://cardapi.dev"]),
                                                 _now()))
    memory.db.commit()
    # the money advisor's reward rates: plain (unrestricted) rates by its categories, never over the owner's own
    adv_map = {"dining": "dining", "groceries": "groceries", "travel": "travel", "airlines": "flights",
               "flights": "flights", "hotels": "hotels", "transit": "transit", "gas": "gas", "streaming": "streaming",
               "drugstores": "drugstores", "online": "online", "entertainment": "entertainment"}
    for r in cat.get("reward_rates") or []:
        if r.get("merchant") or r.get("booking_channel") == "issuer_portal" or r.get("is_rotating") or \
                r.get("choice_group"):
            continue
        cats = ["other"] if r.get("is_base_rate") else [adv_map.get(str(x).split("-")[0], "") for x in r.get("categories") or []]
        for category in [x for x in cats if x in advisor.REWARD_CATEGORIES]:
            mine = memory.db.execute("SELECT confirmed, note FROM fin_rewards WHERE card_id = ? AND category = ?",
                                     (card_id, category)).fetchone()
            if mine and mine["confirmed"] and not str(mine["note"] or "").startswith("CardAPI"):
                continue  # the owner's own word
            memory.db.execute("INSERT OR REPLACE INTO fin_rewards (card_id, category, rate, note, confirmed) "
                              "VALUES (?, ?, ?, ?, 1)", (card_id, category, float(r.get("rate_multiplier") or 0),
                                                         f"CardAPI, {cat.get('name')}"[:120]))
    memory.db.commit()
    return True


def published(memory: Memory, card_id: int) -> dict | None:
    """A confirmed card's published rates and fees (the catalog's, not the owner's account): shown beside them."""
    if not switched_on():
        return None
    _ready(memory)
    m = memory.db.execute("SELECT slug FROM cardapi_matches WHERE card_id = ? AND status = 'confirmed'",
                          (card_id,)).fetchone()
    c = _card(memory, m["slug"]) if m else None
    if not c:
        return None
    return {"card": c.get("name"), "purchase_apr": c.get("interest_rate_purchase"),
            "cash_advance_apr": c.get("interest_rate_cash"), "balance_transfer_apr": c.get("interest_rate_balance_transfer"),
            "penalty_apr": c.get("penalty_apr"), "annual_fee": c.get("annual_fee"),
            "foreign_transaction_fee": c.get("foreign_transaction_fee"), "late_fee": c.get("late_payment_fee"),
            "verified": str(c.get("last_verified") or "")[:10], "page": _page(c)}


# --- 3. the best new card for the owner's real spending --------------------------------------------------------------
KINDS = ("groceries", "gas", "dining", "travel", "transit", "streaming", "drugstores", "other")
NOT_SPENDING = ("housing", "loans", "cash", "fees", "income", "transfer", "transfers")
CAP_TIMES = {"monthly": 12, "quarterly": 4, "annual": 1, "yearly": 1}


def spending(memory: Memory, today: date | None = None) -> dict:
    """A year's spending by kind (the last 12 months, scaled up when there's less history). Code only."""
    from .card_optimizer import transaction_kind  # noqa: PLC0415
    today = today or local_now().date()
    since = (today - timedelta(days=365)).isoformat()
    try:
        rows = [dict(r) for r in memory.db.execute(
            "SELECT day, amount, merchant, category, detail FROM transactions WHERE day >= ? AND amount > 0 AND "
            "currency = 'USD'", (since,))]
    except Exception:  # noqa: BLE001
        return {"by_kind": {}, "days": 0}
    rows = [t for t in rows if (t.get("category") or "") not in NOT_SPENDING and
            not re.search(r"(?i)payment thank you|autopay|interest charge|transfer", str(t.get("merchant") or ""))]
    if not rows:
        return {"by_kind": {}, "days": 0}
    first = min(date.fromisoformat(t["day"][:10]) for t in rows)
    days = max(30, (today - first).days + 1)
    by: dict[str, float] = {}
    for t in rows:
        k = transaction_kind(t)
        by[k] = by.get(k, 0.0) + float(t["amount"])
    scale = 365 / min(days, 365)
    return {"by_kind": {k: round(v * scale, 2) for k, v in by.items()}, "days": min(days, 365)}


def _kind_of(r: dict) -> str | None:
    from .card_optimizer import spend_kind  # noqa: PLC0415
    if r.get("is_base_rate"):
        return "other"
    if r.get("merchant") or r.get("booking_channel") == "issuer_portal" or r.get("is_rotating") or r.get("choice_group"):
        return None  # limited: not counted on general spending
    return spend_kind(" ".join(str(x).replace("-", " ") for x in r.get("categories") or []))


def yearly_value(c: dict, spend: dict, cents: float | None) -> dict:
    """What a card would earn a year on this spending (cash-equivalent), by kind, with caps."""
    per_kind: dict[str, dict] = {}
    base = 0.0
    for r in c.get("reward_rates") or []:
        kind = _kind_of(r)
        if kind is None:
            continue
        factor = 1 if r.get("rate_type") == "percent_cashback" else (cents or 1.0)  # points: cents each
        pct = float(r.get("rate_multiplier") or 0) * factor
        if kind == "other":
            base = max(base, pct)
        slot = per_kind.get(kind)
        if slot is None or pct > slot["pct"]:
            fallback = r.get("fallback_rate")
            per_kind[kind] = {"pct": pct, "cap": r.get("cap_amount"), "cap_times": CAP_TIMES.get(str(r.get("cap_period")), 1),
                              "fallback": None if fallback is None else float(fallback) * factor}
    out, total = {}, 0.0
    for kind, amount in spend.items():
        slot = per_kind.get(kind) or {"pct": base, "cap": None, "cap_times": 1, "fallback": None}
        pct = slot["pct"]
        if slot["cap"]:
            capped = float(slot["cap"]) * slot["cap_times"]
            after = slot["fallback"] if slot["fallback"] is not None else base
            earned = min(amount, capped) * pct / 100 + max(0.0, amount - capped) * after / 100
        else:
            earned = amount * pct / 100
        out[kind] = round(earned, 2)
        total += earned
    return {"by_kind": out, "total": round(total, 2), "rates": {k: round(v["pct"], 2) for k, v in per_kind.items()},
            "base": round(base, 2)}


def best_new(memory: Memory, today: date | None = None, k: int = 5) -> dict:
    """Catalog cards ranked by what they'd add a year over the best of the owner's own cards, on their real
    spending, minus the annual fee. Never a card they have; the issuer's own page, never an affiliate link."""
    from .card_optimizer import rate_value, spend_kind  # noqa: PLC0415
    if not switched_on():  # Buddy's own catalog
        from . import cardbook  # noqa: PLC0415
        return cardbook.best_new(memory, today, k)
    _ready(memory)
    today = today or local_now().date()
    spend = spending(memory, today)
    if not spend["by_kind"]:
        return {"cards": [], "note": "Not enough of your spending is known yet (link a card or share statements)."}
    have = {r["slug"] for r in memory.db.execute("SELECT slug FROM cardapi_matches WHERE status != 'rejected'")}
    own: dict[str, float] = {}
    for r in memory.db.execute("SELECT data FROM fin_card_catalog").fetchall():  # the owner's cards' earn rates
        for e in json.loads(r["data"]).get("earn_rates") or []:
            kind = spend_kind(str(e.get("category") or ""))
            if kind and not re.search(r"(?i)portal|only at|caps|rotating|selected", str(e.get("note") or "")):
                own[kind] = max(own.get(kind, 0.0), rate_value(e))
    own_known = bool(own)
    out = []
    for r in memory.db.execute("SELECT data FROM cardapi_cards WHERE detail_at IS NOT NULL").fetchall():
        c = json.loads(r["data"])
        if not _personal(c) or c.get("card_type") == "secured" or c["slug"] in have or not c.get("reward_rates"):
            continue
        cents = cents_for(memory, c)
        v = yearly_value(c, spend["by_kind"], cents)
        extra = 0.0
        for kind, amount in spend["by_kind"].items():
            new_pct = (v["rates"].get(kind) if kind in v["rates"] else v["base"])
            gain = new_pct - (own.get(kind) or own.get("other") or 0.0)
            if gain > 0:
                extra += amount * gain / 100
        fee = c.get("annual_fee_year2") if c.get("annual_fee_year2") is not None else (c.get("annual_fee") or 0)
        net = round(extra - float(fee or 0), 2)
        if net <= 0:
            continue
        out.append({"slug": c["slug"], "card": c.get("name"), "issuer": (c.get("issuers") or {}).get("name"),
                    "extra_a_year": net, "earns_a_year": v["total"], "annual_fee": fee,
                    "first_year_fee_waived": bool(c.get("annual_fee_waived_first_year")),
                    "where_it_wins": sorted([kd for kd in spend["by_kind"] if (v["rates"].get(kd, v["base"]) -
                                                                               (own.get(kd) or own.get("other") or 0)) > 0],
                                            key=lambda kd: -spend["by_kind"][kd])[:3],
                    "welcome_offer": c.get("signup_bonus"), "welcome_offer_value": c.get("signup_bonus_cash_value"),
                    "min_spend": c.get("signup_min_spend"), "min_spend_months": c.get("signup_min_spend_months"),
                    "credit_score_min": c.get("credit_score_min"), "foreign_fee": c.get("foreign_transaction_fee"),
                    "points_valued_at_cents": cents, "page": _page(c),
                    "verified": str(c.get("last_verified") or "")[:10]})
    out.sort(key=lambda x: -x["extra_a_year"])
    note = NOT_ADVICE + (" Compared with the best of your own cards for each kind of spending." if own_known else
                         " Your own cards' earn rates aren't known yet (confirm their catalog matches), so this is what "
                         "each card would earn, not what it adds.")
    try:
        from .debt import carried  # noqa: PLC0415
        if carried(memory, today)[0]:
            note = ("You're paying interest on a card: that costs more than any card's rewards earn, so pay it down "
                    "(or move it to a 0% card) first. ") + note
    except Exception:  # noqa: BLE001
        pass
    return {"cards": out[:k], "spending_a_year": spend["by_kind"], "from_days": spend["days"], "note": note}


def status(memory: Memory) -> dict:
    _ready(memory)
    st = _state(memory)
    n = memory.db.execute("SELECT COUNT(*), SUM(detail_at IS NOT NULL) FROM cardapi_cards").fetchone()
    offers = memory.db.execute("SELECT COUNT(*) FROM fin_debt_offers WHERE source = 'cardapi'").fetchone()[0] \
        if memory.db.execute("SELECT 1 FROM sqlite_master WHERE name = 'fin_debt_offers'").fetchone() else 0
    return {"set_up": configured(), "switched_on": switched_on(),
            "status": (st.get("status") or "not run yet") if switched_on() else "switched off (Buddy's own catalog is used)",
            "cards": n[0], "with_details": n[1] or 0,
            "calls_today": st.get("used", 0) if st.get("day") == local_now().date().isoformat() else 0,
            "daily_budget": DAILY_CALLS, "list_refreshed": st.get("listed", ""), "offers_for_debt": offers,
            "point_values": len(values(memory).get("by", {})), "matches": matches(memory)}


def card_info(memory: Memory, what: str) -> dict:
    """A catalog card's published terms, from the copy on this server (no call)."""
    _ready(memory)
    c = _card(memory, what)
    if c is None:
        found = candidates(memory, what, "", 1)
        c = _card(memory, found[0]["slug"]) if found else None
    if c is None:
        raise ToolError(f"No card in the catalog matches \"{what}\".")
    keep = ("name", "slug", "network", "card_type", "annual_fee", "annual_fee_waived_first_year", "annual_fee_year2",
            "interest_rate_purchase", "interest_rate_cash", "interest_rate_balance_transfer", "penalty_apr",
            "intro_apr_purchase", "intro_apr_purchase_months", "intro_apr_balance_transfer",
            "intro_apr_balance_transfer_months", "balance_transfer_fee_percent", "balance_transfer_fee_min",
            "foreign_transaction_fee", "late_payment_fee", "signup_bonus", "signup_bonus_cash_value", "signup_min_spend",
            "signup_min_spend_months", "reward_currency_name", "credit_score_min", "last_verified")
    out = {k: c.get(k) for k in keep if c.get(k) is not None}
    out["issuer"] = (c.get("issuers") or {}).get("name")
    out["earn_rates"] = earn_rates(c, cents_for(memory, c))
    out["statement_credits"] = [{"name": s.get("credit_name"), "amount": s.get("credit_amount"),
                                 "period": s.get("credit_period")} for s in c.get("statement_credits") or []]
    out["page"] = _page(c)
    out["note"] = NOT_ADVICE
    return out


TOOL = {
    "name": "card_catalog",
    "description": "The owner's CardAPI catalog of US credit cards (published rates, fees, intro offers, earn rates, "
    "credits, point values), kept on Buddy's server and matched there, so CardAPI never learns the owner's cards. "
    "status: how much is loaded and the owner's card matches. matches: each of the owner's cards and the catalog card "
    "it seems to be. confirm (card_id, slug optional for another candidate) or reject (card_id): the owner's word; "
    "a confirmed match fills that card's earn rates, credits and published fees. card (what: name or slug): a "
    "catalog card's published terms. best_new: catalog cards ranked by what they'd add a year on the owner's real "
    "spending over their own cards, minus the annual fee (say it's a comparison of published terms, approval is the "
    "issuer's; interest on a carried balance comes first). refresh: today's round now (within the daily budget). "
    "Published rates are the card's, never the owner's own APR. Never an affiliate link; Buddy never applies.",
    "input_schema": {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["status", "matches", "confirm", "reject", "card", "best_new", "refresh"]},
        "card_id": {"type": "integer"}, "slug": {"type": "string"}, "what": {"type": "string"}},
        "required": ["action"], "additionalProperties": False},
}


def run_tool(memory: Memory, args: dict) -> str:
    a = args.get("action")
    dump = lambda x: json.dumps(x, ensure_ascii=False, default=str)  # noqa: E731
    if a == "status":
        return dump(status(memory))
    if a == "matches":
        return dump({"matches": matches(memory)})
    if a in ("confirm", "reject"):
        got = decide(memory, int(args.get("card_id") or 0), "yes" if a == "confirm" else "no", str(args.get("slug") or ""))
        return dump(got)
    if a == "card":
        return dump(card_info(memory, str(args.get("what") or args.get("slug") or "")))
    if a == "best_new":
        return dump(best_new(memory))
    if a == "refresh":
        return dump(refresh(memory))
    raise ToolError("Unknown action.")
