"""A plate read by the phone's own AI (Scan food → Dish → What's on my plate?, Gemini Nano on the phone): only the
foods' names and the phone's guess of how many grams of each come here, never the picture. Buddy's code then:

- finds USDA's numbers for each food: the food the owner added for that name before, else USDA's closest match for
  the words (only the words go to USDA, as when they're typed);
- adds the plate up at those amounts (the owner fixes a guess with − and + before adding it), with its style: how
  the calories split between protein, carbohydrate and fat;
- gives one verdict against the owner's plan, labs and conditions (dietcheck.py): Good for you, Cheat meal (fine
  now and then: two a week), or Skip it, each with the reasons it rests on.

Code only: no AI model sees the owner's health or this verdict; the phone's AI saw only the photo. Not medical advice.

  read(memory, foods)          -> {"items": [...], "unmatched": [...]}  (foods: [{"name", "grams"}] from the phone)
  check(memory, items)         -> {"verdict": good | cheat | skip | partial, "headline", "style", "totals", "lines"}
  add(memory, items, slot)     -> each food into the meal; the name -> food kept for next time; the verdict kept
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

from . import coach, dietcheck, foodfacts
from .memory import Memory
from .tools import ToolError, local_now

SCHEMA = """
CREATE TABLE IF NOT EXISTS plate_picks (
    name TEXT PRIMARY KEY COLLATE NOCASE,   -- the food as the phone's AI named it ("pita bread")
    food TEXT NOT NULL,                     -- the USDA food the owner added for it (id, name, kind, per100, portions)
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plate_meals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    slot TEXT NOT NULL DEFAULT '',
    foods TEXT NOT NULL,                    -- the names, comma-separated
    calories INTEGER,
    verdict TEXT NOT NULL                   -- good | cheat | skip | partial, as shown when it was added
);
"""
MAX_FOODS = 8
CHEAT_A_WEEK = 2   # cheat meals that are fine in a week (Monday to Sunday); the next one is a Skip
BIG_MEAL = 0.6     # one plate with this share of the day's calories is a Skip
NUMBERS = dietcheck.NUMBERS
HEADLINES = {"good": "Good for you", "cheat": "Cheat meal: fine now and then", "skip": "Skip it",
             "partial": "Not fully checked"}
NOTE = ("Worked out by Buddy's code from USDA's numbers for each food at these amounts and your plan, labs and "
        "conditions. The phone's own AI named the foods from the photo, on the phone; no AI model sees your health. "
        "Not medical advice.")
STOP_WORDS = {"with", "and", "the", "of", "on", "in", "a", "some", "fresh", "plain", "piece", "slice", "side"}
OTHER_THING = {"dressing", "sauce", "soup", "juice", "drink", "beverage", "powder", "mix", "dry", "dehydrated",
               "flavored", "candy", "chips", "crackers", "imitation", "substitute", "formula", "infant", "toddler",
               "baby", "babyfood", "concentrate", "spread", "seasoning", "gravy"}  # in the name, not in the words


def _ready(memory: Memory) -> None:
    memory.db.executescript(SCHEMA)


def _name(v) -> str:
    return re.sub(r"[^\w '&(),.-]", "", " ".join(str(v or "").split()), flags=re.UNICODE)[:60].strip()


def _grams(v) -> float:
    try:
        g = float(v)
    except (TypeError, ValueError):
        return 0.0
    return round(g, 1) if 1 <= g <= 1500 else 0.0


def _per100(raw) -> dict:
    out = {}
    for k in NUMBERS:
        v = (raw or {}).get(k) if isinstance(raw, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= (5000 if k == "sodium_mg" else 1000):
            out[k] = round(float(v), 2)
    return out


def _food(raw) -> dict | None:
    """A USDA food as the page holds it, checked: its numbers per 100 g, its name, and its portions."""
    if not isinstance(raw, dict):
        return None
    per100 = _per100(raw.get("per100"))
    if "kcal" not in per100:
        return None
    portions = [{"label": str(p.get("label") or "")[:60], "grams": float(p["grams"])}
                for p in (raw.get("portions") or [])[:8] if isinstance(p, dict)
                and isinstance(p.get("grams"), (int, float)) and 0 < p["grams"] <= 3000]
    return {"id": raw.get("id") if isinstance(raw.get("id"), (int, str)) else None,
            "name": " ".join(str(raw.get("name") or "").split())[:120] or "Food", "kind": str(raw.get("kind") or "")[:40],
            "per100": per100, "portions": portions, "ingredients": " ".join(str(raw.get("ingredients") or "").split())[:1500]}


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in STOP_WORDS]


def _stem(w: str) -> str:
    return w[:-3] + "y" if w.endswith("ies") else w[:-2] if w.endswith("es") and len(w) > 4 else \
        w[:-1] if w.endswith("s") and len(w) > 3 else w


def best(found: list[dict], query: str) -> dict | None:
    """USDA's closest food for the words: not another thing made from it (salad dressing for "salad"), the most of
    the words in its name, then basic and survey foods before branded ones, then the shorter name."""
    want = {_stem(w) for w in _words(query)}
    order = {"USDA basic food": 0, "As people eat it": 1, "Branded product": 2}

    def score(f):
        have = {_stem(w) for w in _words(f["name"])}
        other = bool({_stem(w) for w in OTHER_THING} & have - want)
        return (other, -len(want & have), order.get(f["kind"], 3), len(f["name"]))
    usable = [f for f in found if (f.get("per100") or {}).get("kcal") is not None]
    return min(usable, key=score) if usable else None


def picked(memory: Memory, name: str) -> dict | None:
    _ready(memory)
    row = memory.db.execute("SELECT food FROM plate_picks WHERE name = ?", (_name(name),)).fetchone()
    return _food(json.loads(row["food"])) if row else None


def read(memory: Memory, foods, env=None, fetch=None) -> dict:
    """Each food the phone named, with USDA's numbers: the one the owner added for that name before, else USDA's
    closest match. An amount the phone didn't guess is the food's first household portion, else 100 g."""
    clean, seen = [], set()
    for f in foods if isinstance(foods, list) else []:
        n = _name(f.get("name") if isinstance(f, dict) else f)
        if n and n.lower() not in seen and n.lower() != "none":
            seen.add(n.lower())
            clean.append((n, _grams(f.get("grams")) if isinstance(f, dict) else 0.0))
    if not clean:
        raise ToolError("The phone didn't name any food on the plate: try again closer, or type the foods.")
    items, unmatched = [], []
    for n, g in clean[:MAX_FOODS]:
        food, source = picked(memory, n), "yours"
        if food is None:
            food, source = best(foodfacts.foods(memory, n, env=env, fetch=fetch), n), "usda"
        if food is None:
            unmatched.append(n)
            continue
        food = _food(food)
        if not g:
            g = food["portions"][0]["grams"] if food["portions"] else 100.0
        items.append({"name": n, "food": food, "grams": round(g), "guessed": True, "source": source})
    return {"items": items, "unmatched": unmatched}


def items_from(raw) -> list[dict]:
    """The plate as the page sends it back (amounts fixed, foods changed or taken off), checked."""
    out = []
    for r in (raw if isinstance(raw, list) else [])[:MAX_FOODS]:
        if not isinstance(r, dict):
            continue
        name, food, grams = _name(r.get("name")), _food(r.get("food")), _grams(r.get("grams"))
        if name and food and grams:
            out.append({"name": name, "food": food, "grams": grams})
    if not out:
        raise ToolError("Nothing on the plate to check.")
    return out


def totals(items: list[dict]) -> dict:
    out = {k: 0.0 for k in NUMBERS}
    has = {k: False for k in NUMBERS}
    for it in items:
        for k, v in it["food"]["per100"].items():
            out[k] += v * it["grams"] / 100
            has[k] = True
    return {k: round(v, 1) for k, v in out.items() if has[k]} | {"grams": round(sum(i["grams"] for i in items))}


def style(t: dict) -> dict:
    """How the plate's calories split between protein, carbohydrate and fat (4, 4 and 9 kcal a gram)."""
    p, c, f = 4 * t.get("protein_g", 0), 4 * t.get("carbs_g", 0), 9 * t.get("fat_g", 0)
    whole = p + c + f
    if whole < 1:
        return {"label": "", "split": {}}
    split = {"protein": round(100 * p / whole), "carbs": round(100 * c / whole), "fat": round(100 * f / whole)}
    names = [n for n, on in (("High protein", split["protein"] >= 30), ("Carb heavy", split["carbs"] >= 60),
                             ("High fat", split["fat"] >= 40)) if on] or ["Balanced"]
    return {"label": " · ".join(names), "split": split,
            "text": f"{split['protein']}% of the calories from protein, {split['carbs']}% from carbs, "
                    f"{split['fat']}% from fat."}


def _week_start(now: datetime) -> str:
    return (now.date() - timedelta(days=now.weekday())).isoformat()


def cheats_this_week(memory: Memory, now: datetime | None = None) -> int:
    _ready(memory)
    now = now or local_now()
    return memory.db.execute("SELECT COUNT(*) FROM plate_meals WHERE verdict = 'cheat' AND day >= ?",
                             (_week_start(now),)).fetchone()[0]


def check(memory: Memory, items: list[dict], now: datetime | None = None) -> dict:
    """The whole plate against the owner's plan (dietcheck), as one verdict: Skip it when something on it is on
    the allergy list or the foods to avoid (or meat on a vegetarian menu), when two things the owner's labs or
    conditions keep low are high, when it's most of a day's calories, or when this week's cheat meals are used up;
    a Cheat meal when anything else is too much (calories, saturated fat, sodium, sugar); Good for you when nothing
    is, with any tip (more protein or fibre) still shown."""
    now = now or local_now()
    t = totals(items)
    per100 = {k: v * 100 / t["grams"] for k, v in t.items() if k in NUMBERS}
    names = ", ".join(dict.fromkeys([i["name"] for i in items] + [i["food"]["name"] for i in items]))
    rice = sum(i["grams"] for i in items if re.search(r"\brice\b", f"{i['name']} {i['food']['name']}", re.I)
               and not dietcheck.WHITE_RICE_OK.search(f"{i['name']} {i['food']['name']}"))
    got = dietcheck.check(memory, names, per100, t["grams"], " ".join(i["food"]["ingredients"] for i in items)[:2000],
                          now=now, rice_g=rice)
    lines = got["lines"]
    watch = [x for x in lines if x["level"] == "watch" and not x.get("tip")]  # "add vegetables" isn't a cheat
    try:
        from . import dietplan  # noqa: PLC0415
        target = dietplan.targets(memory)["calories"]["value"]
    except Exception:  # noqa: BLE001 - no plan yet: the share of the day isn't known
        target = None
    kcal = got["amount"]["kcal"]
    cheats = cheats_this_week(memory, now)
    why = ""
    if got["verdict"] == "stop":
        verdict, why = "skip", next(x["text"] for x in lines if x["level"] == "stop")
    elif (avoid := [x for x in watch if x["topic"] == "allergy"]):
        verdict, why = "skip", avoid[0]["text"]
    elif len(labs := [x for x in watch if x["topic"] == "labs"]) >= 2:
        verdict, why = "skip", "Two things your labs or conditions keep low are high on this plate."
    elif target and kcal >= BIG_MEAL * target:
        verdict, why = "skip", f"{round(100 * kcal / target)}% of your day's calories on one plate."
    elif watch and cheats >= CHEAT_A_WEEK:
        verdict, why = "skip", f"It's a cheat meal, and you've had {cheats} this week already (two a week is fine)."
    elif watch:
        verdict = "cheat"
        why = f"Your {['first', 'second'][min(cheats, 1)]} cheat meal this week (two a week is fine)."
    elif got["verdict"] == "partial":
        verdict, why = "partial", "Buddy needs your plan to check it fully: set it up in Plan → Menu."
    else:
        verdict = "good"
    return {"verdict": verdict, "headline": HEADLINES[verdict] + (f": {why}" if why and verdict == "skip" else ""),
            "why": why, "style": style(t), "totals": {k: round(v) if k in ("kcal", "sodium_mg", "grams") else v
                                                     for k, v in t.items()},
            "lines": lines, "cheats_this_week": cheats, "goal": got.get("goal"), "note": NOTE}


def add(memory: Memory, items: list[dict], slot: str = "", now: datetime | None = None) -> dict:
    """Each food into the meal for the time (or the slot given), at its amount; the food added for each name is
    kept, so the next plate with it uses it; the plate's verdict is kept for this week's cheat meals."""
    _ready(memory)
    now = now or local_now()
    verdict = check(memory, items, now)["verdict"]
    slot = slot if slot in coach.SLOTS else coach.slot_for(now)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for it in items:
        amount = foodfacts.portion(it["food"], it["grams"])
        coach.add_meal(memory, f"{it['food']['name']} ({it['grams']:g} g)", amount.get("kcal"), amount.get("protein_g"),
                       now=now, extra={k: amount.get(k) for k in coach.EXTRA}, slot=slot)
        memory.db.execute("INSERT INTO plate_picks (name, food, updated_at) VALUES (?, ?, ?) ON CONFLICT(name) DO "
                          "UPDATE SET food = excluded.food, updated_at = excluded.updated_at",
                          (it["name"], json.dumps(it["food"]), stamp))
    kcal = round(sum(it["food"]["per100"]["kcal"] * it["grams"] / 100 for it in items))
    memory.db.execute("INSERT INTO plate_meals (day, slot, foods, calories, verdict) VALUES (?, ?, ?, ?, ?)",
                      (now.date().isoformat(), slot, ", ".join(i["name"] for i in items)[:300], kcal, verdict))
    memory.db.commit()
    return {"slot": slot, "added": [i["name"] for i in items], "verdict": verdict, "calories": kcal,
            "cheats_this_week": cheats_this_week(memory, now)}


def forget(memory: Memory, name: str) -> None:
    """Forget the food kept for a name (the next plate with it uses USDA's closest match again)."""
    _ready(memory)
    memory.db.execute("DELETE FROM plate_picks WHERE name = ?", (_name(name),))
    memory.db.commit()
