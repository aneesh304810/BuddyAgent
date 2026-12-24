"""The owner phoning Buddy's own number (greeted by name once the carrier confirms the caller ID, else rung back),
what the owner is doing right now for callers (a status with a time it ends, heard by phone contacts), and greeting
each known caller in the manner that suits who they are to the owner."""

import asyncio
from datetime import datetime, timedelta

import pytest

from buddy import calls, contacts, receptionist
from buddy.memory import Memory
from buddy.tools import ToolError
from tests.test_calls import ENV, FakeConvo, _closing_mind

OWNER = "12015550199"  # ENV's BUDDY_OWNER_PHONE


@pytest.fixture
def env(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    return ENV


def _memory(tmp_path):
    m = Memory(tmp_path / "b.db")
    contacts.ingest(m, {"contacts": [{"name": "Priya Nair", "numbers": ["+1 201-555-0111"]},
                                     {"name": "Olimpio Costa", "numbers": ["+1 201-555-0122"]},
                                     {"name": "Raj Menon", "numbers": ["+1 201-555-0133"]}]})
    m.remember("Priya is my wife")
    m.remember("Olimpio is my manager")
    return m


def test_the_owner_calling_is_recognised_once_the_carrier_confirms_it(tmp_path, env):
    m = _memory(tmp_path)
    assert calls.owner_calling({"From": OWNER}) and calls.owner_calling({"From": "+1 (201) 555-0199"})
    assert not calls.owner_calling({"From": "12015550111"}) and not calls.owner_calling({})
    how, call = calls.owner_inbound(m, {"From": OWNER, "CallUUID": "u1", "STIRVerification": "Verified"})
    assert how == "talk" and call["kind"] == "tell_me" and call["windows"] == calls.OWNER_IN
    assert call["call_sid"] == "u1" and call["number"] == "+12015550199" and call["who"] == "you"
    said = calls.opener_line(call)                                # by name, like a friend, no "who's calling?"
    assert "Sam" in said and "Buddy" in said and said.endswith("?") and "can I do for you" not in said
    assert {calls.opener_line({**call, "id": i}) for i in range(3)} == {
        "Hey Sam! It's Buddy. What's up?", "Sam! Hey hey, Buddy here. What are we doing?",
        "Hey Sam, your sidekick's on the line. What do you need?"}
    assert calls.screen_hung_up(m, {"CallUUID": "u1", "BillDuration": "120"}) == ""  # nothing to report to them
    assert calls.get(m, call["id"])["status"] == "done" and calls.get(m, call["id"])["minutes"] == 2.0


def test_an_unconfirmed_caller_id_gets_a_call_back_never_the_assistant(tmp_path, env):
    m = _memory(tmp_path)
    for stir in ("Not Verified", "Not Applicable", ""):
        how, call = calls.owner_inbound(m, {"From": OWNER, "CallUUID": "x", "STIRVerification": stir})
        assert how == "callback" and call["windows"] == calls.OWNER_BACK and call["status"] != "answered"
        assert calls.opener_line(call) == "Hi Sam, it's Buddy, calling you right back. What's up?"
    said = calls.callback_xml()
    assert "calling your phone right back" in said and "<Hangup/>" in said and "Sam" not in said  # nothing personal
    assert calls.owner_inbound(m, {"From": OWNER, "STIRVerification": "Not Verified"}) == ("limit", None)  # 3 an hour
    assert "can't call back again" in calls.callback_xml(limit=True)
    how, _ = calls.owner_inbound(m, {"From": OWNER, "CallUUID": "v", "STIRVerification": "Verified"})
    assert how == "talk"  # a confirmed call is still answered


def test_on_their_own_call_the_whole_brain_answers_and_knows_who_rang(tmp_path, env):
    mind, out = _closing_mind(tmp_path, [])
    mind.call.update(kind="tell_me", windows=calls.OWNER_IN, goal="Sam phoned you. Ask what they need.")
    mind.opener = calls.opener_line(mind.call)
    mind.convo = FakeConvo([["Got it.", "I'll tell your contacts you're at dinner until nine."]])
    asyncio.run(mind.heard("I'm out for dinner with my colleagues until nine"))
    first = mind.convo.got[0]
    assert "Sam phoned you from their own mobile" in first and "phone_call away" in first
    assert "Don't greet again" in first and first.endswith("until nine")
    assert out["said"][0] == "Got it."


def test_what_the_owner_is_doing_is_heard_by_contacts_until_it_ends(tmp_path, env):
    m = _memory(tmp_path)
    now = datetime(2026, 12, 22, 18, 30)
    got = receptionist.set_status(m, "I'm out at dinner with colleagues.", "21:00", now=now)
    assert got["text"] == "out at dinner with colleagues" and got["until"] == "2026-12-22 21:00"
    assert got["who"] == "contacts" and got["until_said"] == "9 PM"
    assert receptionist.status_for(m, "contact", now)["text"] == "out at dinner with colleagues"
    assert receptionist.status_for(m, "family", now) and receptionist.status_for(m, "other", now) is None
    assert receptionist.status_for(m, "contact", now + timedelta(hours=3)) is None  # it ended at nine
    again = receptionist.set_status(m, "at the gym", "", now=now)  # no end said: two hours; replaces the last
    assert again["until"] == "2026-12-22 20:30"
    assert [n["text"] for n in receptionist.share_notes(m, now=now) if n["kind"] == "status"] == ["at the gym"]
    private = receptionist.set_status(m, "at the dentist", "19:15", now=now)
    assert private["text"] == "at an appointment" and private["generalised"]  # never the health matter itself
    late = receptionist.set_status(m, "asleep", "07:00", now=now)
    assert late["until"] == "2026-12-23 07:00" and late["until_said"] == "7 AM tomorrow"
    assert receptionist.clear_status(m) == 1 and receptionist.status_for(m, "contact", now) is None
    with pytest.raises(ToolError):
        receptionist.set_status(m, "", "21:00", now=now)
    receptionist.share_note(m, "Sam is travelling in India", "everyone", "2099-01-01")  # ordinary notes are kept
    receptionist.set_status(m, "in a meeting", "", now=now)
    assert len(receptionist.share_notes(m, now=now)) == 2


def test_everyone_who_calls_gets_the_same_casual_upbeat_buddy(tmp_path, env):
    m = _memory(tmp_path)
    form = {"STIRVerification": "Verified"}
    manager = calls.screen_call(m, {**form, "From": "12015550122", "CallUUID": "a"})
    wife = calls.screen_call(m, {**form, "From": "12015550111", "CallUUID": "b"})
    contact = calls.screen_call(m, {**form, "From": "12015550133", "CallUUID": "c"})
    stranger = calls.screen_call(m, {**form, "From": "12015550999", "CallUUID": "d"})
    assert [calls.greeting_style(m, c) for c in (manager, wife, contact, stranger)] == [
        "professional", "playful", "warm", "polite"]
    for caller, name in ((manager, "Olimpio"), (wife, "Priya"), (contact, "Raj")):   # one manner for all of them
        hi = calls.screen_greeting(None, caller, m)
        assert name in hi and "AI sidekick" in hi and "you've got me" in hi or "all yours" in hi
        assert "Can I take a message" not in hi and "Good " not in hi and "Hello " not in hi   # nothing stiff
    assert {calls.screen_greeting(None, {**manager, "id": i}, m).split("!")[0] for i in range(3)} == {
        "Heyyy Olimpio", "Hey hey, Olimpio", "Olimpio"}
    assert "Who" in calls.screen_greeting(None, stranger, m) or "who" in calls.screen_greeting(None, stranger, m)
    receptionist.set_status(m, "out at dinner with colleagues", "23:59")
    hi = calls.screen_greeting(None, manager, m)
    assert "Sam is out at dinner with colleagues until about" in hi and "tied up" not in hi
    assert "So you've got me!" in hi
    assert "out at dinner" in calls.screen_greeting(None, wife, m)
    assert "dinner" not in calls.screen_greeting(None, stranger, m)  # an unknown caller hears only busy and free
    prompt = calls.system_prompt(m, manager)
    assert "executive assistant" not in prompt and "real positive energy" in prompt      # casual for a manager too
    assert "Never tease them" in prompt and f"never joke about Sam's work" in prompt     # but careful humour
    assert "right now: out at dinner with colleagues" in prompt and "their manager" in prompt
    home = calls.system_prompt(m, wife)
    assert "real positive energy" in home and "Never tease them" not in home
    assert "drop the jokes at once" in home and "never changes what you may share" in home
    assert "You don't know this caller yet" in calls.system_prompt(m, stranger)
    assert "out at dinner" not in calls.system_prompt(m, stranger)
    unverified = calls.screen_call(m, {"From": "12015550122", "CallUUID": "e", "STIRVerification": "Not Verified"})
    assert calls.greeting_style(m, unverified) == "warm"  # the number may be faked: no relationship is assumed
    assert "dinner" not in calls.screen_greeting(None, unverified, m)


def test_telling_buddy_sets_it_and_im_back_clears_it(tmp_path, env):
    m = _memory(tmp_path)
    said = asyncio.run(calls.run_tool(m, None, {"action": "away", "text": "out at dinner with colleagues",
                                                "until": "23:59"}))
    assert said.startswith('Set: Phone contacts who call will hear "Sam is out at dinner with colleagues until about')
    assert "Others hear only that you're busy" in said and "Share contacts" not in said
    assert "Cleared" in asyncio.run(calls.run_tool(m, None, {"action": "back"}))
    assert "nothing set" in asyncio.run(calls.run_tool(m, None, {"action": "back"}))
    contacts.forget_all(m)
    said = asyncio.run(calls.run_tool(m, None, {"action": "away", "text": "in meetings"}))
    assert "no contacts are shared" in said  # nobody would be recognised: say so


def test_a_tip_when_contacts_arent_shared(tmp_path, env):
    m = Memory(tmp_path / "b.db")
    call = calls.screen_call(m, {"From": "12015550999", "CallUUID": "a"})
    move = calls.parse('{"action": "end", "priority": "normal", "caller": "Dana", "outcome": "Call back."}')
    calls.screened(m, call, move)
    assert "Share contacts" in calls.screen_message(call, move)
    again = calls.screen_call(m, {"From": "12015550888", "CallUUID": "b"})
    move2 = calls.parse('{"action": "end", "priority": "normal", "caller": "Lee", "outcome": "Call back."}')
    calls.screened(m, again, move2)
    assert "Share contacts" not in calls.screen_message(again, move2)  # once a week, not on every call


def test_the_inbound_address_routes_the_owners_own_call(env, monkeypatch):
    from fastapi.testclient import TestClient

    from buddy import server
    forms = []

    async def fake_form(request, key, what):
        return forms[-1]
    monkeypatch.setattr(server, "_plivo_inbound", fake_form)
    dialled = []
    monkeypatch.setattr(calls, "dial", lambda memory, call, env=None, fetch=None: dialled.append(call["windows"]))

    async def no_wait(_seconds):
        return None
    with TestClient(server.app) as client:
        forms.append({"From": OWNER, "CallUUID": "own-1", "STIRVerification": "Verified"})
        xml = client.post("/calls/inbound/0/k").text
        assert "<Stream" in xml and "wss://" in xml  # answered: straight to the conversation
        monkeypatch.setattr(server.asyncio, "sleep", no_wait)
        forms.append({"From": OWNER, "CallUUID": "own-2", "STIRVerification": "Not Verified"})
        xml = client.post("/calls/inbound/0/k").text
        assert "calling your phone right back" in xml and "<Stream" not in xml
        forms.append({"From": "12015550777", "CallUUID": "other-1"})
        assert "<Stream" in client.post("/calls/inbound/0/k").text  # anyone else: answered as a call for the owner
    row = server.memory.db.execute("SELECT kind FROM phone_calls WHERE call_sid = 'other-1'").fetchone()
    assert row["kind"] == calls.SCREEN and dialled == [calls.OWNER_BACK]


def test_the_owner_hears_a_friend_not_a_formal_assistant():
    for note in (calls.Mind.OWNER_NOTE, calls.Mind.BRAIN_NOTE):
        assert "close friend who's glad to hear from them" in note and "light joke" in note
        assert "If it's serious" in note and "no jokes" in note          # humour stops when it should
        assert "asking for a yes first as always" in note                # being casual changes no rule


def test_the_voice_is_lively_by_default_and_steady_on_request():
    assert calls.delivery({}) == {"speed": 1.0, "stability": 0.45}
    assert calls.delivery({"BUDDY_CALL_ENERGY": "steady"}) == {"speed": 0.95, "stability": 0.6}
    assert calls.delivery({"BUDDY_CALL_ENERGY": "whatever"}) == calls.delivery({})
    assert calls.delivery({"BUDDY_CALL_VOICE_STYLE": "0.3"})["style"] == 0.3
    for bad in ("", "lots", "0", "1.5", "-1"):                           # off unless it is a sensible number
        assert "style" not in calls.delivery({"BUDDY_CALL_VOICE_STYLE": bad})
