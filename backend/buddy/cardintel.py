"""Card intelligence: one read-only service for everything Buddy knows about the owner's cards.

Buddy's agents (the chat brain, agents the owner builds, the pages) ask this one service instead of five tools.
It makes no outside call and changes nothing: every answer is put together from what other modules already
keep on this server, by code, with where each part came from and how old it is.

  request      what it answers                                                        from
  cards        the owner's cards: fee, credits tracked, perks, when last read          benefits.py
  benefits     one card: credits (used, left, ends), perks, earn rates, offers         benefits.py, cardapp.py
  unused       tracked credits with money left this period, soonest end first         benefits.py
  expiring     what runs out within N days: credits, offers, points, welcome bonuses   + cardapp.py, rewards.py
  best_card    the best of the owner's cards for a kind of spending                    card_optimizer.py
  points       points and cash back per program (estimates) and their value            rewards.py
  portfolio    each card's fee against the credits used and rewards earned this year   all of the above
  compare      two or more cards side by side, from Buddy's own catalog                cardbook.py, benefits.py
  offers       offers added to the owner's cards that are still running                cardapp.py
  partners     which card points move to which airline programs (no rates)             awards.py
  catalog      a card in Buddy's own catalog of US cards, or a search of it            cardbook.py
  advice       what Buddy would do next, worked out from the owner's own numbers       rewards.py
  status       how complete and how fresh all of this is                               all of the above

Every answer is {"request", "as_of", "data", "notes"}: "notes" says what is an estimate and what couldn't be
known. Nothing here is advice to buy or apply; Buddy never enrolls, transfers, redeems, books or buys.
"""

import json
import logging
import re
from datetime import date

from .memory import Memory
from .tools import ToolError, local_now

log = logging.getLogger(__name__)

REQUESTS = ("cards", "benefits", "unused", "expiring", "best_card", "points", "portfolio", "compare", "offers",
            "partners", "catalog", "advice", "status")
KINDS = {"groceries": r"grocer|supermarket|whole foods|trader joe|costco|kroger",
         "gas": r"\bgas\b|fuel|shell|exxon|chevron|ev charging",
         "dining": r"dining|restaurant|eating out|eat out|food|coffee|cafe|bar|doordash|takeout",
         "travel": r"travel|flight|airfare|airline|hotel|airbnb|rental car|cruise",
         "transit": r"transit|uber|lyft|rideshare|ride|parking|toll|train|subway|taxi",
         "streaming": r"streaming|netflix|spotify|hulu|disney",
         "drugstores": r"drugstore|pharmac|cvs|walgreens"}
ESTIMATE = ("Points are estimates from each card's published earn rates and the owner's purchases: the bank feed "
            "carries no points balance, and redemptions aren't seen.")


def _kind(text: str) -> str:
    low = str(text or "").lower()
    return next((k for k, rx in KINDS.items() if k == low or re.search(rx, low)), "other")


def _dashboard(memory: Memory, today: date) -> dict:
    from .benefits import Benefits  # noqa: PLC0415
    return Benefits(memory).dashboard(today)


def _card(dash: dict, said: str) -> dict:
    from .benefits import _key  # noqa: PLC0415
    want = [w for w in _key(said).split() if w not in ("my", "the", "card", "credit")]
    digits = re.search(r"\b(\d{4})\b", said or "")
    hits = [c for c in dash["cards"] if (digits and c["last4"] == digits.group(1)) or
            (want and all(any(k.startswith(w[:4]) for k in _key(c["card"]).split()) for w in want))]
    if len(hits) != 1:
        names = ", ".join(c["card"] + (f" ••{c['last4']}" if c["last4"] else "") for c in dash["cards"]) or "none yet"
        raise ToolError(f"Which card? The owner's cards: {names}.")
    return hits[0]


def _cards(memory: Memory, today: date, **_) -> tuple[list, list]:
    dash = _dashboard(memory, today)
    out = [{"card": c["card"], "last4": c["last4"], "connected": c["connected"], "annual_fee": c["annual_fee"],
            "credits": len(c["credits"]), "credits_tracked": sum(1 for x in c["credits"] if x["tracked"]),
            "perks": len(c["perk_details"]), "offers": len(c["offers"]), "needs_name": c["needs_name"],
            "issuer_page_read": c["looked_up"] or c["checked"], "card_app_seen": c["app_seen"]} for c in dash["cards"]]
    notes = [q for q in dash.get("questions") or []]
    notes += [f"{c['card']}: no benefits saved yet (its issuer's page hasn't been read)." for c in out
              if not c["credits"] and not c["perks"] and not c["needs_name"]]
    return out, notes


def _benefits(memory: Memory, today: date, card: str = "", **_) -> tuple[dict, list]:
    c = _card(_dashboard(memory, today), card)
    credits = [{k: x.get(k) for k in ("name", "amount", "period", "tracked", "used", "left", "ends", "days_left",
                                      "used_this_year", "enrollment", "note", "source")} for x in c["credits"]]
    notes = ["Credits not tracked show no usage: track them to follow what is used."] \
        if any(not x["tracked"] for x in c["credits"]) else []
    if not c["app_seen"]:
        notes.append("Usage comes from statement credits in the bank feed; what the card's own app shows (used so "
                     "far, 'Not unlocked', offers) is only known once the owner shares those screens.")
    return {"card": c["card"], "last4": c["last4"], "annual_fee": c["annual_fee"], "credits": credits,
            "perks": c["perk_details"], "earn_rates": c["earn_rates"], "offers": c["offers"],
            "sources": c["sources"], "issuer_page_read": c["looked_up"] or c["checked"],
            "card_app_seen": c["app_seen"]}, notes


def _unused(memory: Memory, today: date, **_) -> tuple[list, list]:
    dash = _dashboard(memory, today)
    out = sorted(({"card": c["card"], "credit": x["name"], "left": x["left"], "of": x["amount"], "period": x["period"],
                   "ends": x["ends"], "days_left": x["days_left"], "enrollment": bool(x.get("enrollment")),
                   "note": x.get("note", "")}
                  for c in dash["cards"] for x in c["credits"] if x["tracked"] and x.get("left", 0) > 0),
                 key=lambda x: (x["days_left"], -x["left"]))
    untracked = sum(1 for c in dash["cards"] for x in c["credits"] if not x["tracked"])
    return out, ([f"{untracked} published credit{'s' if untracked != 1 else ''} aren't tracked, so their use isn't known."]
                 if untracked else [])


def _expiring(memory: Memory, today: date, days: int = 30, **_) -> tuple[list, list]:
    from .rewards import Rewards  # noqa: PLC0415
    days = max(1, min(int(days or 30), 365))
    out = [{"what": "credit", "card": u["card"], "name": u["credit"], "worth": u["left"], "ends": u["ends"],
            "days_left": u["days_left"]} for u in _unused(memory, today)[0] if u["days_left"] <= days]
    for c in _dashboard(memory, today)["cards"]:
        out += [{"what": "offer", "card": c["card"], "name": f"{o['merchant']}: {o['text']}", "worth": None,
                 "ends": o["expires"], "days_left": o["days_left"]}
                for o in c["offers"] if o["added"] and o["days_left"] is not None and o["days_left"] <= days]
    r = Rewards(memory)
    for b in r.balances():
        if b["expires"] and 0 <= (date.fromisoformat(b["expires"]) - today).days <= days:
            lapsing = b["expiring"] or b["balance"]
            out.append({"what": "points", "card": "", "name": f"{lapsing:,.0f} {b['name']}",
                        "worth": round(lapsing * b["cents"] / 100, 2), "ends": b["expires"],
                        "days_left": (date.fromisoformat(b["expires"]) - today).days})
    for b in r.bonuses(today):
        if not b["reached"] and 0 <= b["days_left"] <= days:
            out.append({"what": "welcome bonus", "card": b["card"], "name": f"{b['reward'] or 'bonus'}: {b['say']}",
                        "worth": None, "ends": b["deadline"], "days_left": b["days_left"]})
    return sorted(out, key=lambda x: x["days_left"]), []


def _best_card(memory: Memory, today: date, spending: str = "", **_) -> tuple[dict, list]:
    from .benefits import Benefits  # noqa: PLC0415
    from .card_optimizer import Optimizer  # noqa: PLC0415
    from .rewards import Rewards  # noqa: PLC0415
    kind = _kind(spending)
    guide = Optimizer(Benefits(memory)).earn_guide()
    row = next((g for g in guide if g["kind"] == kind), None) or next((g for g in guide if g["kind"] == "other"), None)
    if not row:
        return {"kind": kind}, ["No earn rates are known for the owner's cards yet: their issuers' pages haven't been read."]
    notes = [f"A welcome bonus is open on {b['card']} ({b['say']}): spending there first can be worth more than the "
             "usual best card." for b in Rewards(memory).bonuses(today) if not b["reached"] and not b["over"]]
    notes.append("Points are valued at the owner's own figure for the program when they gave one, else as the "
                 "card's published earn rate implies; offers limited to a portal, one merchant or a cap are listed "
                 "under 'limited', not counted as the best.")
    return {"asked": spending, "kind": row["kind"], "best": row["best"], "tied_with": row["ties"],
            "limited": row["limited"]}, notes


def _points(memory: Memory, today: date, **_) -> tuple[dict, list]:
    from .rewards import Rewards  # noqa: PLC0415
    p = Rewards(memory).points(today)
    return {k: p[k] for k in ("programs", "cash_back", "days", "from", "no_rates")}, [p["note"]]


def _portfolio(memory: Memory, today: date, **_) -> tuple[dict, list]:
    """Each card's yearly fee against what it gave back this year: credits used and rewards earned (estimates)."""
    from .rewards import Rewards  # noqa: PLC0415
    dash = _dashboard(memory, today)
    r = Rewards(memory)
    led = r._ledger(today)
    earned: dict[str, float] = {}
    for e in led["entries"]:
        if e["program"]:
            cents = r.cents(e["program"][0], e["program"][1])[0]
            earned[e["card"]] = earned.get(e["card"], 0.0) + e["earned"] * cents / 100
        else:
            earned[e["card"]] = earned.get(e["card"], 0.0) + e["earned"]
    cards = []
    for c in dash["cards"]:
        fee, used, rewards = c["annual_fee"] or 0, c["used_this_year"], round(max(0.0, earned.get(c["card"], 0.0)), 2)
        net = round(used + rewards - fee, 2)
        cards.append({"card": c["card"], "last4": c["last4"], "annual_fee": c["annual_fee"],
                      "credits_a_year": c["year_value"], "credits_used_this_year": used,
                      "rewards_earned_12_months": rewards, "net_after_fee": net,
                      "verdict": ("no fee known" if c["annual_fee"] is None else
                                  "gives back more than its fee" if net >= 0 else
                                  f"costs ${-net:,.0f} more than it gave back")})
    cards.sort(key=lambda x: x["net_after_fee"])
    return {"cards": cards, "total_fees": round(sum(c["annual_fee"] or 0 for c in cards), 2),
            "total_given_back": round(sum(c["credits_used_this_year"] + c["rewards_earned_12_months"] for c in cards), 2)}, \
        [ESTIMATE, "Credits used are this calendar year; rewards are the last 12 months. Perks with no dollar amount "
                   "(lounges, insurance, status) aren't counted, so a card can be worth more than this shows."]


def _compare(memory: Memory, today: date, cards=None, **_) -> tuple[list, list]:
    from . import cardbook  # noqa: PLC0415
    names = [str(n) for n in (cards or []) if str(n).strip()][:5]
    if len(names) < 2:
        raise ToolError("Give two to five cards to compare.")
    out, notes = [], []
    for n in names:
        got = cardbook.card(memory, n)
        if got is None:
            notes.append(f"{n}: not in Buddy's own catalog yet (say \"add {n} to my card catalog\").")
            continue
        out.append(got)
    return out, notes


def _offers(memory: Memory, today: date, **_) -> tuple[list, list]:
    from . import cardapp  # noqa: PLC0415
    got = [{k: o[k] for k in ("card", "merchant", "text", "spend", "back", "points", "times", "expires", "days_left",
                              "added", "seen")} for o in cardapp.offers(memory, today=today)]
    return got, ["Offers are the ones on the card app screens the owner last shared; newer ones aren't known until "
                 "they share again."]


def _partners(memory: Memory, today: date, program: str = "", **_) -> tuple[dict, list]:
    from . import awards  # noqa: PLC0415
    from .rewards import BY_KEY, program_of  # noqa: PLC0415
    table = {BY_KEY[k][0]: [BY_KEY[p][0] for p in v] for k, v in awards.PARTNERS.items()}
    if program:
        key = program_of(program)[0]
        if key in awards.PARTNERS:
            table = {BY_KEY[key][0]: table[BY_KEY[key][0]]}
        else:
            table = {name: [BY_KEY[key][0]] for name, v in ((BY_KEY[k][0], awards.PARTNERS[k]) for k in awards.PARTNERS)
                     if key in v}
    return {"partners": table, "as_of": awards.PARTNERS_AS_OF}, [
        "Buddy's own list of long-standing partnerships, with no rates: partners and rates change, so the issuer's "
        "app is the place to check. A transfer can't be undone."]


def _catalog(memory: Memory, today: date, card: str = "", query: str = "", **_) -> tuple[dict, list]:
    from . import cardbook  # noqa: PLC0415
    if card:
        got = cardbook.card(memory, card)
        if got is None:
            raise ToolError(f"\"{card}\" isn't in Buddy's own catalog yet.")
        return got, []
    return {"found": cardbook.search(memory, query), "catalog": cardbook.status(memory)}, []


def _advice(memory: Memory, today: date, **_) -> tuple[list, list]:
    from .rewards import Rewards  # noqa: PLC0415
    return Rewards(memory).advice(today), ["Worked out by code from the owner's own spending, cards and balances."]


def _status(memory: Memory, today: date, **_) -> tuple[dict, list]:
    from . import cardbook  # noqa: PLC0415
    cards, notes = _cards(memory, today)
    try:
        feed = memory.db.execute("SELECT MAX(day) AS d FROM transactions WHERE card != ''").fetchone()["d"] or ""
    except Exception:  # noqa: BLE001
        feed = ""
    return {"cards": len(cards), "cards_with_benefits": sum(1 for c in cards if c["credits"] or c["perks"]),
            "cards_app_seen": sum(1 for c in cards if c["card_app_seen"]), "bank_feed_through": feed,
            "catalog": cardbook.status(memory)}, notes


HANDLERS = {"cards": _cards, "benefits": _benefits, "unused": _unused, "expiring": _expiring, "best_card": _best_card,
            "points": _points, "portfolio": _portfolio, "compare": _compare, "offers": _offers, "partners": _partners,
            "catalog": _catalog, "advice": _advice, "status": _status}


def ask(memory: Memory, request: str, today: date | None = None, **args) -> dict:
    """One request to the service. Read-only; raises ToolError for a request it can't answer."""
    request = str(request or "").strip().lower()
    if request not in HANDLERS:
        raise ToolError("Card intelligence answers: " + ", ".join(REQUESTS) + ".")
    today = today or local_now().date()
    data, notes = HANDLERS[request](memory, today, **{k: v for k, v in args.items() if v not in (None, "")})
    return {"request": request, "as_of": today.isoformat(), "data": json.loads(json.dumps(data, default=str)),
            "notes": notes}


CARD_INTELLIGENCE_TOOL = {
    "name": "card_intelligence",
    "description": "Read-only: everything Buddy knows about the owner's credit cards, in one place, each answer with "
                   "its date and what is an estimate. request: cards (their cards) · benefits (card: credits with "
                   "used/left/ends, perks, earn rates, offers) · unused (credits with money left) · expiring (days: "
                   "credits, offers, points and welcome bonuses running out) · best_card (spending: a kind such as "
                   "dining, groceries, gas, travel, or a shop's name) · points (points and cash back per program, "
                   "estimated) · portfolio (each card's fee against what it gave back) · compare (cards: two to five "
                   "names) · offers (offers added to their cards) · partners (program: which card points move to "
                   "which airlines; no rates) · catalog (card or query: Buddy's own catalog of US cards) · advice "
                   "(what Buddy would do next) · status (how complete and fresh the data is). It changes nothing; to "
                   "track, add or look something up use card_benefits, rewards or card_catalog.",
    "input_schema": {"type": "object", "properties": {
        "request": {"type": "string", "enum": list(REQUESTS)},
        "card": {"type": "string"}, "cards": {"type": "array", "items": {"type": "string"}},
        "spending": {"type": "string"}, "days": {"type": "integer"}, "program": {"type": "string"},
        "query": {"type": "string"}},
        "required": ["request"], "additionalProperties": False},
}


def run_tool(memory: Memory, args: dict) -> str:
    got = ask(memory, args.get("request") or "", card=args.get("card"), cards=args.get("cards"),
              spending=args.get("spending"), days=args.get("days"), program=args.get("program"),
              query=args.get("query"))
    return json.dumps(got, ensure_ascii=False)
