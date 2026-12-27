"""Done for you (donefor.py): one record of each task Buddy finished on the owner's behalf, with the proof."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from buddy import donefor
from buddy.memory import Memory


@pytest.fixture
def mem():
    return Memory(":memory:")


def test_a_finished_task_is_kept_once_with_its_reference_number(mem):
    said = "They agreed a full refund of $84.20 to the original card within 5 to 7 days. Case number NW-4471902."
    assert donefor.record(mem, "call", "Northwind Outfitters: a refund for order 114", said, "call:17") is True
    assert donefor.record(mem, "call", "Northwind Outfitters: a refund for order 114", said, "call:17") is False
    assert donefor.record(mem, "form", "Book Dr Lee", "Booked for Tuesday at 10. Reference CL-88213.", "job:5",
                          url="https://clinic.example/done", file="f123") is True
    assert donefor.record(mem, "payment", "x", "y", "z") is False                  # not a kind of task Buddy does
    got = donefor.recent(mem)
    assert [(d["what"], d["reference"]) for d in got] == [("Form sent", "CL-88213"), ("Call", "NW-4471902")]
    assert got[0]["page"] == "https://clinic.example/done" and got[0]["file"] == "f123" and got[1]["page"] == ""
    told = json.loads(donefor.run_tool(mem, {"days": 30}))
    assert told["done"][1] == {"when": got[1]["when"], "what": "Call",
                               "title": "Northwind Outfitters: a refund for order 114", "outcome": said,
                               "reference": "NW-4471902"}
    assert "the company's own confirmation email is the record" in told["note"]


@pytest.mark.parametrize("text, number", [
    ("Your confirmation number is ABC123.", "ABC123"),
    ("Booked. Booking ref: QX7P2L", "QX7P2L"),
    ("They opened case #4471902 and will call back.", "4471902"),
    ("Reference will follow by email.", ""),
    ("Order confirmed for Tuesday.", ""),
    ("A table for 4 on Friday at 7:30 pm, under Sam.", ""),
])
def test_a_reference_number_is_found_only_when_one_was_said(text, number):
    assert donefor.reference_in(text) == number


def test_old_tasks_are_dropped_and_an_empty_list_says_so(mem):
    assert donefor.run_tool(mem, {}).startswith("Nothing was done on the user's behalf in the last 14 days.")
    old = datetime.now(timezone.utc) - timedelta(days=donefor.KEEP_DAYS + 2)
    donefor.record(mem, "email", "To pat@example.com: The leak", "Sent from your Gmail.", "mail:1", at=old)
    donefor.record(mem, "message", "Neha on WhatsApp", 'Said: "10 minutes late"', "msg:1")
    assert [d["what"] for d in donefor.recent(mem, days=400)] == ["Message sent"]


def test_myday_shows_what_was_done_this_week(mem):
    from buddy import myday
    donefor.record(mem, "call", "Dr. Mehta's office: a checkup", "Booked for Monday 4 January at 9:30 am.", "call:3")
    donefor.record(mem, "form", "Old", "Sent.", "job:1", at=datetime.now(timezone.utc) - timedelta(days=9))
    assert [d["title"] for d in myday._done_for_you(mem)] == ["Dr. Mehta's office: a checkup"]


def test_a_sent_message_is_recorded(mem, monkeypatch):
    from buddy import messaging

    class Thrift:
        def ask_action(self, question, run):
            self.run = run
            return "APPROVAL NEEDED"
    monkeypatch.setattr(messaging.Messages, "find_chat", lambda self, to, app="": {
        "app": "com.whatsapp", "app_name": "WhatsApp", "chat": "Neha"})

    async def phone(request):
        return {"ok": True}
    t = Thrift()
    asyncio.run(messaging.run_tool(mem, {"action": "reply", "to": "Neha", "text": "I'll be 10 minutes late"}, phone, t))
    assert donefor.recent(mem) == []                                     # nothing until the yes
    assert asyncio.run(t.run()) == "Sent to Neha on WhatsApp."
    got = donefor.recent(mem)[0]
    assert (got["what"], got["title"], got["outcome"]) == ("Message sent", "Neha on WhatsApp",
                                                           'Said: "I\'ll be 10 minutes late"')
