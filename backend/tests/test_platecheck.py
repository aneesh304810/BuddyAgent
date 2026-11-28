"""A plate the phone's own AI read (names and grams only): USDA's numbers for each food, the plate added up with its
style, and one verdict worked out by code: Good for you, Cheat meal, or Skip it."""

from datetime import timedelta

import pytest

from buddy import coach, foodfacts, healthpage, healthrecords, labs, platecheck, prevention
from buddy.memory import Memory
from buddy.tools import ToolError, local_now

TODAY = local_now().date()
CHICKEN = {"id": 1, "name": "Chicken, broilers or fryers, breast, meat only, cooked, grilled", "kind": "USDA basic food",
           "per100": {"kcal": 165, "protein_g": 31, "carbs_g": 0, "fat_g": 3.6, "sodium_mg": 74, "sat_fat_g": 1.0,
                      "fiber_g": 0}, "portions": [{"label": "1 breast", "grams": 120}]}
SALAD = {"id": 2, "name": "Lettuce salad with assorted vegetables", "kind": "As people eat it",
         "per100": {"kcal": 17, "protein_g": 1.1, "carbs_g": 3.3, "fat_g": 0.2, "fiber_g": 1.6, "sodium_mg": 22,
                    "sat_fat_g": 0}, "portions": []}
DRESSING = {"id": 3, "name": "Salad dressing, ranch", "kind": "USDA basic food",
            "per100": {"kcal": 430, "fat_g": 44, "sodium_mg": 900}, "portions": []}
PITA = {"id": 4, "name": "Bread, pita, white, enriched", "kind": "USDA basic food",
        "per100": {"kcal": 275, "protein_g": 9.1, "carbs_g": 55.7, "fat_g": 1.2, "fiber_g": 2.2, "sodium_mg": 536,
                   "sat_fat_g": 0.2}, "portions": [{"label": "1 pita, small", "grams": 28}]}
PIZZA = {"id": 5, "name": "Pizza, pepperoni", "kind": "As people eat it",
         "per100": {"kcal": 290, "protein_g": 12, "carbs_g": 31, "fat_g": 13, "fiber_g": 2, "sodium_mg": 680,
                    "sat_fat_g": 5.5}, "portions": []}
USDA = {"grilled chicken breast": [CHICKEN], "green salad": [DRESSING, SALAD], "pita bread": [PITA],
        "pepperoni pizza": [PIZZA]}


@pytest.fixture
def m(tmp_path, monkeypatch):
    mem = Memory(tmp_path / "b.db")
    for d in range(10):
        healthrecords.record(mem, "health_connect", (TODAY - timedelta(days=d)).isoformat(), {"weight_kg": 78})
    prevention.save_profile(mem, {"birth_year": TODAY.year - 45, "sex": "male", "height_cm": 175})
    asked = []

    def foods(memory, text, env=None, fetch=None):
        asked.append(text)
        return USDA.get(text.lower(), [])
    monkeypatch.setattr(foodfacts, "foods", foods)
    mem.asked = asked
    return mem


def _plate(m, *foods):
    return healthpage.act(m, {"action": "plate_read", "foods": [{"name": n, "grams": g} for n, g in foods]})


def test_the_phones_names_get_usdas_closest_food_and_a_good_plate_is_good(m):
    got = _plate(m, ("grilled chicken breast", 130), ("green salad", 80), ("pita bread", 0), ("unicorn", 50))
    by = {i["name"]: i for i in got["items"]}
    assert by["green salad"]["food"]["name"] == SALAD["name"]  # the salad, not the dressing
    assert by["pita bread"]["grams"] == 28  # no guess from the phone: the food's first portion
    assert got["unmatched"] == ["unicorn"]
    c = got["check"]
    assert c["verdict"] == "good" and c["headline"] == "Good for you"
    assert c["style"]["label"] == "High protein" and c["style"]["split"]["protein"] >= 30
    assert c["totals"]["grams"] == 238 and c["totals"]["kcal"] == round(165 * 1.3 + 17 * 0.8 + 275 * 0.28)
    assert "no AI model sees your health" in c["note"]
    assert set(m.asked) == {"grilled chicken breast", "green salad", "pita bread", "unicorn"}  # only the words


def test_too_much_is_a_cheat_meal_then_a_skip_once_two_are_used_this_week(m):
    plate = _plate(m, ("pepperoni pizza", 450))["items"]
    first = platecheck.check(m, plate)
    assert first["verdict"] == "cheat" and first["headline"] == "Cheat meal: fine now and then"
    assert first["why"].startswith("Your first cheat meal this week")
    assert platecheck.add(m, plate, "dinner")["verdict"] == "cheat"
    assert platecheck.check(m, plate)["why"].startswith("Your second cheat meal")
    platecheck.add(m, plate, "lunch")
    third = platecheck.check(m, plate)
    assert third["verdict"] == "skip" and "2 this week already" in third["headline"]
    meals = coach.eaten(m, TODAY)["meals"]
    assert meals[-1]["what"] == "Pizza, pepperoni (450 g)" and meals[-1]["calories"] == round(290 * 4.5)


def test_conditions_and_allergies_make_it_a_skip(m):
    labs._ready(m)
    m.db.execute("INSERT INTO lab_results (report_id, source, test, printed, value, value_text, unit, band, collected) "
                 "VALUES (1, 'lab_upload', 'ldl', 'LDL', 165, '165', 'mg/dL', 'high', '2026-03-02')")
    m.db.commit()
    for d in range(3):
        healthrecords.record(m, "health_connect", (TODAY - timedelta(days=d)).isoformat(),
                             {"bp_systolic": 142, "bp_diastolic": 90})
    coach.add_meal(m, "Lunch", 900, 30, extra={"sat_fat_g": 14, "sodium_mg": 1400})
    pizza = platecheck.check(m, _plate(m, ("pepperoni pizza", 200))["items"])
    assert pizza["verdict"] == "skip" and "labs or conditions" in pizza["why"]
    coach.set_plan(m, {"goals": ["Eat well"], "habits": [{"text": "Walk", "metric": "steps", "target": 8000}],
                       "diet": {"allergies": "wheat"}})
    pita = platecheck.check(m, _plate(m, ("grilled chicken breast", 120), ("pita bread", 60))["items"])
    assert pita["verdict"] == "skip" and "wheat is on your allergy list" in pita["headline"]


def test_amounts_fixed_on_the_page_are_checked_and_the_food_added_is_kept_for_next_time(m):
    items = _plate(m, ("grilled chicken breast", 130), ("pita bread", 60))["items"]
    items[1]["grams"] = 120
    again = healthpage.act(m, {"action": "plate_check", "items": items})["check"]
    assert again["totals"]["grams"] == 250
    items[1]["food"] = dict(PITA, name="Bread, pita, whole-wheat", per100=dict(PITA["per100"], kcal=262))
    added = healthpage.act(m, {"action": "plate_add", "items": items, "slot": "dinner"})
    assert added["slot"] == "dinner" and added["added"] == ["grilled chicken breast", "pita bread"]
    m.asked.clear()
    next_time = _plate(m, ("pita bread", 60))["items"][0]
    assert next_time["food"]["name"] == "Bread, pita, whole-wheat" and next_time["source"] == "yours"
    assert m.asked == []  # the food you added before: USDA isn't asked again
    with pytest.raises(ToolError):
        healthpage.act(m, {"action": "plate_check", "items": [{"name": "x", "grams": 50, "food": {"per100": {}}}]})
    with pytest.raises(ToolError):
        _plate(m)
    kept = platecheck.items_from([{"name": "<b>pita</b>", "grams": 60, "food": PITA},
                                  {"name": "pita", "grams": 99999, "food": PITA},
                                  {"name": "pita", "grams": 60, "food": dict(PITA, per100={"kcal": -5})}])
    assert [(i["name"], i["grams"]) for i in kept] == [("bpitab", 60)]  # no tags, amounts and numbers checked


def test_white_rice_on_a_plate_is_counted_by_the_rice_alone(m):
    rice = {"id": 9, "name": "Rice, white, cooked", "kind": "USDA basic food",
            "per100": {"kcal": 130, "protein_g": 2.7, "carbs_g": 28.6, "fat_g": 0.3, "fiber_g": 0.4}, "portions": []}
    labs._ready(m)
    m.db.execute("INSERT INTO lab_results (report_id, source, test, printed, value, value_text, unit, band, collected) "
                 "VALUES (1, 'lab_upload', 'hba1c', 'A1c', 6.1, '6.1', '%', 'high', '2026-03-02')")
    m.db.commit()
    small = [{"name": "rice", "grams": 150, "food": rice}, {"name": "chicken", "grams": 150, "food": CHICKEN}]
    texts = [x["text"] for x in platecheck.check(m, platecheck.items_from(small))["lines"]]
    assert not any("white rice" in t for t in texts)  # 150 g of rice on a 300 g plate: under a cup
    small[0]["grams"] = 250
    texts = [x["text"] for x in platecheck.check(m, platecheck.items_from(small))["lines"]]
    assert any(t.startswith("More than a cup of white rice (250 g)") for t in texts)
