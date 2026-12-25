"""What the owner's own card app shows, saved from screens they share: benefits, how much is used, offers.

A card's public benefit list comes from the issuer's website (benefits.py) or the card catalog (cardapi.py). Three
things are on neither: how much of each credit THIS account has used, whether a benefit is switched on ("Not
unlocked", "Enrollment required"), and the offers added to the card (Amex Offers, Chase Offers). Only the issuer's
app has those, and no bank feed carries them. So when the owner shares screenshots of that app (or reads them out),
the chat model reads them and calls card_benefits import once with what is on them; nothing is guessed.

  credits   each credit on the screens is put in that card's saved list (name, amount, period, where it works, a
            note such as "Not unlocked" or "Ends Feb 1, 2027") and tracked, so its reminders run. Usage shown in
            the app ("Earned this year $138", "$0 earned Dec") tops up what the statement already shows: Buddy
            never counts the same dollar twice, it adds only the difference.
  perks     every perk with its one-line description, without the issuer lookup's limits.
  offers    offers added to the card: where, spend how much, what comes back, by when ("6 days left" becomes a
            date from the day of the screenshot). A reminder 3 days and 1 day before an added offer ends, each once,
            in the app. Kept until 30 days after they end.

Buddy never enrolls, adds an offer or buys anything: the owner does, in the issuer's app.
Kept: fin_card_offers; credits and perks go in benefits.py's own tables.
"""

import json
import logging
from datetime import date, datetime, timedelta, timezone

from .benefits import CATALOG_VERSION, PERIODS, Benefits, _key, period_bounds
from .memory import Memory
from .tools import ToolError, local_now

log = logging.getLogger(__name__)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fin_card_offers (
    id INTEGER PRIMARY KEY,
    card TEXT NOT NULL,                 -- the card it is on, as Buddy names it
    merchant TEXT NOT NULL,             -- "Nordstrom"
    text TEXT NOT NULL,                 -- "Spend $200 or more, earn $50 back"
    spend REAL,                         -- dollars to spend
    back REAL,                          -- dollars back
    points REAL,                        -- or points earned
    times INTEGER,                      -- "up to 3 times"
    expires TEXT NOT NULL DEFAULT '',   -- YYYY-MM-DD
    added INTEGER NOT NULL DEFAULT 1,   -- added to the card (a tick in the app), or only on offer
    seen TEXT NOT NULL,                 -- the day of the screen it came from
    told TEXT NOT NULL DEFAULT '',
    UNIQUE (card, merchant, text)
);
"""
OFFER_DAYS = (3, 1)      # reminders this many days before an added offer ends
KEEP_ENDED_DAYS = 30     # an ended offer is deleted after this
SOURCE = "your card app"


def _num(v):
    try:
        return round(float(str(v).replace(",", "").replace("$", "")), 2)
    except (TypeError, ValueError):
        return None


def _day(v, fallback: str = "") -> str:
    try:
        return date.fromisoformat(str(v or "")[:10]).isoformat()
    except ValueError:
        return fallback


def _nice(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d:%b} {d.day}" + (f", {d.year}" if d.year != local_now().year else "")


def _ready(memory: Memory) -> None:
    memory.db.executescript(SCHEMA_SQL)


def import_app(b: Benefits, card: str, credits=None, perks=None, offers=None, as_of: str = "",
               today: date | None = None) -> str:
    """Save what the owner's card app shows for one card. Returns what was saved, in words."""
    memory = b.memory
    _ready(memory)
    today = today or local_now().date()
    seen = _day(as_of, today.isoformat())
    card = b.resolve_card(" ".join(str(card or "").split()))
    if not card:
        raise ToolError("Which card are these screens from? For example: Amex Platinum.")
    credits, perks, offers = list(credits or []), list(perks or []), list(offers or [])
    if not (credits or perks or offers):
        raise ToolError("Nothing to save: give the credits, perks or offers that are on the screens.")
    row = memory.db.execute("SELECT data, checked_at FROM fin_card_catalog WHERE card_key = ?", (_key(card),)).fetchone()
    data = json.loads(row["data"]) if row else {"version": CATALOG_VERSION, "card_name": card, "annual_fee": None,
                                                "benefits": [], "perks": [], "earn_rates": [], "as_of_note": ""}
    tracked = [x for x in b.all() if _key(x["card"]) == _key(card)]
    saved_credits = new_tracked = topped = 0
    for c in credits:
        name, amount, period = " ".join(str(c.get("name") or "").split())[:80], _num(c.get("amount")), \
            str(c.get("period") or "").lower()
        if not name or not amount or amount <= 0 or period not in PERIODS:
            continue                                   # a credit needs its name, amount and how often it resets
        ends = _day(c.get("ends"))
        note = "; ".join(x for x in (str(c.get("status") or "").strip(), f"Ends {_nice(ends)}" if ends else "",
                                     str(c.get("note") or "").strip()) if x)[:160]
        merchant = str(c.get("merchant") or "").strip().lower()[:60]
        item = next((x for x in data["benefits"] if x["name"].lower() == name.lower()), None) or \
            next((x for x in data["benefits"] if merchant and x.get("merchant") == merchant
                  and abs(x["amount"] - amount) < 0.01 and x["period"] == period), None)
        if item is None:
            item = {"name": name, "resets": "calendar", "kind": "", "statement_words": [], "source": ""}
            data["benefits"].append(item)
        item.update({"amount": amount, "period": period, "merchant": merchant or item.get("merchant", ""),
                     "enrollment": bool(c.get("enrollment")) or bool(item.get("enrollment")), "note": note,
                     "app": seen})
        saved_credits += 1
        mine = next((x for x in tracked if x["name"].lower() == item["name"].lower()), None) or \
            next((x for x in tracked if merchant and x["merchant"] == merchant and abs(x["amount"] - amount) < 0.01), None)
        if mine is None:
            try:
                b.add(item["name"], amount, period, card, merchant, expires=ends if period == "once" else "",
                      notes=f"from {SOURCE}")
            except ToolError:
                continue
            mine = next(x for x in b.all() if _key(x["card"]) == _key(card) and x["name"] == item["name"])
            tracked.append(mine)
            new_tracked += 1
        topped += _top_up(b, mine, _num(c.get("used")), _num(c.get("used_year")), seen, today)
    saved_perks = 0
    for p in perks:
        name = " ".join(str(p.get("name") or "").split())[:100]
        if not name:
            continue
        item = next((x for x in data["perks"] if x["name"].lower() == name.lower()), None)
        if item is None:
            item = {"name": name, "source": ""}
            data["perks"].append(item)
        what = " ".join(str(p.get("what") or "").split())[:240]
        if what:
            item["what"] = what
        item["app"] = seen
        saved_perks += 1
    data["app_seen"] = seen
    memory.db.execute("INSERT OR REPLACE INTO fin_card_catalog (card_key, card_name, data, sources, checked_at) "
                      "VALUES (?, ?, ?, ?, ?)",
                      (_key(card), data.get("card_name") or card, json.dumps(data), "[]",
                       row["checked_at"] if row else datetime.now(timezone.utc).isoformat()))
    saved_offers = 0
    for o in offers:
        merchant = " ".join(str(o.get("merchant") or "").split())[:60]
        text = " ".join(str(o.get("text") or "").split())[:160]
        if not merchant or not text:
            continue
        memory.db.execute(
            "INSERT INTO fin_card_offers (card, merchant, text, spend, back, points, times, expires, added, seen) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(card, merchant, text) DO UPDATE SET "
            "spend = excluded.spend, back = excluded.back, points = excluded.points, times = excluded.times, "
            "expires = excluded.expires, added = excluded.added, seen = excluded.seen",
            (card, merchant, text, _num(o.get("spend")), _num(o.get("back")), _num(o.get("points")),
             int(_num(o.get("times")) or 0) or None, _day(o.get("expires")), 0 if o.get("added") is False else 1, seen))
        saved_offers += 1
    memory.db.commit()
    parts = []
    if saved_credits:
        parts.append(f"{saved_credits} credit{'s' if saved_credits != 1 else ''}"
                     + (f" ({new_tracked} newly tracked, so their reminders run)" if new_tracked else "")
                     + (f", with ${topped:,.0f} of use the statement hadn't shown" if topped else ""))
    if saved_perks:
        parts.append(f"{saved_perks} perk{'s' if saved_perks != 1 else ''}")
    if saved_offers:
        parts.append(f"{saved_offers} offer{'s' if saved_offers != 1 else ''}")
    if not parts:
        raise ToolError("I couldn't save any of it: each credit needs a name, a dollar amount and how often it "
                        "resets; each offer needs where and what it gives.")
    return (f"Saved for {card} from {SOURCE} ({_nice(seen)}): " + ", ".join(parts) + ". They're on the Cards page "
            "under My cards. I only read what the screens show; your card's terms win.")


def _top_up(b: Benefits, tracked: dict, used, used_year, seen: str, today: date) -> float:
    """The app's own count of use tops up what the statement shows: only the difference is added, never the same
    dollar twice. Returns the dollars added."""
    db, added = b.memory.db, 0.0
    if used is not None:
        have = b.status(tracked, today)["used"]
        more = round(min(used, tracked["amount"]) - have, 2)
        if more > 0.005:
            db.execute("INSERT INTO fin_benefit_uses (benefit_id, day, amount, note) VALUES (?, ?, ?, ?)",
                       (tracked["id"], seen, more, f"from {SOURCE}"))
            added += more
    if used_year is not None:
        have = b._used_this_year(tracked, today)
        more = round(used_year - have, 2)
        if more > 0.005:
            start, _ = period_bounds(tracked, today)
            before = start - timedelta(days=1)       # earlier periods of this year, not the current one
            day = before.isoformat() if before.year == today.year else seen
            db.execute("INSERT INTO fin_benefit_uses (benefit_id, day, amount, note) VALUES (?, ?, ?, ?)",
                       (tracked["id"], day, more, f"earlier this year, from {SOURCE}"))
            added += more
    return added


def offers(memory: Memory, card: str = "", today: date | None = None) -> list[dict]:
    """Offers still running (or with no end date known), soonest to end first."""
    _ready(memory)
    today = today or local_now().date()
    out = []
    for r in memory.db.execute("SELECT * FROM fin_card_offers ORDER BY expires = '', expires, merchant"):
        o = dict(r)
        if card and _key(o["card"]) != _key(card):
            continue
        if o["expires"] and o["expires"] < today.isoformat():
            continue
        o["days_left"] = (date.fromisoformat(o["expires"]) - today).days if o["expires"] else None
        o["added"] = bool(o["added"])
        out.append(o)
    return out


def offer_alerts(memory: Memory, today: date | None = None) -> list[dict]:
    """An added offer about to end: said 3 days and 1 day before, each once. Ended offers are cleared out."""
    _ready(memory)
    today = today or local_now().date()
    memory.db.execute("DELETE FROM fin_card_offers WHERE expires != '' AND expires < ?",
                      ((today - timedelta(days=KEEP_ENDED_DAYS)).isoformat(),))
    memory.db.commit()
    out = []
    for o in offers(memory, today=today):
        if not o["added"] or o["days_left"] is None:
            continue
        due = [d for d in OFFER_DAYS if o["days_left"] <= d]
        mark = f"d{min(due)}" if due else ""
        if not mark or mark in o["told"].split(","):
            continue
        when = "today" if o["days_left"] == 0 else f"in {o['days_left']} day{'s' if o['days_left'] != 1 else ''}"
        out.append({"id": o["id"], "mark": mark,
                    "text": f"⏳ An offer on your {o['card']} ends {when}: {o['merchant']}, {o['text'].rstrip('.')}. "
                            "Only if you were going to buy there anyway."})
    return out


def told_offer(memory: Memory, alert: dict) -> None:
    row = memory.db.execute("SELECT told FROM fin_card_offers WHERE id = ?", (alert["id"],)).fetchone()
    if row:
        told = ",".join(sorted(set(filter(None, row["told"].split(","))) | {alert["mark"]}))
        memory.db.execute("UPDATE fin_card_offers SET told = ? WHERE id = ?", (told, alert["id"]))
        memory.db.commit()
