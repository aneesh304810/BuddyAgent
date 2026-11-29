"""Talking to Buddy about water, meals, weight and blood pressure (daytalk.py): read by code before any AI model,
logged where the pages log them; Buddy's own questions ("Tell me when you've had it", "Did you have lunch?") are
answered with a plain yes or no for an hour."""

import asyncio
import json
from datetime import timedelta, timezone

import pytest

from buddy import coach, daymeals, daytalk
from buddy.connectors import ConnectorHub
from buddy.memory import Memory
from buddy.tools import local_now


@pytest.fixture
def mem(tmp_path, monkeypatch):
    m = Memory(tmp_path / "buddy.db")
    ConnectorHub(m)
    monkeypatch.setattr(daymeals, "_forecast", lambda memory, city: None)
    return m


def at(h, mi=0):
    return local_now().replace(hour=h, minute=mi, second=0, microsecond=0)


def test_water_by_voice(mem):
    assert daytalk.amount("I drank two glasses of water") == 500
    assert daytalk.amount("had a bottle of water") == 500
    assert daytalk.amount("drank 750 ml of water") == 750
    assert daytalk.amount("drank 1.5 liters of water") == 1500
    assert daytalk.amount("had water") == 250
    said = daytalk.handle(mem, "hey I drank water", at(10))
    assert said.startswith("Logged 250 ml. 0.25 of 2.5 L today.")
    assert daymeals.had(mem, local_now().date()) == 250
    assert daytalk.handle(mem, "I had a bottle of water", at(11)).startswith("Logged 500 ml. 0.75 of 2.5 L")
    assert daytalk.handle(mem, "how much water have I had?", at(11)).startswith("0.75 of 2.5 L today.")
    assert daytalk.handle(mem, "I haven't had any water today", at(11)).startswith("0.75 of 2.5 L")  # not logged
    assert daytalk.handle(mem, "undo the last water", at(11)).startswith("Took off the last one. 0.25 of")
    assert "no more water reminders" in daytalk.handle(mem, "stop the water reminders", at(11))
    assert mem.get(daymeals.REMINDERS_OFF) == "1"
    daytalk.handle(mem, "start the water reminders", at(11))
    assert mem.get(daymeals.REMINDERS_OFF) == ""
    assert daytalk.handle(mem, "what's the weather like?", at(11)) is None  # everything else goes on as usual
    for other in ("We had a great time in Cairo", "I had lunch with Neha at Nobu, can you book it again next week?",
                  "the water heater is leaking", "I had water damage in the basement", "can you order water?",
                  "I had a call with the bank"):
        assert daytalk.handle(mem, other, at(12)) is None, other
    assert daytalk.handle(mem, "I had lunch with Neha", at(13)).startswith("What did you have for lunch?")


def test_buddy_asks_and_a_plain_yes_answers(mem):
    text = daymeals.reminder(mem, at(15))
    assert text and text.endswith("Tell me when you've had it.")
    assert daytalk.handle(mem, "yes", at(15, 20)).startswith("Logged 250 ml.")
    assert daytalk.handle(mem, "yes", at(15, 21)) is None  # answered: a later yes isn't about water
    daytalk.asked(mem, "water", now=at(16))
    assert daytalk.handle(mem, "not yet", at(16, 5)) == "OK. Have one when you can."
    daytalk.asked(mem, "water", now=at(17))
    assert daytalk.handle(mem, "yes", at(18, 30)) is None  # more than an hour later


def test_meals_by_voice_suggested_foods_skipped_and_questions(mem):
    q = daymeals.meal_question(mem, at(13, 45))  # lunch at 12:30 (no Oura: usual times), an hour and more after
    assert q.startswith("Did you have lunch? Tell me what you ate, or say “the suggested one”")
    assert daymeals.meal_question(mem, at(14)) is None  # once a day per meal
    said = daytalk.handle(mem, "yes, the suggested one", at(13, 50))
    assert said.startswith("Logged your lunch as suggested:")
    rows = [dict(r) for r in mem.db.execute("SELECT slot, what, calories FROM coach_meals")]
    assert rows[0]["slot"] == "lunch" and rows[0]["calories"]
    assert json.loads(mem.get(daymeals.IGNORED))["lunch"] == 0  # answered

    said = daytalk.handle(mem, "I ate oatmeal and eggs and a mystery muffin for breakfast", at(9))
    assert said.startswith("Logged breakfast: oatmeal, eggs, a mystery muffin.") or \
        said.startswith("Logged breakfast: oatmeal, eggs, mystery muffin.")
    assert "kcal" in said and "mystery muffin" in said.split("yet")[0]
    slots = [r["slot"] for r in mem.db.execute("SELECT slot FROM coach_meals WHERE slot = 'breakfast'")]
    assert len(slots) == 3

    assert daytalk.handle(mem, "I had dinner", at(20, 30)) == \
        "What did you have for dinner? Say the foods, or “the suggested one”."
    said = daytalk.handle(mem, "yes, chicken biryani and raita", at(20, 35))
    assert said.startswith("Logged dinner: chicken biryani, raita.") and "raita" in said.split("yet")[0]
    assert daytalk.handle(mem, "skipped breakfast", at(10)).startswith("Noted: no breakfast.")
    said = daytalk.handle(mem, "what should I eat for dinner?", at(17))
    assert said.startswith("For dinner at ") and "kcal" in said
    assert "won't ask about meals" in daytalk.handle(mem, "stop asking me about meals", at(17))
    assert daymeals.meal_question(mem, local_now().replace(hour=21, minute=30)) is None


def test_meal_questions_stop_for_a_meal_left_unanswered_three_times(mem):
    mem.set(daymeals.IGNORED, json.dumps({"dinner": 3}))
    assert daymeals.meal_question(mem, at(21)) is None
    daytalk.handle(mem, "ask me about meals again", at(12))
    assert daymeals.meal_question(mem, at(21)) is not None


def test_weight_and_blood_pressure_by_voice(mem):
    assert daytalk.handle(mem, "I weigh 82.5 kg") == "Logged your weight: 82.5 kg. It's in Health with how it's going."
    assert "180 lb" in daytalk.handle(mem, "my weight is 180")
    said = daytalk.handle(mem, "my blood pressure is 128 over 82 pulse 70")
    assert said.startswith("Logged your blood pressure, 128 over 82, pulse 70.")
    said = daytalk.handle(mem, "bp 185/125")
    assert said.startswith("That's 180/120 or more.") and said.endswith("Logged your blood pressure, 185 over 125. "
                                                                          "It's in Health with your week's average.")
    assert "between 25 and 350" in daytalk.handle(mem, "I weigh 900 kg")


def test_the_chat_answers_in_code_and_keeps_the_words_from_every_model(monkeypatch):
    from buddy import agent, privacygate

    class Never:
        requests = []

        def stream(self, **kw):
            raise AssertionError("nothing about water goes to a model")
    mem = Memory(":memory:")
    ConnectorHub(mem)
    privacygate.attach(mem)
    convo = agent.Conversation(mem)
    monkeypatch.setattr(agent.client.beta.messages, "stream", Never().stream)
    said = []

    async def say(s):
        said.append(s)
    asyncio.run(convo.reply("hey I drank two glasses of water", say))
    assert said[0].startswith("Logged 500 ml.")
    kept = json.dumps(convo.messages, default=str)
    assert "two glasses" not in kept and "kept from every AI model" in kept
    asyncio.run(convo.reply("I ate oatmeal for breakfast", say))  # the Privacy Gateway would block it: logged instead
    assert said[1].startswith("Logged breakfast: oatmeal.")
