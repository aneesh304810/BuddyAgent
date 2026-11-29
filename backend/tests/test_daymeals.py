"""MyDay's meals and water (daymeals.py), by code from the owner's Oura Ring, their day and their diet plan; no AI
model is given any of it. Meals follow last night's sleep, the day's activity and the schedule; water has a target
with its reasons, tap-to-log, and reminders only when they help, learned from which ones the owner answers."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from buddy import daymeals, myday
from buddy.connectors import ConnectorHub
from buddy.memory import Memory
from buddy.tools import ToolError, local_now


@pytest.fixture
def mem(tmp_path, monkeypatch):
    m = Memory(tmp_path / "buddy.db")
    ConnectorHub(m)
    monkeypatch.setattr(daymeals, "_forecast", lambda memory, city: {"days": [{"high": 31}], "unit": "°C"})
    from buddy import oura
    oura._ready(m)
    today = local_now().date()
    for n in range(1, 15):  # two usual weeks: 400 active calories, in bed 23:30, up at 07:00
        m.db.execute("INSERT INTO oura_daily (day, readiness, sleep_score, active_calories, sleep_minutes, bedtime, "
                     "wake, updated_at) VALUES (?, 82, 84, 400, 450, '23:30', '07:00', 'x')",
                     ((today - timedelta(days=n)).isoformat(),))
    m.db.execute("INSERT INTO oura_daily (day, readiness, sleep_score, active_calories, sleep_minutes, bedtime, wake, "
                 "updated_at) VALUES (?, 64, 62, 700, 320, '01:10', '06:40', 'x')", (today.isoformat(),))
    noon = local_now().replace(hour=12, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()
    m.db.execute("INSERT INTO records (source, external_id, kind, title, body, start_at, data, synced_at) VALUES "
                 "('calendar', 'e1', 'event', 'Team review', '', ?, '{}', ?)", (noon, noon))
    m.db.commit()
    return m


def at(h, mi=0):
    return local_now().replace(hour=h, minute=mi, second=0, microsecond=0)


def test_meals_follow_sleep_activity_and_the_schedule(mem):
    got = daymeals.meals(mem, at(8))
    by = {m["meal"]: m for m in got["meals"]}
    assert set(by) == {"b", "l", "d", "s"} and all(m["items"] for m in by.values())
    assert any("protein first" in w for w in by["b"]["why"])  # 5 h 20 min asleep, readiness 64
    assert by["l"]["time"] == "11:30" and "busy over lunch" in by["l"]["why"][0]  # the 12:00 meeting
    assert by["d"]["time"] == "20:00" and any("Earlier tonight" in w for w in by["d"]["why"])  # 3.5 h before 23:30
    assert got["scale"] == 1.1 and any("very active day" in w for w in by["l"]["why"])  # 700 against 400 usual
    assert got["caffeine_by"] == "15:30" and any("by 15:30" in t for t in got["tips"])
    assert got["signals"][0] == "Slept 5 h 20 min, sleep score 62"
    assert "no AI model" in got["note"]


def test_with_a_calorie_target_the_portions_follow(mem, monkeypatch):
    from buddy import dietplan
    real = dietplan.targets

    def targets(memory):
        t = real(memory)
        t["calories"] = {"value": 2000, "how": "set"}
        return t
    monkeypatch.setattr(dietplan, "targets", targets)
    got = daymeals.meals(mem, at(8))
    by = {m["meal"]: m for m in got["meals"]}
    assert any("lighter tonight (a quarter" in w for w in by["d"]["why"])
    assert any("10% more food" in w for w in by["l"]["why"])
    assert by["d"]["kcal"] < by["l"]["kcal"]


def test_water_target_logging_and_reminders_that_learn(mem):
    w = daymeals.water(mem, at(15))
    assert w["target_ml"] == 2500 + 400 + 500  # base (sex unknown), 700 active calories, 31 °C
    assert w["had_ml"] == 0 and w["behind_ml"] > 1000 and any("31" in t for t in w["tips"])
    text = daymeals.reminder(mem, at(15))
    assert text.startswith("Time for a glass of water: 0.00 of 3.4 L so far. It's 31°C today.")
    assert daymeals.reminder(mem, at(15, 30)) is None  # 90 minutes apart
    assert daymeals.log_water(mem, 250, at(15, 20))["had_ml"] == 250
    assert mem.db.execute("SELECT answered FROM water_nudges").fetchone()[0] == 1  # answered within 45 minutes
    assert daymeals.undo_water(mem, at(15, 21))["had_ml"] == 0
    assert daymeals.reminder(mem, at(12, 15)) is None  # in a meeting
    assert daymeals.reminder(mem, at(6)) is None  # asleep
    assert daymeals.reminder(mem, at(23)) is None  # within the hour before bed
    with pytest.raises(ToolError):
        daymeals.log_water(mem, 5000)

    # three unanswered at 16:00 on earlier days: none at 16:00 any more
    for n in (1, 2, 3):
        day = (local_now().date() - timedelta(days=n)).isoformat()
        mem.db.execute("INSERT INTO water_nudges (day, at, hour, answered) VALUES (?, ?, 16, 0)",
                       (day, f"{day}T16:00:00+00:00"))
    mem.db.commit()
    assert daymeals.reminder(mem, at(16, 50)) is None
    assert daymeals.reminder(mem, at(17, 5)) is not None  # another hour: still

    # a doctor's limit wins; very low kidney function: no target and no reminders until the owner sets it
    assert "2,000 ml" in daymeals.set_limit(mem, 2000)
    assert daymeals.water(mem, at(15))["target_ml"] == 2000
    daymeals.set_limit(mem, 0)
    from buddy import labs
    labs._ready(mem)
    mem.db.execute("INSERT INTO lab_results (report_id, source, test, printed, value, value_text, unit, band, collected) "
                   "VALUES (1, 'lab', 'egfr', 'eGFR', 24, '24', 'mL/min/1.73m2', 'low', ?)",
                   (local_now().date().isoformat(),))
    mem.db.commit()
    w = daymeals.water(mem, at(15))
    assert w["target_ml"] is None and not w["reminders"] and "your doctor" in w["how"][0]
    assert daymeals.reminder(mem, at(19)) is None


def test_nothing_about_meals_or_water_goes_to_an_ai_model(mem):
    import asyncio
    daymeals.log_water(mem, 500, at(9))
    out = asyncio.run(myday.run_tool(mem, {"action": "today"}))
    assert "water" not in out.lower() and "Slept" not in out and "breakfast" not in out.lower()
    src = open(daymeals.__file__).read()
    assert "claude_client" not in src and "anthropic" not in src
