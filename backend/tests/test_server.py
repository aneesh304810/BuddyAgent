"""End-to-end over the WebSocket, with Claude replaced by a fake."""

import asyncio
from types import SimpleNamespace

from fastapi.testclient import TestClient

from buddy import agent, ambient, server


class FakeStream:
    def __init__(self, text):
        self.text = text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __aiter__(self):
        async def gen():
            for word in self.text.split(" "):
                yield SimpleNamespace(type="text", text=word + " ")
                await asyncio.sleep(0)
        return gen()

    async def get_final_message(self):
        return SimpleNamespace(
            stop_reason="end_turn",
            model="claude-opus-5",
            usage=SimpleNamespace(input_tokens=10, output_tokens=5),
            content=[SimpleNamespace(type="text", text=self.text)],
        )


def test_reply_streams_sentences(monkeypatch):
    monkeypatch.setattr(
        agent.client.beta.messages, "stream",
        lambda **kw: FakeStream("Hey Aneesh! Sure thing. You've got this."),
    )
    with TestClient(server.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "user", "text": "hi buddy"})
        got = [ws.receive_json() for _ in range(5)]
    assert [m["type"] for m in got] == ["thinking", "say", "say", "say", "done"]
    got = got[1:]
    assert got[0]["text"] == "Hey Aneesh!"


def test_listen_in_whispers(monkeypatch):
    async def fake_create(**kw):
        return SimpleNamespace(
            stop_reason="end_turn",
            model="claude-opus-5",
            usage=SimpleNamespace(input_tokens=10, output_tokens=5),
            content=[SimpleNamespace(
                type="text",
                text='{"whisper": true, "kind": "about_you", '
                     '"message": "They are joking that you are always late."}',
            )],
        )

    monkeypatch.setattr(ambient.client.beta.messages, "create", fake_create)
    with TestClient(server.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "ambient", "text": "Aneesh hamesha late aata hai", "lang": "hi-IN"})
        msg = ws.receive_json()
    assert msg == {"type": "whisper", "kind": "about_you",
                   "text": "They are joking that you are always late."}


def test_addressed_to_buddy():
    assert server.addressed_to_buddy("Buddy, what did he say?") == "what did he say?"
    assert server.addressed_to_buddy("hey buddy translate that") == "translate that"
    assert server.addressed_to_buddy("Budo, Buddy, why is the allowance 516?") == "why is the allowance 516?"
    assert server.addressed_to_buddy("Okay buddy, what did she say?") == "what did she say?"
    assert server.addressed_to_buddy("hey body what's the score") == "what's the score"
    assert server.addressed_to_buddy("My body hurts after the game") is None  # "body" alone isn't Buddy
    assert server.addressed_to_buddy("my buddy is late") is None


def test_rejects_bad_token(monkeypatch):
    monkeypatch.setattr(server, "authorized", lambda t: False)
    with TestClient(server.app) as c:
        try:
            with c.websocket_connect("/ws") as ws:
                ws.receive_json()
        except Exception as e:  # WebSocketDisconnect with 4401
            assert getattr(e, "code", None) == 4401


def test_job_reports_need_the_token(monkeypatch):
    monkeypatch.setattr(server, "authorized", lambda t: t == "s3cret")
    job_id = server.jobs.submit("research", "rent in Lima", {"question": "rent in Lima"})
    server.jobs._finish(job_id, "done", summary="Miraflores.", report="# Report", findings="[]", sources="[]")
    with TestClient(server.app) as client:
        assert client.get(f"/api/jobs/{job_id}").status_code == 401
        headers = {"Authorization": "Bearer s3cret"}
        job = client.get(f"/api/jobs/{job_id}", headers=headers).json()
        assert job["summary"] == "Miraflores." and job["report"] == "# Report"
        assert any(j["id"] == job_id for j in client.get("/api/jobs", headers=headers).json())
        assert client.get("/api/jobs/99999", headers=headers).status_code == 404


def test_conversation_offers_job_tools():
    names = {t["name"] for t in agent.Conversation(server.memory, server.registry, server.jobs).tools()}
    assert {"start_research", "list_jobs", "job_report", "cancel_job"} <= names


def test_asking_for_a_yes_shows_approval_buttons(monkeypatch):
    from buddy.agents import PendingAction

    async def fake_reply(self, text, say, via="user"):
        await say("Shall I send Priya the email saying Friday works?")
        server.registry.pending["abc123"] = PendingAction("abc123", "gmail", "send_mail", {}, 1, 0.0)

    monkeypatch.setattr(agent.Conversation, "reply", fake_reply)
    try:
        with TestClient(server.app) as c, c.websocket_connect("/ws") as ws:
            ws.send_json({"type": "user", "text": "reply to Priya"})
            assert ws.receive_json() == {"type": "thinking"}
            got = [ws.receive_json() for _ in range(3)]
    finally:
        server.registry.pending.pop("abc123", None)
    assert [m["type"] for m in got] == ["say", "approval", "done"]
    assert got[1]["question"] == "Shall I send Priya the email saying Friday works?"


def test_whisper_on_the_server(monkeypatch):
    import base64
    from buddy import whisper

    async def fake_transcribe(pcm, language="", prompt="", **kwargs):
        assert pcm == b"\x01\x00" * 8000 and language == "auto"
        return "hola, ¿dónde está la estación?", "es"

    monkeypatch.setattr(whisper, "transcribe", fake_transcribe)
    audio = base64.b64encode(b"\x01\x00" * 8000).decode()
    with TestClient(server.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "audio", "pcm": audio, "lang": "auto"})
        got = ws.receive_json()
    assert {k: got[k] for k in ("type", "text", "lang", "id")} == {
        "type": "heard", "text": "hola, ¿dónde está la estación?", "lang": "es", "id": None}
    assert got["engine"] == "local" and got["stt_ms"] >= 0  # for the phone's voice timing


def test_whisper_not_installed_says_how(monkeypatch):
    import base64
    from buddy import whisper

    async def missing(pcm, language="", prompt="", **kwargs):
        raise whisper.WhisperUnavailable("Whisper isn't installed on the server yet: run deploy/whisper.sh")

    monkeypatch.setattr(whisper, "transcribe", missing)
    with TestClient(server.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "audio", "pcm": base64.b64encode(b"\x00\x00").decode()})
        got = ws.receive_json()
    assert got["type"] == "error" and "whisper.sh" in got["text"]


def test_no_token_means_closed_unless_developing(monkeypatch):
    from dataclasses import replace

    monkeypatch.setattr(server, "settings", replace(server.settings, access_token="", dev_mode=False))
    assert not server.authorized(None) and not server.authorized("anything")
    monkeypatch.setattr(server, "settings", replace(server.settings, access_token="s3cret"))
    assert server.authorized("s3cret") and not server.authorized("s3cre")


def test_api_docs_are_not_public():
    with TestClient(server.app) as c:
        assert c.get("/docs").status_code in (404, 405) or "swagger" not in c.get("/docs").text.lower()
        assert "openapi" not in c.get("/openapi.json").text.lower()


def test_yes_heard_in_listen_in_cannot_approve():
    import asyncio as aio
    from buddy.memory import Memory
    from buddy.thrift import Thrift

    thrift = Thrift(Memory(":memory:"))
    ran = []

    async def act():
        ran.append(1)
        return "Sent."

    thrift.turn = 1
    thrift.ask_action("Send the email to Priya?", act)
    said, _ = aio.run(thrift.resolve("yes, send it", trusted=False))
    assert "tap Approve" in said and not ran and thrift.pending is not None
    said, _ = aio.run(thrift.resolve("yes", trusted=True))
    assert said == "Sent." and ran == [1]


def test_slow_answers_get_a_quick_filler(monkeypatch):
    class SlowStream(FakeStream):
        def __aiter__(self):
            async def gen():
                await asyncio.sleep(0.3)  # e.g. a web search before the first word
                yield SimpleNamespace(type="text", text="Found it. ")
            return gen()

    monkeypatch.setattr(agent, "FILLER_AFTER_SECONDS", 0.05)
    monkeypatch.setattr(agent.client.beta.messages, "stream", lambda **kw: SlowStream("Found it."))
    with TestClient(server.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "user", "text": "best spa near me"})
        assert ws.receive_json() == {"type": "thinking"}
        got = [ws.receive_json() for _ in range(3)]
    assert got[0]["type"] == "say" and got[0]["text"] in agent.FILLERS
    assert got[1] == {"type": "say", "text": "Found it."} and got[2]["type"] == "done"


def test_whispers_become_context_for_follow_ups():
    from buddy.memory import Memory

    convo = agent.Conversation(Memory(":memory:"))
    convo.note_proactive("Canberra is the capital of Australia.")  # nothing said before: still kept
    assert [m["role"] for m in convo.messages] == ["user", "assistant"]
    assert convo.messages[1]["content"] == "Canberra is the capital of Australia."
    convo.messages.append({"role": "user", "content": "a question being answered"})
    convo.note_proactive("A nudge")  # mid-turn: not inserted
    assert convo.messages[-1]["content"] == "a question being answered"


def test_trace_shows_both_directions(monkeypatch, caplog):
    import logging

    monkeypatch.setattr(agent.client.beta.messages, "stream", lambda **kw: FakeStream("Hi there."))
    with TestClient(server.app) as c:
        assert c.post("/admin/trace?on=true").json() == {"tracing": True}
        with caplog.at_level(logging.INFO, logger="buddy.trace"), c.websocket_connect("/ws") as ws:
            ws.send_json({"type": "user", "text": "hey buddy my card is 4111 1111 1111 1111", "via": "room"})
            for _ in range(3):
                ws.receive_json()
        c.post("/admin/trace?on=false")
    lines = [r.getMessage() for r in caplog.records if r.name == "buddy.trace"]
    assert any(line.startswith("← user") and "room" in line for line in lines)
    assert any(line.startswith("→ thinking") for line in lines) and any("→ say" in line for line in lines)
    assert not any("4111 1111 1111 1111" in line for line in lines)  # masked in the log too


def test_tools_load_on_demand_and_history_is_trimmed():
    from buddy.memory import Memory

    convo = agent.Conversation(Memory(":memory:"))
    tools = convo.tools()
    assert tools[0]["type"] == "tool_search_tool_bm25_20251119"
    loaded = {t["name"] for t in tools if not t.get("defer_loading")}
    assert loaded >= {"tool_search_tool_bm25", "remember_fact", "set_reminder", "add_task", "web_search"}
    assert len(loaded) <= 10 and len(tools) > 20  # everything is there, few are loaded
    assert next(t for t in tools if t["name"] == "add_expense")["defer_loading"] is True

    convo.messages = []
    for i in range(30):
        convo.messages += [{"role": "user", "content": f"q{i}"},
                           {"role": "assistant", "content": [{"type": "tool_use", "id": f"t{i}"}]},
                           {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{i}"}]}]
    convo._trim_history()
    assert len(convo.messages) <= agent.KEEP_HISTORY
    assert convo.messages[0]["role"] == "user" and isinstance(convo.messages[0]["content"], str)
    assert agent._request_kwargs("x")["cache_control"] == {"type": "ephemeral"}


def test_a_sentence_cut_off_by_a_pause_is_put_back_together(monkeypatch):
    import base64
    from buddy import whisper

    heard = iter(["Why can't we use...", "the free model for the news?"])

    async def fake_transcribe(pcm, language="", prompt="", **kwargs):
        return next(heard), "en"

    asked = []

    def fake_stream(**kw):
        asked.append(kw["messages"][-1]["content"])
        return FakeStream("Because the news is live.")

    monkeypatch.setattr(whisper, "transcribe", fake_transcribe)
    monkeypatch.setattr(agent.client.beta.messages, "stream", fake_stream)
    monkeypatch.setattr(server, "FRAGMENT_WAIT_SECONDS", 30)
    audio = base64.b64encode(b"\x01\x00" * 800).decode()
    with TestClient(server.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "audio", "pcm": audio, "lang": "en-US", "mode": "talk"})
        first = ws.receive_json()["text"]
        ws.send_json({"type": "user", "text": first})  # the phone sends what it heard: no answer yet
        assert ws.receive_json() == {"type": "waiting"}  # the app shows "Go on…"
        ws.send_json({"type": "audio", "pcm": audio, "lang": "en-US", "mode": "talk"})
        rest = ws.receive_json()
        assert rest["type"] == "heard"  # not "thinking": the half sentence wasn't answered
        ws.send_json({"type": "user", "text": rest["text"]})
        got = [ws.receive_json() for _ in range(3)]
    assert [m["type"] for m in got] == ["thinking", "say", "done"]
    assert "Why can't we use the free model for the news?" in str(asked[-1])


def test_sleep_until_hey_buddy_switches_the_app_to_listen_in(monkeypatch):
    steps = iter([
        SimpleNamespace(stop_reason="tool_use", model="claude-opus-5", usage=SimpleNamespace(input_tokens=10, output_tokens=5),
                        content=[SimpleNamespace(type="tool_use", id="m1", name="switch_mode", input={"mode": "listen_in"})]),
        SimpleNamespace(stop_reason="end_turn", model="claude-opus-5", usage=SimpleNamespace(input_tokens=10, output_tokens=5),
                        content=[SimpleNamespace(type="text", text="Going quiet.")]),
    ])

    class Step(FakeStream):
        def __init__(self):
            self.final = next(steps)
            super().__init__(" ".join(b.text for b in self.final.content if b.type == "text"))

        def __aiter__(self):
            return super().__aiter__() if self.text else self._none()

        async def _none(self):
            return
            yield

        async def get_final_message(self):
            return self.final

    monkeypatch.setattr(agent.client.beta.messages, "stream", lambda **kw: Step())
    with TestClient(server.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "user", "text": "My friends are here, only answer when I call you."})
        got = []
        while not got or got[-1]["type"] != "done":
            got.append(ws.receive_json())
    assert {"type": "mode", "mode": "listen"} in got
    assert any(m["type"] == "say" and m["text"] == "Going quiet." for m in got)


def test_unsure_talk_clips_are_not_answered(monkeypatch):
    import base64
    from buddy import whisper

    clips = iter([("It's a good idea. It's an equity.", -1.1), ("What's the weather?", -0.2)])

    async def fake_transcribe(pcm, language="", prompt="", meta=None, **kwargs):
        text, score = next(clips)
        meta["confidence"] = score
        return text, "en"

    monkeypatch.setattr(whisper, "transcribe", fake_transcribe)
    audio = base64.b64encode(b"\x01\x00" * 16000).decode()
    with TestClient(server.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "audio", "pcm": audio, "lang": "en-US", "mode": "talk"})
        ws.send_json({"type": "audio", "pcm": audio, "lang": "en-US", "mode": "talk"})
        first, second = ws.receive_json(), ws.receive_json()
    # The TV line isn't answered, but the phone is told it was missed (so it can say so, not wait)
    assert first["type"] == "heard" and first["text"] == "" and first["missed"] == "unclear"
    assert second["type"] == "heard" and second["text"] == "What's the weather?"


def test_mode_commands_switch_without_claude():
    assert server.mode_command("Listen-in mode") == "listen"
    assert server.mode_command("Hey Buddy, talk mode.") == "talk"
    assert server.mode_command("Buddy, go to sleep until I call you") == "listen"
    assert server.mode_command("wake up, buddy") == "talk"
    assert server.mode_command("switch to listening mode please") == "listen"
    assert server.mode_command("I want to talk about the room we booked") is None
    with TestClient(server.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "user", "text": "Listen-in mode"})
        got = [ws.receive_json() for _ in range(3)]
    assert got[0] == {"type": "say", "text": "Listen-in mode."} and got[1] == {"type": "mode", "mode": "listen"}


def test_voice_match_ignores_other_voices_in_talk(monkeypatch):
    import base64
    from buddy import voiceprint, whisper

    async def fake_transcribe(pcm, language="", prompt="", **kwargs):
        return "What's on TV?", "en"

    monkeypatch.setattr(whisper, "transcribe", fake_transcribe)
    monkeypatch.setattr(voiceprint, "on", lambda memory: True)
    verdicts = iter([("not_you", 0.12), ("you", 0.8)])
    monkeypatch.setattr(voiceprint, "check", lambda memory, pcm, since: next(verdicts))
    audio = base64.b64encode(b"\x01\x00" * 32000).decode()
    with TestClient(server.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "audio", "pcm": audio, "lang": "en-US", "mode": "talk"})
        ws.send_json({"type": "audio", "pcm": audio, "lang": "en-US", "mode": "talk"})
        got = ws.receive_json()
    assert got["type"] == "heard"  # only the second clip (the user's voice) was transcribed and came back


def test_sentences_ending_on_a_hanging_word_wait_for_the_rest():
    for cut in ("I just need to understand how Buddy is doing its", "And Claude is the last resort, but.",
                "Why can't we use...", "So what I'm asking is", "Book the flight for Tuesday,"):
        assert server.unfinished(cut), cut
    for whole in ("What's the weather in Kochi?", "Thanks Buddy.", "I need to understand the AI models.",
                  "എന്താ വിശേഷം?", "Stop!"):
        assert not server.unfinished(whole), whole
    for natural in ("I'll do that.", "That's what it is.", "Keep it like that, so.", "What are you looking for?"):
        assert not server.DANGLING.search(natural), natural


def test_the_same_words_twice_within_seconds_are_answered_once(monkeypatch):
    monkeypatch.setattr(agent.client.beta.messages, "stream", lambda **kw: FakeStream("Hi!"))
    with TestClient(server.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "user", "text": "Hey there Buddy."})
        ws.send_json({"type": "user", "text": "Hey there Buddy."})
        got = []
        while not got or got[-1]["type"] != "done":
            got.append(ws.receive_json())
        ws.send_json({"type": "user", "text": "Status check."})
        nxt = ws.receive_json()
    assert [m["type"] for m in got].count("thinking") == 1
    assert nxt["type"] == "thinking"  # the next real message is still answered


def test_a_ride_notification_doesnt_break_replies(monkeypatch):
    """An Uber promotion once replaced the connection's `say` with None: every reply after it crashed."""
    monkeypatch.setattr(agent.client.beta.messages, "stream", lambda **kw: FakeStream("Still here."))
    with TestClient(server.app) as c, c.websocket_connect("/ws") as ws:
        ws.send_json({"type": "notification", "device": "fold", "app": "com.ubercab", "app_name": "Uber",
                      "title": "50% off your next 3 rides", "text": "Use code RIDE50", "key": "k1",
                      "posted_at": "2026-10-31T15:00:00Z"})
        ws.send_json({"type": "user", "text": "what's new with my week buddy"})
        got = [ws.receive_json() for _ in range(3)]
    assert [m["type"] for m in got] == ["thinking", "say", "done"] and got[1]["text"] == "Still here."


def test_conversation_carries_over_a_reconnect(monkeypatch):
    """The phone reconnecting kept nothing: Buddy forgot the weekly report it had just sent."""
    from buddy.memory import Memory
    monkeypatch.setattr(server, "memory", Memory(":memory:"))  # nothing in the saved chat log
    monkeypatch.setattr(server, "connections", {})
    monkeypatch.setattr(server, "_last_conversation", {"messages": [], "at": 0.0})
    old = SimpleNamespace(messages=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hey"}],
                          _repair_history=lambda: None)
    old.messages += [{"role": "user", "content": "(Buddy spoke up on its own)"},
                     {"role": "assistant", "content": "Your weekly money report: spent $412."}]
    server._keep_conversation(old)
    new = SimpleNamespace(messages=[], _repair_history=lambda: None)
    server._resume_conversation(new)
    assert new.messages[-1]["content"].startswith("Your weekly money report")
    # the old socket not yet noticed as closed: carry on from it
    server.connections["old-ws"] = old
    newer = SimpleNamespace(messages=[], _repair_history=lambda: None)
    server._resume_conversation(newer)
    assert newer.messages == old.messages
    # too old, and nothing in the saved log: start fresh
    server.connections.clear()
    server._last_conversation["at"] -= 13 * 3600
    fresh = SimpleNamespace(messages=[], _repair_history=lambda: None)
    server._resume_conversation(fresh)
    assert fresh.messages == []


def test_kept_history_never_starts_mid_tool_call():
    msgs = [{"role": "assistant", "content": "x"},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]},
            {"role": "assistant", "content": "done"},
            {"role": "user", "content": "next"}, {"role": "assistant", "content": "sure"}]
    assert server._tail(msgs)[0] == {"role": "user", "content": "next"}


def test_conversation_survives_a_restart(monkeypatch, tmp_path):
    """Nothing in the server's memory (it restarted): the chat comes back from the saved log."""
    from buddy import convolog
    from buddy.memory import Memory
    m = Memory(tmp_path / "b.db")
    monkeypatch.setattr(server, "memory", m)
    monkeypatch.setattr(server, "connections", {})
    monkeypatch.setattr(server, "_last_conversation", {"messages": [], "at": 0.0})
    convolog.log(m, "assistant", "Your weekly money report: spent $412.")
    convolog.log(m, "user", "thanks, and the soccer plan?")
    convolog.log(m, "assistant", "Saturday 9 AM at the park.")
    c = agent.Conversation(m)
    server._resume_conversation(c)
    assert c.messages[0]["role"] == "user"
    assert any("weekly money report" in convolog.text_of(x) for x in c.messages)
    assert c.messages[-1]["content"] == "Saturday 9 AM at the park."
    c.log_new_messages()  # resumed lines are not logged twice
    assert m.db.execute("SELECT COUNT(*) FROM convo_log").fetchone()[0] == 3


def test_a_page_request_that_fails_says_why_and_the_deals_page_learns_the_collectors_status(monkeypatch):
    from buddy import whentobuy

    monkeypatch.setattr(server, "authorized", lambda t: t == "s3cret")
    headers = {"Authorization": "Bearer s3cret"}

    def broken(memory):
        raise RuntimeError("the price book is locked: https://x.example/y?apikey=SECRET123")

    monkeypatch.setattr(whentobuy, "open_calls", broken)
    with TestClient(server.app, raise_server_exceptions=False) as client:
        assert client.get("/api/deals/calls").status_code == 401                 # still needs the owner's token
        failed = client.get("/api/deals/calls", headers=headers)
        assert failed.status_code == 500
        said = failed.json()["detail"]
        assert said.startswith("Buddy hit an error here: RuntimeError: the price book is locked")
        assert "SECRET123" not in said                                            # a key in an address is never shown
        page = client.get("/api/deals?days=7", headers=headers).json()
        assert set(page["collector"]) >= {"off", "last_run", "feeds", "starts_at_hour"}


def test_pages_are_always_checked_for_a_newer_copy_and_the_new_money_views_answer():
    with TestClient(server.app) as c:
        for path in ("/money.html", "/money.js", "/buddy.css"):
            page = c.get(path)
            assert page.status_code == 200 and page.headers["cache-control"] == "no-cache", path  # an update shows at once
        again = c.get("/money.js", headers={"If-None-Match": c.get("/money.js").headers["etag"]})
        assert again.status_code == 304                                   # an unchanged file isn't downloaded again
        plan = c.get("/api/debt?view=payoff").json()
        assert plan["paying_interest"] is False and "note" in plan        # no debt here: it says so
        lists = c.get("/api/cardbook?view=lists").json()["lists"]
        assert [g["group"] for g in lists][0] == "Money savers" and sum(len(g["lists"]) for g in lists) == 19
        assert c.get("/api/cardbook?view=best_for&what=lounge+access").json()["list"] == "lounge"
        assert c.get("/api/cardbook?view=best_for&what=knitting").status_code == 400
