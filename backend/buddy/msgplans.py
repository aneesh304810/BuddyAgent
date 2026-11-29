"""Plans in the owner's messages: sessions, classes, appointments and meet-ups ("Neha or Aneesh meets Yohan at 10 am
on Tuesday"), read from every chat message they get (WhatsApp, Messages, Signal, Telegram) and other notifications.

Claude reads the messages (personal details go to Claude only, as before; the Privacy Gateway cuts anything about
health first) with what Buddy already knows about the people in them, so "meets Yohan" is known as strength
training once Buddy knows Yohan is the trainer. Each plan says when, with whom, what kind (workout, medical, class,
social, errand, kids) and whose it is: the owner's, someone else's (Advaitha's slot), or unclear ("Neha or
Aneesh").

  Whose       unclear -> Buddy asks once ("Is Tuesday 10:00 with Yohan you or Neha?") and remembers the answer; the
              same person, weekday and time decided the same way twice is decided by itself after that. Someone
              else's plan is remembered, with no reminders.
  Reminders   the evening before (from 7 pm) and an hour before, for the owner's plans (and unclear ones).
  After       half an hour after it ends: "Did you go to strength training with Yohan?". A yes: done in MyDay;
              a strength workout counts in Health's week (with Oura's workout when the ring saw it); a doctor,
              dentist or lab visit is kept in Health as attended (private, never in Buddy's memory for Claude);
              other plans go into Buddy's memory ("went to ... with ...") so it learns the owner's routine. "Neha
              went" makes it Neha's. A no: noted as missed.
  By voice    "I went to strength training", "I didn't go to Yohan today", "it's me" / "Neha's going" are read by
              Buddy's code (daytalk.py).
Kept 400 days.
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
CREATE TABLE IF NOT EXISTS msg_plans (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    day TEXT NOT NULL,                    -- YYYY-MM-DD
    time TEXT NOT NULL DEFAULT '',        -- HH:MM
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'other',   -- workout | medical | class | social | errand | kids | other
    with_who TEXT NOT NULL DEFAULT '',
    place TEXT NOT NULL DEFAULT '',
    minutes INTEGER NOT NULL DEFAULT 60,
    whose TEXT NOT NULL DEFAULT '',       -- me | a person's name | '' (not known yet)
    candidates TEXT NOT NULL DEFAULT '[]',
    note TEXT NOT NULL DEFAULT '',        -- the message's own words, short
    source TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'planned',  -- planned | went | missed | cancelled
    said TEXT NOT NULL DEFAULT '[]',      -- noted | who | eve | hour | after
    oura TEXT NOT NULL DEFAULT '',        -- the ring's workout that matched, as said
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""
KINDS = ("workout", "medical", "class", "social", "errand", "kids", "other")
KEEP_DAYS = 400
EVENING_FROM = 19
STRENGTH = re.compile(r"(?i)strength|weights?|resistance|lifting|gym|trainer|personal training|crossfit|kettlebell|"
                      r"calisthenics|bodyweight|pilates|functional")
ME = re.compile(r"(?i)^\s*(?:me|i|i am|i'm|i'll|i will|mine|it's me|it is me|myself|i'm going|i am going|both|"
                r"both of us|we both)\b")


def _ready(memory: Memory) -> None:
    memory.db.executescript(SCHEMA)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _owner() -> str:
    try:
        from .config import settings  # noqa: PLC0415
        return (settings.user_name or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _is_me(name: str) -> bool:
    name = str(name or "").strip().lower()
    owner = _owner().lower()
    return name in ("me", "i", "owner", "you", "the owner") or bool(owner and (name == owner or
                                                                                name == owner.split()[0]))


def _row(r) -> dict:
    d = dict(r)
    d["candidates"] = json.loads(d.get("candidates") or "[]")
    d["said"] = json.loads(d.get("said") or "[]")
    return d


def _get(memory: Memory, plan_id: int) -> dict:
    _ready(memory)
    r = memory.db.execute("SELECT * FROM msg_plans WHERE id = ?", (int(plan_id),)).fetchone()
    if r is None:
        raise ToolError("No such plan.")
    return _row(r)


def _said(memory: Memory, p: dict, what: str) -> None:
    said = list(dict.fromkeys([*p["said"], what]))
    memory.db.execute("UPDATE msg_plans SET said = ?, updated_at = ? WHERE id = ?", (json.dumps(said), _now(), p["id"]))
    memory.db.commit()
    p["said"] = said


def _start(p: dict) -> datetime | None:
    if not p["time"]:
        return None
    try:
        from .tools import user_tz  # noqa: PLC0415
        return datetime.fromisoformat(f"{p['day']}T{p['time']}").replace(tzinfo=user_tz())
    except ValueError:
        return None


def _when(p: dict, today: date) -> str:
    d = date.fromisoformat(p["day"])
    day = "today" if d == today else "tomorrow" if d == today + timedelta(days=1) else d.strftime("%a %b %-d")
    return f"{day} at {p['time']}" if p["time"] else day


def people_context(memory: Memory, limit: int = 30) -> str:
    """What Buddy knows about the people in the owner's messages (its notes "About ..."), for reading new ones."""
    try:
        rows = memory.db.execute("SELECT title, text FROM brain_notes WHERE title LIKE 'About %' ORDER BY id DESC "
                                 "LIMIT ?", (limit,)).fetchall()
    except Exception:  # noqa: BLE001
        return ""
    return "\n".join(f"- {r['title'][6:]}: {r['text'][:160]}" for r in rows)


def role_of(memory: Memory, who: str) -> str:
    """What the owner said or Buddy's memory says about one person ("Yohan: strength trainer.")."""
    if not who:
        return ""
    known = _people(memory).get(who.lower())
    if known:
        return f"{who}: {known['role']}."
    try:
        return " ".join(r["text"] for r in memory.db.execute("SELECT text FROM brain_notes WHERE title = ?",
                                                              (f"About {who}",)))
    except Exception:  # noqa: BLE001
        return ""


def pattern(memory: Memory, with_who: str, day: str, time: str) -> str:
    """Whose this usually is: the same person, weekday and time decided the same way the last two times."""
    if not with_who:
        return ""
    weekday = date.fromisoformat(day).weekday()
    rows = [r for r in memory.db.execute(
        "SELECT day, whose FROM msg_plans WHERE lower(with_who) = lower(?) AND time = ? AND whose != '' AND day < ? "
        "ORDER BY day DESC LIMIT 6", (with_who, time, day)) if date.fromisoformat(r["day"]).weekday() == weekday][:2]
    return rows[0]["whose"] if len(rows) == 2 and rows[0]["whose"] == rows[1]["whose"] else ""


def save(memory: Memory, p: dict, source: str) -> dict | None:
    """One plan from a message (Claude's reading of it). The same plan read again updates it; a cancelled one is
    marked cancelled. A promise saved for the same day and person before is dropped (it was this plan)."""
    _ready(memory)
    day = str(p.get("date") or "")[:10]
    try:
        date.fromisoformat(day)
    except ValueError:
        return None
    time = str(p.get("time") or "")[:5]
    time = time if re.fullmatch(r"\d{2}:\d{2}", time) else ""
    title = " ".join(str(p.get("title") or "").split())[:120]
    with_who = " ".join(str(p.get("with") or "").split())[:60]
    if not title:
        return None
    kind = p.get("activity") if p.get("activity") in KINDS else "other"
    known = _people(memory).get(with_who.lower()) if with_who else None
    if known and kind == "other":  # the owner said who this person is
        kind = known["kind"]
    for_whom = str(p.get("for_whom") or "").strip()
    candidates = [str(c).strip()[:40] for c in p.get("candidates") or [] if str(c).strip()][:4]
    whose = "me" if _is_me(for_whom) else "" if for_whom.lower() in ("", "unclear", "unknown") else for_whom[:40]
    if not whose and candidates and not any(_is_me(c) for c in candidates):
        whose = candidates[0] if len(candidates) == 1 else ""
    if not whose and not candidates:
        whose = "me"
    key = f"{day}|{time}|{(with_who or title).lower()}"
    now = _now()
    old = memory.db.execute("SELECT * FROM msg_plans WHERE key = ?", (key,)).fetchone()
    if old is None and not whose:
        whose = pattern(memory, with_who, day, time)
    status = "cancelled" if p.get("cancelled") else None
    if old is None:
        memory.db.execute(
            "INSERT INTO msg_plans (key, day, time, title, kind, with_who, place, minutes, whose, candidates, note, "
            "source, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (key, day, time, title, kind, with_who, str(p.get("place") or "")[:120],
             int(p.get("minutes") or 60) if 10 <= int(p.get("minutes") or 60) <= 480 else 60, whose,
             json.dumps([c for c in candidates if not _is_me(c)] + (["me"] if any(_is_me(c) for c in candidates) else [])),
             str(p.get("note") or "")[:200], source[:100], status or "planned", now, now))
    else:
        memory.db.execute("UPDATE msg_plans SET title = ?, kind = CASE WHEN ? != 'other' THEN ? ELSE kind END, "
                          "place = CASE WHEN ? != '' THEN ? ELSE place END, status = COALESCE(?, status), "
                          "updated_at = ? WHERE id = ?",
                          (title, kind, kind, str(p.get("place") or ""), str(p.get("place") or "")[:120], status, now,
                           old["id"]))
    role = " ".join(str(p.get("with_role") or "").split())[:80]
    if with_who and role:
        learn_person(memory, with_who, role, source)
    if with_who:  # the same plan, noted earlier as a promise: one place for it
        try:
            memory.db.execute("DELETE FROM map_commitments WHERE due = ? AND status = 'open' AND lower(what) LIKE ?",
                              (day, f"%{with_who.lower()}%"))
        except Exception:  # noqa: BLE001
            pass
    memory.db.commit()
    return _row(memory.db.execute("SELECT * FROM msg_plans WHERE key = ?", (key,)).fetchone())


def learn_person(memory: Memory, who: str, role: str, source: str = "") -> None:
    """Remember who someone is ("Yohan: strength trainer"), once, in Buddy's memory."""
    from .brain import Brain  # noqa: PLC0415
    brain = Brain(memory, embed=lambda t: None)  # makes its tables the first time
    have = memory.db.execute("SELECT 1 FROM brain_notes WHERE title = ? AND lower(text) LIKE ?",
                             (f"About {who}", f"%{role.lower()[:40]}%")).fetchone()
    if not have:
        brain.add_note("learned", f"About {who}", f"{who}: {role}.", source)


PEOPLE_KEY = "msgplans:people"   # {name: {"name", "role", "kind"}}: who people are, as the owner said (code only)
ROLES = r"trainer|coach|instructor|teacher|tutor|doctor|dentist|physio\w*|therapist|pediatrician|optometrist|" \
        r"chiropractor|nutritionist|dietitian|nanny|babysitter|cleaner|driver|accountant|lawyer|barber|stylist|" \
        r"hairdresser|mechanic|manager|boss|colleague|friend|neighbou?r"
ROLE_KIND = [(re.compile(r"(?i)doctor|dentist|physio|therap|pediatric|optometr|chiropract|nutrition|dietit|\bdr\b"),
              "medical"),
             (re.compile(r"(?i)strength|trainer|gym|fitness|yoga|pilates|swim|tennis|boxing|crossfit|running|coach"),
              "workout"),
             (re.compile(r"(?i)teacher|tutor|instructor|lesson"), "class")]


def _people(memory: Memory) -> dict:
    try:
        got = json.loads(memory.get(PEOPLE_KEY) or "{}")
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


def kind_for_role(role: str) -> str:
    return next((k for rx, k in ROLE_KIND if rx.search(role or "")), "other")


def tell_role(memory: Memory, who: str, role: str) -> str:
    """"Yohan is my strength trainer": kept (by code), plans with Yohan become strength training, and, unless it's
    about health (a doctor, a therapist), Buddy's memory has it for reading new messages."""
    _ready(memory)
    who, role = " ".join(who.split())[:60], " ".join(role.split()).strip(" .!")[:60]
    kind = kind_for_role(role)
    people = _people(memory)
    people[who.lower()] = {"name": who, "role": role, "kind": kind}
    memory.set(PEOPLE_KEY, json.dumps(people))
    if kind != "medical":  # who the owner's doctor is stays out of what Claude is given
        learn_person(memory, who, f"the owner's {role}", "the owner said")
    n = memory.db.execute("UPDATE msg_plans SET kind = ?, title = CASE WHEN ? = 'workout' AND lower(title) NOT LIKE "
                          "'%train%' AND lower(title) NOT LIKE '%session%' THEN ? ELSE title END, updated_at = ? "
                          "WHERE lower(with_who) = lower(?) AND kind = 'other' AND status = 'planned'",
                          (kind, kind, f"Strength training with {who}" if STRENGTH.search(role) else
                           f"Session with {who}", _now(), who)).rowcount
    memory.db.commit()
    said = f"Got it: {who} is your {role}."
    if kind == "workout":
        said += f" Sessions with {who} count as {'strength training' if STRENGTH.search(role) else 'workouts'} in Health."
    elif kind == "medical":
        said += " Kept by Buddy's code only; visits go to Health when you tell me you went."
    return said + (f" Updated {n} plan{'s' if n != 1 else ''} with {who}." if n else "")


# --- the owner's answers ----------------------------------------------------------------------------------------
def set_whose(memory: Memory, plan_id: int, text: str) -> str:
    """"It's me" / "Neha's going" / "both": whose the plan is; remembered for the same person, weekday and time."""
    p = _get(memory, plan_id)
    m = re.search(r"[A-Z][a-z]+", text or "")
    if ME.match(text or "") or (m and _is_me(m.group(0))):
        whose = "me"
    else:
        names = [c for c in p["candidates"] if c != "me"]
        whose = next((c for c in names if c.lower() in (text or "").lower()), "") or (m.group(0) if m else "")
    if not whose:
        return "Whose is it: yours, or someone else's? Say “me” or their name."
    memory.db.execute("UPDATE msg_plans SET whose = ?, updated_at = ? WHERE id = ?", (whose, _now(), p["id"]))
    memory.db.commit()
    if whose == "me":
        return (f"Got it: {p['title']} {_when(p, local_now().date())} is yours. I'll remind you the evening before "
                "and an hour before.")
    return f"Got it: it's {whose}'s. I won't remind you about it."


def _oura_workout(memory: Memory, p: dict) -> dict | None:
    try:
        from . import oura  # noqa: PLC0415
        oura._ready(memory)
        r = memory.db.execute("SELECT workouts FROM oura_daily WHERE day = ?", (p["day"],)).fetchone()
        got = json.loads(r["workouts"] or "[]") if r else []
    except Exception:  # noqa: BLE001
        return None
    start = _start(p)
    for w in got if isinstance(got, list) else []:
        at = str(w.get("start") or "")[11:16]
        if not start or not at or abs((int(at[:2]) * 60 + int(at[3:])) - (start.hour * 60 + start.minute)) <= 90:
            return w
    return None


def went(memory: Memory, plan_id: int, yes: bool, text: str = "") -> str:
    """The owner's answer to "Did you go?". A yes counts in Health (a strength workout, a doctor visit), MyDay and
    Buddy's memory; "Neha went" makes it hers; a no is noted as missed."""
    from . import myday  # noqa: PLC0415
    p = _get(memory, plan_id)
    m = re.search(r"\b([A-Z][a-z]+)\s+(?:went|did|took it|go)", text or "")
    if m and not _is_me(m.group(1)):
        memory.db.execute("UPDATE msg_plans SET whose = ?, status = 'went', updated_at = ? WHERE id = ?",
                          (m.group(1), _now(), p["id"]))
        memory.db.commit()
        return f"Got it: {m.group(1)} went. I'll remember that slot is {m.group(1)}'s."
    if not yes:
        memory.db.execute("UPDATE msg_plans SET status = 'missed', whose = CASE WHEN whose = '' THEN 'me' ELSE whose "
                          "END, updated_at = ? WHERE id = ?", (_now(), p["id"]))
        memory.db.commit()
        return f"OK: noted that you didn't go to {p['title']}."
    kind = p["kind"]
    if kind == "other" and STRENGTH.search(f"{text} {p['title']}"):
        kind = "workout"
    memory.db.execute("UPDATE msg_plans SET status = 'went', whose = 'me', kind = ?, updated_at = ? WHERE id = ?",
                      (kind, _now(), p["id"]))
    memory.db.commit()
    myday._ready(memory)
    myday.mark(memory, f"msgplan:{p['id']}")
    said = f"Great: {p['title']} is done."
    if kind == "workout":
        w = _oura_workout(memory, p)
        if w:
            mins = w.get("minutes") or w.get("duration_min") or ""
            cal = w.get("calories") or ""
            note = f"Oura saw it: {w.get('activity') or w.get('type') or 'a workout'}" + (
                f", {mins} min" if mins else "") + (f", {cal} kcal" if cal else "")
            memory.db.execute("UPDATE msg_plans SET oura = ? WHERE id = ?", (note, p["id"]))
            memory.db.commit()
            said += f" {note}."
        if STRENGTH.search(f"{text} {p['title']} {role_of(memory, p['with_who'])}" if not w else
                           f"{text} {p['title']} {w.get('activity') or w.get('type') or ''}"):
            from . import activity  # noqa: PLC0415
            activity.log_strength(memory, p["day"])
            said += " It counts as a strength session in Health's week."
        else:
            said += " It's in Health as a workout."
    elif kind == "medical":
        said += " Kept in Health as a visit you went to (private)."
    if kind != "medical":  # Buddy learns the routine; health visits never go into its memory for Claude
        from .brain import Brain  # noqa: PLC0415
        d = date.fromisoformat(p["day"])
        Brain(memory, embed=lambda t: None).add_note(
            "learned", f"Routine: {p['with_who'] or p['title']}",
            f"Went to {p['title']}" + (f" with {p['with_who']}" if p["with_who"] else "")
            + f" on {d.strftime('%A %b %-d')}" + (f" at {p['time']}" if p["time"] else "") + ".", "the owner said")
    return said


# --- the round: noted, the evening before, an hour before, did you go? -------------------------------------------------
def round_(memory: Memory, now: datetime | None = None) -> list[tuple[str, str]]:
    """What to say now about the plans from messages, at most one question at a time."""
    from . import daytalk  # noqa: PLC0415
    _ready(memory)
    now = now or local_now()
    today = now.date()
    out: list[tuple[str, str]] = []
    rows = [_row(r) for r in memory.db.execute(
        "SELECT * FROM msg_plans WHERE status = 'planned' AND day >= ? AND day <= ? ORDER BY day, time",
        ((today - timedelta(days=1)).isoformat(), (today + timedelta(days=60)).isoformat()))]
    asking = daytalk.pending_kind(memory, now)
    for p in rows:
        start = _start(p)
        mine = p["whose"] in ("me", "")
        if "noted" not in p["said"]:
            if start and start < now:
                _said(memory, p, "noted")
            elif p["whose"] == "me":
                _said(memory, p, "noted")
                day = date.fromisoformat(p["day"])
                if start and start - timedelta(minutes=60) <= now:
                    _said(memory, p, "hour")
                    _said(memory, p, "eve")
                    then = "That's within the hour."
                elif day == today or (day == today + timedelta(days=1) and now.hour >= EVENING_FROM):
                    _said(memory, p, "eve")
                    then = "I'll remind you an hour before."
                else:
                    then = "I'll remind you the evening before and an hour before."
                out.append(("reminder", f"Noted from {p['source'] or 'a message'}: {p['title']}, "
                                        f"{_when(p, today)}. {then}"))
                continue
            elif not p["whose"]:
                if asking:
                    continue  # one question at a time: this one next round
                _said(memory, p, "noted")
                _said(memory, p, "who")
                others = [c for c in p["candidates"] if c != "me"]
                who = " or ".join(["you", *others]) if others else "yours"
                out.append(("reminder", f"From {p['source'] or 'a message'}: {p['title']}, {_when(p, today)}. "
                                        f"Is it {who}?"))
                daytalk.asked(memory, "whose", str(p["id"]), now)
                asking = "whose"
                continue
            else:
                _said(memory, p, "noted")
                continue
        if not mine:
            continue
        if date.fromisoformat(p["day"]) == today + timedelta(days=1) and now.hour >= EVENING_FROM and \
                "eve" not in p["said"]:
            _said(memory, p, "eve")
            out.append(("reminder", f"Tomorrow{' at ' + p['time'] if p['time'] else ''}: {p['title']}"
                                    + (f" at {p['place']}" if p["place"] else "") + "."))
        if start and start - timedelta(minutes=60) <= now < start and "hour" not in p["said"]:
            _said(memory, p, "hour")
            out.append(("reminder", f"In an hour: {p['title']} at {p['time']}"
                                    + (f", {p['place']}" if p["place"] else "") + "."))
        end = (start or datetime.combine(date.fromisoformat(p["day"]), datetime.min.time(), now.tzinfo)
               .replace(hour=12)) + timedelta(minutes=p["minutes"] + 30)
        if end <= now <= end + timedelta(hours=12) and "after" not in p["said"] and not asking and now.hour < 23:
            _said(memory, p, "after")
            out.append(("reminder", f"Did you go to {p['title'][0].lower() + p['title'][1:]}?"))
            daytalk.asked(memory, "went", str(p["id"]), now)
            asking = "went"
    return out


# --- for MyDay and Health ------------------------------------------------------------------------------------------
def for_agenda(memory: Memory, start: date, end: date) -> list[dict]:
    """The owner's plans (and unclear ones) between two days, for MyDay."""
    _ready(memory)
    return [_row(r) for r in memory.db.execute(
        "SELECT * FROM msg_plans WHERE status IN ('planned', 'went') AND whose IN ('me', '') AND day >= ? AND day <= ? "
        "ORDER BY day, time", (start.isoformat(), end.isoformat()))]


def visits(memory: Memory, days: int = 365) -> list[dict]:
    """Doctor, dentist and lab visits and workouts the owner said they went to, newest first (Health)."""
    _ready(memory)
    since = (local_now().date() - timedelta(days=days)).isoformat()
    return [{"day": r["day"], "time": r["time"], "title": r["title"], "kind": r["kind"], "with": r["with_who"],
             "oura": r["oura"]} for r in memory.db.execute(
        "SELECT * FROM msg_plans WHERE status = 'went' AND whose = 'me' AND kind IN ('medical', 'workout') AND day >= ? "
        "ORDER BY day DESC, time DESC", (since,))]


def find_today(memory: Memory, text: str, now: datetime | None = None) -> dict | None:
    """The owner's plan today (or yesterday) that their words name: by the person or the title."""
    _ready(memory)
    now = now or local_now()
    words = {w for w in re.findall(r"[a-z]{3,}", (text or "").lower())}
    best, score = None, 0
    for r in memory.db.execute("SELECT * FROM msg_plans WHERE day IN (?, ?) AND status IN ('planned', 'missed')",
                               (now.date().isoformat(), (now.date() - timedelta(days=1)).isoformat())):
        own = {w for w in re.findall(r"[a-z]{3,}", f"{r['title']} {r['with_who']}".lower())} - {"with", "the", "and"}
        hit = len(words & own)
        if hit > score:
            best, score = _row(r), hit
    return best


def purge(memory: Memory, today: date | None = None) -> int:
    _ready(memory)
    cut = ((today or local_now().date()) - timedelta(days=KEEP_DAYS)).isoformat()
    n = memory.db.execute("DELETE FROM msg_plans WHERE day < ?", (cut,)).rowcount
    memory.db.commit()
    return n
