"""Reviews and timing for a trip's places (placereviews.py), from official APIs only: Google Places, Tripadvisor's
Content API and Yelp Fusion side by side, merged for lunch and dinner picks; the time to leave from opening hours,
the best time and Google Routes' travel time; the leave-now nudge; MyDay taps run while background work is paused."""

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from buddy import myday, placereviews, tripnear
from buddy.connect import Connect
from buddy.connectors import ConnectorHub
from buddy.memory import Memory
from buddy.tools import local_now

ENV = {"BUDDY_GOOGLE_PLACES_KEY": "g", "BUDDY_TRIPADVISOR_KEY": "t", "BUDDY_YELP_KEY": "y"}
PERIODS = [{"open": {"day": d, "hour": 8, "minute": 0}, "close": {"day": d, "hour": 17, "minute": 0}} for d in range(7)]


@pytest.fixture
def mem(tmp_path):
    m = Memory(tmp_path / "buddy.db")
    ConnectorHub(m)
    return m


def gplace(name, lat, lng, rating, count, price="PRICE_LEVEL_INEXPENSIVE", periods=None):
    return {"id": name, "displayName": {"text": name}, "rating": rating, "userRatingCount": count, "priceLevel": price,
            "location": {"latitude": lat, "longitude": lng}, "googleMapsUri": f"https://maps.google.com/?cid={len(name)}",
            "regularOpeningHours": {"weekdayDescriptions": ["Monday: 8:00 AM – 5:00 PM"], "periods": periods or []}}


def fake():
    calls = []

    def fetch(url, data=None, headers=None, method=None):
        calls.append((url, json.loads(data) if data else None, dict(headers or {})))
        body = json.loads(data) if data else {}
        if "places:searchText" in url:
            q = body.get("textQuery", "")
            if q == "restaurant":
                return json.dumps({"places": [gplace("Koshary Abou Tarek", 30.0507, 31.2394, 4.5, 21000),
                                              gplace("Fancy Grill", 30.051, 31.24, 4.7, 900, "PRICE_LEVEL_MODERATE"),
                                              gplace("Tiny Cafe", 30.05, 31.24, 4.9, 12)]}).encode()
            if q.startswith("Giza Pyramids"):
                return json.dumps({"places": [gplace("Pyramids of Giza", 29.9792, 31.1342, 4.7, 180000,
                                                     None, PERIODS)]}).encode()
            if q.startswith("Airbnb Cairo"):
                return json.dumps({"places": [gplace("Airbnb Cairo, Nile Corniche", 30.0444, 31.2357, 0, 0)]}).encode()
            return json.dumps({"places": []}).encode()
        if "/v1/places/" in url:  # Place Details by the kept ID
            return json.dumps({**gplace("Pyramids of Giza", 29.9792, 31.1342, 4.7, 180000, None, PERIODS),
                               "id": url.rsplit("/", 1)[1]}).encode()
        if "computeRoutes" in url:
            return json.dumps({"routes": [{"duration": "2100s", "distanceMeters": 18000}]}).encode()
        if "tripadvisor" in url and "/search?" in url:
            return json.dumps({"data": [{"location_id": "123"}]}).encode()
        if "tripadvisor" in url and "nearby_search" in url:
            return json.dumps({"data": [{"location_id": "777"}]}).encode()
        if "tripadvisor" in url and "/777/details" in url:
            return json.dumps({"name": "Koshary Abou Tarek", "rating": "4.5", "num_reviews": "6400",
                               "ranking_data": {"ranking_string": "#3 of 3,400 Restaurants in Cairo"},
                               "price_level": "$", "web_url": "https://www.tripadvisor.com/R777"}).encode()
        if "tripadvisor" in url and "/details" in url:
            return json.dumps({"name": "Pyramids of Giza", "rating": "4.5", "num_reviews": "38000",
                               "ranking_data": {"ranking_string": "#1 of 400 things to do in Giza"},
                               "web_url": "https://www.tripadvisor.com/A123", "latitude": "29.979",
                               "longitude": "31.134"}).encode()
        if "api.yelp.com" in url:
            return json.dumps({"businesses": []}).encode()  # few places in Egypt
        raise AssertionError(url)
    return fetch, calls


def test_live_ratings_picks_and_only_ids_kept(mem):
    fetch, calls = fake()
    found = placereviews.look(mem, "Giza Pyramids", "Giza", "see", ENV, fetch)
    assert [r["source"] for r in found] == ["Google", "Tripadvisor"]
    assert found[1]["rank"] == "#1 of 400 things to do in Giza" and found[0]["lat"] == 29.9792
    assert placereviews.opening(found[0]["periods"], date(2026, 12, 3)) == (480, 1020)
    kept = [json.loads(r["data"]) for r in mem.db.execute("SELECT data FROM place_reviews")]
    assert {"id": "Pyramids of Giza", "lat": 29.9792, "lng": 31.1342} in kept and {"id": "123"} in kept
    assert not any("rating" in json.dumps(k) for k in kept)  # Google and Tripadvisor: IDs (and where) only
    again = placereviews.look(mem, "Giza Pyramids", "Giza", "see", ENV, fetch)
    assert "/v1/places/Pyramids" in calls[-2][0] and again[0]["rating"] == 4.7  # by the kept ID, live
    food = placereviews.food_near(mem, 30.0507, 31.2394, ENV, fetch)
    assert [f["name"] for f in food] == ["Koshary Abou Tarek", "Fancy Grill"]  # cheap first; 12 reviews isn't enough
    assert food[0]["sources"] == ["Google", "Tripadvisor"] and food[0]["cheap"] and "rating" not in json.dumps(food)
    assert food[0]["links"]["Tripadvisor"] == "https://www.tripadvisor.com/R777"
    tkey = next(c for c in calls if "tripadvisor" in c[0])[0]
    assert "key=t" in tkey and "g" == next(c for c in calls if "places" in c[0])[2]["X-Goog-Api-Key"]
    now = placereviews.ratings(mem, food[0]["ids"], ENV, fetch)
    assert [(r["source"], r["rating"]) for r in now] == [("Google", 4.7), ("Tripadvisor", 4.5)]
    assert placereviews.score([{"rating": 5, "count": 2}]) < placereviews.score([{"rating": 4.5, "count": 5000}])


def test_the_day_plan_time_to_leave_and_lunch_and_the_nudge(mem):
    c = Connect(mem)
    c.save_plan({"kind": "flight", "flight": "MS988", "date": local_now().date().isoformat(), "title": "MS988",
                 "from": "EWR", "to": "CAI"}, "x")
    c.save_plan({"kind": "flight", "flight": "MS987", "date": (local_now().date() + timedelta(days=6)).isoformat(),
                 "title": "MS987", "from": "CAI", "to": "EWR"}, "x")
    c.save_plan({"kind": "hotel", "date": local_now().date().isoformat(),
                 "end_date": (local_now().date() + timedelta(days=6)).isoformat(),
                 "title": "Airbnb Cairo, Nile Corniche", "place": "Cairo"}, "x")
    t = myday.trips(mem)[0]
    day = (local_now().date() + timedelta(days=1)).isoformat()
    advice = {"guide": [{"day": day, "city": "Giza", "title": "Giza Pyramids", "kind": "see", "why": "go early",
                         "best_time": "07:30", "why_time": "before the crowds and the heat", "visit_min": 180}],
              "food": {"places": []}}
    fetch, calls = fake()
    out = placereviews.enrich(mem, t, advice, ENV, fetch)
    plan = next(d for d in out["days_plan"] if d["day"] == day)
    s = plan["sights"][0]
    assert (s["arrive"], s["travel_min"], s["leave_by"]) == ("08:00", 35, "07:15")  # opens at 8: not before
    assert s["how"] == "by car with traffic (Google)" and s["at_opening"]
    assert "rating" not in json.dumps(out) and "periods" not in json.dumps(out)  # kept: Buddy's plan, IDs, links
    route = next(c for c in calls if "computeRoutes" in c[0])[1]
    assert route["origin"]["location"]["latLng"] == {"latitude": 30.044, "longitude": 31.236}  # rounded, ~100 m
    assert plan["lunch"] and plan["dinner"] and plan["stay"] == "Airbnb Cairo, Nile Corniche"
    assert out["review_sources"] == ["google", "tripadvisor", "yelp", "web search"]

    mem.db.execute("INSERT OR REPLACE INTO trip_advice (trip, hash, data, at) VALUES (?, 'h', ?, ?)",
                   (t["key"], json.dumps(out), datetime.now(timezone.utc).isoformat()))
    mem.db.commit()
    when = local_now().replace(hour=7, minute=5) + timedelta(days=1)
    said = tripnear.leave_nudge(mem, when)
    assert said == ("Leave by 07:15 for Giza Pyramids: about 35 min by car with traffic (Google), to be there at "
                    "08:00, when it opens (before the crowds and the heat).")
    assert tripnear.leave_nudge(mem, when + timedelta(minutes=5)) is None  # once


def test_without_keys_an_estimate_and_nothing_sent(mem):
    fetch, calls = fake()
    assert placereviews.sources({}) == []
    mins, how = placereviews.travel(mem, (30.0444, 31.2357), (29.9792, 31.1342), local_now(), {}, fetch)
    assert how == "by car, estimated from the distance" and 30 <= mins <= 60 and calls == []
    advice = {"guide": [], "food": {"places": []}}
    assert placereviews.enrich(mem, {"items": []}, advice, {}, fetch) is advice


def test_a_myday_tap_runs_while_background_work_is_paused(mem, monkeypatch):
    from fastapi.testclient import TestClient
    from buddy import budgets, server
    monkeypatch.setattr(budgets, "held", lambda memory=None: True)
    seen = []

    async def advise(memory, key, today=None, ask=None, force=False):
        budgets.check_claude()  # would raise for background work
        seen.append(key)
        return {"ok": True}
    monkeypatch.setattr(myday, "advise", advise)
    monkeypatch.setattr(server, "memory", mem)
    monkeypatch.setattr(server, "authorized", lambda t: t == "s3cret")
    client = TestClient(server.app)
    r = client.post("/api/myday", json={"action": "advise", "trip": "trip-x"}, headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 200 and seen == ["trip-x"]  # the owner's tap: not background work
    with pytest.raises(budgets.BudgetStop):
        asyncio.run(advise(mem, "y"))  # the same work in the background is still paused
