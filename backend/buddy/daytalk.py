"""Talking to Buddy about the day's health: water, meals, weight and blood pressure, read by Buddy's code before any
AI model sees the words (the Privacy Gateway: health goes to no model), and logged in the same places as the pages.

  "I drank water" / "had two glasses" / "a bottle of water" / "500 ml"      -> the water log (a glass is 250 ml)
  "how much water have I had?" / "undo the last water" / "stop the water reminders" / "start the water reminders"
  "I had the suggested lunch" / "yes, the suggested one"                    -> MyDay's meal, with its USDA numbers
  "I ate oatmeal and eggs for breakfast" / "had chicken biryani"            -> each food: its usual numbers (taught
                                                                                with Scan food), else the diet
                                                                                plan's USDA dishes, else the name
  "I had lunch" -> Buddy asks what; "skipped lunch" -> noted
  "what should I eat for dinner?"                                           -> MyDay's suggestion and why
  "stop asking about meals" / "ask me about meals again"
  "I weigh 82 kg" / "180 lb"; "my blood pressure is 128 over 82"             -> Health's body log

Buddy asks too: a water reminder ("Tell me when you've had it") or a meal question ("Did you have lunch?"); for the
next hour a plain "yes", "done" or "no" answers it. In the conversation that later turns send to Claude, these
exchanges are kept only as a placeholder.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

from .memory import Memory
from .tools import ToolError, local_now

ASKED = "daytalk:asked"     # {"what": "water" | "meal", "slot": ..., "at": iso}: Buddy's last question
ANSWER_MIN = 60
NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "half a": 0.5, "half": 0.5,
       "a couple of": 2, "couple of": 2, "a few": 3}
SIZE = {"glass": 250, "cup": 250, "mug": 300, "bottle": 500, "can": 330, "litre": 1000, "liter": 1000}
NUMBER = r"(\d+(?:\.\d+)?|a couple of|couple of|a few|half a|half|an|a|one|two|three|four|five|six)"

WATER = re.compile(r"(?i)\b(?:drank|drunk|drink|had|have had|finished|downed|got)\b[^.?!]{0,40}?\bwater\b|"
                   r"^\s*(?:a |one |two |\d+ )?(?:glass|glasses|bottle|bottles|cup|cups)(?: of)? water\b|"
                   r"\bwater\b[^.?!]{0,12}\b(?:done|drunk|finished)\b")
NOT_DONE = re.compile(r"(?i)\b(?:didn'?t|did not|haven'?t|have not|not yet|forgot to|no)\b[^.?!]{0,20}\b(?:drink|drank|"
                      r"had|water)\b")
WATER_ASK = re.compile(r"(?i)\bhow much water\b|\bwater (?:today|so far|target|left)\b|\bam i (?:drinking enough|"
                       r"hydrated)\b|\bhow(?:'s| is) my water\b")
WATER_UNDO = re.compile(r"(?i)\b(?:undo|remove|delete|take back)\b[^.?!]{0,20}\b(?:water|glass)\b|\bi didn'?t drink "
                        r"that\b")
WATER_OFF = re.compile(r"(?i)\b(?:stop|no more|pause|turn off|mute)\b[^.?!]{0,12}\bwater (?:reminders?|nudges?|"
                       r"messages?)\b")
WATER_ON = re.compile(r"(?i)\b(?:start|resume|turn on|bring back)\b[^.?!]{0,12}\bwater (?:reminders?|nudges?)\b")
ML = re.compile(r"(?i)(\d+(?:\.\d+)?)\s*(ml|millilit(?:er|re)s?|l|lit(?:er|re)s?|oz|ounces?)\b")
COUNT = re.compile(rf"(?i)\b{NUMBER}\s+(?:big |small |large |full |more )?(glass|glasses|cups?|mugs?|bottles?|cans?|"
                   r"lit(?:er|re)s?)\b")

MEAL = r"(breakfast|brunch|lunch|dinner|supper|a snack|snack)"
SLOT_OF = {"breakfast": "breakfast", "brunch": "lunch", "lunch": "lunch", "dinner": "dinner", "supper": "dinner",
           "a snack": "snack", "snack": "snack"}
SUGGESTED = re.compile(r"(?i)\b(?:the |your )?(?:suggested|planned|recommended)\b|\b(?:the one|what) you "
                       r"suggested\b|\bfrom (?:the )?(?:menu|myday|my day)\b|\bas planned\b")
ATE = re.compile(rf"(?i)\b(?:i|we)\s+(?:just\s+|already\s+)?(?:ate|had|have had|'ve had|finished|eaten)\s+(.*)$")
SKIPPED = re.compile(rf"(?i)\b(?:skipped|skipping|skip|no|didn'?t (?:have|eat)|haven'?t (?:had|eaten))\s+(?:my |the )?"
                     rf"{MEAL}\b")
EAT_ASK = re.compile(rf"(?i)\bwhat (?:should|shall|can|do) i (?:eat|have)\b|\bwhat(?:'s| is) for {MEAL}\b|"
                     rf"\bsuggest (?:a |my )?{MEAL}\b")
MEALS_OFF = re.compile(r"(?i)\b(?:stop|don'?t|no more)\b[^.?!]{0,12}\bask(?:ing)?\b[^.?!]{0,12}\b(?:meals?|food|"
                       r"breakfast|lunch|dinner)\b")
MEALS_ON = re.compile(r"(?i)\b(?:start|resume)\b[^.?!]{0,12}\bask(?:ing)?\b[^.?!]{0,16}\b(?:meals?|food)\b|"
                      r"\bask me about (?:my )?(?:meals?|food|breakfast|lunch|dinner) again\b")
WEIGHT = re.compile(r"(?i)\b(?:i weigh(?:ed)?|my weight(?: is| was|:)?|weighed in at|weight today(?: is)?)\s*"
                    r"(\d{2,3}(?:\.\d)?)\s*(kg|kgs|kilos?|kilograms?|lbs?|pounds?)?\b")
BP = re.compile(r"(?i)\b(?:blood pressure|bp)\b[^\d]{0,24}(\d{2,3})\s*(?:/|over|by)\s*(\d{2,3})"
                r"(?:[^\d]{1,20}(?:pulse|heart rate)[^\d]{0,8}(\d{2,3}))?")
REQUEST = re.compile(r"(?i)\?|\b(?:can you|could you|would you|will you|please|book|remind|schedule|find|send|"
                     r"email|text|call|search|order|reserve)\b")
NOT_DRINK = re.compile(r"(?i)\bwater (?:damage|heater|bill|leak|pipe|filter|park|pressure|softener|main|line|tank|"
                       r"level|front|proof|fall|ski|sport|polo|color|colour)")
PEOPLE = re.compile(r"\b(?:with|at)\s+(?:[A-Z][\w'&-]*)(?:\s+(?:and\s+)?[A-Z][\w'&-]*)*")
YES = re.compile(r"(?i)^\s*(?:yes|yep|yeah|yup|ya|done|did it|i did|already|sure did|just did|drank it|had it|"
                 r"sure|ok(?:ay)?|correct)\b")
NO = re.compile(r"(?i)^\s*(?:no|nope|not yet|later|haven'?t|nah|not now)\b")
FILLER = re.compile(rf"(?i)\b(?:for|at|with|as)\s+(?:my |the )?{MEAL}\b|\b(?:my|the)\s+{MEAL}\b|\btoday\b|\bjust now\b|"
                    r"\bthis (?:morning|afternoon|evening)\b|\bearlier\b|\balready\b|[.!?]+$")


def _now(now: datetime | None) -> datetime:
    return now or local_now()


def asked(memory: Memory, what: str, slot: str = "", now: datetime | None = None) -> None:
    """Remember Buddy's question, so a plain yes or no in the next hour answers it."""
    memory.set(ASKED, json.dumps({"what": what, "slot": slot, "at": _now(now).isoformat()}))


def _pending(memory: Memory, now: datetime) -> dict | None:
    try:
        got = json.loads(memory.get(ASKED) or "{}")
        at = datetime.fromisoformat(got["at"])
    except (ValueError, KeyError, TypeError):
        return None
    return got if now - at <= timedelta(minutes=ANSWER_MIN) else None


def _clear(memory: Memory) -> None:
    memory.set(ASKED, "")


def pending_kind(memory: Memory, now: datetime | None = None) -> str:
    """What Buddy is waiting on an answer to (water, meal, whose, went), or ""."""
    got = _pending(memory, _now(now))
    return got["what"] if got else ""


# --- water -------------------------------------------------------------------------------------------------------------
def amount(text: str) -> int:
    """The water in the words: "two glasses" 500, "a bottle" 500, "750 ml", "1.5 liters", "16 oz"; else a glass."""
    m = ML.search(text)
    if m:
        v, unit = float(m.group(1)), m.group(2).lower()
        return int(round(v * (1000 if unit.startswith("l") else 29.57 if unit.startswith(("oz", "ounce")) else 1)))
    m = COUNT.search(text)
    if m:
        n = NUM.get(m.group(1).lower()) if not m.group(1)[0].isdigit() else float(m.group(1))
        size = next(v for k, v in SIZE.items() if m.group(2).lower().startswith(k[:4]))
        return int(round((n or 1) * size))
    return 250


def _water_line(memory: Memory, now: datetime) -> str:
    from . import daymeals  # noqa: PLC0415
    w = daymeals.water(memory, now)
    if not w["target_ml"]:
        return f"{w['had_ml'] / 1000:.2f} L today."
    pace = (f" You're {w['behind_ml'] / 1000:.1f} L behind the day's pace." if w["behind_ml"] >= 250 else
            " You're on pace." if w["had_ml"] < w["target_ml"] else " That's today's target: well done.")
    return f"{w['had_ml'] / 1000:.2f} of {w['target_ml'] / 1000:.1f} L today.{pace}"


def _water(memory: Memory, text: str, now: datetime) -> str | None:
    from . import daymeals  # noqa: PLC0415
    if WATER_OFF.search(text):
        memory.set(daymeals.REMINDERS_OFF, "1")
        return "OK: no more water reminders. Say “start the water reminders” to have them back."
    if WATER_ON.search(text):
        memory.set(daymeals.REMINDERS_OFF, "")
        return "Water reminders are back on: only when you're behind, while you're awake, and never in a meeting."
    if WATER_UNDO.search(text):
        daymeals.undo_water(memory, now)
        return "Took off the last one. " + _water_line(memory, now)
    if WATER.search(text) and not NOT_DONE.search(text) and not NOT_DRINK.search(text) and not REQUEST.search(text):
        ml = amount(text)
        daymeals.log_water(memory, ml, now)
        _clear(memory)
        return f"Logged {ml} ml. " + _water_line(memory, now)
    if WATER_ASK.search(text) or (WATER.search(text) and NOT_DONE.search(text) and not NOT_DRINK.search(text)):
        return _water_line(memory, now)
    return None


# --- meals -------------------------------------------------------------------------------------------------------------
def _slot(text: str, now: datetime) -> str:
    from . import coach  # noqa: PLC0415
    m = re.search(rf"(?i)\b{MEAL}\b", text)
    return SLOT_OF[m.group(1).lower()] if m else coach.slot_for(now)


def _suggested(memory: Memory, slot: str, now: datetime) -> str:
    from . import coach, daymeals  # noqa: PLC0415
    letter = {v: k for k, v in daymeals.SLOT.items()}[slot]
    m = next((x for x in daymeals.meals(memory, now)["meals"] if x["meal"] == letter), None)
    if m is None:
        return f"I don't have a suggested {slot} today: tell me what you ate."
    what = f"{m['name']}: " + ", ".join(f"{i['name']} ({i['amount']})" for i in m["items"])
    coach.add_meal(memory, what, m["totals"]["kcal"], m["totals"]["protein_g"], now=now,
                   extra={k: m["totals"][k] for k in coach.EXTRA if k in m["totals"]}, slot=slot)
    daymeals.answered(memory, slot)
    _clear(memory)
    return f"Logged your {slot} as suggested: {m['kcal']} kcal, {m['protein_g']} g protein."


def _dish(name: str) -> dict | None:
    """One of the diet plan's USDA dishes that the words name ("eggs" -> boiled egg, "biryani" -> chicken biryani)."""
    from . import dietfoods  # noqa: PLC0415
    words = {w.rstrip("s") for w in re.findall(r"[a-z]+", name.lower()) if len(w) > 2}
    best, score = None, 0
    for key, d in dietfoods.DISHES.items():
        own = {w.rstrip("s") for w in re.findall(r"[a-z]+", f"{key.replace('_', ' ')} {d['name'].split(',')[0]}".lower())
               if len(w) > 2}
        hit = len(words & own)
        if hit > score or (hit == score and hit and best and len(own) < len(best[1])):
            best, score = (key, own), hit
    return dietfoods.DISHES[best[0]] | {"key": best[0]} if best and score else None


def _foods(memory: Memory, foods: str, slot: str, now: datetime) -> str:
    from . import coach, daymeals, dietplan, platefoods  # noqa: PLC0415
    names = [n.strip(" .,") for n in re.split(r"(?i),|\band\b|\bwith\b|\bplus\b|&|\+", foods) if n.strip(" .,")]
    names = [re.sub(r"(?i)^(?:some|a|an|the|a bowl of|a plate of|a cup of|a slice of|two|three)\s+", "", n) for n in names]
    names = [n for n in names if n][:8]
    if not names:
        return ""
    kcal = protein = 0.0
    known, unknown = [], []
    for n in names:
        got = platefoods.usual(memory, n)
        if got:
            coach.add_meal(memory, got["what"], got["calories"], got["protein_g"], now=now,
                           extra={k: got[k] for k in coach.EXTRA}, slot=slot)
            kcal += got["calories"] or 0
            protein += got["protein_g"] or 0
            known.append(n)
            continue
        dish = _dish(n)
        if dish:
            amt = dietplan._amount(dish, 1)
            coach.add_meal(memory, f"{dish['name']} ({dish['portion']})", amt["kcal"], amt["protein_g"], now=now,
                           extra={k: amt[k] for k in coach.EXTRA if k in amt}, slot=slot)
            kcal += amt["kcal"]
            protein += amt["protein_g"]
            known.append(n)
        else:
            coach.add_meal(memory, n, None, None, now=now, slot=slot)
            unknown.append(n)
    daymeals.answered(memory, slot)
    _clear(memory)
    said = f"Logged {slot}: {', '.join(names)}."
    if known:
        said += f" About {kcal:,.0f} kcal and {protein:.0f} g protein for {', '.join(known)} (USDA numbers, one portion)."
    if unknown:
        said += (f" I don't know the numbers for {', '.join(unknown)} yet: scan it once (Scan food) and I'll remember "
                 "them.")
    return said


def _meals(memory: Memory, text: str, now: datetime) -> str | None:
    from . import daymeals  # noqa: PLC0415
    if MEALS_OFF.search(text):
        memory.set(daymeals.ASK_OFF, "1")
        return "OK: I won't ask about meals. Say “ask me about meals again” any time."
    if MEALS_ON.search(text):
        memory.set(daymeals.ASK_OFF, "")
        memory.set(daymeals.IGNORED, "{}")
        return "I'll ask about meals again: once, about an hour after each meal's time."
    if EAT_ASK.search(text):
        slot = _slot(text, now)
        letter = {v: k for k, v in daymeals.SLOT.items()}[slot]
        got = daymeals.meals(memory, now)
        m = next((x for x in got["meals"] if x["meal"] == letter), None)
        if m is None:
            return "I can't suggest a meal yet: set up your diet plan in Health."
        why = (" " + " ".join(m["why"])) if m["why"] else ""
        return (f"For {slot} at {m['time']}: " + ", ".join(f"{i['name'].split(',')[0]} ({i['amount']})"
                                                           for i in m["items"])
                + f". About {m['kcal']} kcal and {m['protein_g']} g protein.{why} Say “I had the suggested {slot}” "
                "when you've eaten it.")
    skipped = SKIPPED.search(text)
    if skipped and not ATE.search(text.replace(skipped.group(0), "")):
        slot = SLOT_OF[skipped.group(1).lower()]
        memory.set(f"meals:asked:{now.date().isoformat()}:{slot}", now.isoformat())
        daymeals.answered(memory, slot)
        _clear(memory)
        return f"Noted: no {slot}. Have something with protein when you can, and keep up the water."
    ate = ATE.search(text)
    if not ate or WATER.search(text) or REQUEST.search(text):
        return None
    if not re.search(r"(?i)\b(?:ate|eaten)\b", text) and not re.search(rf"(?i)\b{MEAL}\b", text):
        return None  # "we had a great time": not a meal
    slot = _slot(text, now)
    if SUGGESTED.search(text):
        return _suggested(memory, slot, now)
    foods = FILLER.sub(" ", PEOPLE.sub(" ", ate.group(1)))
    foods = re.sub(rf"(?i)^\s*{MEAL}\s*$", "", foods).strip(" ,.")
    if not foods:
        asked(memory, "meal", slot, now)
        return f"What did you have for {slot}? Say the foods, or “the suggested one”."
    return _foods(memory, foods, slot, now)


# --- body: weight and blood pressure --------------------------------------------------------------------------------
def _body(memory: Memory, text: str) -> str | None:
    from . import bodylog  # noqa: PLC0415
    m = BP.search(text)
    if m:
        got = bodylog.add_bp(memory, m.group(1), m.group(2), m.group(3))
        r = got["reading"]
        said = f"Logged your blood pressure, {r['systolic']} over {r['diastolic']}" + (
            f", pulse {r['pulse']}" if r["pulse"] else "") + ". It's in Health with your week's average."
        return f"{got['alert']} {said}".strip() if got["alert"] else said
    m = WEIGHT.search(text)
    if m:
        v, unit = float(m.group(1)), (m.group(2) or "").lower()
        unit = "lb" if unit.startswith(("lb", "pound")) else "kg" if unit else ("lb" if v > 130 else "kg")
        bodylog.add_measure(memory, "weight", v, unit)
        return f"Logged your weight: {v:g} {unit}. It's in Health with how it's going."
    return None


# --- plans from messages: whose it is, and did you go -----------------------------------------------------------------
WENT = re.compile(r"(?i)\bi (?:just )?(?:went|did|made it|finished|attended|had)\b(?: (?:to|my|the|it))?\s*(.*)$")
NOT_WENT = re.compile(r"(?i)\bi (?:didn'?t|did not|couldn'?t|could not|skipped|missed|wasn'?t able to)\b"
                      r"(?: (?:go|make it|do|attend))?(?: (?:to|my|the))?\s*(.*)$")


def _plans(memory: Memory, text: str, now: datetime) -> str | None:
    from . import msgplans  # noqa: PLC0415
    if REQUEST.search(text):
        return None
    m = NOT_WENT.search(text) or WENT.search(text)
    if not m:
        return None
    p = msgplans.find_today(memory, m.group(1) or text, now)
    if p is None:
        if WENT.search(text) and not NOT_WENT.search(text) and msgplans.STRENGTH.search(text) and \
                re.search(r"(?i)\b(?:training|workout|session|strength|weights|gym|lifting)\b", text):
            from . import activity  # noqa: PLC0415  "I did strength training today", with no plan for it
            activity.log_strength(memory, now.date().isoformat())
            return "Noted: a strength session today. It counts in Health's week."
        return None
    _clear(memory)
    return msgplans.went(memory, p["id"], not NOT_WENT.search(text), text)


def _who_is(memory: Memory, text: str) -> str | None:
    """"Yohan is my strength trainer", "Dr. Rao is our dentist": who someone is, kept by code."""
    from . import msgplans  # noqa: PLC0415
    m = re.match(rf"^\s*((?:Dr\.?\s+)?[A-Z][\w'-]*(?:\s+[A-Z][\w'-]*)?)\s+is\s+(?:my|our|(?:my|our) (?:son|daughter|"
                 rf"kids?|children)['’]?s?)\s+((?:[a-z][a-z' -]{{0,30}}?\s)?(?:{msgplans.ROLES}))\s*[.!]?\s*$", text, re.I)
    if not m or m.group(1).lower() in ("this", "that", "it", "he", "she", "there", "here", "what", "who", "which"):
        return None
    return msgplans.tell_role(memory, m.group(1), m.group(2).lower())


# --- the door ---------------------------------------------------------------------------------------------------------
def handle(memory: Memory, text: str, now: datetime | None = None) -> str | None:
    """Buddy's answer when the words are about water, meals, weight or blood pressure (or answer Buddy's own
    question about them); None for anything else, which goes on as usual."""
    now = _now(now)
    text = " ".join(str(text or "").split())
    if not text or len(text) > 300:
        return None
    pending = _pending(memory, now)
    if pending and pending["what"] in ("whose", "went"):
        from . import msgplans  # noqa: PLC0415
        plan_id = int(pending.get("slot") or 0)
        if pending["what"] == "whose" and (msgplans.ME.match(text) or (len(text.split()) <= 6 and
                                                                      re.search(r"[A-Z][a-z]+", text))):
            _clear(memory)
            return msgplans.set_whose(memory, plan_id, text)
        if pending["what"] == "went":
            other = re.search(r"\b([A-Z][a-z]+)\s+(?:went|did|took it)\b", text)
            if YES.match(text) or NO.match(text) or (other and len(text.split()) <= 6):
                _clear(memory)
                return msgplans.went(memory, plan_id, bool(YES.match(text)) and not NO.match(text), text)
    if pending and pending["what"] in ("water", "meal") and (YES.match(text) or NO.match(text)):
        rest = re.sub(r"(?i)^\s*(?:yes|yep|yeah|yup|ya|done|i did|sure)[,.! ]*", "", text)
        if pending["what"] == "water":
            if NO.match(text):
                _clear(memory)
                return "OK. Have one when you can."
            return _water(memory, f"I drank {rest or 'a glass of'} water" if not WATER.search(text) else text, now)
        if pending["what"] == "meal":
            slot = pending.get("slot") or _slot(text, now)
            if NO.match(text):
                _clear(memory)
                return f"OK. If you skipped {slot}, have something with protein when you can."
            if SUGGESTED.search(text):
                return _suggested(memory, slot, now)
            foods = FILLER.sub(" ", PEOPLE.sub(" ", rest)).strip(" ,.")
            if foods and not YES.match(foods):
                return _foods(memory, foods, slot, now)
            return f"What did you have for {slot}? Say the foods, or “the suggested one”."
    if pending and pending["what"] == "meal" and not YES.match(text) and not NO.match(text) and \
            SUGGESTED.search(text) and len(text) < 60:
        return _suggested(memory, pending.get("slot") or _slot(text, now), now)
    try:
        return _who_is(memory, text) or _water(memory, text, now) or _meals(memory, text, now) or \
            _body(memory, text) or _plans(memory, text, now)
    except ToolError as e:
        return str(e)
