"""MyDay learns from the owner's feedback, and asks before each rule.

Feedback comes three ways: a button on each item in MyDay (Done, Hide, Not part of a trip, Not urgent, a different
group), a short review at the end of the day ("Anything wrong or missing today?"), and chat ("that Optum thing
isn't travel"). The item the owner touched changes at once. When the correction could apply to more than that one
item, Buddy words a rule and asks first: "Treat emails from americanexpress.com that say 'we've received your
payment' as not urgent?" Only a yes makes it a rule; a no is remembered, so the same rule isn't asked again.
Rules show in MyDay ("What Buddy learned"), each with how many days it was used, and Undo.

Rules
  mail_calm   sender + words: never urgent, never "needs you"
  mail_hide   sender + words: left out of MyDay
  mail_group  a sender: always in this group (Family, Work, Finance...)
  not_trip    a word: bookings with it are never part of a trip
  hide        kind + words: an item like this never shows in MyDay

The review and chat text is read by code first: the items it names (by their words) and what to do with them.
Each thing it finds is a suggestion that waits for the owner's yes too ("Take 'Optum' out of your trips?"). When
code can't place it and the text has nothing about health, Claude reads it with the day's items (health ones only
as "a private appointment") and suggests the corrections, each still waiting for a yes. Text about health is read
by code only (the Privacy Gateway). Everything stays on the owner's server; feedback is kept a year.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone

from .memory import Memory
from .tools import ToolError, local_now

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS myday_feedback (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    day TEXT NOT NULL,
    source TEXT NOT NULL,               -- button | review | chat
    action TEXT NOT NULL,               -- done | hide | not_trip | not_urgent | group | review
    target TEXT NOT NULL DEFAULT '',    -- the item's key
    title TEXT NOT NULL DEFAULT '',
    value TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT ''       -- the owner's own words (review, chat)
);
CREATE TABLE IF NOT EXISTS myday_rules (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,                 -- mail_calm | mail_hide | mail_group | not_trip | hide | item
    match TEXT NOT NULL DEFAULT '',     -- sender|words, kind|words, or a word
    value TEXT NOT NULL DEFAULT '',     -- a group; for an item suggestion, the action
    target TEXT NOT NULL DEFAULT '',    -- an item suggestion's item ('' for a rule)
    title TEXT NOT NULL DEFAULT '',     -- an item suggestion's item, as shown
    extra TEXT NOT NULL DEFAULT '{}',   -- an item suggestion's sender and kind, for the rule after it
    said TEXT NOT NULL,                 -- the question, as asked
    status TEXT NOT NULL,               -- asked | yes | no | undone | done
    source TEXT NOT NULL DEFAULT '',
    uses INTEGER NOT NULL DEFAULT 0,    -- the days it was used
    used_on TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    decided_at TEXT NOT NULL DEFAULT '',
    UNIQUE (kind, match, value, target)
);
CREATE TABLE IF NOT EXISTS myday_marks (
    key TEXT PRIMARY KEY,               -- calm:mail:<id> | group:mail:<id>
    value TEXT NOT NULL,
    at TEXT NOT NULL
);
"""
ACTIONS = ("done", "hide", "not_trip", "not_urgent", "group")
REVIEWED = "myday:reviewed"            # the day the owner last answered the review
REVIEW_FROM = 18                       # the review shows from 6 pm
KEEP_DAYS = 365
STOP = {"the", "and", "for", "you", "your", "our", "with", "from", "that", "this", "has", "have", "was", "are", "is",
        "been", "of", "to", "in", "on", "at", "a", "an", "it", "be", "we", "us", "my", "me", "fwd", "re", "fw", "not",
        "isn't", "it's", "today", "tomorrow", "thing", "one", "email", "mail", "item", "bill"}
DATES = {"jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec", "january",
         "february", "march", "april", "june", "july", "august", "september", "october", "november", "december",
         "mon", "tue", "wed", "thu", "fri", "sat", "sun", "monday", "tuesday", "wednesday", "thursday", "friday",
         "saturday", "sunday", "am", "pm"}
CONSUMER = re.compile(r"(?i)^(gmail|googlemail|yahoo|ymail|hotmail|outlook|live|msn|icloud|me|mac|aol|proton(mail)?|"
                      r"pm|gmx|zoho|mail|yandex|rediffmail)\.")
GROUP_NAMES = ("Family", "Work", "Finance", "Home", "Kids & school", "Travel", "Health", "Other")


def _ready(memory: Memory) -> None:
    from . import myday  # noqa: PLC0415
    myday._ready(memory)
    memory.db.executescript(SCHEMA)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z][a-z'&]+", re.sub(r"\$?\d[\d,.:/]*", " ", str(text or "").lower()))


def phrase(text: str, n: int = 6) -> str:
    """A subject or title as a rule's words, without numbers and amounts: "Your bill payment of $1,000.00 was made to
    Con Edison" -> "your bill payment of was made"."""
    words = [w for w in _words(re.sub(r"^\s*(?:re|fwd?|fw)\s*:\s*", "", str(text or ""), flags=re.I))
             if w not in DATES]
    return " ".join(words[:n])


def _key_words(p: str) -> set[str]:
    return {w for w in _words(p) if len(w) > 2 and w not in STOP} or set(_words(p))


def _like(p: str, text: str) -> bool:
    """Every word of the rule's phrase that counts is in the text."""
    want = _key_words(p)
    return bool(want) and want <= set(_words(text))


def sender_of(raw: str) -> str:
    """The part of a sender a rule keys on: the domain, or the whole address for a personal mailbox."""
    m = re.search(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)", str(raw or "").lower())
    if not m:
        return ""
    domain = m.group(1)
    return m.group(0) if CONSUMER.match(domain) else domain


def _sender_matches(rule_sender: str, raw: str) -> bool:
    raw = str(raw or "").lower()
    if not rule_sender:
        return False
    if "@" in rule_sender:
        return rule_sender in raw
    m = re.search(r"@([\w.-]+)", raw)
    return bool(m) and (m.group(1) == rule_sender or m.group(1).endswith("." + rule_sender))


# --- the rules in use ----------------------------------------------------------------------------------------------
def _active(memory: Memory, kind: str) -> list[dict]:
    try:
        return [dict(r) for r in memory.db.execute(
            "SELECT id, match, value, used_on FROM myday_rules WHERE status = 'yes' AND kind = ?", (kind,))]
    except Exception:  # noqa: BLE001 - not made yet
        return []


def _used(memory: Memory, rule: dict) -> None:
    today = local_now().date().isoformat()
    if rule.get("used_on") != today:
        memory.db.execute("UPDATE myday_rules SET uses = uses + 1, used_on = ? WHERE id = ? AND used_on != ?",
                          (today, rule["id"], today))
        memory.db.commit()
        rule["used_on"] = today


def not_trip(memory: Memory, x: dict) -> bool:
    """A booking the owner's rules keep out of trips."""
    text = " ".join(str(x.get(k) or "") for k in ("title", "provider", "city"))
    for r in _active(memory, "not_trip"):
        if _like(r["match"], text):
            _used(memory, r)
            return True
    return False


def hidden(memory: Memory, kind: str, title: str) -> bool:
    """An agenda item the owner's rules leave out of MyDay."""
    for r in _active(memory, "hide"):
        k, _, words = r["match"].partition("|")
        if (not k or k == kind) and _like(words, title):
            _used(memory, r)
            return True
    return False


def mail(memory: Memory, key: str, raw_from: str, subject: str) -> dict:
    """What the owner's corrections and rules say about one email: hide it, calm it (not urgent), or its group."""
    out = {"hide": False, "calm": False, "group": ""}
    try:
        marks = {r["key"]: r["value"] for r in memory.db.execute(
            "SELECT key, value FROM myday_marks WHERE key IN (?, ?)", (f"calm:{key}", f"group:{key}"))}
    except Exception:  # noqa: BLE001
        marks = {}
    out["calm"] = f"calm:{key}" in marks
    out["group"] = marks.get(f"group:{key}", "")
    for kind in ("mail_hide", "mail_calm"):
        for r in _active(memory, kind):
            who, _, words = r["match"].partition("|")
            if _sender_matches(who, raw_from) and (not words or _like(words, subject)):
                out["hide" if kind == "mail_hide" else "calm"] = True
                _used(memory, r)
    if not out["group"]:
        for r in _active(memory, "mail_group"):
            if _sender_matches(r["match"], raw_from):
                out["group"] = r["value"]
                _used(memory, r)
                break
    return out


# --- feedback on one item, and the rule it might teach ---------------------------------------------------------------
def _ask(memory: Memory, kind: str, match: str, said: str, value: str = "", source: str = "button", target: str = "",
         title: str = "", extra: dict | None = None) -> dict | None:
    """Save a question for the owner, unless the same one was asked before (whatever they said)."""
    if not match and not target:
        return None
    cur = memory.db.execute(
        "INSERT OR IGNORE INTO myday_rules (kind, match, value, target, title, extra, said, status, source, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 'asked', ?, ?)",
        (kind, match[:200], value[:60], target[:160], title[:200], json.dumps(extra or {}), said[:300], source,
         _now()))
    memory.db.commit()
    if not cur.rowcount:
        row = memory.db.execute("SELECT * FROM myday_rules WHERE kind = ? AND match = ? AND value = ? AND target = ?",
                                (kind, match[:200], value[:60], target[:160])).fetchone()
        return _row(row) if row and row["status"] == "asked" else None
    return _row(memory.db.execute("SELECT * FROM myday_rules WHERE id = ?", (cur.lastrowid,)).fetchone())


def _row(r) -> dict:
    return {"id": r["id"], "kind": r["kind"], "said": r["said"], "status": r["status"], "uses": r["uses"],
            "item": r["target"] != "", "created": r["created_at"][:10], "decided": (r["decided_at"] or "")[:10]}


def _rule_for(memory: Memory, action: str, title: str, value: str, sender: str, kind: str, source: str) -> dict | None:
    """The rule a correction on one item might teach, worded as a question."""
    words = phrase(title)
    who = sender_of(sender)
    if action == "not_urgent" and who and words:
        return _ask(memory, "mail_calm", f"{who}|{words}", f"Treat emails from {who} that say “{words}” as not urgent "
                    "from now on?", source=source)
    if action == "hide" and who and words:
        return _ask(memory, "mail_hide", f"{who}|{words}", f"Leave emails from {who} that say “{words}” out of MyDay "
                    "from now on?", source=source)
    if action == "hide" and words and not who:
        return _ask(memory, "hide", f"{kind}|{words}", f"Hide things like “{words}” from MyDay from now on?",
                    source=source)
    if action == "group" and who and value:
        return _ask(memory, "mail_group", who, f"Always put email from {who} in {value}?", value=value, source=source)
    if action == "not_trip":
        word = next((w for w in _words(title) if len(w) > 2 and w not in STOP), "")
        if word:
            return _ask(memory, "not_trip", word, f"Never add bookings with “{word}” to your trips?", source=source)
    return None


def act(memory: Memory, action: str, target: str, title: str = "", value: str = "", sender: str = "", kind: str = "",
        source: str = "button") -> dict:
    """The owner's correction on one item, made now; and the rule Buddy would like to learn from it, asked (it
    isn't used until they say yes)."""
    from . import myday  # noqa: PLC0415
    _ready(memory)
    action, target = str(action or ""), str(target or "")[:160]
    if action not in ACTIONS:
        raise ToolError(f"Say one of: {', '.join(ACTIONS)}.")
    if not target:
        raise ToolError("Which item? (its key)")
    if action == "group" and value not in GROUP_NAMES:
        raise ToolError(f"Which group: {', '.join(GROUP_NAMES)}?")
    memory.db.execute("INSERT INTO myday_feedback (at, day, source, action, target, title, value) VALUES "
                      "(?, ?, ?, ?, ?, ?, ?)", (_now(), local_now().date().isoformat(), source, action, target,
                                               str(title)[:200], str(value)[:60]))
    if action == "done":
        myday.mark(memory, target)
        said = "Done."
        if target.startswith("msgplan:"):  # a plan from a message, ticked: the owner went (Health, memory)
            from . import msgplans  # noqa: PLC0415
            said = msgplans.went(memory, int(target.split(":")[1]), True)
    elif action == "hide":
        myday.mark(memory, f"hide:{target}")
        if target.startswith("mail:"):
            myday.mark(memory, target)
        said = "Hidden."
    elif action == "not_trip":
        myday.mark(memory, f"out:{target}")
        said = "Taken out of your trips."
    else:
        memory.db.execute("INSERT OR REPLACE INTO myday_marks (key, value, at) VALUES (?, ?, ?)",
                          (f"{'calm' if action == 'not_urgent' else 'group'}:{target}", value or "1", _now()))
        said = "Not urgent." if action == "not_urgent" else f"Moved to {value}."
    memory.db.commit()
    return {"said": said, "ask": _rule_for(memory, action, title, value, sender, kind, source)}


def undo_item(memory: Memory, action: str, target: str) -> dict:
    """Put one item back the way it was."""
    from . import myday  # noqa: PLC0415
    _ready(memory)
    key = {"done": target, "hide": f"hide:{target}", "not_trip": f"out:{target}"}.get(action)
    if key:
        myday.mark(memory, key, False)
    else:
        memory.db.execute("DELETE FROM myday_marks WHERE key = ?",
                          (f"{'calm' if action == 'not_urgent' else 'group'}:{target}",))
        memory.db.commit()
    return {"said": "Put back."}


# --- the questions and the rules -------------------------------------------------------------------------------------
def asked(memory: Memory) -> list[dict]:
    _ready(memory)
    return [_row(r) for r in memory.db.execute("SELECT * FROM myday_rules WHERE status = 'asked' ORDER BY id DESC "
                                               "LIMIT 12")]


def learned(memory: Memory) -> list[dict]:
    _ready(memory)
    return [_row(r) for r in memory.db.execute("SELECT * FROM myday_rules WHERE status = 'yes' AND target = '' "
                                               "ORDER BY id DESC")]


def decide(memory: Memory, rule_id: int, yes: bool) -> dict:
    """The owner's answer to a question. A yes to an item suggestion makes that correction (which may ask a rule
    in turn); a yes to a rule starts using it."""
    _ready(memory)
    r = memory.db.execute("SELECT * FROM myday_rules WHERE id = ?", (int(rule_id),)).fetchone()
    if r is None or r["status"] != "asked":
        raise ToolError("That question was already answered.")
    follow = None
    status = "no"
    if yes and r["kind"] == "item":
        extra = json.loads(r["extra"] or "{}")
        follow = act(memory, r["value"], r["target"], r["title"], extra.get("value", ""), extra.get("sender", ""),
                     extra.get("kind", ""), r["source"] or "review")["ask"]
        status = "done"
    elif yes:
        status = "yes"
    memory.db.execute("UPDATE myday_rules SET status = ?, decided_at = ? WHERE id = ?", (status, _now(), r["id"]))
    memory.db.commit()
    said = ("Done." if r["kind"] == "item" else "Learned: I'll do that from now on. Undo it any time in MyDay.") if yes \
        else "OK, I won't."
    return {"said": said, "ask": follow}


def undo(memory: Memory, rule_id: int) -> dict:
    _ready(memory)
    n = memory.db.execute("UPDATE myday_rules SET status = 'undone', decided_at = ? WHERE id = ? AND status = 'yes'",
                          (_now(), int(rule_id))).rowcount
    memory.db.commit()
    if not n:
        raise ToolError("No such rule in use.")
    return {"said": "Undone: I've stopped using that rule."}


# --- the review and chat: the owner's own words ------------------------------------------------------------------------
NOT_TRIP = re.compile(r"(?i)\b(not (?:a |part of (?:the |my |a )?)?trip|isn'?t (?:travel|a trip|part of)|not travel|"
                      r"nothing to do with (?:the |my )?trip|not (?:a )?travel)")
CALM = re.compile(r"(?i)\b(not urgent|isn'?t urgent|no(?:thing)? to do|no action|don'?t need (?:to )?(?:do|reply)|"
                  r"already paid|was paid|paid already|just a confirmation|only a confirmation|ignore)")
DONE = re.compile(r"(?i)\b(done|did it|finished|completed|handled|took care|i paid|paid it|called them)\b")
HIDE = re.compile(r"(?i)\b(don'?t show|hide|remove|not needed|irrelevant|spam|junk|shouldn'?t (?:be|show)|"
                  r"wrong|not mine|not for me)\b")
GROUP = re.compile(r"(?i)\b(?:is|are|should be|in|to|under)\s+(family|work|finance|home|travel|health|kids)\b")
HOME = re.compile(r"(?i)\b(?:my )?home (?:airport |city )?is ([A-Za-z][\w .()-]{1,40})|\bi live in ([A-Za-z][\w .-]{1,40})")
FINE = re.compile(r"(?i)^\s*(all good|fine|good|great|ok(ay)?|nothing|no|none|perfect|looks good|all fine)[.! ]*$")
MISSING = re.compile(r"(?i)\b(missing|forgot|not there|didn'?t show|isn'?t (?:there|showing)|where is|no sign of)\b")
AI_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["suggestions"], "properties": {
    "suggestions": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                               "required": ["action", "item"], "properties": {
                                                   "action": {"type": "string", "enum": list(ACTIONS)},
                                                   "item": {"type": "string"},
                                                   "group": {"type": "string", "enum": list(GROUP_NAMES) + [""]}}}}}}
AI_PROMPT = """The owner of a personal assistant wrote feedback about their day's list. Match it to the items it is \
about and say what they want done with each: done (they did it), hide (it shouldn't show), not_trip (it isn't part \
of a trip), not_urgent (an email that needs nothing from them), group (an email in the wrong group: give the group). \
Only items from the list, by their id; nothing they didn't say. An empty list when nothing matches.

Items:
{items}

Their feedback: {text}"""


def _candidates(memory: Memory, today: date) -> list[dict]:
    """The things the owner may be talking about: today's and tomorrow's items, trip bookings, email that needs them."""
    from . import myday  # noqa: PLC0415
    out = []
    try:
        for d in myday.agenda(memory, today, today + timedelta(days=1), today)["days"]:
            for i in d["items"]:
                out.append({"id": i["key"], "title": i["title"], "kind": i["kind"], "area": i["area"],
                            "detail": i["detail"], "trip": i["kind"] == "trip" or i["source"] == "Your bookings"})
        for t in myday.trips(memory, today):
            for x in t["items"]:
                out.append({"id": x["id"], "title": x["title"], "kind": x["kind"], "area": "travel", "detail": "",
                            "trip": True})
        for g in myday.attention(memory)["groups"]:
            for m in g["emails"]:
                out.append({"id": m["key"], "title": m["subject"], "kind": "email", "area": g["group"].lower(),
                            "detail": m["from"], "sender": m.get("address", ""), "group": g["group"], "trip": False})
    except Exception:  # noqa: BLE001
        log.debug("myday review: items unavailable", exc_info=True)
    seen, uniq = set(), []
    for c in out:
        if c["id"] not in seen:
            seen.add(c["id"])
            uniq.append(c)
    return uniq


def _named(text: str, items: list[dict]) -> list[dict]:
    """The items the text names: the most of their own words (4 letters or more) in it."""
    said = set(_words(text))
    scored = []
    for i in items:
        own = {w for w in _words(f"{i['title']} {i['detail']}") if len(w) >= 4 and w not in STOP}
        hit = len(own & said)
        if hit:
            scored.append((hit, i))
    if not scored:
        return []
    best = max(h for h, _ in scored)
    return [i for h, i in scored if h == best][:3]


def _suggest_item(memory: Memory, action: str, i: dict, source: str, group: str = "") -> dict | None:
    what = {"done": f"Mark “{i['title']}” done?", "hide": f"Hide “{i['title']}”?",
            "not_trip": f"Take “{i['title']}” out of your trips?",
            "not_urgent": f"Treat “{i['title']}” from {i['detail']} as not urgent?",
            "group": f"Move “{i['title']}” from {i['detail']} to {group}?"}[action]
    return _ask(memory, "item", "", what, value=action, source=source, target=i["id"], title=i["title"],
                extra={"sender": i.get("sender", ""), "kind": i["kind"], "value": group})


def _by_code(memory: Memory, text: str, items: list[dict], source: str) -> list[dict]:
    from . import myday  # noqa: PLC0415
    out = []
    home = HOME.search(text)
    if home:
        where = (home.group(1) or home.group(2) or "").strip(" .")
        if where:
            q = _ask(memory, "item", "", f"Set your home to {myday.place_name(where)}, so trips start and end there?",
                     value="home", source=source, target=f"home:{where.lower()}", title=where)
            if q:
                out.append(q)
    for i in _named(text, items):
        group = GROUP.search(text)
        if NOT_TRIP.search(text) and i["trip"]:
            action = "not_trip"
        elif i["kind"] == "email" and group:
            action = "group"
        elif i["kind"] == "email" and CALM.search(text):
            action = "not_urgent"
        elif DONE.search(text) and not HIDE.search(text):
            action = "done"
        elif HIDE.search(text) or CALM.search(text) or NOT_TRIP.search(text):
            action = "hide"
        else:
            continue
        g = next((n for n in GROUP_NAMES if group and n.lower().startswith(group.group(1).lower())), "")
        if action == "group" and not g:
            continue
        q = _suggest_item(memory, action, i, source, g)
        if q:
            out.append(q)
    return out


async def _by_claude(memory: Memory, text: str, items: list[dict], source: str, ask=None) -> list[dict]:
    """Claude matches the words to the day's items (health ones only as a private appointment, never the owner's
    health text: that is read by code only)."""
    from . import myday  # noqa: PLC0415
    shown = []
    for n, i in enumerate(items[:60]):
        private = i["area"] == "health" or myday.HEALTH_WORDS.search(f"{i['title']} {i['detail']}")
        shown.append({"id": str(n), "kind": i["kind"], "title": "A private appointment" if private else i["title"],
                      "from": "" if private else i["detail"]})
    prompt = AI_PROMPT.format(items="\n".join(json.dumps(s, ensure_ascii=False) for s in shown), text=text[:1500])
    if ask is not None:
        got = await ask(prompt)
    else:
        import time  # noqa: PLC0415
        from . import usage  # noqa: PLC0415
        from .agent import fallback_kwargs  # noqa: PLC0415
        from .config import claude_client, settings  # noqa: PLC0415
        model = settings.chat_model
        started = time.monotonic()
        r = await claude_client().beta.messages.create(
            model=model, max_tokens=1_000, messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": AI_SCHEMA}},
            **fallback_kwargs(model))
        if hasattr(r, "usage"):
            usage.record(memory, r.model, r.usage, purpose="myday:feedback", response=r, started=started)
        if r.stop_reason == "refusal":
            return []
        try:
            got = json.loads("".join(b.text for b in r.content if getattr(b, "type", "") == "text"))
        except json.JSONDecodeError:
            return []
    out = []
    for s in (got or {}).get("suggestions") or []:
        try:
            i = items[int(s.get("item"))]
        except (TypeError, ValueError, IndexError):
            continue
        action = s.get("action")
        if action not in ACTIONS or (action == "not_urgent" and i["kind"] != "email") or \
                (action == "group" and (i["kind"] != "email" or s.get("group") not in GROUP_NAMES)) or \
                (action == "not_trip" and not i["trip"]):
            continue
        q = _suggest_item(memory, action, i, source, s.get("group", ""))
        if q:
            out.append(q)
    return out


async def review(memory: Memory, text: str, source: str = "review", now: datetime | None = None, ask=None) -> dict:
    """The owner's own words about MyDay (the evening review, or chat): kept, and turned into suggestions, each
    waiting for their yes."""
    from . import myday  # noqa: PLC0415
    _ready(memory)
    now = now or local_now()
    text = str(text or "").strip()[:2000]
    today = now.date()
    memory.db.execute("INSERT INTO myday_feedback (at, day, source, action, note) VALUES (?, ?, ?, 'review', ?)",
                      (_now(), today.isoformat(), source, text))
    memory.db.commit()
    if source == "review":
        memory.set(REVIEWED, today.isoformat())
    if not text or FINE.match(text):
        return {"said": "Thanks: glad it was right.", "asks": []}
    items = _candidates(memory, today)
    asks = _by_code(memory, text, items, source)
    if not asks and not myday.HEALTH_WORDS.search(text):
        try:
            asks = await _by_claude(memory, text, items, source, ask)
        except Exception:  # noqa: BLE001 - Claude unavailable: the owner's words are kept for the buttons
            log.debug("myday review: Claude unavailable", exc_info=True)
    if asks:
        said = "Here's what I'd change: say yes to each one you want."
    elif MISSING.search(text):
        said = ("Noted what's missing. If it came by email, I'll pick it up when I read your email next (Trips → Read "
                "my booking emails now does it at once); anything else, tell me in chat and I'll add it.")
    else:
        said = ("Thanks, I've kept it. I couldn't tell which item you meant: tap the item and use its buttons, or "
                "name it (\"the Optum one isn't travel\").")
    return {"said": said, "asks": asks}


def review_due(memory: Memory, now: datetime | None = None) -> dict | None:
    """The evening question, until it's answered."""
    now = now or local_now()
    if now.hour < REVIEW_FROM or (memory.get(REVIEWED) or "") == now.date().isoformat():
        return None
    return {"title": "How did MyDay do today?", "asked": "Anything wrong, missing or not needed?",
            "hint": "\"The Optum one isn't travel\", \"Chase payment emails aren't urgent\", \"Neha is family\"."}


def decide_home(memory: Memory, rule_id: int, yes: bool) -> dict | None:
    """A yes to "Set your home to ...?" (kept apart: it changes trips, not an item)."""
    from . import myday  # noqa: PLC0415
    r = memory.db.execute("SELECT * FROM myday_rules WHERE id = ?", (int(rule_id),)).fetchone()
    if r is None or r["value"] != "home" or r["status"] != "asked":
        return None
    memory.db.execute("UPDATE myday_rules SET status = ?, decided_at = ? WHERE id = ?",
                      ("done" if yes else "no", _now(), r["id"]))
    memory.db.commit()
    return {"said": myday.set_home(memory, r["title"]) if yes else "OK, I won't.", "ask": None}


def answer(memory: Memory, rule_id: int, yes: bool) -> dict:
    return decide_home(memory, rule_id, yes) or decide(memory, rule_id, yes)


def view(memory: Memory, now: datetime | None = None) -> dict:
    """For the page: the questions waiting, the rules in use, and the evening review."""
    return {"asks": asked(memory), "learned": learned(memory), "review": review_due(memory, now)}


def purge(memory: Memory, today: date | None = None) -> int:
    _ready(memory)
    cut = ((today or local_now().date()) - timedelta(days=KEEP_DAYS)).isoformat()
    n = memory.db.execute("DELETE FROM myday_feedback WHERE day < ?", (cut,)).rowcount
    n += memory.db.execute("DELETE FROM myday_rules WHERE status IN ('done', 'no', 'undone') AND decided_at < ?",
                           (cut,)).rowcount
    n += memory.db.execute("DELETE FROM myday_marks WHERE at < ?", (cut,)).rowcount
    memory.db.commit()
    return n
