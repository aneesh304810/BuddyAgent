"""Card intelligence: one read-only service for everything Buddy knows about the owner's cards.

Buddy's agents (the chat brain, agents the owner builds, the pages) ask this one service instead of five tools.
It makes no outside call and changes nothing: every answer is put together from what other modules already
keep on this server, by code, with where each part came from and how old it is.

  request      what it answers                                                        from
  overview     the first screen: totals across every card, what needs attention,       all of the below
               ranked suggestions and new cards worth a look
  cards        the owner's cards: fee, credits tracked, perks, when last read          benefits.py
  benefits     one card: credits (used, left, ends), perks, earn rates, offers         benefits.py, cardapp.py
  unused       tracked credits with money left this period, soonest end first         benefits.py
  expiring     what runs out within N days: credits, offers, points, welcome bonuses   + cardapp.py, rewards.py
  best_card    the best of the owner's cards for a kind of spending                    card_optimizer.py
  spending_plan  which card to use for each kind of spending, from where the owner's   rewards.py, the bank feed
               money actually goes and which card they use there now, with what
               switching is worth a year
  points       points and cash back per program (estimates) and their value            rewards.py
  portfolio    each card's fee against the credits used and rewards earned this year   all of the above
  compare      two or more cards side by side, from Buddy's own catalog                cardbook.py, benefits.py
  offers       offers added to the owner's cards that are still running                cardapp.py
  partners     which card points move to which airline programs (no rates)             awards.py
  catalog      a card in Buddy's own catalog of US cards, or a search of it            cardbook.py
  advice       what Buddy would do next, worked out from the owner's own numbers       rewards.py
  new_cards    new cards worth a look, from what the owner pays and owes today:         cardbook.py, debt.py
               a 0% transfer when a card carries interest, else cards that earn
               more on their real spending, after the fee
  status       how complete and how fresh all of this is                               all of the above

Every answer is {"request", "as_of", "data", "notes"}: "notes" says what is an estimate and what couldn't be
known. Nothing here is advice to buy or apply; Buddy never enrolls, transfers, redeems, books or buys.
Summary first: `overview` is what a page or an agent shows before anything else, across all cards at once; the
other requests are where it drills down. Nothing is entered by hand: every figure comes from the owner's
connected cards, their issuers' pages, the bank feed and Buddy's own catalog. (Reading what is owed lets the debt
engine bring its own interest tally up to date from the bank feed, as it does wherever it is read.)
"""

import json
import logging
import re
from datetime import date, timedelta

from .memory import Memory
from .tools import ToolError, local_now

log = logging.getLogger(__name__)

REQUESTS = ("overview", "cards", "benefits", "unused", "expiring", "best_card", "spending_plan", "points", "portfolio",
            "compare", "offers", "partners", "catalog", "advice", "new_cards", "best_for", "status")
NOT_PURCHASES = re.compile(r"(?i)payment thank you|autopay|interest charge|finance charge|transfer|annual fee|late fee")
WORTH_A_NEW_CARD = 20.0   # dollars a year: below this a new card isn't suggested
ENROLL = re.compile(r"(?i)\benroll|\bactivat|\bregister|\bopt[- ]in\b|\bsign[- ]up\b")
SPENDING = {"groceries": "groceries", "gas": "gas", "dining": "eating out", "travel": "travel",
            "transit": "transit and rides", "streaming": "streaming", "drugstores": "drugstores",
            "other": "everyday purchases"}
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


def _usd(x) -> str:
    x = float(x or 0)
    return f"${x:,.0f}" if abs(x) >= 100 or x == int(x) else f"${x:,.2f}"


def _nice(day: str) -> str:
    d = date.fromisoformat(day[:10])
    return f"{d.strftime('%b')} {d.day}"


def _unused(memory: Memory, today: date, dash: dict | None = None, **_) -> tuple[list, list]:
    dash = dash or _dashboard(memory, today)
    out = sorted(({"card": c["card"], "credit": x["name"], "left": x["left"], "of": x["amount"], "period": x["period"],
                   "ends": x["ends"], "days_left": x["days_left"], "enrollment": bool(x.get("enrollment")),
                   "note": x.get("note", "")}
                  for c in dash["cards"] for x in c["credits"] if x["tracked"] and x.get("left", 0) > 0),
                 key=lambda x: (x["days_left"], -x["left"]))
    untracked = sum(1 for c in dash["cards"] for x in c["credits"] if not x["tracked"])
    return out, ([f"{untracked} published credit{'s' if untracked != 1 else ''} aren't tracked, so their use isn't known."]
                 if untracked else [])


def _expiring(memory: Memory, today: date, days: int = 30, dash: dict | None = None, **_) -> tuple[list, list]:
    from .rewards import Rewards  # noqa: PLC0415
    days = max(1, min(int(days or 30), 365))
    dash = dash or _dashboard(memory, today)
    out = [{"what": "credit", "card": u["card"], "name": u["credit"], "worth": u["left"], "ends": u["ends"],
            "days_left": u["days_left"]} for u in _unused(memory, today, dash)[0] if u["days_left"] <= days]
    for c in dash["cards"]:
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


def _portfolio(memory: Memory, today: date, dash: dict | None = None, **_) -> tuple[dict, list]:
    """Each card's yearly fee against what it gave back this year: credits used and rewards earned (estimates)."""
    from .rewards import Rewards  # noqa: PLC0415
    dash = dash or _dashboard(memory, today)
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


def _best_for(memory: Memory, today: date, query: str = "", **_) -> tuple[dict, list]:
    """The best cards on the market for one thing (a list's key or a few words); with no words, the lists there are."""
    from . import cardbest  # noqa: PLC0415
    if not str(query or "").strip():
        return {"lists": cardbest.lists()}, ["Say which list: a few words are enough (\"lounge access\", \"groceries\")."]
    got = cardbest.best_for(memory, query, 5, today)
    return got, [got["how_ranked"]]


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


def _spending_plan(memory: Memory, today: date, **_) -> tuple[dict, list]:
    """Which of the owner's cards to use for each kind of spending, worked out from the last 12 months of purchases
    on their linked cards: how much goes where, the best card for it, the card they use there most now, and what
    using the best one would add a year. Points are valued at the owner's own figure when they gave one."""
    from .card_optimizer import SPEND, transaction_kind  # noqa: PLC0415
    from .cardapi import NOT_SPENDING  # noqa: PLC0415
    from .rewards import Rewards  # noqa: PLC0415
    cards = [c for c in Rewards(memory)._earning_cards() if c["value"]]
    by4 = {c["last4"]: c for c in cards if c["last4"]}
    if not by4:
        return {"kinds": [], "wallet": [], "extra_a_year": 0.0, "days": 0}, [
            "No linked card has earn rates Buddy can use yet: their issuers' pages haven't been read."]
    since = (today - timedelta(days=365)).isoformat()
    try:
        rows = [dict(r) for r in memory.db.execute(
            "SELECT day, amount, merchant, merchant_raw, category, card, detail FROM transactions WHERE day >= ? AND "
            "day <= ? AND amount > 0 AND currency = 'USD' AND card != ''", (since, today.isoformat()))]
    except Exception:  # noqa: BLE001 - no bank feed
        rows = []
    rows = [t for t in rows if str(t["card"])[-4:] in by4 and (t.get("category") or "") not in NOT_SPENDING
            and not NOT_PURCHASES.search(f"{t.get('merchant') or ''} {t.get('merchant_raw') or ''}")]
    if not rows:
        return {"kinds": [], "wallet": [], "extra_a_year": 0.0, "days": 0}, [
            "No purchases on your linked cards are in the bank feed yet."]
    days = max(30, min(365, (today - date.fromisoformat(min(t["day"] for t in rows)[:10])).days + 1))
    scale = 365 / days
    pct = lambda c, kind: c["value"].get(kind) or c["value"].get("other") or 0.0  # noqa: E731
    label = lambda c, kind: (c["rates"].get(kind) or c["rates"].get("other") or {})  # noqa: E731
    spend: dict[str, dict[str, float]] = {}
    for t in rows:
        by_card = spend.setdefault(transaction_kind(t), {})
        by_card[str(t["card"])[-4:]] = by_card.get(str(t["card"])[-4:], 0.0) + float(t["amount"])
    names = {k: lab for k, lab, _ in SPEND}
    kinds = []
    for kind, by_card in spend.items():
        total = sum(by_card.values())
        best = max(cards, key=lambda c: pct(c, kind))
        most4 = max(by_card, key=by_card.get)
        most = by4[most4]
        now = sum(amount * pct(by4[l4], kind) / 100 for l4, amount in by_card.items())
        extra = round((total * pct(best, kind) / 100 - now) * scale, 2)
        r = label(best, kind)
        kinds.append({"kind": kind, "label": names.get(kind, kind.title()), "spend_a_year": round(total * scale, 2),
                      "use": {"card": best["card"], "last4": best["last4"], "worth_pct": round(pct(best, kind), 2),
                              "rate": f"{r.get('rate', 0):g}{'%' if str(r.get('unit')) == 'percent' else 'x'}" if r else ""},
                      "using": {"card": most["card"], "last4": most4, "worth_pct": round(pct(most, kind), 2),
                                "share": round(100 * by_card[most4] / total)},
                      "already_best": pct(most, kind) >= pct(best, kind) - 0.005 and extra < 1,
                      "extra_a_year": max(0.0, extra)})
    kinds.sort(key=lambda k: -k["spend_a_year"])
    wallet = []
    for c in cards:
        mine = [k for k in kinds if k["use"]["card"] == c["card"]]
        wallet.append({"card": c["card"], "last4": c["last4"],
                       "use_for": [SPENDING.get(k["kind"], k["kind"]) for k in mine],
                       "spend_a_year": round(sum(k["spend_a_year"] for k in mine), 2)})
    wallet.sort(key=lambda w: -w["spend_a_year"])
    idle = [w["card"] for w in wallet if not w["use_for"]]
    notes = [f"Scaled to a year from {days} days of purchases on your linked cards. Rates limited to a portal, one "
             "merchant, a cap or rotating categories aren't counted; a point is valued at your own figure for its "
             "program when you gave one, else 1 cent."]
    if idle:
        notes.append(f"{', '.join(idle)}: not your best card for any kind of spending you do. Keep "
                     f"{'it' if len(idle) == 1 else 'them'} for the credits and perks, not for everyday spending.")
    return {"kinds": kinds, "wallet": wallet, "extra_a_year": round(sum(k["extra_a_year"] for k in kinds), 2),
            "days": days}, notes


def _owed(memory: Memory, today: date) -> dict | None:
    """What the owner's cards owe and what it costs, from the debt engine (None when it can't say)."""
    try:
        from . import debt  # noqa: PLC0415
        d = debt.overview(memory, today)
        return {"owed": d["owed"], "carrying": d["carrying_interest"], "apr": d["weighted_apr"],
                "interest_a_month": d["interest_this_month_estimate"],
                "interest_last_12_months": d["interest_last_12_months_actual"], "rate_unknown": len(d["need"])}
    except Exception:  # noqa: BLE001 - no cards or no feed yet
        log.debug("debt overview unavailable for card intelligence", exc_info=True)
        return None


def _new_cards(memory: Memory, today: date, dash: dict | None = None, **_) -> tuple[dict, list]:
    """New cards worth a look, from what the owner pays and owes today: when a card carries interest, the 0%
    transfer offers that save the most (that comes before rewards); then catalog cards ranked by what they'd add a
    year (more rewards on the owner's real spending, plus the credits that match what they already spend on, minus
    the annual fee), and the best of those with no fee. Perks with no dollar amount are named, not counted."""
    from . import cardbook  # noqa: PLC0415
    port = _portfolio(memory, today, dash)[0]
    owed = _owed(memory, today)
    because, cards, notes = [], [], []
    if port["total_fees"]:
        because.append(f"You pay {_usd(port['total_fees'])} a year in annual fees; your cards gave back about "
                       f"{_usd(port['total_given_back'])} in credits used and rewards earned.")
    if owed and owed["carrying"]:
        n = len(owed["carrying"])
        because.append(f"You carry a balance on {n} card{'s' if n != 1 else ''}"
                       + (f" at about {owed['apr']:g}%" if owed["apr"] else "")
                       + f": about {_usd(owed['interest_a_month'])} a month in interest. That comes before rewards.")
        try:  # the payoff plan's picks: cards anyone can apply for (no union, mail-only or one-state cards), one a bank
            from . import payoff  # noqa: PLC0415
            for b in sorted(payoff.transfers(memory, today), key=lambda b: -b["best"][0]["saves"])[:2]:
                for o in b["best"][:2]:
                    cards.append({"kind": "transfer", "card": o["card"], "saves": o["saves"],
                                  "why": f"Moving {b['from_card']}'s {_usd(b['balance'])} from {b['apr']:g}%: "
                                         f"{o['rate_during']:g}% for {o['months_at']} months, a {_usd(o['fee'])} transfer "
                                         f"fee. Paying {_usd(o['pay_a_month_to_clear_in_time'])} a month clears it in "
                                         f"time and saves about {_usd(o['saves'])}.",
                                  "page": (o.get("issuer_page") or {}).get("page") or o.get("terms") or "",
                                  "as_of": o.get("as_of", ""), "source": o.get("source", "")})
        except Exception:  # noqa: BLE001
            log.debug("transfer offers unavailable", exc_info=True)
    elif owed is not None:
        because.append("No interest is being paid on your cards, so rewards and fees are what a new card can improve.")
    best = cardbook.best_new(memory, today, 3)
    seen, small = set(), 0
    for c in best["cards"] + cardbook.best_new(memory, today, 2, max_fee=0)["cards"]:
        if c["slug"] in seen:
            continue
        if c["extra_a_year"] < WORTH_A_NEW_CARD:  # a hard inquiry and a new account for a few dollars isn't a tip
            small += 1
            seen.add(c["slug"])
            continue
        seen.add(c["slug"])
        wins = ", ".join(SPENDING.get(k, k) for k in c["where_it_wins"])
        parts = ([f"earns about {_usd(c['more_rewards_a_year'])} a year more than the best of your cards on {wins}"]
                 if c["more_rewards_a_year"] >= 1 and wins else [])
        if c["credits_you_would_use"]:
            parts.append(f"{_usd(c['credits_you_would_use'])} a year of its credits match what you already spend on "
                         f"({', '.join(c['credits_counted'][:3])})")
        why = "; ".join(parts)
        why = (why[:1].upper() + why[1:]) if why else ""
        if c["annual_fee"]:
            why += f". After its {_usd(c['annual_fee'])} annual fee, about {_usd(c['extra_a_year'])} a year better."
        elif len(parts) == 1 and not c["credits_you_would_use"]:
            why += ", with no annual fee."
        else:
            why += f". No annual fee: about {_usd(c['extra_a_year'])} a year better."
        if c.get("other_credits_a_year"):
            why += (f" It also has up to {_usd(c['other_credits_a_year'])} a year of credits at particular places or "
                    "with conditions, not counted.")
        if c.get("who"):
            why += f" Note: {c['who']}."
        if c["perk_count"]:
            why += (f" Also {c['perk_count']} perk{'s' if c['perk_count'] != 1 else ''} with no dollar amount, not "
                    f"counted: {', '.join(c['perks'][:4])}{'…' if c['perk_count'] > 4 else ''}.")
        cards.append({"kind": "rewards", "card": c["card"], "issuer": c["issuer"], "extra_a_year": c["extra_a_year"],
                      "more_rewards_a_year": c["more_rewards_a_year"], "credits_you_would_use": c["credits_you_would_use"],
                      "other_credits_a_year": c.get("other_credits_a_year") or 0, "who": c.get("who") or "",
                      "perks": c["perks"], "perk_count": c["perk_count"], "annual_fee": c["annual_fee"],
                      "welcome_offer": c["welcome_offer"], "page": c["page"], "read_on": c["verified"], "why": why})
    st = cardbook.status(memory)
    if small and not any(c["kind"] == "rewards" for c in cards):
        notes.append(f"No card Buddy has read would add {_usd(WORTH_A_NEW_CARD)} a year or more over what you hold: "
                     "your cards already fit how you spend.")
    if not best.get("spending_a_year"):
        notes.append(best["note"])
    elif st["read"] < st["cards"] or not st["cards"]:
        notes.append(f"Buddy's own catalog has read {st['read']} of {st['cards']} cards' pages so far"
                     + (f" ({st['per_day']} a day)" if st["per_day"] else "") + ": more suggestions appear as it reads.")
    notes.append("Published terms compared by code on your own spending, fees and balances. Approval, limits and "
                 "rates are the issuer's decision; a new card means a hard inquiry. Buddy never applies.")
    return {"because": because, "cards": cards, "catalog": {"cards": st["cards"], "read": st["read"]}}, notes


def _suggestions(memory: Memory, today: date, dash: dict, missed: dict, port: dict, owed: dict | None,
                 new_cards: dict) -> list[dict]:
    """What Buddy would do, across all the owner's cards at once, each with what it is worth and where to look.
    Soonest first, then by dollars."""
    from .rewards import Rewards  # noqa: PLC0415
    r, out = Rewards(memory), []
    credits = [(c["card"], x) for c in dash["cards"] for x in c["credits"]]
    soon = sorted(((card, x) for card, x in credits if x["tracked"] and x.get("left", 0) > 0
                   and x.get("days_left", 999) <= 31), key=lambda p: p[1]["days_left"])
    if soon:
        total, first = sum(x["left"] for _, x in soon), soon[0][1]
        names = "; ".join(f"{x['name']} {_usd(x['left'])}" for _, x in soon[:3]) + (
            f" and {len(soon) - 3} more" if len(soon) > 3 else "")
        out.append({"kind": "credits_ending", "worth": round(total, 2), "per": "to use", "urgent": first["days_left"] <= 7,
                    "title": f"Use {_usd(total)} of credits before they reset", "see": "coming_up",
                    "text": f"{len(soon)} credit{'s' if len(soon) != 1 else ''} with money left end{'s' if len(soon) == 1 else ''} "
                            f"within a month, the first on {_nice(first['ends'])}: {names}."})
    enroll = [(card, x) for card, x in credits if x.get("enrollment") and x["tracked"] and not x.get("used_this_year")
              and not x.get("used")]
    if enroll:
        worth = sum(x["year_value"] for _, x in enroll)
        out.append({"kind": "enroll", "worth": round(worth, 2), "per": "a year", "urgent": False, "see": "category",
                    "title": f"{len(enroll)} credit{'s' if len(enroll) != 1 else ''} worth {_usd(worth)} a year "
                             f"need{'s' if len(enroll) == 1 else ''} enrolling first",
                    "text": "These pay only after a one-time enrollment in the issuer's app, and none has paid this "
                            "year: " + "; ".join(f"{x['name']} ({card})" for card, x in enroll[:4])
                            + (f" and {len(enroll) - 4} more" if len(enroll) > 4 else "") + "."})
    switch_on = [(c["card"], p["name"]) for c in dash["cards"] for p in c["perk_details"]
                 if ENROLL.search(f"{p['name']} {p.get('what', '')}")]
    if switch_on:
        out.append({"kind": "perks_enroll", "worth": None, "per": "", "urgent": False, "see": "category",
                    "title": f"{len(switch_on)} perk{'s' if len(switch_on) != 1 else ''} you have to switch on once",
                    "text": "These only work after you enroll or activate them with the issuer, so check each is on: "
                            + "; ".join(f"{name} ({card})" for card, name in switch_on[:5])
                            + (f" and {len(switch_on) - 5} more" if len(switch_on) > 5 else "") + "."})
    tracked = [(card, x) for card, x in credits if x["tracked"]]
    unused = sorted(((x["year_value"] - x.get("used_this_year", 0), card, x) for card, x in tracked
                     if x["year_value"] - x.get("used_this_year", 0) >= 1), key=lambda t: -t[0])
    left_year = sum(t[0] for t in unused)
    if left_year >= 50:
        used = sum(x.get("used_this_year", 0) for _, x in tracked)
        out.append({"kind": "credits_unused", "worth": round(left_year, 2), "per": "a year", "urgent": False,
                    "see": "category", "title": f"{_usd(left_year)} of this year's credits haven't been used",
                    "text": f"You used {_usd(used)} of {_usd(used + left_year)} in tracked credits this year. The "
                            "largest left: " + "; ".join(f"{x['name']} {_usd(gap)}" for gap, _, x in unused[:3]) + "."})
    for g in r.switches(today):
        out.append({"kind": "switch", "worth": g["yearly"], "per": "a year", "urgent": False, "see": "missed",
                    "title": f"Use {g['better']} for {SPENDING.get(g['kind'], g['kind'])}",
                    "text": f"It earns about {g['better_pct']:g}% there, against {g['used_pct']:g}% on {g['used']}, "
                            f"where {_usd(round(g['spend']))} of it went in the last {g['days']} days."})
    if missed.get("total") and not any(s["kind"] == "switch" for s in out):
        out.append({"kind": "missed", "worth": missed["yearly"], "per": "a year", "urgent": False, "see": "missed",
                    "title": "Use your best card each time",
                    "text": f"In the last {missed['days']} days the best of your cards would have earned "
                            f"{_usd(missed['total'])} more."})
    for a in r.advice(today):
        if a["kind"].startswith("bonus"):
            out.append({"kind": a["kind"], "worth": None, "per": "", "urgent": a["kind"] == "bonus_short",
                        "see": "rewards", "title": f"Welcome bonus on {a['card']}", "text": a["text"]})
    for b in r.balances():
        left = (date.fromisoformat(b["expires"]) - today).days if b["expires"] else None
        if left is not None and 0 <= left <= 90 and b["balance"] > 0:
            lapsing = b["expiring"] or b["balance"]
            out.append({"kind": "points_lapsing", "worth": round(lapsing * b["cents"] / 100, 2), "per": "to use",
                        "urgent": left <= 14, "see": "rewards",
                        "title": f"{lapsing:,.0f} {b['name']} lapse on {_nice(b['expires'])}",
                        "text": "Use them, or check whether any activity on the account resets the clock (the "
                                "program's own rule decides)."})
    for c in port["cards"]:
        if c["annual_fee"] and c["net_after_fee"] < 0:
            mine = next((x for x in dash["cards"] if x["card"] == c["card"]), {})
            spare = round(max(0.0, mine.get("year_value", 0) - mine.get("used_this_year", 0)), 2)
            out.append({"kind": "fee", "worth": round(-c["net_after_fee"], 2), "per": "a year", "urgent": False,
                        "see": "cards", "card": c["card"],
                        "title": f"{c['card']} costs {_usd(-c['net_after_fee'])} more than it gave back",
                        "text": f"Its {_usd(c['annual_fee'])} fee against {_usd(c['credits_used_this_year'])} of credits "
                                f"used and about {_usd(c['rewards_earned_12_months'])} of rewards."
                                + (f" It has {_usd(spare)} of credits you didn't use: using them would cover it."
                                   if spare > -c["net_after_fee"] else "")
                                + " Before its next annual fee, ask the issuer about a lower-fee version (the account "
                                  "keeps its age). Perks with no dollar amount aren't counted."})
    if owed and owed["carrying"]:
        best = next((x for x in new_cards["cards"] if x["kind"] == "transfer"), None)
        out.append({"kind": "interest", "worth": round(owed["interest_a_month"] * 12, 2), "per": "a year", "urgent": True,
                    "see": "payoff", "title": f"Interest is costing about {_usd(owed['interest_a_month'])} a month",
                    "text": f"{', '.join(owed['carrying'][:3])} carr{'ies' if len(owed['carrying']) == 1 else 'y'} a "
                            "balance. Paying it down beats any card's rewards."
                            + (f" {best['why']}" if best else "")})
    top = next((x for x in new_cards["cards"] if x["kind"] == "rewards"), None)
    if top and not (owed and owed["carrying"]):
        out.append({"kind": "new_card", "worth": top["extra_a_year"], "per": "a year", "urgent": False, "see": "new_cards",
                    "title": f"A new card could add about {_usd(top['extra_a_year'])} a year", "text": f"{top['card']}: {top['why']}"})
    return sorted(out, key=lambda s: (not s["urgent"], -(s["worth"] or 0)))


def _overview(memory: Memory, today: date, **_) -> tuple[dict, list]:
    """The first screen: every card at once. Totals, what runs out soon, ranked suggestions and new cards."""
    from .benefits import Benefits  # noqa: PLC0415
    from .card_optimizer import Optimizer  # noqa: PLC0415
    from .rewards import Rewards  # noqa: PLC0415
    b = Benefits(memory)
    dash = b.dashboard(today)
    try:
        missed = Optimizer(b).missed()
    except Exception:  # noqa: BLE001 - no earn rates or feed yet
        missed = {"items": [], "total": 0.0, "yearly": 0.0, "days": 30}
    r = Rewards(memory)
    points = r.points(today)
    port = _portfolio(memory, today, dash)[0]
    owed = _owed(memory, today)
    new_cards, new_notes = _new_cards(memory, today, dash)
    bonuses = [x for x in r.bonuses(today) if not x["reached"] and not x["over"]]
    held = round(sum(p["value"] for p in points["programs"] if p["known"]), 2)
    earned = round(sum(p["earned_year"] * p["cents"] / 100 for p in points["programs"]) + points["cash_back"]["total"], 2)
    t = dash["totals"]
    totals = {"cards": t["cards"], "benefits": sum(len(c["credits"]) + len(c["perks"]) for c in dash["cards"]),
              "annual_fees": t["fees"], "credits_a_year": t["year_value"], "credits_used_this_year": t["used_this_year"],
              "credits_left_now": t["left_this_period"], "given_back_a_year": port["total_given_back"],
              "missed_30_days": missed["total"], "missed_a_year": missed["yearly"],
              "points_held_value": held, "rewards_earned_a_year": earned, "cash_back_a_year": points["cash_back"]["total"],
              "bonuses_open": len(bonuses), "bonus_left_to_spend": round(sum(x["left"] for x in bonuses), 2),
              "owed": owed["owed"] if owed else None, "interest_a_month": owed["interest_a_month"] if owed else None}
    plan, plan_notes = _spending_plan(memory, today)
    programs = [{"program": p["program"], "name": p["name"], "known": p["known"], "value": p["value"], "cents": p["cents"],
                 "points": p["estimate_now"] if p["known"] else p["earned_year"], "basis": p["basis"],
                 "expires": p["expires"], "cards": p["cards"]} for p in points["programs"]]
    notes = [ESTIMATE] + ([f"No earn rates are known yet for {', '.join(points['no_rates'])}: their issuers' pages "
                           "haven't been read."] if points["no_rates"] else []) + list(dash.get("questions") or [])
    return {"totals": totals, "attention": _expiring(memory, today, 30, dash)[0][:8],
            "suggestions": _suggestions(memory, today, dash, missed, port, owed, new_cards),
            "new_cards": {**new_cards, "notes": new_notes}, "spending_plan": {**plan, "notes": plan_notes},
            "points": {"programs": programs, "cash_back": points["cash_back"]},
            "bonuses": [{k: x[k] for k in ("card", "last4", "reward", "target", "spent", "left", "deadline", "days_left",
                                           "percent", "on_track", "say")} for x in bonuses]}, notes


HANDLERS = {"overview": _overview, "new_cards": _new_cards, "spending_plan": _spending_plan, "cards": _cards, "benefits": _benefits, "unused": _unused, "expiring": _expiring, "best_card": _best_card,
            "points": _points, "portfolio": _portfolio, "compare": _compare, "offers": _offers, "partners": _partners,
            "catalog": _catalog, "advice": _advice, "best_for": _best_for, "status": _status}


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
                   "its date and what is an estimate. request: overview (start here: totals across all cards, what "
                   "runs out soon, ranked suggestions with what each is worth, new cards worth a look) · new_cards "
                   "(new cards from what they pay and owe: a 0% transfer when a card carries interest, else cards "
                   "that earn more on their real spending after the fee) · spending_plan (which of their cards "
                   "to use for each kind of spending, from where their money goes and the card they use there "
                   "now, with what switching adds a year) · cards (their cards) · benefits (card: credits with "
                   "used/left/ends, perks, earn rates, offers) · unused (credits with money left) · expiring (days: "
                   "credits, offers, points and welcome bonuses running out) · best_card (spending: a kind such as "
                   "dining, groceries, gas, travel, or a shop's name) · points (points and cash back per program, "
                   "estimated) · portfolio (each card's fee against what it gave back) · compare (cards: two to five "
                   "names) · offers (offers added to their cards) · partners (program: which card points move to "
                   "which airlines; no rates) · catalog (card or query: Buddy's own catalog of US cards) · "
                   "best_for (query: the best cards on the market for one thing: balance transfer, 0% purchases, "
                   "flat cash back, no foreign fee, dining, groceries, gas, travel, streaming, online shopping, "
                   "lounges, Global Entry, checked bag, hotel status, trip insurance, cell phone, purchase "
                   "protection, rental car, welcome offers; no query: the lists) · advice "
                   "(what Buddy would do next) · status (how complete and fresh the data is). It changes nothing; to "
                   "track, add or look something up use card_benefits, rewards or card_catalog. Paying a card off "
                   "is the debt tool's payoff_plan.",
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
