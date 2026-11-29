"""Near a good place on a trip: when the owner's phone is close to one of the trip guide's places (the cheapest
well-reviewed food, the sights and things to do Buddy picked for that city), Buddy says so.

  "You're 350 m from Koshary Abou Tarek (4.5 on reviews, about 80 EGP): Egypt's classic koshary."

Where the places are: the latitude and longitude the trip's advice gave, else looked up once by the place's name
and city on OpenStreetMap's Nominatim (its public search, at most one request a second, with Buddy's name; only the
public place name is sent, never where the owner is). Where the owner is stays on the server: the distance is
worked out here. Said only on a trip day, while awake (8 am to 10 pm), food around meal times (11:30 to 2:30, 6 to
9:30), within 600 m, each place once a trip, at most one an hour and 5 a day. The owner's thumbs on these messages
quiet them (attention.py).
"""

from __future__ import annotations

import json
import logging
import math
import time as _time
from datetime import datetime, timedelta, timezone

from .memory import Memory
from .tools import local_now

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS trip_places (
    trip TEXT NOT NULL,
    name TEXT NOT NULL,
    city TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'do',      -- eat | see | do | shop
    lat REAL, lng REAL,                   -- NULL: not found
    detail TEXT NOT NULL DEFAULT '',
    said_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (trip, name)
);
"""
NEAR_M = 600
MAX_A_DAY = 5
GAP_MIN = 60
LOOKUPS = 5             # places looked up on the map a round
FRESH_MIN = 20          # the phone's location must be this recent
MEALS = ((11 * 60 + 30, 14 * 60 + 30), (18 * 60, 21 * 60 + 30))
SAID_KEY = "tripnear:said"


def _ready(memory: Memory) -> None:
    memory.db.executescript(SCHEMA)


def metres(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def _geocode(query: str):
    from .connect import _nominatim  # noqa: PLC0415
    _time.sleep(1.1)  # Nominatim's policy: one request a second
    return _nominatim(query)


def sync(memory: Memory, trip: dict, advice: dict, geocode=None) -> int:
    """The trip's places from its advice (guide picks and the food places), with where they are."""
    _ready(memory)
    rows = []
    for g in advice.get("guide") or []:
        rows.append((g.get("title"), g.get("city"), g.get("kind") or "do", g.get("lat"), g.get("lng"), g.get("why")))
    for p in (advice.get("food") or {}).get("places") or []:
        detail = " · ".join(x for x in (p.get("rating"), p.get("price")) if x)
        rows.append((p.get("name"), p.get("city"), "eat", p.get("lat"), p.get("lng"),
                     (f"({detail}) " if detail else "") + (p.get("why") or "")))
    for name, city, kind, lat, lng, why in rows:
        if not name:
            continue
        memory.db.execute("INSERT INTO trip_places (trip, name, city, kind, lat, lng, detail) VALUES (?, ?, ?, ?, ?, ?, ?) "
                          "ON CONFLICT (trip, name) DO UPDATE SET lat = COALESCE(excluded.lat, lat), "
                          "lng = COALESCE(excluded.lng, lng), detail = excluded.detail",
                          (trip["key"], str(name)[:160], str(city or "")[:60], kind, lat, lng, str(why or "")[:300]))
    looked = 0
    for r in memory.db.execute("SELECT name, city FROM trip_places WHERE trip = ? AND lat IS NULL AND detail != "
                               "'not found'", (trip["key"],)).fetchall():
        if looked >= LOOKUPS:
            break
        looked += 1
        try:
            pos = (geocode or _geocode)(f"{r['name']}, {r['city']}" if r["city"] else r["name"])
        except Exception:  # noqa: BLE001 - offline: next round
            log.debug("tripnear: lookup failed", exc_info=True)
            break
        if pos:
            memory.db.execute("UPDATE trip_places SET lat = ?, lng = ? WHERE trip = ? AND name = ?",
                              (pos[0], pos[1], trip["key"], r["name"]))
        else:
            memory.db.execute("UPDATE trip_places SET detail = 'not found' WHERE trip = ? AND name = ?",
                              (trip["key"], r["name"]))
    memory.db.commit()
    return looked


LEAVE_KEY = "tripnear:left"


def leave_nudge(memory: Memory, now: datetime | None = None) -> str | None:
    """"Leave by 7:20 for the Giza Pyramids": 15 minutes before the day plan's time to leave, once."""
    from . import myday  # noqa: PLC0415
    now = now or local_now()
    trip = next((t for t in myday.trips(memory, now.date()) if t["status"] == "now"), None)
    row = memory.db.execute("SELECT data FROM trip_advice WHERE trip = ?", (trip["key"],)).fetchone() if trip else None
    if row is None:
        return None
    day = next((d for d in json.loads(row["data"]).get("days_plan") or [] if d["day"] == now.date().isoformat()), None)
    try:
        said = set(json.loads(memory.get(LEAVE_KEY) or "[]"))
    except ValueError:
        said = set()
    mins = now.hour * 60 + now.minute
    for s in (day or {}).get("sights") or []:
        if not s.get("leave_by"):
            continue
        h, m = map(int, s["leave_by"].split(":"))
        key = f"{now.date().isoformat()}|{s['title']}"
        if key not in said and h * 60 + m - 15 <= mins <= h * 60 + m:
            memory.set(LEAVE_KEY, json.dumps(sorted(said | {key})[-40:]))
            why = f" ({s['why_time']})" if s.get("why_time") else ""
            opens = ", when it opens" if s.get("at_opening") else ""
            return (f"Leave by {s['leave_by']} for {s['title']}: about {s['travel_min']} min {s['how']}, to be there "
                    f"at {s['arrive']}{opens}{why}.")
    return None


def nudge(memory: Memory, now: datetime | None = None, geocode=None, here: dict | None = None) -> str | None:
    """The one good place to mention now, if the owner is near it on a trip day."""
    from . import myday  # noqa: PLC0415
    _ready(memory)
    now = now or local_now()
    mins = now.hour * 60 + now.minute
    if not 8 * 60 <= mins <= 22 * 60:
        return None
    trip = next((t for t in myday.trips(memory, now.date()) if t["status"] == "now"), None)
    if trip is None:
        return None
    row = memory.db.execute("SELECT data FROM trip_advice WHERE trip = ?", (trip["key"],)).fetchone()
    if row is None:
        return None
    sync(memory, trip, json.loads(row["data"]), geocode)
    if here is None:
        from .location import Location  # noqa: PLC0415
        here = Location(memory).current()
    if not here or "lat" not in here:
        return None
    try:
        fresh = datetime.fromisoformat(here["at"]) >= datetime.now(timezone.utc) - timedelta(minutes=FRESH_MIN)
    except (KeyError, TypeError, ValueError):
        fresh = False
    if not fresh:
        return None
    try:
        said = json.loads(memory.get(SAID_KEY) or "[]")
    except ValueError:
        said = []
    today = [s for s in said if s[:10] == now.date().isoformat()]
    if len(today) >= MAX_A_DAY or (said and datetime.fromisoformat(said[-1]) > now - timedelta(minutes=GAP_MIN)):
        return None
    meal = any(a <= mins <= z for a, z in MEALS)
    best = None
    for r in memory.db.execute("SELECT * FROM trip_places WHERE trip = ? AND lat IS NOT NULL AND said_at = ''",
                               (trip["key"],)):
        if r["kind"] == "eat" and not meal:
            continue
        d = metres((here["lat"], here["lng"]), (r["lat"], r["lng"]))
        if d <= NEAR_M and (best is None or d < best[0]):
            best = (d, dict(r))
    if best is None:
        return None
    d, p = best
    memory.db.execute("UPDATE trip_places SET said_at = ? WHERE trip = ? AND name = ?",
                      (now.isoformat(), trip["key"], p["name"]))
    memory.db.commit()
    memory.set(SAID_KEY, json.dumps((said + [now.isoformat()])[-20:]))
    dist = f"{round(d / 50) * 50:.0f} m" if d >= 100 else "right by"
    lead = "Hungry? " if p["kind"] == "eat" else ""
    where = f"You're {dist} from" if dist != "right by" else "You're right by"
    detail = p["detail"]
    if detail.startswith("(") and ")" in detail:  # "(4.5 on reviews · EGP 80) the classic"
        head, rest = detail[:detail.index(")") + 1], detail[detail.index(")") + 1:].strip()
        named = f"{p['name']} {head}" + (f": {rest}" if rest else "")
    else:
        named = f"{p['name']}: {detail}" if detail else p["name"]
    return f"{lead}{where} {named} (from your trip guide)."
