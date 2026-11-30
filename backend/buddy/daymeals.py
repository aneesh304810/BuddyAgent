"""MyDay's meals and water: breakfast, lunch and dinner for the day and how much to drink, worked out by code on the
owner's server from their Oura Ring (last night's sleep and readiness, the day's activity, their usual wake and
bed times), the day's schedule (a meeting over lunch, a flight, an evening out, a trip), the weather, and what
Buddy knows about them (weight and sex, their labs, their diet plan's targets and cuisines). No AI model is given
any of it (the Privacy Gateway). Not medical advice.

Meals   the diet plan's menu for the day (dietplan.py: USDA numbers, the owner's cuisines), adjusted:
        - after poor sleep or low readiness (under 6 hours asleep, or a sleep score or readiness under 70): a
          protein-first breakfast (the option with the most protein), protein with every carbohydrate, the last
          coffee 8 hours before the usual bedtime, and dinner earlier (3.5 hours before bed) and lighter;
        - a very active day (active calories 30% over the 14-day average, or 45 minutes or more of medium or
          vigorous activity): 10% more food, and protein within 2 hours after the workout; a rest day (under 70%
          of the average by the evening): 5% less;
        - the schedule: a meeting over lunch -> eat before or after it, packed or quick; a flight -> eat before
          leaving for the airport, pack fruit and nuts; dinner out -> what to choose there; on a trip -> the trip
          guide's food picks for that city.
        Times: breakfast within an hour of waking (Oura's usual wake time), lunch at 12:30 (moved around
        meetings), dinner 3 hours before the usual bedtime.
Water   the day's target: the National Academies' adequate intake from drinks (about 3.0 L for men, 2.2 L for
        women, 2.5 L when Buddy doesn't know), plus the day's activity (about 1 ml per active calorie over 300, up
        to 1.5 L), heat (0.5 L on a day over 30 °C, 0.25 L over 25 °C) and a flight (0.5 L). A fluid limit the
        owner's doctor gave them, set here, wins. With an eGFR under 30 in their labs there's no target and no
        reminder until they set their doctor's limit. Logged with a tap (a glass, 250 ml; a bottle, 500 ml).
Reminders  only when the owner is 400 ml or more behind the day's pace, in their waking hours (the usual wake
        time to an hour before the usual bedtime), not during a calendar event or a flight, at least 90 minutes
        apart (3 hours after three in a row went unanswered), at most 6 a day, and not in an hour of the day when
        the last three there went unanswered: Buddy learns when they want them. A reminder is answered by a glass
        logged within 45 minutes. The owner's thumbs on these messages quiet them too (attention.py).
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
CREATE TABLE IF NOT EXISTS water_log (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    at TEXT NOT NULL,
    ml INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS water_nudges (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    at TEXT NOT NULL,
    hour INTEGER NOT NULL,
    answered INTEGER NOT NULL DEFAULT 0
);
"""
LIMIT_KEY = "water:limit_ml"          # a fluid limit from the owner's doctor, in ml a day
REMINDERS_OFF = "water:reminders_off"  # "1": the owner said stop the water reminders
ASK_OFF = "meals:ask_off"              # "1": the owner said stop asking about meals
IGNORED = "meals:ignored"              # {slot: questions in a row without an answer}
SLOT = {"b": "breakfast", "l": "lunch", "d": "dinner", "s": "snack"}
KEEP_DAYS = 90
GLASS, BOTTLE = 250, 500
BASE_ML = {"male": 3000, "female": 2200, "": 2500}   # National Academies: total water 3.7 / 2.7 L, about 80% drinks
BEHIND_ML = 400
GAP_MIN, QUIET_GAP_MIN = 90, 180
MAX_A_DAY = 6
LIGHT_DINNER = {"b": 0.27, "l": 0.38, "d": 0.25, "s": 0.10}   # after a poor night: more earlier, less at dinner
ANSWER_MIN = 45
DINNER_OUT = re.compile(r"(?i)\b(dinner|restaurant|party|reservation|wedding|gala|drinks|bbq|barbecue|banquet|"
                        r"reception|supper)\b")


def _ready(memory: Memory) -> None:
    memory.db.executescript(SCHEMA)


def _hm(t: str) -> int | None:
    m = re.match(r"^(\d{1,2}):(\d{2})", str(t or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _clock(minutes: float) -> str:
    minutes = int(round(minutes)) % (24 * 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


# --- what Buddy knows about the owner's day ---------------------------------------------------------------------------
def _oura(memory: Memory, day: date) -> dict:
    try:
        from . import oura  # noqa: PLC0415
        oura._ready(memory)
        row = memory.db.execute("SELECT * FROM oura_daily WHERE day = ?", (day.isoformat(),)).fetchone()
        return dict(row) if row else {}
    except Exception:  # noqa: BLE001 - no Oura Ring
        return {}


def _history(memory: Memory, day: date, n: int = 14) -> list[dict]:
    try:
        from . import oura  # noqa: PLC0415
        oura._ready(memory)
        return [dict(r) for r in memory.db.execute("SELECT * FROM oura_daily WHERE day < ? AND day >= ? ORDER BY day",
                                                    (day.isoformat(), (day - timedelta(days=n)).isoformat()))]
    except Exception:  # noqa: BLE001
        return []


def usual_times(memory: Memory, day: date) -> dict:
    """The owner's usual wake time and bedtime (the middle of the last 14 nights from Oura), else 07:00 and 23:00."""
    rows = _history(memory, day + timedelta(days=1))

    def middle(field: str, late: bool) -> int | None:
        got = sorted(m + (24 * 60 if late and m < 12 * 60 else 0) for m in (_hm(r.get(field)) for r in rows)
                     if m is not None)
        return got[len(got) // 2] if got else None
    wake, bed = middle("wake", False), middle("bedtime", True)
    return {"wake": wake if wake is not None else 7 * 60, "bed": bed if bed is not None else 23 * 60,
            "from_oura": wake is not None and bed is not None}


def body_signals(memory: Memory, now: datetime) -> dict:
    """Last night's sleep, today's readiness and activity against the usual, from Oura."""
    today = now.date()
    row, yday = _oura(memory, today), _oura(memory, today - timedelta(days=1))
    hist = _history(memory, today)
    avg = [r["active_calories"] for r in hist if r.get("active_calories")]
    usual = sum(avg) / len(avg) if len(avg) >= 5 else None
    active_today = row.get("active_calories") or 0
    minutes = (row.get("moderate_minutes") or 0) + (row.get("vigorous_minutes") or 0)
    workouts = []
    try:
        workouts = json.loads(row.get("workouts") or "[]")
    except ValueError:
        pass
    asleep = row.get("sleep_minutes")
    poor = bool((asleep and asleep < 360) or (row.get("sleep_score") and row["sleep_score"] < 70) or
                (row.get("readiness") and row["readiness"] < 70))
    very = bool((usual and active_today >= 1.3 * usual) or minutes >= 45 or
                (now.hour < 12 and usual and (yday.get("active_calories") or 0) >= 1.3 * usual))
    rest = bool(not very and usual and now.hour >= 17 and active_today < 0.7 * usual)
    said = []
    if asleep:
        said.append(f"Slept {asleep // 60} h {asleep % 60:02d} min" + (f", sleep score {row['sleep_score']}"
                                                                        if row.get("sleep_score") else ""))
    if row.get("readiness"):
        said.append(f"readiness {row['readiness']}")
    if active_today:
        said.append(f"{active_today:,} active calories so far" + (f" (usually {usual:,.0f})" if usual else ""))
    return {"oura": bool(row or hist), "poor_sleep": poor, "very_active": very, "rest_day": rest,
            "active_calories": active_today, "usual_active": usual, "activity_minutes": minutes,
            "workouts": workouts if isinstance(workouts, list) else [], "said": said}


def day_signals(memory: Memory, now: datetime) -> dict:
    """The day's schedule as it touches meals and water: meetings, a flight, an evening out, a trip, the weather."""
    from . import myday  # noqa: PLC0415
    today = now.date()
    out = {"events": [], "flight": None, "dinner_out": None, "trip": None, "city": "", "hot": None, "unit": ""}
    try:
        day = myday.agenda(memory, today, today, today)
        items = day["days"][0]["items"] if day["days"] else []
    except Exception:  # noqa: BLE001
        items = []
    for i in items:
        start = _hm(i["time"])
        if start is None:
            continue
        if i["kind"] in ("event", "appointment"):
            out["events"].append({"start": start, "end": start + 60, "title": i["title"]})
            if start >= 18 * 60 and DINNER_OUT.search(f"{i['title']} {i['detail']}") and not out["dinner_out"]:
                out["dinner_out"] = {"time": i["time"], "title": i["title"]}
    try:
        for t in myday.trips(memory, today):
            for x in t["items"]:
                start = _hm(x["time"])
                if x["kind"] == "flight" and x["start"] == today.isoformat() and start is not None:
                    title = x["details"].get("flight") or x["title"]
                    out["flight"] = out["flight"] or {"time": x["time"], "title": title}
                    out["events"].append({"start": start - 180, "end": start + 120, "title": title})
            if t["status"] == "now" and out["trip"] is None:
                out["trip"] = t
                d = next((d for d in myday.itinerary(t) if d["day"] == today.isoformat()), None)
                out["city"] = (d or {}).get("city") or (t["places"][0] if t["places"] else "")
    except Exception:  # noqa: BLE001
        log.debug("daymeals: trips unavailable", exc_info=True)
    try:
        fc = _forecast(memory, out["city"])
        if fc and fc.get("days"):
            high = float(fc["days"][0]["high"])
            out["hot"] = high if fc.get("unit") != "°F" else (high - 32) * 5 / 9
            out["unit"] = fc.get("unit", "")
            out["high_shown"] = f"{fc['days'][0]['high']}{fc.get('unit', '')}"
    except Exception:  # noqa: BLE001
        pass
    return out


def _forecast(memory: Memory, city: str) -> dict | None:
    from .weather import Weather  # noqa: PLC0415
    w = Weather(memory)
    if city:
        p = w.place(city)
        return w.forecast(p["lat"], p["lng"], 1, p["name"])
    return w.here(1)


def _person(memory: Memory) -> dict:
    try:
        from . import dietplan  # noqa: PLC0415
        return dietplan._person(memory)
    except Exception:  # noqa: BLE001
        return {"weight": None, "sex": "", "conditions": set()}


def _kidney_limit(memory: Memory) -> bool:
    """An eGFR under 30: drinking a set amount isn't for Buddy to suggest."""
    try:
        from . import prevention  # noqa: PLC0415
        lab = prevention._latest_lab(memory, "egfr")
        return bool(lab and lab["value"] < 30)
    except Exception:  # noqa: BLE001
        return False


# --- meals ------------------------------------------------------------------------------------------------------------
def _guide_food(memory: Memory, trip: dict, city: str) -> list[str]:
    try:
        row = memory.db.execute("SELECT data FROM trip_advice WHERE trip = ?", (trip["key"],)).fetchone()
        guide = json.loads(row["data"]).get("guide") or [] if row else []
    except Exception:  # noqa: BLE001
        return []
    picks = [g for g in guide if g.get("kind") == "eat" and (not city or not g.get("city") or
                                                             city.lower() in str(g.get("city")).lower())]
    return [f"{g['title']}: {g.get('why', '')}".strip(": ") for g in picks[:3]]


def meals(memory: Memory, now: datetime | None = None, body: dict | None = None, day: dict | None = None) -> dict:
    """Breakfast, lunch, dinner and a snack for today, with a time and the reasons for each change."""
    from . import dietplan  # noqa: PLC0415
    now = now or local_now()
    today = now.date()
    body, day = body or body_signals(memory, now), day or day_signals(memory, now)
    times = usual_times(memory, today)
    scale = 1.1 if body["very_active"] else 0.95 if body["rest_day"] else 1.0
    shares = LIGHT_DINNER if body["poor_sleep"] else None
    swap = {}
    if body["poor_sleep"]:  # a protein-first breakfast: the option with the most protein
        first = dietplan.menu(memory, today, None, scale, shares)
        b = next((m for m in first["meals"] if m["meal"] == "b"), None)
        if b and b.get("options", 1) > 1:
            best = max(range(b["options"]), key=lambda k: next(
                m["totals"]["protein_g"] for m in dietplan.menu(memory, today, {"b": k}, scale, shares)["meals"]
                if m["meal"] == "b"))
            swap = {"b": best}
    menu = dietplan.menu(memory, today, swap, scale, shares)
    sized = bool(menu["targets"]["calories"]["value"])  # with a calorie target the portions follow these changes
    busy = lambda a, z: any(e["start"] < z and e["end"] > a for e in day["events"])  # noqa: E731
    wake, bed = times["wake"], times["bed"]
    when = {"b": wake + 45, "l": 12 * 60 + 30, "d": max(18 * 60, min(20 * 60 + 30, bed - (210 if body["poor_sleep"]
                                                                                          else 180))),
            "s": 16 * 60}
    why: dict[str, list[str]] = {"b": [], "l": [], "d": [], "s": []}
    if busy(when["l"], when["l"] + 45):
        free = next((t for t in range(11 * 60 + 30, 14 * 60 + 31, 15) if not busy(t, t + 30)), None)
        why["l"].append("You're busy over lunch: eat it " + (f"at {_clock(free)}" if free is not None else
                                                              "packed, between meetings") + ".")
        if free is not None:
            when["l"] = free
    if body["poor_sleep"]:
        why["b"].append("After a short or restless night: protein first, which keeps energy steadier than a "
                        "carbohydrate-only breakfast.")
        why["d"].append("Earlier and lighter tonight (a quarter of the day's food), so you sleep better." if sized else
                        "Earlier tonight, and a smaller plate than lunch, so you sleep better.")
    if body["very_active"]:
        why["l"].append("A very active day: 10% more food today, with the staple portion up." if sized else
                        "A very active day: add a portion of the staple (rice, bread, quinoa) at lunch.")
        why["s"].append("Protein within 2 hours after your workout helps you recover.")
    elif body["rest_day"]:
        why["d"].append("A quieter day than usual: a little less food today." if sized else
                        "A quieter day than usual: a smaller portion of the staple tonight.")
    tips = []
    if day["flight"]:
        dep = _hm(day["flight"]["time"])
        tips.append(f"Flying today ({day['flight']['title']}): eat a proper meal before you leave for the airport"
                    + (f" (by {_clock(dep - 240)})" if dep is not None else "") + "; pack fruit, nuts or a sandwich, "
                    "and at the airport pick grilled protein and vegetables over fried food and salty snacks.")
        if dep is not None:
            for m in "lds":
                if dep - 240 <= when[m] <= dep + 120:
                    why[m].append("Around your flight: eat it before you head to the airport, or pack it.")
    if day["dinner_out"]:
        when["d"] = _hm(day["dinner_out"]["time"]) or when["d"]
        why["d"].append(f"You're out for {day['dinner_out']['title']}: choose grilled fish or chicken and vegetables, "
                        "share a dessert, and keep lunch as planned.")
    if day["trip"]:
        food = _guide_food(memory, day["trip"], day["city"])
        if food:
            tips.append(f"In {day['city'] or day['trip']['title']}, from your trip guide: " + "; ".join(food) + ".")
        tips.append("Away from home, the menu below is a guide: pick the local dish nearest it (protein, vegetables, "
                    "a whole grain), and drink bottled or treated water where the trip's advice says to.")
    caffeine = _clock(bed - 8 * 60) if body["poor_sleep"] or times["from_oura"] else ""
    if caffeine:
        tips.append(f"Last coffee or tea with caffeine by {caffeine}: 8 hours before your usual bedtime ({_clock(bed)}).")
    out = []
    for m in menu["meals"]:
        out.append({"meal": m["meal"], "name": m["name"], "time": _clock(when[m["meal"]]),
                    "items": [{"name": i["name"], "amount": i["amount"]} for i in m["items"]],
                    "kcal": round(m["totals"]["kcal"]), "protein_g": round(m["totals"]["protein_g"]),
                    "why": why[m["meal"]], "totals": m["totals"]})
    return {"meals": sorted(out, key=lambda x: x["time"]), "tips": tips + menu.get("tips", []),
            "signals": body["said"], "oura": body["oura"], "calories": menu["targets"]["calories"]["value"],
            "scale": scale, "caffeine_by": caffeine, "notes": menu["targets"].get("notes", []),
            "missing": menu["targets"].get("missing", []),
            "note": "Worked out by code on your server from your Oura Ring, your day and your diet plan (USDA numbers); "
                    "no AI model sees any of it. Not medical advice: a registered dietitian can tailor it."}


# --- water ------------------------------------------------------------------------------------------------------------
def _limit(memory: Memory) -> int | None:
    try:
        v = int(memory.get(LIMIT_KEY) or 0)
    except ValueError:
        return None
    return v or None


def set_limit(memory: Memory, ml: int) -> str:
    ml = int(ml or 0)
    if ml and not 500 <= ml <= 5000:
        raise ToolError("A daily fluid limit between 500 and 5,000 ml.")
    memory.set(LIMIT_KEY, str(ml) if ml else "")
    return f"Your doctor's limit is set: {ml:,} ml a day." if ml else "Back to Buddy's daily target."


def had(memory: Memory, day: date) -> int:
    _ready(memory)
    return int(memory.db.execute("SELECT COALESCE(SUM(ml), 0) FROM water_log WHERE day = ?",
                                 (day.isoformat(),)).fetchone()[0])


def water(memory: Memory, now: datetime | None = None, body: dict | None = None, day: dict | None = None) -> dict:
    """Today's water: the target and why, what's been had, the pace, and tips for the day."""
    _ready(memory)
    now = now or local_now()
    today = now.date()
    body = body or body_signals(memory, now)
    day = day or day_signals(memory, now)
    times = usual_times(memory, today)
    me = _person(memory)
    limit = _limit(memory)
    how, tips = [], []
    if limit:
        target = limit
        how.append("your doctor's fluid limit")
    elif _kidney_limit(memory):
        target = None
        how.append("With your kidney results, how much to drink is for your doctor to say: set their limit here.")
    else:
        target = BASE_ML.get(me.get("sex") or "", BASE_ML[""])
        how.append(f"{target / 1000:.1f} L from drinks (National Academies"
                   + (f", {me['sex']})" if me.get("sex") else "; set your sex in Labs → Checkups)"))
        extra = max(0, min(1500, int(body["active_calories"] or 0) - 300))
        if extra >= 100:
            target += extra
            how.append(f"+{extra / 1000:.1f} L for {body['active_calories']:,} active calories")
        if day["hot"] is not None and day["hot"] >= 25:
            add = 500 if day["hot"] >= 30 else 250
            target += add
            how.append(f"+{add / 1000:.2f} L for the heat ({day.get('high_shown', '')})")
        if day["flight"]:
            target += 500
            how.append("+0.5 L for flying")
        target = int(round(target / 50) * 50)
    drunk = had(memory, today)
    wake, last = times["wake"], times["bed"] - 60
    mins = now.hour * 60 + now.minute
    share = min(1.0, max(0.0, (mins - wake) / max(60, last - wake)))
    expected = int(target * share) if target else 0
    if body["poor_sleep"]:
        tips.append("After a short night, start with a big glass of water: you lose water overnight.")
    if day["hot"] is not None and day["hot"] >= 25:
        tips.append(f"It's {day.get('high_shown', 'hot')} today: drink before you're thirsty, more if you're outside.")
    if body["very_active"] or body["activity_minutes"] >= 30:
        tips.append("Drink during and after exercise, and a little more with the next meal.")
    if day["flight"]:
        tips.append("Cabin air is dry: a glass of water every hour or so in the air; go easy on alcohol and coffee.")
    if day["dinner_out"]:
        tips.append("Out tonight: a glass of water with each drink.")
    tips.append("Coffee and tea count toward the total; pale yellow means you're drinking enough.")
    log_rows = [dict(r) for r in memory.db.execute("SELECT id, at, ml FROM water_log WHERE day = ? ORDER BY id",
                                                   (today.isoformat(),))]
    return {"target_ml": target, "had_ml": drunk, "expected_ml": expected,
            "behind_ml": max(0, expected - drunk) if target else 0, "how": how, "tips": tips[:4],
            "limit_ml": limit, "reminders": bool(target), "log": log_rows, "glass": GLASS, "bottle": BOTTLE,
            "awake": {"from": _clock(wake), "to": _clock(last)}}


def log_water(memory: Memory, ml: int, now: datetime | None = None) -> dict:
    """A glass or a bottle: logged, and the latest reminder counts as answered."""
    _ready(memory)
    ml = int(ml or 0)
    if not 50 <= ml <= 2000:
        raise ToolError("Between 50 and 2,000 ml.")
    now = now or local_now()
    at = now.astimezone(timezone.utc)
    memory.db.execute("INSERT INTO water_log (day, at, ml) VALUES (?, ?, ?)", (now.date().isoformat(), at.isoformat(), ml))
    memory.db.execute("UPDATE water_nudges SET answered = 1 WHERE day = ? AND at >= ?",
                      (now.date().isoformat(), (at - timedelta(minutes=ANSWER_MIN)).isoformat()))
    memory.db.commit()
    return water(memory, now)


def undo_water(memory: Memory, now: datetime | None = None) -> dict:
    _ready(memory)
    now = now or local_now()
    row = memory.db.execute("SELECT id FROM water_log WHERE day = ? ORDER BY id DESC LIMIT 1",
                            (now.date().isoformat(),)).fetchone()
    if row:
        memory.db.execute("DELETE FROM water_log WHERE id = ?", (row["id"],))
        memory.db.commit()
    return water(memory, now)


def reminder(memory: Memory, now: datetime | None = None) -> str | None:
    """A water reminder, only when it helps (see the module notes); recorded so Buddy learns when it's wanted."""
    _ready(memory)
    now = now or local_now()
    today = now.date().isoformat()
    body, day = body_signals(memory, now), day_signals(memory, now)
    w = water(memory, now, body, day)
    if not w["reminders"] or w["behind_ml"] < BEHIND_ML or memory.get(REMINDERS_OFF) == "1":
        return None
    times = usual_times(memory, now.date())
    mins = now.hour * 60 + now.minute
    if not times["wake"] + 30 <= mins <= times["bed"] - 60:
        return None
    if any(e["start"] <= mins < e["end"] for e in day["events"]):
        return None  # in a meeting or on the way to a flight
    sent = [dict(r) for r in memory.db.execute("SELECT * FROM water_nudges WHERE day = ? ORDER BY id", (today,))]
    if len(sent) >= MAX_A_DAY:
        return None
    cut = (now.astimezone(timezone.utc) - timedelta(minutes=ANSWER_MIN)).isoformat()
    recent = [dict(r) for r in memory.db.execute(
        "SELECT * FROM water_nudges WHERE at < ? ORDER BY at DESC LIMIT 3", (cut,))]
    gap = QUIET_GAP_MIN if len(recent) == 3 and not any(r["answered"] for r in recent) else GAP_MIN
    if sent and datetime.fromisoformat(sent[-1]["at"]) > now.astimezone(timezone.utc) - timedelta(minutes=gap):
        return None
    hour = [dict(r) for r in memory.db.execute(
        "SELECT answered FROM water_nudges WHERE hour = ? AND day >= ? AND day < ? ORDER BY at DESC LIMIT 3",
        (now.hour, (now.date() - timedelta(days=21)).isoformat(), today))]
    if len(hour) == 3 and not any(r["answered"] for r in hour):
        return None  # the owner doesn't want them at this hour
    memory.db.execute("INSERT INTO water_nudges (day, at, hour) VALUES (?, ?, ?)",
                      (today, now.astimezone(timezone.utc).isoformat(), now.hour))
    memory.db.commit()
    why = ""
    if day["hot"] is not None and day["hot"] >= 25:
        why = f" It's {day.get('high_shown', 'hot')} today."
    elif body["very_active"]:
        why = " You've been active today."
    elif day["flight"]:
        why = " You're flying today."
    from . import daytalk  # noqa: PLC0415
    daytalk.asked(memory, "water", now=now)
    return (f"Time for a glass of water: {w['had_ml'] / 1000:.2f} of {w['target_ml'] / 1000:.1f} L so far.{why} "
            "Tell me when you've had it.")


# --- meals by voice: Buddy asks once after each meal's time, and learns which questions are wanted ----------------------
def logged(memory: Memory, day: date, slot: str) -> bool:
    try:
        from . import coach  # noqa: PLC0415
        coach._ready(memory)
        return bool(memory.db.execute("SELECT 1 FROM coach_meals WHERE day = ? AND slot = ?",
                                      (day.isoformat(), slot)).fetchone())
    except Exception:  # noqa: BLE001
        return False


def _ignored(memory: Memory) -> dict:
    try:
        got = json.loads(memory.get(IGNORED) or "{}")
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


def answered(memory: Memory, slot: str) -> None:
    got = _ignored(memory)
    if got.get(slot):
        got[slot] = 0
        memory.set(IGNORED, json.dumps(got))


def meal_question(memory: Memory, now: datetime | None = None) -> str | None:
    """"Did you have lunch?": an hour after the meal's time (up to three hours), once a day per meal, not during a
    meeting, only when nothing is logged for it, and not for a meal whose last three questions went unanswered."""
    now = now or local_now()
    if memory.get(ASK_OFF) == "1" or not 8 <= now.hour < 23:
        return None
    mins = now.hour * 60 + now.minute
    body, day = body_signals(memory, now), day_signals(memory, now)
    if any(e["start"] <= mins < e["end"] for e in day["events"]):
        return None
    ignored = _ignored(memory)
    for m in meals(memory, now, body, day)["meals"]:
        slot, t = SLOT[m["meal"]], _hm(m["time"])
        if m["meal"] == "s" or t is None or not t + 60 <= mins <= t + 180:
            continue
        key = f"meals:asked:{now.date().isoformat()}:{slot}"
        if memory.get(key) or logged(memory, now.date(), slot) or int(ignored.get(slot) or 0) >= 3:
            continue
        memory.set(key, now.isoformat())
        ignored[slot] = int(ignored.get(slot) or 0) + 1  # until answered
        memory.set(IGNORED, json.dumps(ignored))
        from . import daytalk  # noqa: PLC0415
        daytalk.asked(memory, "meal", slot, now)
        names = ", ".join(i["name"].split(",")[0].lower() for i in m["items"][:3])
        return f"Did you have {slot}? Tell me what you ate, or say “the suggested one” ({names})."
    return None


def view(memory: Memory, now: datetime | None = None) -> dict:
    now = now or local_now()
    body, day = body_signals(memory, now), day_signals(memory, now)
    return {"meals": meals(memory, now, body, day), "water": water(memory, now, body, day)}


def purge(memory: Memory, today: date | None = None) -> int:
    _ready(memory)
    cut = ((today or local_now().date()) - timedelta(days=KEEP_DAYS)).isoformat()
    n = memory.db.execute("DELETE FROM water_log WHERE day < ?", (cut,)).rowcount
    n += memory.db.execute("DELETE FROM water_nudges WHERE day < ?", (cut,)).rowcount
    memory.db.commit()
    return n
