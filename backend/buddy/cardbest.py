"""Best cards for…: short lists from Buddy's own card catalog, each ranked by code on one plain rule.

Four groups, the way people ask: money savers (the longest 0% on a balance transfer or on purchases, flat cash back
with no annual fee, no foreign fee), rewards by kind of spending (on the owner's own spending where Buddy knows it),
travel perks (lounges, a Global Entry or TSA PreCheck credit, a checked bag, hotel status and free nights, trip
insurance), and protections and bonuses (cell phone, purchase protection, rental car cover, the biggest welcome
offers).

Every list is the issuers' published terms, read on the date shown: the catalog's facts for cards whose page Buddy
has read, and the federal survey's promotional rates for the 0% lists. Cards anyone in the US can apply for come
first; a members-only card (a credit union's, an association's) is only shown when few others fit, and says so.
Nothing here is advice, and Buddy never applies for a card. No model ranks anything.
"""
from __future__ import annotations

import json
import re
from datetime import date

from . import cardbook
from .card_optimizer import RESTRICTED, card_rates, earns_on, rate_value, spend_kind, spending_cap
from .memory import Memory
from .tools import ToolError, local_now

GROUPS = [
    ("Money savers", [("balance_transfer", "Longest 0% on a balance transfer"),
                      ("zero_purchases", "Longest 0% on purchases"),
                      ("flat_cash_back", "Flat cash back, no annual fee"),
                      ("no_foreign_fee", "No foreign fee, no annual fee")]),
    ("Rewards by spending", [("dining", "Eating out"), ("groceries", "Groceries"), ("gas", "Gas"), ("travel", "Travel"),
                             ("streaming", "Streaming"), ("online_shopping", "Online shopping")]),
    ("Travel perks", [("lounge", "Airport lounges"), ("global_entry", "Global Entry or TSA PreCheck credit"),
                      ("checked_bag", "Free checked bag"), ("hotel_status", "Hotel status and free nights"),
                      ("trip_insurance", "Trip insurance")]),
    ("Protections and bonuses", [("cell_phone", "Cell phone protection"),
                                 ("purchase_protection", "Purchase protection and extended warranty"),
                                 ("rental_car", "Rental car cover"), ("welcome", "Biggest welcome offers")]),
]
TITLES = {key: title for _, lists in GROUPS for key, title in lists}
SPENDING_LISTS = ("dining", "groceries", "gas", "travel", "streaming")
# For each perk list: what a perk or credit must say, and what rules it out (words that look alike but mean
# something else: a delayed bag isn't a free one, a fuel programme's "Gold status" isn't a hotel's).
PERKS = {
    "lounge": (r"lounge|priority pass|centurion|sky club|admirals club|united club", r""),
    "global_entry": (r"global entry|tsa pre|precheck", r""),
    "checked_bag": (r"(free|complimentary|first|two|2|waived).{0,25}checked bags?|checked bags? (free|at no|fee waiv)|free bags?\b",
                    r"delay|insurance|lost|reimburs"),
    "hotel_status": (r"(marriott|bonvoy|hilton|hyatt|ihg|wyndham|choice|best western|radisson|accor|sonesta|hotel)"
                     r".{0,60}(status|free night|night award|night certificate)|free night|anniversary night|night award|"
                     r"(silver|gold|platinum|diamond|titanium) elite|discoverist|explorist|globalist", r"fuel|gas|priceline"),
    "trip_insurance": (r"trip (cancel|delay|interrupt)|travel accident|baggage (delay|insurance)|lost (luggage|baggage)|"
                       r"travel (insurance|protection)|emergency (evacuation|assistance)", r""),
    "cell_phone": (r"(cell|mobile) ?phone (protection|insurance|coverage)|phone protection", r""),
    "purchase_protection": (r"purchase (protection|security|assurance)|extended warranty|warranty (protection|manager)|"
                            r"return protection", r""),
    "rental_car": (r"(auto|car|vehicle) rental.{0,25}(cover|insur|collision|loss|protect|damage|waiver)|"
                   r"rental (car|vehicle).{0,25}(cover|insur|collision|protect|damage|waiver)|rental collision|"
                   r"collision damage|\bcdw\b", r"discount|credits? on|% (back|off)"),
}
# a benefit that is only partly there: a few passes, a discount, a spending target, a membership tier
LIMITED = re.compile(r"(?i)voucher|one-time|day pass|\b(a|one|two|three|four|five|six|eight|ten|twelve|\d{1,2})\b"
                     r".{0,25}(?<!priority )(pass(es)?|visits?|certificates?)\b|discount|"
                     r"\$\d+ off|\d+% off|\btier\b|after \$|requires? \$|once you spend|when you spend")
RANKED = {
    "balance_transfer": "The most months at the promotional rate first, then the lowest transfer fee.",
    "zero_purchases": "The most months at the promotional rate first.",
    "flat_cash_back": "The highest cash back on everything, among cards with no annual fee.",
    "no_foreign_fee": "No foreign transaction fee and no annual fee, the highest everyday rate first.",
    "online_shopping": "The highest plain rate on online purchases first, then the lowest annual fee.",
    "welcome": "The biggest offer in dollars first (points at Buddy's cautious values), with what you must spend.",
}
# what someone might say, to the list it means (the first that matches)
SAID = [("balance_transfer", r"balance transfer|transfer (a |my )?balance|pay ?off|debt"),
        ("zero_purchases", r"0 ?% .{0,12}purchase|intro(ductory)? .{0,12}purchase|interest[- ]free purchase|big purchase|finance a"),
        ("no_foreign_fee", r"foreign|abroad|overseas|international"),
        ("trip_insurance", r"trip|travel (insurance|protection)|delay|cancel|baggage|luggage"),
        ("hotel_status", r"hotel status|elite|free night|status"),
        ("lounge", r"lounge|priority pass"), ("global_entry", r"global entry|tsa|pre ?check"),
        ("checked_bag", r"\bbags?\b"), ("cell_phone", r"phone"),
        ("purchase_protection", r"purchase protection|warranty|return protection"),
        ("rental_car", r"rental|car (insurance|cover)|collision"),
        ("welcome", r"welcome|sign[- ]?up|bonus|intro offer"),
        ("online_shopping", r"online|e-?commerce|amazon"), ("streaming", r"stream|netflix|spotify"),
        ("groceries", r"grocer|supermarket"), ("gas", r"\bgas\b|fuel"), ("dining", r"dining|restaurant|eat|food"),
        ("travel", r"travel|flight|airline|hotel|miles"), ("flat_cash_back", r"cash ?back|flat|everything|simple")]
NOTE = ("Published terms, read on the date shown; the issuer's own page wins, and approval is the issuer's decision. "
        "Buddy never applies for a card.")


def lists() -> list[dict]:
    return [{"group": group, "lists": [{"key": k, "title": t} for k, t in items]} for group, items in GROUPS]


def which(said: str) -> str:
    """The list a few words mean ("lounge access", "best for groceries"), or '' when none does."""
    low = " ".join(str(said or "").lower().replace("_", " ").split())
    if low.replace(" ", "_") in TITLES:
        return low.replace(" ", "_")
    return next((key for key, rx in SAID if re.search(rx, low)), "")


# --- the catalog's cards, ready to rank --------------------------------------------------------------------------
def _who(issuer: str, name: str, listed: dict) -> str:
    """'' for a card anyone in the US can apply for, else who it is for."""
    from .payoff import AFFINITY, MEMBERS_ONLY  # noqa: PLC0415
    if MEMBERS_ONLY.search(issuer) or AFFINITY.search(name):
        return "members only"
    if listed.get("offered") and "national" not in str(listed["offered"]).lower():
        return "offered in some states only"
    if not (cardbook.LARGE.search(issuer) or listed.get("top25")):
        return "a smaller bank: check you can apply where you live"
    return ""


def _cards(memory: Memory) -> list[dict]:
    from .benefits import Benefits  # noqa: PLC0415
    from .payoff import brand, card_label  # noqa: PLC0415
    cardbook._ready(memory)
    have: set[str] = set()
    try:
        for name in Benefits(memory).known_cards():
            have |= {r["slug"] for _, r in cardbook._find(memory, name, k=2, floor=1.0)}
    except Exception:  # noqa: BLE001 - no cards of their own yet
        pass
    out = []
    for row in memory.db.execute("SELECT * FROM cb_cards WHERE status = 'read'").fetchall():
        listed, d = json.loads(row["listed"] or "{}"), json.loads(row["details"] or "{}")
        if listed.get("secured") or re.search(r"(?i)\bsecured\b", row["name"]):
            continue
        fee = d.get("annual_fee") if d.get("annual_fee") is not None else listed.get("annual_fee")
        foreign = d.get("foreign_fee_pct") if d.get("foreign_fee_pct") is not None else listed.get("foreign_fee_pct")
        out.append({"slug": row["slug"], "name": row["name"], "issuer": row["issuer"], "bank": brand(row["issuer"]),
                    "card": card_label(row["issuer"], best_name(row["name"], d.get("card_name"))), "d": d, "fee": fee,
                    "foreign": foreign,
                    "who": _who(row["issuer"], row["name"], listed), "have": row["slug"] in have,
                    "read_on": (row["read_at"] or "")[:10], "url": row["url"],
                    "plain": not (cardbook.VARIANT.search(row["name"]) or cardbook.SEGMENT.search(row["name"])),
                    "facts": sum(len(d.get(x) or []) for x in ("benefits", "perks", "earn_rates"))})
    # the survey lists one card's versions apart ("Venture X Rewards", "Venture X Rewards (NPSL)"): one of them
    base = lambda c: (c["issuer"], re.sub(r"\(.*?\)", "", c["name"]).strip().lower())  # noqa: E731
    kept: dict[tuple, dict] = {}
    for c in sorted(out, key=lambda c: (not c["plain"], -c["facts"], len(c["name"]))):
        kept.setdefault(base(c), c)
    return list(kept.values())


def best_name(listed: str, issuers: str | None) -> str:
    """The name the issuer's own page gives the card ("U.S. Bank Shield Visa Card") when it is plainly the same card
    as the survey's shorthand ("USB Shield"): they share a word that isn't a generic one. Else the survey's name."""
    from .benefits import _key  # noqa: PLC0415
    generic = {"card", "credit", "visa", "mastercard", "the", "from", "american", "express", "world", "elite", "signature",
               "rewards", "by", "with", "and", "of", "cards", "platinum", "bank"}
    words = lambda x: {w for w in _key(x).split() if w not in generic and len(w) > 1}  # noqa: E731
    issuers = re.sub(r"[®™℠]", "", str(issuers or "")).strip()
    return issuers if issuers and words(listed) & words(issuers) else listed


def _item(c: dict, why: str, page: str = "", **more) -> dict:
    return {"card": c["card"], "issuer": c["bank"], "annual_fee": c["fee"], "why": why,
            "page": page or c["url"], "read_on": c["read_on"], "you_have": c["have"], "who": c["who"], **more}


def _top(rows: list[tuple], k: int) -> list[dict]:
    """rows: (rank key, card, item). Cards anyone can apply for first, one issuer's look-alikes once (the plainest
    name), then members-only ones if there's room."""
    rows.sort(key=lambda r: (bool(r[1]["who"]), r[0], not r[1]["plain"], len(r[1]["name"])))
    seen, out = set(), []
    for _rank, c, item in rows:
        twin = (c["bank"], item["why"], c["fee"])
        if twin in seen:
            continue
        seen.add(twin)
        out.append(item)
        if len(out) == k:
            break
    return out


def _fee_words(fee) -> str:
    return "no annual fee" if fee == 0 else (f"${fee:,.0f} annual fee" if fee else "annual fee not stated")


def _rate_words(e: dict) -> str:
    from .benefits import _rate_text  # noqa: PLC0415
    words = _rate_text(e)
    note = str(e.get("note") or "").strip()
    return f"{words} ({note})" if note else words


# --- the lists -----------------------------------------------------------------------------------------------
def _promotions(memory: Memory, kind: str, k: int, today: date) -> tuple[list[dict], str]:
    from . import debt, payoff  # noqa: PLC0415
    held = payoff._held(memory)
    from .benefits import _key  # noqa: PLC0415
    try:
        debt.ensure_offers(memory, today=today)                # loaded now when they aren't on file yet
    except Exception:  # noqa: BLE001
        pass
    rows, seen = [], set()
    for o in debt.offers(memory, kind, 400, today):
        if not payoff.open_to_all(memory, o) or (o.get("intro_apr") or 0) > 0.01:
            continue
        cat = payoff._in_catalog(memory, o)
        label = payoff.card_label(o["issuer"], best_name(o["product"], cat.get("name")))
        if label in seen:
            continue
        seen.add(label)
        what = "balance transfers" if kind == "balance_transfer" else "purchases"
        fee = ("" if kind != "balance_transfer" else
               (", no transfer fee" if o.get("fee_pct") == 0 else f", {o['fee_pct']:g}% transfer fee" if o.get("fee_pct") else ""))
        after = f"; then up to {o['apr_high']:g}%" if o.get("apr_high") else ""
        name = _key(str(o.get("product") or ""))
        rows.append(((not cat["read"], -int(o["intro_months"]), o.get("fee_pct") or 0, o.get("apr_high") or 99), {
            "card": label, "issuer": payoff.brand(o["issuer"]), "annual_fee": o.get("annual_fee"),
            "why": f"0% for {int(o['intro_months'])} months on {what}{fee}{after}",
            "months": int(o["intro_months"]), "page": cat.get("page") or o["url"],
            "read_on": cat.get("read_on") or o["as_of"], "the_issuers_page_said": cat.get("said", ""),
            "from": "your offer" if o["yours"] else f"the federal survey of card plans, {o['as_of']}",
            "you_have": any(h and (h in name or name in h) for h in held), "who": ""}))
    rows.sort(key=lambda r: r[0])
    note = "" if rows else ("The federal survey's promotional rates couldn't be loaded just now; Buddy tries again "
                            "within the hour.")
    return [item for _, item in rows[:k]], note


def _spend(memory: Memory, today: date) -> dict:
    from .cardapi import spending  # noqa: PLC0415
    try:
        return spending(memory, today).get("by_kind") or {}
    except Exception:  # noqa: BLE001
        return {}


def _by_spending(memory: Memory, kind: str, k: int, today: date) -> tuple[list[dict], str]:
    amount = _spend(memory, today).get(kind) or 0
    rows = []
    for c in _cards(memory):
        rates = card_rates(cardbook._with_values(memory, c["d"]))
        slot = rates.get(kind)
        if not slot or not (slot["value"] or slot.get("capped")):
            continue
        capped = slot.get("capped") if (slot.get("capped") or {}).get("value", 0) > slot["value"] else None
        if amount:
            rate = earns_on(rates, kind, amount) / amount * 100
        else:
            rate = capped["value"] if capped else slot["value"]
        if rate <= 1.0:
            continue
        label = (f"{capped['label']} up to ${capped['cap']:,.0f} a year" if capped else slot["label"])
        on_yours = round(amount * rate / 100, 2) if amount else None
        why = label + (f": about ${on_yours:,.0f} a year on your ${amount:,.0f}" if on_yours else "") + f"; {_fee_words(c['fee'])}"
        rows.append(((-round(rate, 2), c["fee"] or 0), c, _item(c, why, rate=round(rate, 2), on_your_spending=on_yours)))
    note = (f"Worked out on your own ${amount:,.0f} a year of {TITLES[kind].lower()}." if amount else
            "Your spending of this kind isn't known, so cards are in order of their rate.")
    return _top(rows, k), note + " " + cardbook.POINTS_NOTE.strip()


def _online(memory: Memory, k: int) -> list[dict]:
    rows = []
    for c in _cards(memory):
        best = None
        for e in cardbook._with_values(memory, c["d"]).get("earn_rates", []):
            text = f"{e.get('category', '')} {e.get('note', '')}"
            if not re.search(r"(?i)online", str(e.get("category") or "")):
                continue
            cap = spending_cap(text)
            if RESTRICTED.search(cap[1] if cap else text):
                continue
            if best is None or rate_value(e) > rate_value(best):
                best = e
        if best and rate_value(best) > 1.0:
            rows.append(((-rate_value(best), c["fee"] or 0), c,
                         _item(c, f"{_rate_words(best)}; {_fee_words(c['fee'])}", best.get("source") or "",
                               rate=round(rate_value(best), 2))))
    return _top(rows, k)


def _flat(memory: Memory, k: int, abroad: bool) -> list[dict]:
    rows = []
    for c in _cards(memory):
        if c["fee"] != 0 or (abroad and c["foreign"] != 0):
            continue
        base = None
        for e in cardbook._with_values(memory, c["d"]).get("earn_rates", []):
            text = f"{e.get('category', '')} {e.get('note', '')}"
            if spend_kind(str(e.get("category") or "")) != "other" or RESTRICTED.search(text):
                continue
            cash = str(e.get("unit") or "") == "percent" and cardbook.CASH.search(str(e.get("reward") or ""))
            if (abroad or cash) and (base is None or rate_value(e) > rate_value(base)):
                base = e
        if base is None and not abroad:
            continue
        value = rate_value(base) if base else 0.0
        why = (("No foreign transaction fee; " if abroad else "") +
               (f"{_rate_words(base)}" if base else "no rewards stated") + "; no annual fee")
        rows.append(((-value,), c, _item(c, why, (base or {}).get("source") or "", rate=round(value, 2))))
    return _top(rows, k)


def _with_perk(memory: Memory, key: str, k: int) -> list[dict]:
    """Cards that have the benefit in full first (the lowest annual fee first), then ones that have it in part: a few
    passes, a discount, or only after a spending target."""
    rx, no = re.compile("(?i)" + PERKS[key][0]), (re.compile("(?i)" + PERKS[key][1]) if PERKS[key][1] else None)
    rows = []
    for c in _cards(memory):
        hits = []
        for b in c["d"].get("benefits", []):
            words = f"{b.get('name', '')} {b.get('merchant', '')} {b.get('note', '')}"
            if rx.search(words) and not (no and no.search(words)):
                per = {"monthly": "a month", "quarterly": "a quarter", "semiannual": "every six months",
                       "annual": "a year", "once": "once"}.get(str(b.get("period")), "")
                hits.append((f"{b['name']}: ${b['amount']:,.0f} {per}".strip() + (f" ({b['note']})" if b.get("note") else ""),
                             b.get("source") or ""))
        for p in c["d"].get("perks", []):
            words = f"{p.get('name', '')} {p.get('what', '')}"
            if rx.search(words) and not (no and no.search(words)):
                hits.append((f"{p['name']}: {p['what']}" if p.get("what") else p["name"], p.get("source") or ""))
        if hits:
            hits.sort(key=lambda h: bool(LIMITED.search(h[0])))          # a full benefit before a partial one
            partly = bool(LIMITED.search(hits[0][0]))
            why = hits[0][0][:220] + (f" (+{len(hits) - 1} more)" if len(hits) > 1 else "") + f"; {_fee_words(c['fee'])}"
            rows.append(((partly, c["fee"] if c["fee"] is not None else 9999, -len(hits)), c,
                         _item(c, why, hits[0][1], in_part=partly)))
    return _top(rows, k)


def _welcome(memory: Memory, k: int) -> list[dict]:
    from .rewards import BY_KEY, Rewards, program_of  # noqa: PLC0415
    r, rows = Rewards(memory), []
    for c in _cards(memory):
        w = c["d"].get("welcome_offer") or {}
        if not (w.get("amount") and w.get("spend") and w.get("months")):
            continue  # "up to", a free night, or no spending target: can't be put in dollars
        if w.get("unit") == "dollars":
            value, about = float(w["amount"]), ""
        else:
            rates = c["d"].get("earn_rates", [])
            reward = next((str(e.get("reward") or "") for e in rates if str(e.get("unit") or "") != "percent"), "")
            key = program_of(reward)[0] if reward.strip() else ""
            cents, where = r.cents(key, reward) if key else (None, "")
            if where != "your own figure":
                brand_only = any(str(e.get("note") or "").strip().lower().startswith("only at") for e in rates)
                named = bool(set(re.findall(r"[a-z]{2,}", reward.lower().replace("'s", ""))) - cardbook.PLAIN_WORDS)
                if key in cardbook.CAUTIOUS_CENTS:
                    cents = cardbook.CAUTIOUS_CENTS[key]
                elif key in BY_KEY or not named:
                    cents = 1.0
                elif brand_only:
                    continue  # points only good at one store: not a dollar value
                else:
                    cents = cardbook.UNKNOWN_CENTS
            value = float(w["amount"]) * float(cents) / 100
            about = f" (about ${value:,.0f} at {cents:g}¢ each)"
        if value < 50 or value > 5000:
            continue
        why = (f"{w.get('reward') or ''}{about} after ${w['spend']:,.0f} in {int(w['months'])} months; "
               f"{_fee_words(c['fee'])}").strip()
        rows.append(((-round(value, 2), c["fee"] or 0), c, _item(c, why, w.get("source") or "", worth=round(value, 2),
                                                               spend=w["spend"], months=int(w["months"]))))
    return _top(rows, k)


def best_for(memory: Memory, what: str, k: int = 5, today: date | None = None) -> dict:
    """One list: {list, title, how_ranked, cards: [{card, issuer, annual_fee, why, page, read_on, you_have, who}],
    note}. `what`: a list's key or a few words ("lounge access")."""
    key = which(what)
    if not key:
        raise ToolError("Which list? " + "; ".join(f"{g}: " + ", ".join(t for _, t in items) for g, items in GROUPS) + ".")
    today = today or local_now().date()
    k = max(1, min(int(k or 5), 10))
    extra = ""
    if key in ("balance_transfer", "zero_purchases"):
        cards, extra = _promotions(memory, "balance_transfer" if key == "balance_transfer" else "purchase", k, today)
        how = RANKED[key]
    elif key in SPENDING_LISTS:
        cards, extra = _by_spending(memory, key, k, today)
        how = "The most earned on this kind of spending first (a capped rate counts up to its cap), then the lowest annual fee."
    elif key == "online_shopping":
        cards, how = _online(memory, k), RANKED[key]
    elif key in ("flat_cash_back", "no_foreign_fee"):
        cards, how = _flat(memory, k, key == "no_foreign_fee"), RANKED[key]
    elif key == "welcome":
        cards, how = _welcome(memory, k), RANKED[key]
    else:
        cards, how = _with_perk(memory, key, k), ("Cards that have this in full, the lowest annual fee first; then "
                                                  "ones that have it in part (a few passes, a discount, a spending target).")
    st = cardbook.status(memory)
    if not cards and not extra:
        extra = ("No card Buddy has read fits this yet." if st["read"] else
                 "Buddy's card catalog has no cards read yet: import the catalog file, or wait for the nightly reading.")
    if st["read"] < st["cards"]:
        extra = (extra + f" From the {st['read']} of {st['cards']} cards read so far.").strip()
    return {"list": key, "title": TITLES[key], "how_ranked": how, "cards": cards,
            "note": " ".join(x for x in (extra, NOTE) if x)}


def overview(memory: Memory, k: int = 1, today: date | None = None) -> dict:
    """The top card of every list, for a first look."""
    out = []
    for group, items in GROUPS:
        rows = []
        for key, title in items:
            got = best_for(memory, key, k, today)["cards"]
            if got:
                rows.append({"key": key, "title": title, "top": got[0]})
        out.append({"group": group, "lists": rows})
    return {"groups": out, "note": NOTE}
