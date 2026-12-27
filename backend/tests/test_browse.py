"""Buddy's browser: the agent drives the page, stops before a submit, and only the user's yes presses it."""

import asyncio
import json
from types import SimpleNamespace as NS

from buddy import browse
from buddy.memory import Memory

PAGE = {"session": "s1", "title": "Clinic", "url": "https://clinic.example/book",
        "items": ["[1 input text] Full name", "[2 button] Book appointment"], "text": "Book an appointment"}


def tool(name, **args):
    return NS(type="tool_use", name=name, input=args, id=f"t-{name}")


def test_a_form_is_filled_then_waits_for_the_users_yes(monkeypatch):
    calls = []

    async def step(session, cmd):
        calls.append(cmd)
        if cmd.get("op") == "screenshot":
            return {"session": "s1"}
        if cmd.get("op") == "click" and not cmd.get("approved"):
            return {"needs_approval": True, "label": "Book appointment", **PAGE}
        return dict(PAGE)
    monkeypatch.setattr(browse, "step", step)
    script = iter([[tool("my_details", question="name")], [tool("type", ref=1, text="Aneesh Nair")],
                   [tool("click", ref=2)]])

    async def create(**kw):
        return NS(content=next(script), stop_reason="tool_use")
    monkeypatch.setattr(browse.client.beta.messages, "create", create)

    class Ctx:
        memory, cost = Memory(":memory:"), 0.0

        def record(self, r):
            return 0.0
    result = asyncio.run(browse.run_browse({"title": "Book", "params": {"task": "book Dr Lee",
                                                                        "url": "https://clinic.example/book"}}, Ctx()))
    pending = browse.pending_of({"findings": result.findings})
    assert pending == {"session": "s1", "ref": 2, "summary": "Press \"Book appointment\"",
                       "url": "https://clinic.example/book", "label": "Book appointment", "task": "book Dr Lee",
                       "approved": ["Aneesh Nair"], "again": False}
    assert not any(c.get("approved") for c in calls)  # nothing sent without the user
    assert "any Next or Confirm that follows" in browse.ask(pending) and "money" in browse.ask(pending)

    class Jobs:
        sent = []

        def submit(self, kind, title, params):
            self.sent.append((kind, title, params))
    said = browse.go_on(Jobs(), {"title": "Book", "params": {"task": "book Dr Lee"}}, pending)
    assert said.startswith("Sending it now.")
    kind, title, params = Jobs.sent[0]                      # the same task carries on, in the browser still open
    assert (kind, title, params["task"]) == ("browse", "Book", "book Dr Lee")
    assert params["resume"] == {"session": "s1", "ref": 2, "label": "Book appointment", "approved": ["Aneesh Nair"]}


class Ctx:
    cost = 0.0

    def __init__(self):
        self.memory = Memory(":memory:")

    def record(self, r):
        return 0.0


def _after_yes(monkeypatch, pages, script, approved=("Aneesh Nair", "aneesh@example.com")):
    """Run the part of a browser task that follows the owner's yes. pages: what each press or action returns."""
    calls, closed = [], []
    answers = iter(pages)

    async def step(session, cmd):
        calls.append(cmd)
        if cmd.get("op") in ("screenshot", "read"):
            return {"session": "s1", "items": [], "url": "https://clinic.example/done"}
        return next(answers)
    monkeypatch.setattr(browse, "step", step)

    async def call(op, **kw):
        closed.append(op)
        return {}
    monkeypatch.setattr(browse.sandbox, "call", call)
    turns = iter(script)

    async def create(**kw):
        return NS(content=next(turns), stop_reason="tool_use")
    monkeypatch.setattr(browse.client.beta.messages, "create", create)
    job = {"title": "Book", "params": {"task": "book Dr Lee", "url": "", "resume": {
        "session": "s1", "ref": 2, "label": "Book appointment", "approved": list(approved)}}}
    return asyncio.run(browse.run_browse(job, Ctx())), calls, closed


def test_one_yes_carries_a_task_through_the_pages_that_follow(monkeypatch):
    review = {"session": "s1", "title": "Review", "url": "https://clinic.example/review", "text": "Check your details",
              "items": ['[1 input text] Email = "aneesh@example.com"', "[4 button] Confirm booking"]}
    done = {"session": "s1", "title": "Booked", "url": "https://clinic.example/done", "items": [],
            "text": "You are booked. Reference CL-88213."}
    pages = [review,                                                   # after the approved button
             {"needs_approval": True, "label": "Confirm booking", **review},   # the model clicks Confirm
             done]                                                     # Buddy presses it: nothing new went in
    result, calls, closed = _after_yes(monkeypatch, pages, [
        [tool("click", ref=4)], [tool("finish", answer="Booked for Tuesday at 10. Reference CL-88213.")]])
    assert calls[0] == {"op": "click", "ref": 2, "approved": True}     # what they said yes to
    assert {"op": "click", "ref": 4, "approved": True} in calls       # and the Confirm after it, by the same yes
    assert browse.pending_of({"findings": result.findings}) is None and closed == ["browser_close"]
    assert result.summary == "Booked for Tuesday at 10. Reference CL-88213."
    assert browse.sent_of({"findings": result.findings}) == {"url": "https://clinic.example/done", "presses": 2}
    assert 'pressed "Confirm booking" (covered by your yes)' in result.report


def test_something_new_about_the_owner_stops_for_a_second_yes(monkeypatch):
    more = {"session": "s1", "title": "One more thing", "url": "https://clinic.example/more", "text": "Your phone",
            "items": ["[1 input text required] Phone", "[2 checkbox] Text me reminders", "[4 button] Confirm booking"]}
    pages = [more, dict(more), dict(more),                             # pressed; typed; ticked
             {"needs_approval": True, "label": "Confirm booking", **more}]
    result, calls, closed = _after_yes(monkeypatch, pages, [
        [tool("type", ref=1, text="555-0100")], [tool("check", ref=2, on=True)], [tool("click", ref=4)]])
    pending = browse.pending_of({"findings": result.findings})
    assert pending["again"] is True and pending["ref"] == 4 and closed == []          # the browser waits, open
    assert pending["summary"].startswith("The next page asks for more that you haven't seen: 555-0100; "
                                         "ticked: Text me reminders.")
    assert sum(1 for c in calls if c.get("approved")) == 1             # only the button they approved was pressed
    assert "555-0100" in pending["approved"] and "Aneesh Nair" in pending["approved"]   # what a second yes covers
    assert browse.sent_of({"findings": result.findings}) is None
    assert browse.ask(pending).startswith("Shall I go on with that?")


def test_a_detail_they_already_approved_can_be_typed_again(monkeypatch):
    again = {"session": "s1", "title": "Confirm", "url": "https://clinic.example/c", "text": "Confirm your email",
             "items": ["[1 input text] Email again", "[4 button] Confirm"]}
    pages = [again, dict(again), {"session": "s1", "title": "Done", "url": "https://clinic.example/done",
                                  "items": [], "text": "Done"}]
    result, calls, _ = _after_yes(monkeypatch, pages, [
        [tool("type", ref=1, text="Aneesh@Example.com ")], [tool("submit", ref=4, summary="Confirm")],
        [tool("finish", answer="Done.")]])
    assert browse.pending_of({"findings": result.findings}) is None
    assert {"op": "click", "ref": 4, "approved": True} in calls


def test_nothing_new_leaves_the_page_by_any_button_after_the_yes(monkeypatch):
    more = {"session": "s1", "title": "One more thing", "url": "https://clinic.example/more", "text": "Your phone",
            "items": ["[1 input text required] Phone", "[5 button] Next"]}       # "Next" isn't a sending word
    result, calls, _ = _after_yes(monkeypatch, [more, dict(more)], [
        [tool("type", ref=1, text="555-0100")], [tool("click", ref=5)]])
    pending = browse.pending_of({"findings": result.findings})
    assert pending["again"] and pending["ref"] == 5 and pending["label"] == "Next"
    assert not any(c.get("op") == "click" and c.get("ref") == 5 for c in calls)   # it was never pressed


def test_enter_cannot_stand_in_for_the_send_button(monkeypatch):
    form = {"session": "s1", "title": "Contact", "url": "https://acme.example/contact", "text": "Contact us",
            "items": ["[1 input text] Message", "[2 button] Send message"]}
    search = {"session": "s1", "title": "Search", "url": "https://acme.example/", "text": "Find",
              "items": ["[1 input text] Search", "[2 button] Search"]}
    calls = []

    async def step(session, cmd):
        calls.append(cmd)
        if cmd.get("op") == "open":
            return dict(form) if "contact" in cmd["url"] else dict(search)
        if cmd.get("op") in ("screenshot", "read"):
            return {"session": "s1", "items": [], "url": ""}
        return dict(form)
    monkeypatch.setattr(browse, "step", step)

    async def call(op, **kw):
        return {}
    monkeypatch.setattr(browse.sandbox, "call", call)
    script = iter([[tool("type", ref=1, text="Where is my refund?", enter=True)], [tool("finish", answer="Stopped.")],
                   [tool("type", ref=1, text="opening hours", enter=True)], [tool("finish", answer="Found.")]])

    async def create(**kw):
        return NS(content=next(script), stop_reason="tool_use")
    monkeypatch.setattr(browse.client.beta.messages, "create", create)
    asyncio.run(browse.run_browse({"title": "x", "params": {"task": "t", "url": "https://acme.example/contact"}}, Ctx()))
    typed = [c for c in calls if c.get("op") == "type"]
    assert typed[0]["enter"] is False                     # on a form with a Send button, Enter is not pressed
    asyncio.run(browse.run_browse({"title": "x", "params": {"task": "t", "url": "https://acme.example/"}}, Ctx()))
    assert [c for c in calls if c.get("op") == "type"][1]["enter"] is True       # a search box still works


def test_one_yes_does_not_press_buttons_without_end(monkeypatch):
    loop = {"session": "s1", "title": "Step", "url": "https://clinic.example/step", "text": "Next step",
            "items": ["[4 button] Confirm"]}
    pages = [loop] + [x for _ in range(browse.MAX_PRESSES) for x in ({"needs_approval": True, "label": "Confirm", **loop},
                                                                    dict(loop))] + [
        {"needs_approval": True, "label": "Confirm", **loop}]
    result, calls, _ = _after_yes(monkeypatch, pages, [[tool("click", ref=4)]] * (browse.MAX_PRESSES + 1))
    pending = browse.pending_of({"findings": result.findings})
    assert pending["again"] and pending["summary"].startswith("That is a lot of pages for one yes")
    assert sum(1 for c in calls if c.get("approved")) == 1 + browse.MAX_PRESSES


def test_a_press_that_fails_says_so_and_sends_nothing_more(monkeypatch):
    result, calls, closed = _after_yes(monkeypatch, [{"error": "that browser has closed", "session": "s1"}], [])
    assert result.summary == "It didn't go through: that browser has closed Nothing more was sent."
    assert closed == ["browser_close"] and len(calls) == 1 and result.findings == []


def test_an_old_sandbox_says_to_update(monkeypatch):
    import pytest
    from buddy.jobs import JobFailed

    async def step(session, cmd):
        return {"error": "workspace names are lowercase letters, digits and dashes", "session": ""}
    monkeypatch.setattr(browse, "step", step)

    class Ctx:
        memory, cost = Memory(":memory:"), 0.0
    with pytest.raises(JobFailed, match="update.sh"):
        asyncio.run(browse.run_browse({"title": "x", "params": {"task": "t", "url": ""}}, Ctx()))


def test_news_that_arrives_mid_reply_is_kept_for_the_next_turn():
    from buddy.agent import Conversation
    c = Conversation.__new__(Conversation)
    c.messages = [{"role": "user", "content": "did you fill the form"}]
    c.note_proactive("The browser task didn't finish.", "job_done")
    assert len(c.messages) == 1 and c._held_notes == [("The browser task didn't finish.", "job_done")]


def test_a_task_that_fails_closes_its_browser(monkeypatch):
    import pytest
    closed = []

    async def step(session, cmd):
        return dict(PAGE)
    monkeypatch.setattr(browse, "step", step)

    async def call(op, **kw):
        closed.append((op, kw.get("session")))
        return {}
    monkeypatch.setattr(browse.sandbox, "call", call)

    async def create(**kw):
        raise RuntimeError("Background AI work is paused")
    monkeypatch.setattr(browse.client.beta.messages, "create", create)

    class Ctx:
        memory, cost = Memory(":memory:"), 0.0
    with pytest.raises(RuntimeError):
        asyncio.run(browse.run_browse({"title": "x", "params": {"task": "t", "url": "https://a.example"}}, Ctx()))
    assert closed == [("browser_close", "s1")]
