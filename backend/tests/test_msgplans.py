"""Plans in the owner's messages (msgplans.py): every chat message is read for sessions, classes, appointments and
meet-ups; whose it is (asked once when unclear, then learned), the evening-before and hour-before reminders, "did you
go?" after it, and a yes counted in Health (a strength session, a doctor visit), MyDay and Buddy's memory."""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from buddy import activity, daytalk, msgplans, myday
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


def at(n, h, mi=0):
    return local_now().replace(hour=h, minute=mi, second=0, microsecond=0) + timedelta(days=n)


def message(mem, n, text, app="com.google.android.apps.messaging"):
    when = datetime.now(timezone.utc).isoformat()
    mem.db.execute("INSERT INTO records (source, external_id, kind, title, body, start_at, data, synced_at) VALUES "
                   "('phone', ?, 'notification', 'Neha', ?, ?, ?, ?)",
                   (f"n{n}", text, when, json.dumps({"app": app, "app_name": "Messages"}), when))
    mem.db.commit()


def reading(seen):
    async def extract(memory, content):
        seen.append(content)
        out = []
        if "meets Yohan" in content:
            out.append({"kind": "activity", "title": "Strength training with Yohan", "date": d(1), "time": "10:00",
                        "with": "Yohan", "with_role": "strength trainer", "activity": "workout",
                        "for_whom": "unclear", "candidates": ["Neha", "me"], "note": "taking Advaitha's slot for Neha"})
        if "Advaitha takes" in content:
            out.append({"kind": "activity", "title": "Strength training with Yohan", "date": d(2), "time": "12:00",
                        "with": "Yohan", "activity": "workout", "for_whom": "Advaitha"})
        if "cleaning" in content:
            out.append({"kind": "activity", "title": "Dental cleaning with Dr. Rao", "date": d(0), "time": "08:00",
                        "with": "Dr. Rao", "activity": "medical", "for_whom": "me"})
        return {"plans": out}
    return extract


def test_a_session_from_a_message_who_reminders_did_you_go_and_health(mem):
    from buddy.maps import Maps
    Maps(mem).add_commitment("Neha or Aneesh meets Yohan at 10 am", d(1), "", "a message")  # how it was noted before
    message(mem, 1, "Neha or Aneesh meets Yohan at 10 am on Tuesday, taking Advaitha's slot for Neha")
    message(mem, 2, "Advaitha takes Wednesday 12pm slot")
    seen = []
    asyncio.run(Connect(mem).scan(extract=reading(seen)))
    assert len(seen) == 1 and "meets Yohan" in seen[0] and "Advaitha takes" in seen[0]  # short chat messages too
    rows = {r["day"]: dict(r) for r in mem.db.execute("SELECT * FROM msg_plans")}
    assert rows[d(1)]["whose"] == "" and rows[d(2)]["whose"] == "Advaitha"
    assert mem.db.execute("SELECT COUNT(*) FROM map_commitments").fetchone()[0] == 0  # one place for it now
    assert "Yohan: strength trainer." in msgplans.people_context(mem)  # in Buddy's memory, for the next messages

    said = msgplans.round_(mem, at(0, 14))
    assert said == [("reminder", f"From a message from Messages: Strength training with Yohan, tomorrow at 10:00. "
                                 "Is it you or Neha?")]  # Advaitha's: remembered, nothing said
    assert daytalk.handle(mem, "it's me", at(0, 14, 5)).startswith("Got it: Strength training with Yohan tomorrow at "
                                                                     "10:00 is yours.")
    agenda = [i for x in myday.agenda(mem, local_now().date(), local_now().date() + timedelta(days=2))["days"]
              for i in x["items"] if i["source"] == "From your messages"]
    assert [(i["title"], i["time"]) for i in agenda] == [("Strength training with Yohan", "10:00")]  # not Advaitha's

    assert msgplans.round_(mem, at(0, 19, 30)) == [("reminder", "Tomorrow at 10:00: Strength training with Yohan.")]
    assert msgplans.round_(mem, at(0, 20)) == []  # once
    assert msgplans.round_(mem, at(1, 9, 5)) == [("reminder", "In an hour: Strength training with Yohan at 10:00.")]
    assert msgplans.round_(mem, at(1, 11, 0)) == []  # not before it's over
    assert msgplans.round_(mem, at(1, 11, 35)) == [("reminder", "Did you go to strength training with Yohan?")]
    said = daytalk.handle(mem, "yes", at(1, 11, 40))
    assert said.startswith("Great: Strength training with Yohan is done.") and "strength session" in said
    assert mem.db.execute("SELECT day FROM strength_log").fetchone()["day"] == d(1)
    assert activity.days(mem, 3)[d(1)]["strength"] == 1
    assert mem.db.execute("SELECT 1 FROM brain_notes WHERE title = 'Routine: Yohan'").fetchone()
    assert msgplans.visits(mem)[0]["title"] == "Strength training with Yohan"
    assert mem.db.execute("SELECT 1 FROM myday_done WHERE key LIKE 'msgplan:%'").fetchone()


def test_whose_is_learned_from_the_owners_answers(mem):
    for week in (0, 1):
        p = msgplans.save(mem, {"title": "Session with Yohan", "date": d(1 + 7 * week), "time": "10:00",
                                "with": "Yohan", "activity": "workout", "for_whom": "unclear",
                                "candidates": ["Neha", "me"]}, "a message")
        assert p["whose"] == ""
        msgplans.set_whose(mem, p["id"], "me")
    p = msgplans.save(mem, {"title": "Session with Yohan", "date": d(15), "time": "10:00", "with": "Yohan",
                            "for_whom": "unclear", "candidates": ["Neha", "me"]}, "a message")
    assert p["whose"] == "me"  # the same person, weekday and time, twice the same: decided by itself
    p = msgplans.save(mem, {"title": "Session with Yohan", "date": d(16), "time": "10:00", "with": "Yohan",
                            "for_whom": "unclear", "candidates": ["Neha", "me"]}, "a message")
    assert p["whose"] == ""  # another weekday: asked
    assert "Neha's" in msgplans.set_whose(mem, p["id"], "Neha is going")
    q = msgplans.save(mem, {"title": "Session with Yohan", "date": d(16), "time": "10:00", "with": "Yohan",
                            "cancelled": True}, "a message")
    assert q["status"] == "cancelled"


def test_a_doctor_visit_goes_to_health_not_to_memory_and_a_no_or_someone_else(mem):
    message(mem, 3, "Reminder: your dental cleaning is today at 8 am", app="com.whatsapp")
    asyncio.run(Connect(mem).scan(extract=reading([])))
    assert msgplans.round_(mem, at(0, 7, 5)) == [("reminder", "Noted from a message from Messages: Dental cleaning "
                                                              "with Dr. Rao, today at 08:00. That's within the hour.")]
    assert msgplans.round_(mem, at(0, 7, 15)) == []
    assert msgplans.round_(mem, at(0, 9, 35)) == [("reminder", "Did you go to dental cleaning with Dr. Rao?")]
    assert "Kept in Health as a visit you went to (private)" in daytalk.handle(mem, "yep", at(0, 9, 40))
    from buddy.brain import Brain
    Brain(mem, embed=lambda t: None)
    assert not mem.db.execute("SELECT 1 FROM brain_notes WHERE title LIKE 'Routine:%'").fetchone()  # never for Claude
    assert msgplans.visits(mem)[0]["kind"] == "medical"

    p = msgplans.save(mem, {"title": "Swim class", "date": d(0), "time": "17:00", "with": "Coach Lee",
                            "activity": "class", "for_whom": "me"}, "a message")
    assert daytalk.handle(mem, "I didn't go to the swim class", at(0, 19)) == "OK: noted that you didn't go to Swim class."
    assert msgplans._get(mem, p["id"])["status"] == "missed"
    p = msgplans.save(mem, {"title": "Tennis with Sam", "date": d(0), "time": "18:00", "with": "Sam",
                            "activity": "social", "for_whom": "me"}, "a message")
    assert msgplans.went(mem, p["id"], True, "Neha went") == "Got it: Neha went. I'll remember that slot is Neha's."


def test_a_paid_bill_leaves_the_home_card(mem):
    from buddy import today
    from buddy.money import Money
    Money(mem).add_bill("American Express", 640.0, "USD", d(-2), "", "email:amex")
    assert today._due(mem, local_now())["title"] == "American Express bill"
    when = datetime.now(timezone.utc).isoformat()
    mem.db.execute("INSERT INTO records (source, external_id, kind, title, body, start_at, data, synced_at) VALUES "
                   "('email', 'p1', 'email', 'We''ve received your payment', '', ?, ?, ?)",
                   (when, json.dumps({"from": "American Express <x@welcome.americanexpress.com>"}), when))
    mem.db.commit()
    assert today._due(mem, local_now()) is None
    assert mem.db.execute("SELECT status FROM bills").fetchone()["status"] == "paid"


def test_a_strength_session_said_without_a_plan(mem):
    assert daytalk.handle(mem, "I did strength training at the gym today") == \
        "Noted: a strength session today. It counts in Health's week."
    assert activity.days(mem, 2)[d(0)]["strength"] == 1


def test_the_owner_says_who_someone_is(mem):
    p = msgplans.save(mem, {"title": "Meet Yohan", "date": d(1), "time": "10:00", "with": "Yohan", "for_whom": "me"},
                      "a message")
    assert p["kind"] == "other"
    said = daytalk.handle(mem, "Yohan is my strength trainer")
    assert said == ("Got it: Yohan is your strength trainer. Sessions with Yohan count as strength training in Health. "
                    "Updated 1 plan with Yohan.")
    assert msgplans._get(mem, p["id"])["kind"] == "workout"
    assert msgplans._get(mem, p["id"])["title"] == "Strength training with Yohan"
    assert "Yohan: the owner's strength trainer." in msgplans.people_context(mem)  # for reading new messages
    q = msgplans.save(mem, {"title": "Meet Yohan", "date": d(8), "time": "10:00", "with": "Yohan", "for_whom": "me"},
                      "a message")
    assert q["kind"] == "workout"
    assert "Kept by Buddy's code only" in daytalk.handle(mem, "Dr. Rao is my dentist")
    assert "Rao" not in msgplans.people_context(mem)  # health: never in what Claude is given
    assert daytalk.handle(mem, "This is my friend") is None and daytalk.handle(mem, "Neha is my wife") is None
