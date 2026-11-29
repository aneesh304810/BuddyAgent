"""MyDay learns from the owner's feedback (mydaylearn.py): a button on one item changes it at once and asks the
rule it might teach; only a yes makes it a rule (a no isn't asked again); the evening review and chat are read by
code first, then by Claude when there's nothing about health, and each thing found waits for a yes."""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from buddy import myday, mydaylearn
from buddy.connectors import ConnectorHub
from buddy.memory import Memory
from buddy.tools import ToolError, local_now


@pytest.fixture
def mem(tmp_path):
    m = Memory(tmp_path / "buddy.db")
    ConnectorHub(m)
    return m


def mail(memory, n, sender, subject, urgent=True):
    when = datetime.now(timezone.utc).isoformat()
    cur = memory.db.execute("INSERT INTO records (source, external_id, kind, title, body, start_at, data, synced_at) "
                            "VALUES ('email', ?, 'email', ?, '', ?, ?, ?)",
                            (f"m{n}", subject, when, json.dumps({"from": sender}), when))
    memory.db.executescript("CREATE TABLE IF NOT EXISTS mail_triage (record_id INTEGER PRIMARY KEY, account TEXT NOT "
                            "NULL, sender TEXT NOT NULL, subject TEXT NOT NULL, priority TEXT NOT NULL, reason TEXT NOT "
                            "NULL, done TEXT NOT NULL DEFAULT '', received_at TEXT, sorted_at TEXT NOT NULL)")
    if urgent:
        memory.db.execute("INSERT INTO mail_triage VALUES (?, 'a', 'x', 'x', 'urgent', 'needs a look', '', ?, ?)",
                          (cur.lastrowid, when, when))
    memory.db.commit()
    return cur.lastrowid


def shown(memory):
    return {m["record_id"]: (g["group"], m["urgent"]) for g in myday.attention(memory)["groups"] for m in g["emails"]}


def test_a_button_changes_one_item_now_and_the_rule_waits_for_a_yes(mem):
    a = mail(mem, 1, "Amex <alerts@welcome.americanexpress.com>", "Your statement is ready: 2,140.12 due Dec 3")
    b = mail(mem, 2, "Amex <alerts@welcome.americanexpress.com>", "Your statement is ready: 980.00 due Jan 3")
    assert shown(mem)[a][1] and shown(mem)[b][1]
    got = mydaylearn.act(mem, "not_urgent", f"mail:{a}", "Your statement is ready: 2,140.12 due Dec 3",
                         sender="Amex <alerts@welcome.americanexpress.com>", kind="email")
    assert got["said"] == "Not urgent." and a not in shown(mem)  # this one: at once
    assert b in shown(mem)  # the other one: not until the owner says yes
    ask = got["ask"]
    assert ask["said"] == ("Treat emails from welcome.americanexpress.com that say “your statement is ready due” "
                           "as not urgent from now on?")
    assert [q["id"] for q in mydaylearn.asked(mem)] == [ask["id"]]
    assert "Learned" in mydaylearn.answer(mem, ask["id"], True)["said"]
    assert b not in shown(mem) and mydaylearn.asked(mem) == []
    assert mydaylearn.learned(mem)[0]["uses"] == 1
    mydaylearn.undo(mem, ask["id"])
    assert b in shown(mem)

    # a no is remembered: the same rule isn't asked again
    c = mail(mem, 3, "Neha Sareen <neha.s@gmail.com>", "Photos from the weekend", urgent=True)
    got = mydaylearn.act(mem, "group", f"mail:{c}", "Photos from the weekend", "Family", "neha.s@gmail.com")
    assert shown(mem)[c][0] == "Family"
    assert got["ask"]["said"] == "Always put email from neha.s@gmail.com in Family?"  # a personal mailbox: the address
    mydaylearn.answer(mem, got["ask"]["id"], False)
    assert mydaylearn.act(mem, "group", f"mail:{c}", "Photos", "Family", "neha.s@gmail.com")["ask"] is None
    with pytest.raises(ToolError):
        mydaylearn.answer(mem, got["ask"]["id"], True)
    with pytest.raises(ToolError):
        mydaylearn.act(mem, "group", f"mail:{c}", "x", "Nowhere")
    mydaylearn.undo_item(mem, "group", f"mail:{c}")


def test_not_a_trip_hide_and_done_on_agenda_items(mem):
    from buddy.connect import Connect
    from buddy.money import Money
    c = Connect(mem)
    c.save_plan({"kind": "flight", "flight": "MS988", "date": (local_now().date() + timedelta(days=3)).isoformat(),
                 "title": "MS988", "from": "EWR", "to": "CAI"}, "an email")
    c.save_plan({"kind": "flight", "flight": "MS987", "date": (local_now().date() + timedelta(days=9)).isoformat(),
                 "title": "MS987", "from": "CAI", "to": "EWR"}, "an email")
    c.save_plan({"kind": "reservation", "date": (local_now().date() + timedelta(days=4)).isoformat(),
                 "title": "Sobol Gallery tour", "place": "Cairo"}, "an email")
    t = myday.trips(mem)[0]
    tour = next(x for x in t["items"] if x["title"] == "Sobol Gallery tour")  # in Cairo: it joins the trip
    got = mydaylearn.act(mem, "not_trip", tour["id"], tour["title"])
    assert not any(x["title"] == "Sobol Gallery tour" for x in myday.trips(mem)[0]["items"])
    assert got["ask"]["said"] == "Never add bookings with “sobol” to your trips?"
    mydaylearn.answer(mem, got["ask"]["id"], True)
    c.save_plan({"kind": "reservation", "date": (local_now().date() + timedelta(days=5)).isoformat(),
                 "title": "Sobol dinner", "place": "Cairo"}, "an email")
    assert not any("Sobol" in x["title"] for x in myday.trips(mem)[0]["items"])  # the rule, for a new one too

    Money(mem).add_bill("Cloudflare", 32.0, "USD", (local_now().date() - timedelta(days=25)).isoformat(), "", "e:1")
    today = local_now().date()
    item = next(i for d in myday.agenda(mem, today, today)["days"] for i in d["items"] if i["title"] == "Cloudflare bill")
    got = mydaylearn.act(mem, "done", item["key"], item["title"], kind="bill")
    assert got["ask"] is None  # done is about this one only
    v = myday.today_view(mem)
    assert next(i for i in v["items"] if i["title"] == "Cloudflare bill")["done"]
    assert "Cloudflare bill" not in [p["title"] for p in v["priorities"]]
    got = mydaylearn.act(mem, "hide", item["key"], item["title"], kind="bill")
    assert not any(i["title"] == "Cloudflare bill" for i in myday.today_view(mem)["items"])
    assert got["ask"]["said"] == "Hide things like “cloudflare bill” from MyDay from now on?"
    mydaylearn.undo_item(mem, "hide", item["key"])
    assert any(i["title"] == "Cloudflare bill" for i in myday.today_view(mem)["items"])


def test_the_evening_review_by_code_then_claude_each_waiting_for_a_yes(mem):
    from buddy.connect import Connect
    Connect(mem).save_plan({"kind": "reservation", "date": local_now().date().isoformat(), "time": "10:00",
                            "title": "Optum", "place": "Optum"}, "an email")
    a = mail(mem, 5, "Chase <no.reply.alerts@chase.com>", "Your autopay amount changed")
    evening = local_now().replace(hour=19, minute=0)
    assert mydaylearn.review_due(mem, evening)["title"] == "How did MyDay do today?"
    assert mydaylearn.review_due(mem, local_now().replace(hour=9)) is None

    calls = []

    async def claude(prompt):
        calls.append(prompt)
        assert "Optum" not in prompt and "A private appointment" in prompt  # health stays private
        n = next(line for line in prompt.splitlines() if "autopay" in line)
        return {"suggestions": [{"action": "not_urgent", "item": json.loads(n)["id"]},
                                {"action": "not_trip", "item": json.loads(n)["id"]}]}  # not a trip item: dropped

    # health words: code only, never Claude
    got = asyncio.run(mydaylearn.review(mem, "The Optum appointment isn't travel, it's a doctor visit", now=evening,
                                        ask=claude))
    assert calls == []
    assert got["asks"] and got["asks"][0]["said"] in ("Take “Optum” out of your trips?", "Hide “Optum”?")
    assert mydaylearn.review_due(mem, evening) is None  # answered for today

    got = asyncio.run(mydaylearn.review(mem, "Chase autopay message is not urgent", now=evening, ask=claude))
    assert calls == [] and got["asks"][0]["said"].startswith("Treat “Your autopay amount changed” from Chase as not")
    mydaylearn.answer(mem, got["asks"][0]["id"], True)
    assert a not in shown(mem)
    follow = mydaylearn.asked(mem)[0]  # the rule that correction teaches, asked in turn
    assert follow["said"].startswith("Treat emails from chase.com that say “your autopay amount changed”")

    got = asyncio.run(mydaylearn.review(mem, "that bank message can wait", now=evening, ask=claude))
    assert len(calls) == 1 and [q["said"] for q in got["asks"]] == []  # the same question isn't asked twice

    got = asyncio.run(mydaylearn.review(mem, "my home airport is EWR", now=evening, ask=claude))
    assert got["asks"][0]["said"] == "Set your home to Newark, so trips start and end there?"
    mydaylearn.answer(mem, got["asks"][0]["id"], True)
    assert myday.home_place(mem)["metro"] == "new york"
    assert asyncio.run(mydaylearn.review(mem, "all good", now=evening))["said"].startswith("Thanks")


def test_chat_feedback_keeps_health_private(mem):
    from buddy.connect import Connect
    Connect(mem).save_plan({"kind": "reservation", "date": local_now().date().isoformat(), "title": "Optum",
                            "place": "Optum"}, "an email")
    out = json.loads(asyncio.run(myday.run_tool(mem, {"action": "feedback", "text": "remove the Optum thing"})))
    assert out["asks"] and all(q["said"] == "A question about a private item: answer it in MyDay." for q in out["asks"])
    rows = mem.db.execute("SELECT source, note FROM myday_feedback").fetchall()
    assert rows[0]["source"] == "chat" and "Optum" in rows[0]["note"]  # kept on the server


def test_chat_correct_makes_the_item_now_and_asks_the_rule(mem):
    a = mail(mem, 9, "Chase <no.reply.alerts@chase.com>", "Your statement is ready")
    out = json.loads(asyncio.run(myday.run_tool(mem, {"action": "correct", "what": "not_urgent", "key": f"mail:{a}"})))
    assert out["said"] == "Not urgent." and a not in shown(mem)
    assert out["ask"]["said"].startswith("Treat emails from chase.com that say “your statement is ready”")
