"""The trip's transport, food adviser and money plan (myday.py's advice), and the nearby nudges on a trip day
(tripnear.py): where the owner is stays on the server; only public place names are looked up on the map."""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from buddy import myday, tripnear
from buddy.connect import Connect
from buddy.connectors import ConnectorHub
from buddy.memory import Memory
from buddy.tools import local_now


@pytest.fixture
def mem(tmp_path):
    m = Memory(tmp_path / "buddy.db")
    ConnectorHub(m)
    return m


def d(n):
    return (local_now().date() + timedelta(days=n)).isoformat()


RAW = {"weather": "Warm", "agent": [], "safety": {}, "money": ["Egyptian pound"], "packing": [], "sources": [],
       "guide": [{"day": "", "city": "Cairo", "title": "Egyptian Museum", "why": "Tutankhamun", "kind": "see",
                  "link": "https://egymonuments.gov.eg", "lat": 30.0478, "lng": 31.2336},
                 {"day": "", "city": "Cairo", "title": "Khan el-Khalili", "why": "the old bazaar", "kind": "shop"}],
       "transport": [{"city": "Cairo", "route": "Airport to Heliopolis", "how": "Uber", "price": "EGP 250 (~$5)",
                      "rating": "most-recommended on travel forums", "tip": "Avoid the touts at arrivals",
                      "link": "https://www.uber.com"}],
       "food": {"dishes": [{"name": "Koshary", "what": "rice, lentils, pasta, tomato sauce"}],
                "places": [{"city": "Cairo", "name": "Koshary Abou Tarek", "area": "Downtown", "price": "EGP 80",
                            "rating": "4.5 on reviews", "why": "the classic", "lat": 30.0507, "lng": 31.2394,
                            "link": "javascript:alert(1)"}],
                "tips": ["Bottled water only"]},
       "money_plan": {"currency": "Egyptian pound (EGP)", "rate": "1 USD = 48.5 EGP (CBE, today)",
                      "verdict": "Use an ATM in Cairo with a no-fee debit card; don't change dollars in the US",
                      "options": [{"option": "Change in the US", "cost": "about 8-12% worse", "why": "markup"},
                                  {"option": "ATM in Cairo", "cost": "your bank's $5 + 1%", "why": "near the real rate"}],
                      "cards": [{"card": "Chase Sapphire Preferred", "use_for": "paying",
                                 "why": "no foreign transaction fee"}],
                      "cash": "EGP 3,000 in small notes for tips and taxis", "tips": ["Always pay in EGP"]}}


def test_transport_food_and_the_money_plan_use_the_owners_cards_by_name_only(mem):
    from buddy.finance import Finance
    Finance(mem).card(name="Chase Sapphire Preferred", issuer="Chase", last4="4242", due_date=d(10), due_day=5,
                      statement_balance=1200.0, currency="USD", source="email")
    ctx = myday.money_context(mem)
    assert "Chase Sapphire Preferred (credit card" in ctx and "4242" not in ctx and "1200" not in ctx
    c = Connect(mem)
    c.save_plan({"kind": "flight", "flight": "MS988", "date": d(3), "title": "MS988", "from": "EWR", "to": "CAI"}, "x")
    c.save_plan({"kind": "flight", "flight": "MS987", "date": d(9), "title": "MS987", "from": "CAI", "to": "EWR"}, "x")
    prompts = []

    async def ask(memory, prompt):
        prompts.append(prompt)
        return RAW
    key = myday.trips(mem)[0]["key"]
    got = asyncio.run(myday.advise(mem, key, ask=ask))
    assert "Chase Sapphire Preferred" in prompts[0] and "4242" not in prompts[0]
    assert "cheapest options that reviews rate well" in prompts[0]
    assert got["transport"][0]["how"] == "Uber" and got["transport"][0]["price"] == "EGP 250 (~$5)"
    assert got["food"]["places"][0]["link"] == "" and got["food"]["places"][0]["lat"] == 30.0507  # links: https only
    assert got["money_plan"]["verdict"].startswith("Use an ATM in Cairo")
    assert got["guide"][0]["lat"] == 30.0478 and "lat" not in got["guide"][1]


def test_near_a_good_place_on_a_trip_day(mem):
    c = Connect(mem)
    c.save_plan({"kind": "flight", "flight": "MS988", "date": d(-1), "title": "MS988", "from": "EWR", "to": "CAI"}, "x")
    c.save_plan({"kind": "flight", "flight": "MS987", "date": d(5), "title": "MS987", "from": "CAI", "to": "EWR"}, "x")
    t = myday.trips(mem)[0]
    clean = myday._clean_advice(RAW)
    mem.db.execute("INSERT INTO trip_advice (trip, hash, data, at) VALUES (?, 'h', ?, ?)",
                   (t["key"], json.dumps(clean), datetime.now(timezone.utc).isoformat()))
    mem.db.commit()
    looked = []

    def geocode(q):
        looked.append(q)
        return (30.0477, 31.2620) if "Khan" in q else None
    fresh = datetime.now(timezone.utc).isoformat()
    here = {"lat": 30.0500, "lng": 31.2380, "at": fresh}  # downtown Cairo, 150 m from the koshary place
    lunch = local_now().replace(hour=12, minute=30)
    said = tripnear.nudge(mem, lunch, geocode, here)
    assert said == "Hungry? You're 150 m from Koshary Abou Tarek (4.5 on reviews · EGP 80): the classic (from your " \
                   "trip guide)."
    assert looked == ["Khan el-Khalili, Cairo"]  # only the place's public name, never where the owner is
    assert tripnear.nudge(mem, lunch + timedelta(minutes=20), geocode, here) is None  # an hour apart
    later = lunch + timedelta(hours=2)
    assert tripnear.nudge(mem, later, geocode, here).startswith("You're 500 m from Egyptian Museum: Tutankhamun")
    assert tripnear.nudge(mem, later + timedelta(hours=2), geocode, here) is None  # each place once
    stale = {**here, "at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()}
    assert tripnear.nudge(mem, later + timedelta(hours=3), geocode, {**stale, "lng": 31.2620, "lat": 30.0477}) is None
    assert tripnear.nudge(mem, local_now().replace(hour=23), geocode, here) is None  # not at night
    assert tripnear.metres((30.0500, 31.2380), (30.0507, 31.2394)) == pytest.approx(155, abs=10)


def test_every_day_has_must_try_places_with_the_dish_to_order_and_old_advice_is_remade(mem):
    c = Connect(mem)
    c.save_plan({"kind": "flight", "flight": "MS988", "date": d(2), "title": "MS988", "from": "EWR", "to": "CAI"}, "x")
    c.save_plan({"kind": "flight", "flight": "MS987", "date": d(5), "title": "MS987", "from": "CAI", "to": "EWR"}, "x")
    t = myday.trips(mem)[0]
    raw = {**RAW, "guide": [{"day": d(3), "city": "Giza", "title": "Giza Pyramids", "kind": "see", "lat": 29.979,
                             "lng": 31.134}],
           "food": {"dishes": [], "tips": [], "places": [
               {"city": "Cairo", "name": "Koshary Abou Tarek", "speciality": "koshary with extra crispy onions",
                "meal": "lunch", "must_try": True, "day": d(2), "rating": "4.5 on Google"},
               {"city": "Giza", "name": "Felfela Giza", "speciality": "ta'ameya (Egyptian falafel)", "meal": "lunch",
                "lat": 29.98, "lng": 31.13},
               {"city": "Cairo", "name": "Zooba", "speciality": "street-food platter", "meal": "dinner"},
               {"city": "Cairo", "name": "El Fishawy", "speciality": "mint tea", "meal": "coffee", "day": "bad"}]}}
    clean = myday._clean_advice(raw)
    assert clean["food"]["places"][0]["speciality"] == "koshary with extra crispy onions"
    assert clean["food"]["places"][3]["day"] == "" and clean["food"]["places"][1]["meal"] == "lunch"
    by = myday.eat_by_day(t, clean)
    assert [p["name"] for p in by[d(2)]] == ["Koshary Abou Tarek"]  # the day the advice gave
    assert "Felfela Giza" in [p["name"] for p in by[d(3)]]  # nearest that day's sights
    assert all(by[x] for x in (d(2), d(3), d(4)))  # the rest spread so every day has somewhere to eat
    old = {**clean}
    old.pop("version", None)
    mem.db.execute("INSERT INTO trip_advice (trip, hash, data, at) VALUES (?, ?, ?, ?)",
                   (t["key"], "x", json.dumps(old), datetime.now(timezone.utc).isoformat()))
    mem.db.commit()
    assert myday.trip_plan(mem, t["key"])["advice"]["outdated"]
    assert myday._stale(t, datetime.now(timezone.utc).isoformat(), local_now().date(), old)  # remade at once
    assert not myday._stale(t, datetime.now(timezone.utc).isoformat(), local_now().date(),
                            {**old, "version": myday.ADVICE_VERSION})


def test_dishes_in_detail_by_day_and_whether_they_fit_the_owner(mem):
    from buddy import dietplan
    c = Connect(mem)
    c.save_plan({"kind": "flight", "flight": "MS988", "date": d(2), "title": "MS988", "from": "EWR", "to": "CAI"}, "x")
    c.save_plan({"kind": "flight", "flight": "MS987", "date": d(5), "title": "MS987", "from": "CAI", "to": "EWR"}, "x")
    t = myday.trips(mem)[0]
    raw = {**RAW, "food": {"tips": [], "places": [
        {"city": "Cairo", "name": "Koshary Abou Tarek", "speciality": "koshary", "meal": "lunch", "day": d(3)}],
        "dishes": [{"name": "Koshary", "local_name": "كشري", "what": "rice, lentils, macaroni, spiced tomato sauce, "
                    "crispy onions", "how": "street food, any time; add the garlic vinegar and chilli to taste",
                    "where": ["Koshary Abou Tarek"], "price": "EGP 40-80", "veg": True, "contains": ["gluten", "Gluten"],
                    "spicy": 1, "tip": "Ask for 'wasat' (medium)", "must_try": True},
                   {"name": "Hawawshi", "what": "spiced minced beef baked in bread", "veg": False,
                    "contains": ["beef", "gluten", "plutonium"], "spicy": 7, "day": d(4)}]}}
    clean = myday._clean_advice(raw)
    k, h = clean["food"]["dishes"]
    assert k["local_name"] == "كشري" and k["where"] == ["Koshary Abou Tarek"] and k["spicy"] == 1 and k["must_try"]
    assert k["contains"] == ["gluten"]
    assert h["contains"] == ["beef", "gluten"] and h["spicy"] == 3  # only known words; spiciness 0 to 3
    mem.db.execute("INSERT INTO trip_advice (trip, hash, data, at) VALUES (?, ?, ?, ?)",
                   (t["key"], "x", json.dumps({**clean, "version": myday.ADVICE_VERSION}),
                    datetime.now(timezone.utc).isoformat()))
    mem.db.commit()
    plan = myday.trip_plan(mem, t["key"])["advice"]
    assert plan["dishes_by_day"][d(3)] == ["Koshary"] and plan["dishes_by_day"][d(4)] == ["Hawawshi"]
    assert all(x["fits_you"] is True for x in plan["food"]["dishes"])  # eats everything by default
    dietplan.set_prefs(mem, "keep", [], ["american"], ["kerala"])  # vegetarian
    plan = myday.trip_plan(mem, t["key"])["advice"]
    assert [x["fits_you"] for x in plan["food"]["dishes"]] == [True, False]
    import asyncio
    told = asyncio.run(myday.run_tool(mem, {"action": "trip", "trip": t["key"]}))
    assert "fits_you" not in told and "Koshary" in told  # the diet plan stays out of the conversation
