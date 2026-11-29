"""Reviews and timing for the places on a trip, from official APIs only (Buddy never scrapes):

  Google Places   rating, number of reviews, price level, opening hours, where it is (BUDDY_GOOGLE_PLACES_KEY)
  Tripadvisor     rating, review count, its ranking ("#12 of 3,400 restaurants in Cairo") (BUDDY_TRIPADVISOR_KEY)
  Yelp            rating and review count; strong in the US and Canada, thin elsewhere (BUDDY_YELP_KEY)
  Google Routes   how long it takes from the stay to a sight, with traffic, for the time to leave (the Google key)
  Web search      the trip's advice already reads public review pages, forums and posts (Claude, no key)

When a trip's advice is made, the ratings and opening hours are read live and used to pick and time things:
- each day with sights gets a plan: the time to be at each one (its opening time, or the best time reviews and the
  advice give: before the crowds and the heat), how long it takes from the stay (Google Routes with traffic, else
  an estimate from the distance), and the time to leave; then the next sight after the visit;
- lunch near the day's first sight and dinner near the stay: the cheapest places that reviews rate well (4.2 or
  more on 100 or more reviews), every source merged.
What's kept follows each source's terms: Google, a place's ID (and where it is, 30 days); Tripadvisor, a place's ID;
Yelp, its answers for 24 hours. So the plan keeps Buddy's own picks and times with each place's IDs and links, and
the ratings are read again, live, when the owner taps a place ("today's ratings"), each with its source's name and
link. Only public names, cities and the places' own locations go to these services; the stay's location, rounded
to about 100 m, goes to Google Routes, and to about 1 km for "dinner near the stay"; never the phone's position.
Each source has a daily cap.
"""

from __future__ import annotations

import json
import logging
import math
import re
import urllib.parse
from datetime import date, datetime, timedelta, timezone

from . import gateway
from .memory import Memory
from .tools import local_now

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS place_reviews (
    source TEXT NOT NULL,
    query TEXT NOT NULL,
    data TEXT NOT NULL,                   -- Google: id and location; Tripadvisor: id; Yelp: its answer
    at TEXT NOT NULL,
    PRIMARY KEY (source, query)
);
"""
KEEP_DAYS = {"google": 30, "tripadvisor": 3650, "yelp": 1}
DAILY = {"google": 150, "tripadvisor": 30, "yelp": 150, "routes": 80}  # Tripadvisor: under its 1,000 free a month
G_FIELDS = ("places.id,places.displayName,places.rating,places.userRatingCount,places.priceLevel,places.location,"
            "places.googleMapsUri,places.regularOpeningHours")
PRICE = {"PRICE_LEVEL_FREE": 0, "PRICE_LEVEL_INEXPENSIVE": 1, "PRICE_LEVEL_MODERATE": 2, "PRICE_LEVEL_EXPENSIVE": 3,
         "PRICE_LEVEL_VERY_EXPENSIVE": 4}
GOOD, ENOUGH = 4.2, 100          # a place reviews rate well: this rating or more, on this many reviews or more
BUFFER_MIN = 10                  # leave this much earlier than the travel time
VISIT_MIN = 120                  # a sight's visit when the advice doesn't say
CITY_KMH = 22                    # an estimate's speed in a city, when Google Routes isn't set


def _ready(memory: Memory) -> None:
    memory.db.executescript(SCHEMA)


def sources(env=None) -> list[str]:
    return [s for s, k in (("google", "BUDDY_GOOGLE_PLACES_KEY"), ("tripadvisor", "BUDDY_TRIPADVISOR_KEY"),
                           ("yelp", "BUDDY_YELP_KEY")) if gateway._secret(env, k)]


def _spend(memory: Memory, source: str) -> bool:
    """One more call to a source today, within its daily cap."""
    key = f"placereviews:{source}:{local_now().date().isoformat()}"
    used = int(memory.get(key) or 0)
    if used >= DAILY[source]:
        return False
    memory.set(key, str(used + 1))
    return True


def _kept(memory: Memory, source: str, query: str) -> dict | None:
    _ready(memory)
    row = memory.db.execute("SELECT data, at FROM place_reviews WHERE source = ? AND query = ?",
                            (source, query)).fetchone()
    if row and datetime.fromisoformat(row["at"]) > datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS[source]):
        return json.loads(row["data"])
    return None


def _keep(memory: Memory, source: str, query: str, data: dict) -> None:
    _ready(memory)
    memory.db.execute("INSERT OR REPLACE INTO place_reviews (source, query, data, at) VALUES (?, ?, ?, ?)",
                      (source, query, json.dumps(data), datetime.now(timezone.utc).isoformat()))
    memory.db.commit()


def _live(memory: Memory, source: str, get):
    if not _spend(memory, source):
        return None
    try:
        return get()
    except Exception as e:  # noqa: BLE001 - one source down: the others still count
        log.info("placereviews: %s failed (%s)", source, type(e).__name__)
        return None


def purge(memory: Memory) -> int:
    _ready(memory)
    n = 0
    for source, days in KEEP_DAYS.items():
        cut = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        n += memory.db.execute("DELETE FROM place_reviews WHERE source = ? AND at < ?", (source, cut)).rowcount
    memory.db.commit()
    return n


# --- each source (live) ----------------------------------------------------------------------------------------------
def _google_place(p: dict) -> dict:
    loc = p.get("location") or {}
    return {"source": "Google", "id": p.get("id", ""), "name": (p.get("displayName") or {}).get("text", ""),
            "rating": p.get("rating"), "count": p.get("userRatingCount"), "price": PRICE.get(p.get("priceLevel") or ""),
            "lat": loc.get("latitude"), "lng": loc.get("longitude"), "url": p.get("googleMapsUri", ""),
            "periods": (p.get("regularOpeningHours") or {}).get("periods") or []}


def google_find(memory: Memory, name: str, city: str, env=None, fetch=None) -> dict | None:
    """A place on Google, live: by its kept ID (Place Details) or found by name (Text Search, then its ID kept)."""
    if "google" not in sources(env):
        return None
    q = f"{name}, {city}" if city else name
    kept = _kept(memory, "google", f"find:{q.lower()}")
    if kept and kept.get("id"):
        got = _live(memory, "google", lambda: gateway.call(
            memory, "google_places", f"/v1/places/{urllib.parse.quote(kept['id'])}",
            headers={"X-Goog-FieldMask": G_FIELDS.replace("places.", "")}, env=env, fetch=fetch, purpose="trip"))
        return _google_place(got) if got else None
    got = _live(memory, "google", lambda: gateway.call(
        memory, "google_places", "/v1/places:searchText", json_body={"textQuery": q, "maxResultCount": 1},
        headers={"X-Goog-FieldMask": G_FIELDS}, env=env, fetch=fetch, purpose="trip"))
    places = (got or {}).get("places") or []
    if not places:
        return None
    p = _google_place(places[0])
    _keep(memory, "google", f"find:{q.lower()}", {"id": p["id"], "lat": p["lat"], "lng": p["lng"]})  # their terms
    return p


def google_food(memory: Memory, lat: float, lng: float, env=None, fetch=None) -> list[dict]:
    if "google" not in sources(env):
        return []
    lat, lng = round(lat, 2), round(lng, 2)
    got = _live(memory, "google", lambda: gateway.call(
        memory, "google_places", "/v1/places:searchText",
        json_body={"textQuery": "restaurant", "includedType": "restaurant", "maxResultCount": 10, "minRating": GOOD,
                   "priceLevels": ["PRICE_LEVEL_INEXPENSIVE", "PRICE_LEVEL_MODERATE"],
                   "locationBias": {"circle": {"center": {"latitude": lat, "longitude": lng}, "radius": 1200.0}}},
        headers={"X-Goog-FieldMask": G_FIELDS}, env=env, fetch=fetch, purpose="trip"))
    return [_google_place(p) for p in (got or {}).get("places") or []]


def _ta(memory: Memory, path: str, params: dict, env=None, fetch=None) -> dict:
    q = urllib.parse.urlencode({"key": gateway._secret(env, "BUDDY_TRIPADVISOR_KEY"), "language": "en", **params})
    return gateway.call(memory, "tripadvisor", f"/api/v1/location/{path}?{q}", env=env, fetch=fetch,
                        purpose="trip") or {}


def _ta_details(memory: Memory, location_id: str, env=None, fetch=None) -> dict | None:
    d = _live(memory, "tripadvisor", lambda: _ta(memory, f"{location_id}/details", {"currency": "USD"}, env, fetch))
    if not d:
        return None
    return {"source": "Tripadvisor", "id": str(location_id), "name": d.get("name", ""),
            "rating": float(d["rating"]) if d.get("rating") else None, "count": int(d.get("num_reviews") or 0) or None,
            "rank": (d.get("ranking_data") or {}).get("ranking_string", ""),
            "price": str(d.get("price_level") or "").count("$") or None, "url": d.get("web_url", ""),
            "lat": float(d["latitude"]) if d.get("latitude") else None,
            "lng": float(d["longitude"]) if d.get("longitude") else None}


def tripadvisor_find(memory: Memory, name: str, city: str, category: str, env=None, fetch=None) -> dict | None:
    if "tripadvisor" not in sources(env):
        return None
    q = f"find:{category}:{name.lower()}:{city.lower()}"
    kept = _kept(memory, "tripadvisor", q)
    if kept is None:
        found = _live(memory, "tripadvisor", lambda: _ta(memory, "search", {"searchQuery": f"{name} {city}".strip(),
                                                                           "category": category}, env, fetch))
        first = ((found or {}).get("data") or [None])[0]
        if not first:
            return None
        kept = {"id": str(first["location_id"])}
        _keep(memory, "tripadvisor", q, kept)  # the location ID only: their caching policy
    return _ta_details(memory, kept["id"], env, fetch)


def tripadvisor_food(memory: Memory, lat: float, lng: float, env=None, fetch=None) -> list[dict]:
    if "tripadvisor" not in sources(env):
        return []
    lat, lng = round(lat, 2), round(lng, 2)
    q = f"food:{lat},{lng}"
    kept = _kept(memory, "tripadvisor", q)
    if kept is None:
        near = _live(memory, "tripadvisor", lambda: _ta(memory, "nearby_search", {
            "latLong": f"{lat},{lng}", "category": "restaurants", "radius": "1.2", "radiusUnit": "km"}, env, fetch))
        kept = {"ids": [str(x["location_id"]) for x in ((near or {}).get("data") or [])[:5]]}
        _keep(memory, "tripadvisor", q, kept)
    return [d for d in (_ta_details(memory, i, env, fetch) for i in kept["ids"]) if d]


def _yelp_biz(b: dict) -> dict:
    c = b.get("coordinates") or {}
    return {"source": "Yelp", "id": b.get("id", ""), "name": b.get("name", ""), "rating": b.get("rating"),
            "count": b.get("review_count"), "price": len(b.get("price") or "") or None,
            "url": (b.get("url") or "").split("?")[0], "lat": c.get("latitude"), "lng": c.get("longitude")}


def _yelp(memory: Memory, query: str, path: str, env=None, fetch=None) -> dict:
    kept = _kept(memory, "yelp", query)  # Yelp's answers may be kept 24 hours
    if kept is not None:
        return kept
    got = _live(memory, "yelp", lambda: gateway.call(memory, "yelp", path, env=env, fetch=fetch, purpose="trip"))
    if got is not None:
        _keep(memory, "yelp", query, got)
    return got or {}


def yelp_find(memory: Memory, name: str, city: str, env=None, fetch=None) -> dict | None:
    if "yelp" not in sources(env):
        return None
    q = urllib.parse.urlencode({"term": name, "location": city or name, "limit": 1})
    biz = _yelp(memory, f"find:{name.lower()}:{city.lower()}", f"/v3/businesses/search?{q}", env, fetch).get("businesses") or []
    return _yelp_biz(biz[0]) if biz and _same(biz[0].get("name", ""), name) else None


def yelp_food(memory: Memory, lat: float, lng: float, env=None, fetch=None) -> list[dict]:
    if "yelp" not in sources(env):
        return []
    lat, lng = round(lat, 2), round(lng, 2)
    q = urllib.parse.urlencode({"latitude": lat, "longitude": lng, "categories": "restaurants", "radius": 1200,
                                "sort_by": "best_match", "limit": 10})
    return [_yelp_biz(b) for b in _yelp(memory, f"food:{lat},{lng}", f"/v3/businesses/search?{q}", env,
                                         fetch).get("businesses") or []]


# --- together --------------------------------------------------------------------------------------------------------
def _norm(name: str) -> str:
    words = re.findall(r"[a-z0-9]+", (name or "").lower())
    return " ".join(w for w in words if w not in ("the", "restaurant", "cafe", "el", "al"))[:40]


def _same(a: str, b: str) -> bool:
    x, y = set(_norm(a).split()), set(_norm(b).split())
    return bool(x and y) and len(x & y) / min(len(x), len(y)) >= 0.5


def score(reviews: list[dict]) -> float:
    """All sources' ratings together, weighted by how many reviews each has (a few reviews count for little)."""
    num = sum((r.get("rating") or 0) * (r.get("count") or 0) for r in reviews if r.get("rating"))
    n = sum(r.get("count") or 0 for r in reviews if r.get("rating"))
    return round((num + 50 * 4.0) / (n + 50), 2)


def _ref(found: list[dict]) -> dict:
    """What may be kept of a place: its IDs and links by source (not its ratings: the sources' terms)."""
    return {"ids": {r["source"].lower(): r["id"] for r in found if r.get("id")},
            "links": {r["source"]: r["url"] for r in found if r.get("url")}}


def look(memory: Memory, name: str, city: str, kind: str = "see", env=None, fetch=None) -> list[dict]:
    """One place on every source set up, live."""
    return [g for g in (google_find(memory, name, city, env, fetch),
                        tripadvisor_find(memory, name, city, "restaurants" if kind == "eat" else "attractions",
                                         env, fetch),
                        yelp_find(memory, name, city, env, fetch) if kind == "eat" else None) if g]


def ratings(memory: Memory, ids: dict, env=None, fetch=None) -> list[dict]:
    """Today's ratings for one place, live from each source by its kept ID (the trip page's "Ratings")."""
    out = []
    if ids.get("google") and "google" in sources(env):
        got = _live(memory, "google", lambda: gateway.call(
            memory, "google_places", f"/v1/places/{urllib.parse.quote(str(ids['google']))}",
            headers={"X-Goog-FieldMask": "id,rating,userRatingCount,googleMapsUri"}, env=env, fetch=fetch,
            purpose="trip"))
        if got and got.get("rating"):
            out.append({"source": "Google", "rating": got["rating"], "count": got.get("userRatingCount"),
                        "url": got.get("googleMapsUri", "")})
    if ids.get("tripadvisor") and "tripadvisor" in sources(env):
        d = _ta_details(memory, str(ids["tripadvisor"]), env, fetch)
        if d and d.get("rating"):
            out.append({k: d[k] for k in ("source", "rating", "count", "rank", "url") if d.get(k) not in (None, "")})
    if ids.get("yelp") and "yelp" in sources(env):
        b = _yelp(memory, f"biz:{ids['yelp']}", f"/v3/businesses/{urllib.parse.quote(str(ids['yelp']))}", env, fetch)
        if b.get("rating"):
            out.append({"source": "Yelp", "rating": b["rating"], "count": b.get("review_count"),
                        "url": (b.get("url") or "").split("?")[0]})
    return out


def food_near(memory: Memory, lat: float, lng: float, env=None, fetch=None, n: int = 2) -> list[dict]:
    """The cheapest places to eat near a point that reviews rate well, every source merged (live)."""
    merged: list[dict] = []
    for r in google_food(memory, lat, lng, env, fetch) + tripadvisor_food(memory, lat, lng, env, fetch) + \
            yelp_food(memory, lat, lng, env, fetch):
        if not r.get("name") or not r.get("rating"):
            continue
        m = next((x for x in merged if _same(x["name"], r["name"])), None)
        if m is None:
            m = {"name": r["name"], "found": [], "price": r.get("price"), "lat": r.get("lat"), "lng": r.get("lng")}
            merged.append(m)
        m["found"].append(r)
        m["price"] = m["price"] if m["price"] is not None else r.get("price")
    good = [m for m in merged if score(m["found"]) >= GOOD - 0.1 and sum(r.get("count") or 0 for r in m["found"]) >= ENOUGH]
    good.sort(key=lambda m: (m["price"] if m["price"] is not None else 2, -score(m["found"])))
    out = []
    for m in good[:n]:
        out.append({"name": m["name"], **_ref(m["found"]), "cheap": m["price"] is not None and m["price"] <= 1,
                    "metres": round(metres((lat, lng), (m["lat"], m["lng"]))) if m.get("lat") is not None else None,
                    "sources": sorted({r["source"] for r in m["found"]})})
    return out


# --- timing ---------------------------------------------------------------------------------------------------------
def metres(a, b) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def opening(periods: list, day: date) -> tuple[int, int] | None:
    """(opens, closes) in minutes that day, from Google's periods (day 0 is Sunday)."""
    weekday = (day.weekday() + 1) % 7
    for p in periods or []:
        o, c = p.get("open") or {}, p.get("close") or {}
        if o.get("day") == weekday:
            start = int(o.get("hour", 0)) * 60 + int(o.get("minute", 0))
            end = int(c.get("hour", 23)) * 60 + int(c.get("minute", 59)) if c else 24 * 60
            return start, end if end > start else end + 24 * 60
    return None


def travel(memory: Memory, a: tuple[float, float], b: tuple[float, float], depart: datetime, env=None,
           fetch=None) -> tuple[int, str]:
    """Minutes from a to b leaving then: Google Routes with traffic when set, else an estimate from the distance."""
    if "google" in sources(env):
        o, d = (round(a[0], 3), round(a[1], 3)), (round(b[0], 3), round(b[1], 3))
        when = max(depart, datetime.now(timezone.utc) + timedelta(minutes=5)).astimezone(timezone.utc)
        got = _live(memory, "routes", lambda: gateway.call(memory, "google_routes", "/directions/v2:computeRoutes", json_body={
            "origin": {"location": {"latLng": {"latitude": o[0], "longitude": o[1]}}},
            "destination": {"location": {"latLng": {"latitude": d[0], "longitude": d[1]}}},
            "travelMode": "DRIVE", "routingPreference": "TRAFFIC_AWARE",
            "departureTime": when.strftime("%Y-%m-%dT%H:%M:%SZ")},
            headers={"X-Goog-FieldMask": "routes.duration,routes.distanceMeters"}, env=env, fetch=fetch,
            purpose="trip", personal=True))
        seconds = int(str(((got or {}).get("routes") or [{}])[0].get("duration") or "0s").rstrip("s") or 0)
        if seconds:
            return max(1, round(seconds / 60)), "by car with traffic (Google)"
    km = metres(a, b) / 1000 * 1.35
    return max(5, round(km / CITY_KMH * 60) + 5), "by car, estimated from the distance"


def _clock(m: int) -> str:
    m %= 24 * 60
    return f"{m // 60:02d}:{m % 60:02d}"


def _hm(t: str) -> int | None:
    m = re.match(r"^(\d{1,2}):(\d{2})", str(t or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def day_plan(memory: Memory, day: date, stay: dict | None, sights: list[dict], env=None, fetch=None) -> dict:
    """One day: when to be at each sight and when to leave for it, lunch near the first, dinner near the stay.
    Each sight's live finds (its location and opening hours) are used here and not kept."""
    from .tools import user_tz  # noqa: PLC0415
    out: dict = {"day": day.isoformat(), "stay": (stay or {}).get("name", ""), "sights": [], "lunch": [], "dinner": []}
    here = (stay["lat"], stay["lng"]) if stay and stay.get("lat") is not None else None
    clock = None
    first = None
    for s in [s for s in sights if s.get("_lat") is not None][:4]:
        opens = opening(s.get("_periods") or [], day)
        best = _hm(s.get("best_time"))
        arrive = max(x for x in (opens[0] if opens else None, best, 9 * 60 if not (opens or best) else None)
                     if x is not None)
        travel_min, how = (None, "")
        if here:
            depart = datetime.combine(day, datetime.min.time(), user_tz()) + timedelta(minutes=arrive - 45)
            travel_min, how = travel(memory, here, (s["_lat"], s["_lng"]), depart, env, fetch)
        if clock is not None and travel_min is not None:
            arrive = max(arrive, clock + travel_min)
        if opens and arrive >= opens[1]:
            continue  # closed by then
        leave = arrive - travel_min - BUFFER_MIN if travel_min is not None else None
        out["sights"].append({"title": s["title"], "arrive": _clock(arrive), "leave_by": _clock(leave) if leave else "",
                              "travel_min": travel_min, "how": how, "from": "the stay" if clock is None else
                              "the last stop", "at_opening": bool(opens and arrive == opens[0]),
                              "why_time": s.get("why_time", ""), **{k: s[k] for k in ("ids", "links") if s.get(k)}})
        clock = arrive + int(s.get("visit_min") or VISIT_MIN)
        here = (s["_lat"], s["_lng"])
        first = first or (s["_lat"], s["_lng"])
    if first:
        out["lunch"] = food_near(memory, first[0], first[1], env, fetch)
    if stay and stay.get("lat") is not None:
        out["dinner"] = food_near(memory, stay["lat"], stay["lng"], env, fetch)
    return out


def enrich(memory: Memory, trip: dict, advice: dict, env=None, fetch=None) -> dict:
    """The trip's advice with each place's IDs and links, and a timed plan for each day with sights. Ratings and
    hours are used live to pick and time; none of it is kept (the sources' terms)."""
    from . import myday  # noqa: PLC0415
    if not sources(env):
        return advice
    live: dict[str, dict] = {}
    for g in advice.get("guide") or []:
        found = look(memory, g["title"], g.get("city", ""), g.get("kind", "see"), env, fetch)
        g.update(_ref(found))
        g_live = next((r for r in found if r["source"] == "Google"), None) or \
            next((r for r in found if r.get("lat") is not None), None)
        live[g["title"]] = {"_lat": (g_live or {}).get("lat"), "_lng": (g_live or {}).get("lng"),
                            "_periods": (g_live or {}).get("periods") or []}
    for p in (advice.get("food") or {}).get("places") or []:
        p.update(_ref(look(memory, p["name"], p.get("city", ""), "eat", env, fetch)))
    days = []
    stays = [x for x in trip["items"] if x["kind"] in ("hotel", "cruise")]
    for d in myday.itinerary(trip)[:12]:
        sights = [{**g, **live.get(g["title"], {})} for g in advice.get("guide") or []
                  if g.get("day") == d["day"] and g.get("kind") in ("see", "do")]
        if not sights:
            continue
        stay_item = next((s for s in stays if s["start"] <= d["day"] < (s["end"] or s["start"])), None) or \
            next((s for s in stays if s["start"] <= d["day"] <= (s["end"] or s["start"])), None)
        stay = None
        if stay_item:
            found = google_find(memory, stay_item["title"], stay_item.get("city") or d.get("city", ""), env, fetch)
            if found and found.get("lat") is not None:
                stay = {"name": stay_item["title"], "lat": found["lat"], "lng": found["lng"]}
        days.append(day_plan(memory, date.fromisoformat(d["day"]), stay, sights, env, fetch))
    advice["days_plan"] = days
    advice["review_sources"] = sources(env) + ["web search"]
    return advice


# --- Buddy Connect's Test ------------------------------------------------------------------------------------------
def check_tripadvisor(memory=None, env=None, fetch=None) -> None:
    _ta(memory, "search", {"searchQuery": "Eiffel Tower Paris", "category": "attractions"}, env, fetch)


def check_yelp(memory=None, env=None, fetch=None) -> None:
    gateway.call(memory, "yelp", "/v3/businesses/search?term=pizza&location=New%20York&limit=1", env=env,
                 fetch=fetch, purpose="health")


def check_routes(memory=None, env=None, fetch=None) -> None:
    gateway.call(memory, "google_routes", "/directions/v2:computeRoutes", json_body={
        "origin": {"location": {"latLng": {"latitude": 40.75, "longitude": -73.99}}},
        "destination": {"location": {"latLng": {"latitude": 40.71, "longitude": -74.01}}}, "travelMode": "DRIVE"},
        headers={"X-Goog-FieldMask": "routes.duration"}, env=env, fetch=fetch, purpose="health", personal=True)
