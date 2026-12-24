"""Calls that behave like a person on the phone: interruptions, a line gone quiet, a caller who hangs up early, a
reply that doesn't come."""
import asyncio
import base64
import json
import time

import pytest

from buddy import calls
from buddy.memory import Memory

ENV = {"BUDDY_PLIVO_AUTH_ID": "MAID", "BUDDY_PLIVO_AUTH_TOKEN": "ptok", "BUDDY_PLIVO_NUMBER": "+12015550100",
       "BUDDY_DEEPGRAM_KEY": "dg", "BUDDY_ELEVENLABS_KEY": "el", "BUDDY_CALLS_PUBLIC_URL": "https://box.ts.net:8443",
       "BUDDY_OWNER_FULL_NAME": "Sam Rivera", "BUDDY_OWNER_PHONE": "201-555-0199"}


def stream_over(server, call_id: int, seconds: float = 20.0) -> bool:
    """Wait until the server's handler for this call's stream has finished its own last work (see test_calls.py)."""
    end = time.monotonic() + seconds
    while call_id in server._call_streams and time.monotonic() < end:
        time.sleep(0.02)
    return call_id not in server._call_streams


class Moves:
    def __init__(self, *moves):
        self.moves, self.seen = list(moves), []

    async def __call__(self, memory, call, history, env=None):
        self.seen.append(history)
        return calls.parse(json.dumps(self.moves.pop(0)))


class _FakeStream:
    def __init__(self, pieces):
        self.pieces = pieces

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    @property
    async def text_stream(self):
        for p in self.pieces:
            yield p

    async def get_final_message(self):
        return object()  # no usage: nothing to record


@pytest.fixture
def env(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    return ENV


def _mind(m, call, brain):
    out = {"said": [], "finished": []}

    async def say(t):
        out["said"].append(t)

    async def finish(move):
        out["finished"].append(move)
    return calls.Mind(m, call, say=say, press_keys=None, finish=finish, brain=brain), out


# --- what counts as talking over Buddy -----------------------------------------------------------------------------
def test_a_nod_is_not_an_interruption_and_wait_is():
    kind = calls.speech_kind
    assert [kind(t) for t in ("Mm-hmm.", "yeah, okay", "Right, got it.", "Hello?", "uh-huh")] == ["nod"] * 5
    assert [kind(t) for t in ("Wait.", "No, Friday", "sorry, what?", "hold on")] == ["stop"] * 4
    assert kind("I need to change") == "talk" and kind("yeah Thursday works") == "talk"
    assert kind("Thursday") == "word"                      # one word: kept until Buddy has finished its sentence
    assert kind("Thanks, bye!") == "word"                  # a goodbye over Buddy's goodbye doesn't cut it off
    assert kind("um") == "" and kind("") == ""
    assert kind("No problem.") == "nod" and kind("oh no worries") == "nod"  # a "no" that isn't a no
    assert calls.real_words("Hello? yeah, it's Maria from the school") == 5


def test_claude_is_told_about_how_much_they_heard():
    said = calls.Spoken(rate=10.0, lag=0.0)
    said.add("He's in a meeting until three.", 0.0)       # 30 characters: three seconds
    said.add("I can take a message for him.", 0.5)        # queued behind it
    said.started(1.0)                                     # the voice began a second after the words were queued
    assert round(said.left(2.0), 1) == 4.9 and said.over(2.0) < 0
    heard, lost = said.cut(2.7)                           # 1.7 s in: seventeen characters
    assert heard == "He's in a meeting" and lost == "until three. I can take a message for him."
    note = calls.cut_note(heard, lost)
    assert note.startswith("[Note for you: they spoke over you.") and '"He\'s in a meeting"' in note
    assert "until three. I can take a message for him." in note and "don't repeat what they heard" in note
    assert "heard almost none" in calls.cut_note("He's", "in a meeting until three.")
    assert calls.cut_note("He's in a meeting until", "three.") == ""  # all but a word: nothing worth saying
    said.clear()
    assert said.cut(9.0) == ("", "") and said.left(9.0) == 0


def test_a_quiet_line_is_asked_once_then_let_go():
    q = calls.Quiet(ask_s=8, end_s=7)
    assert q.step(0, busy=True) == "" and q.step(5, busy=False) == ""     # Buddy's last words ended at 0
    assert q.step(7.9, False) == "" and q.step(8.1, False) == "ask"       # eight seconds of nothing
    assert q.step(9, True) == ""                                          # Buddy asks; the count starts after it
    assert q.step(15.9, False) == "" and q.step(16.1, False) == "end"
    q = calls.Quiet(ask_s=8, end_s=7)
    q.step(0, False)
    assert q.step(9, False) == "ask"
    q.they_spoke("Yes, sorry, I'm here")
    assert q.step(10, False) == "" and q.step(17, False) == "" and q.step(18.5, False) == "ask"
    q = calls.Quiet(ask_s=8, end_s=7, wait_s=45)
    q.they_spoke("Hold on, let me find the number")                       # they asked Buddy to wait
    assert q.step(0, False) == "" and q.step(30, False) == "" and q.step(46, False) == "ask"
    assert q.step(52, False) == "" and q.step(53.5, False) == "end"


def test_the_words_for_a_quiet_line_and_for_trouble_fit_the_call(env):
    screen, mine, shop = {"kind": "screen"}, {"kind": "tell_me"}, {"kind": "question"}
    assert calls.still_there(screen) == "Hello? Are you still there?"
    assert calls.still_there(mine) == "Sam, are you still there?" and "¿Sigue ahí?" in calls.still_there(screen, "es")
    assert calls.quiet_bye(screen) == "I can't hear anything, so I'll let Sam know you called. Bye for now."
    assert "trouble hearing you" in calls.quiet_bye(screen, deaf=True) and "Adiós" in calls.quiet_bye(screen, "es")
    assert "Call me back anytime" in calls.quiet_bye(mine)
    # only a call Buddy placed can promise to call back
    assert "I'll call back shortly" in calls.trouble_line(shop)
    assert calls.trouble_line(screen) == ("Sorry, I'm having a little trouble on my end. I'll let Sam know you "
                                          "called. Bye for now.")
    assert calls.trouble_line(mine) == "Sorry, Sam, I'm having trouble on my end. Try me again in a minute. Bye!"
    assert "call them back" in calls.trouble_move(screen)["outcome"]
    assert calls.trouble_move(shop)["outcome"] == "The call broke off on Buddy's side; nothing was settled."


# --- a reply that doesn't come ------------------------------------------------------------------------------------
class _Slow(_FakeStream):
    def __init__(self, pieces, wait):
        super().__init__(pieces)
        self.wait = wait

    @property
    async def text_stream(self):
        await asyncio.sleep(self.wait)
        for p in self.pieces:
            yield p


def test_a_slow_start_is_asked_once_more_and_a_second_one_gives_up(tmp_path, env, monkeypatch):
    m = Memory(tmp_path / "b.db")
    call = {**calls.plan(m, "Dr", "2015550123", "question", "hours?"), "_system": "x"}
    monkeypatch.setattr(calls, "FIRST_WORD_S", 0.05)
    waits = [1.0, 0.0]

    class Client:
        class messages:
            @staticmethod
            def stream(**kw):
                return _Slow(["We open at nine.\n## ", '{"action": "continue"}'], waits.pop(0))
    monkeypatch.setattr(calls, "_CLIENT", Client)
    move = asyncio.run(calls.think(m, call, [{"role": "user", "content": "hi"}]))
    assert move["say"] == "We open at nine." and waits == []  # the second try answered
    waits[:] = [1.0, 1.0]
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(calls.think(m, call, [{"role": "user", "content": "hi"}]))


def test_claude_reads_the_calls_instructions_while_the_greeting_plays(tmp_path, env, monkeypatch):
    m = Memory(tmp_path / "b.db")
    call = {**calls.plan(m, "Dr", "2015550123", "question", "hours?"), "_system": "the call's instructions"}
    asked = []

    class Client:
        class messages:
            @staticmethod
            async def create(**kw):
                asked.append(kw)
                if len(asked) > 1:
                    raise RuntimeError("max_tokens must be at least 1")
                return object()
    monkeypatch.setattr(calls, "_CLIENT", Client)
    monkeypatch.setattr(calls, "_WARM_REFUSED", {})
    monkeypatch.setattr(calls, "_THINK_OFF_REFUSED", {})
    assert asyncio.run(calls.warm(m, call)) == 0.0
    kw = asked[0]
    assert kw["max_tokens"] == 0 and kw["system"][0]["text"] == "the call's instructions"  # read, nothing written
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert kw["thinking"] == calls.THINK_OFF["thinking"]  # the same settings as the real turns: the same cached copy
    assert asyncio.run(calls.warm(m, call)) == 0.0        # refused: never raises...
    assert asyncio.run(calls.warm(m, call)) == 0.0 and len(asked) == 2  # ...and isn't asked again


# --- a reply dropped because they went on talking -----------------------------------------------------------------
def test_a_dropped_reply_keeps_what_they_heard_and_both_halves_are_answered_together(tmp_path, env):
    m = Memory(tmp_path / "b.db")
    call = {**calls.plan(m, "Dr", "2015550123", "question", "hours?"), "_system": "x"}
    seen, gate = [], {}

    async def brain(memory, c, history, env=None, say_now=None):
        seen.append(history)
        if len(seen) == 1:
            await say_now("Sure, one moment.")
            await gate["never"].wait()  # still writing when they go on talking
        return calls.parse('Friday at ten works.\n## {"action": "continue"}')
    brain.streams = True

    async def go():
        gate["never"] = asyncio.Event()
        mind, out = _mind(m, call, brain)
        first = asyncio.ensure_future(mind.heard("Could I move my appointment"))
        await asyncio.sleep(0.05)
        assert mind.writing
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert not mind.writing
        mind.cut_note = calls.cut_note("Sure, one", "moment. Let me look at the calendar for you.")
        await mind.heard("to Friday morning instead?")
        return mind, out
    mind, out = asyncio.run(go())
    assert out["said"] == ["Sure, one moment.", "Friday at ten works."]
    story = [(h["role"], h["content"]) for h in mind.history]
    assert story[1] == ("assistant", 'Sure, one moment. —\n## {"action": "continue"}')  # what they did hear of it
    assert story[2][1].startswith("[They said] to Friday morning instead?\n[Note for you: they spoke over you")
    assert [h["role"] for h in seen[1]] == ["user", "assistant", "user"] and mind.cut_note == ""


def test_a_wrong_guess_at_the_end_of_their_turn_leaves_no_trace(tmp_path, env):
    m = Memory(tmp_path / "b.db")
    call = {**calls.plan(m, "Dr", "2015550123", "question", "hours?"), "_system": "x"}
    brain = Moves({"say": "We open at nine.", "action": "continue"}, {"say": "Yes, Saturdays too.", "action": "continue"})

    async def go():
        mind, out = _mind(m, call, brain)
        mind.sure = asyncio.Event()                       # Flux thinks they've finished, and isn't sure
        guess = asyncio.ensure_future(mind.heard("What time do you open", guess=True))
        await asyncio.sleep(0.05)
        assert out["said"] == [] and mind.writing         # the answer is ready, and not a word of it is said
        guess.cancel()                                    # they went on: "...on Saturdays?"
        with pytest.raises(asyncio.CancelledError):
            await guess
        assert mind.history == [] and mind.their_words == 0
        mind.sure = asyncio.Event()
        right = asyncio.ensure_future(mind.heard("What time do you open on Saturdays", guess=True))
        await asyncio.sleep(0.05)
        mind.sure.set()                                   # Flux is sure: this was the whole turn
        await right
        return mind, out
    mind, out = asyncio.run(go())
    assert out["said"] == ["Yes, Saturdays too."] and len(mind.history) == 2
    assert brain.seen[1] == [{"role": "user", "content": "[They said] What time do you open on Saturdays"}]


def test_eager_answers_are_off_unless_asked_for(monkeypatch):
    monkeypatch.delenv("BUDDY_CALL_EAGER", raising=False)
    assert calls.eager_level() == 0.0
    for raw, level in (("1", 0.5), ("on", 0.5), ("0.4", 0.4), ("0.1", 0.3), ("off", 0.0), ("0", 0.0)):
        monkeypatch.setenv("BUDDY_CALL_EAGER", raw)
        assert calls.eager_level() == level


# --- a caller who hangs up before Buddy has wrapped up -------------------------------------------------------------
def _answered(m, number, uuid):
    call = calls.screen_call(m, {"From": number, "CallUUID": uuid})
    calls.update(m, call["id"], status="answered")
    return calls.get(m, call["id"])


def test_a_message_half_left_still_reaches_the_owner(tmp_path, env):
    m = Memory(tmp_path / "b.db")
    call = _answered(m, "12015550999", "e-1")
    brain = Moves({"say": "Sure, go ahead.", "action": "continue"},
                  {"say": "", "action": "end", "priority": "normal", "caller": "Maria", "callback": "",
                   "outcome": "Maria from Dr. Patel's office wants a call back about Thursday's appointment."})
    told = []

    async def deliver(kind, text, **extra):
        told.append(text)

    async def go():
        mind, _out = _mind(m, call, brain)
        await mind.heard("Hi, this is Maria from Dr. Patel's office.")
        before = list(mind.history)
        move = await calls.left_early(m, call, mind, "Please call us back about Thursday", deliver)
        assert mind.history == before                     # the write-up isn't part of the call's story
        return move
    move = asyncio.run(go())
    asked = brain.seen[1][-1]["content"]
    assert "[They said] Please call us back about Thursday" in asked and "The caller has hung up" in asked
    assert move["action"] == "end" and move["outcome"].endswith("(They hung up before I'd finished.)")
    assert len(told) == 1 and told[0].startswith(
        "📞 Missed call from Maria (+12015550999). Maria from Dr. Patel's office wants a call back about Thursday's "
        "appointment. (They hung up before I'd finished.)")
    assert '"Call Maria back" is in your tasks' in told[0]  # filed like any other call Buddy answered
    got = calls.get(m, call["id"])
    assert got["status"] == "done" and got["who"] == "Maria" and "Dr. Patel" in got["outcome"]


def test_a_caller_who_said_nothing_is_reported_as_before(tmp_path, env):
    m = Memory(tmp_path / "b.db")
    m.remember("Mom's mobile is 201-555-0777")
    stranger, mom = _answered(m, "12015550999", "e-2"), _answered(m, "12015550777", "e-3")
    brain, told = Moves(), []

    async def deliver(kind, text, **extra):
        told.append(text)

    async def go():
        for call in (stranger, mom):
            mind, _out = _mind(m, call, brain)
            mind.heard_any, mind.their_words = True, 0    # a "Hello?" and nothing more
            assert await calls.left_early(m, call, mind, "hello", deliver) is None
    asyncio.run(go())
    assert brain.seen == [] and len(told) == 1 and "Missed call from Mom" in told[0]
    assert "without leaving a message" in told[0]
    assert calls.get(m, stranger["id"])["outcome"] == calls.NO_MESSAGE


def test_a_scam_that_hangs_up_is_only_counted_and_a_failed_write_up_still_says_so(tmp_path, env):
    m = Memory(tmp_path / "b.db")
    scam, real = _answered(m, "12015550666", "e-4"), _answered(m, "12015550555", "e-5")
    told = []

    async def deliver(kind, text, **extra):
        told.append(text)

    async def down(memory, call, history, env=None):
        raise RuntimeError("Claude can't be reached")

    async def go():
        mind, _out = _mind(m, scam, Moves({"say": "", "action": "end", "priority": "scam", "outcome": "IRS threat"}))
        mind.their_words = 9
        await calls.left_early(m, scam, mind, "", deliver)
        mind, _out = _mind(m, real, down)
        mind.their_words = 9
        return await calls.left_early(m, real, mind, "", deliver)
    move = asyncio.run(go())
    assert calls.scams_today(m) == 1
    assert len(told) == 1 and "couldn't write up what they'd said" in told[0] and "+12015550555" in told[0]
    assert move["priority"] == "normal"


def test_plivos_hang_up_report_leaves_a_streamed_call_to_its_stream(tmp_path, env, monkeypatch):
    m = Memory(tmp_path / "b.db")
    m.remember("Mom's mobile is 201-555-0777")
    monkeypatch.setattr(calls, "_STREAMED", {})
    mom = _answered(m, "12015550777", "e-6")
    calls.streamed(mom["id"])                             # its audio reached Buddy: the stream knows what was said
    assert calls.screen_hung_up(m, {"CallUUID": "e-6", "BillDuration": "20"}) == ""
    assert calls.get(m, mom["id"])["minutes"] == 0.3      # the minutes are still counted


def test_a_silent_unknown_number_isnt_worth_a_message(tmp_path, env):
    m = Memory(tmp_path / "b.db")
    m.remember("Mom's mobile is 201-555-0777")
    quiet = {"action": "end", "priority": "low", "silent": True, "outcome": "They said nothing after I answered."}
    assert calls.screen_message(_answered(m, "12015550999", "e-7"), quiet) == ""
    assert "They said nothing after I answered." in calls.screen_message(_answered(m, "12015550777", "e-8"), quiet)


def test_the_scripts_no_longer_force_a_stock_opening_line(tmp_path, env):
    m = Memory(tmp_path / "b.db")
    prompts = [calls.system_prompt(m, _answered(m, "12015550999", "e-9")),
               calls.system_prompt(m, calls.plan(m, "Dr", "2015550123", "question", "hours?")),
               calls.system_prompt(m, calls.plan(m, "Sam", "2015550199", "tell_me", "the plumber is coming at 3"))]
    for prompt in prompts:
        assert "four to eight words" not in prompt and "spoke over you" in prompt
        assert "first sentence of a reply short" in prompt


# --- whole calls over the stream ----------------------------------------------------------------------------------
def _stage(monkeypatch, script, per_char=0.0, says_when_done=True):
    """A fake hearing and voice for one whole call. `script(stt)` runs once the call's audio starts and says what
    the caller says; the voice "speaks" `per_char` seconds of audio for each character. `says_when_done=False`: a
    voice that never reports the end of its words, so the line only notices seconds later."""
    from pipecat.frames.frames import (InterimTranscriptionFrame, InterruptionFrame, StartFrame, TranscriptionFrame,
                                       TTSAudioRawFrame, TTSSpeakFrame, TTSStartedFrame, TTSStoppedFrame)
    from pipecat.processors.frame_processor import FrameProcessor
    from pipecat.services.deepgram import stt as dg
    from pipecat.services.deepgram.flux import stt as dgf
    from pipecat.services.elevenlabs import tts as el
    from pipecat.transcriptions.language import Language

    from buddy import server

    out = {"spoken": [], "at": [], "cuts": [], "told": [], "hung": [], "settings": []}

    class StandIn:
        def __init__(self, **kw):
            self.kw = kw

    class Hearing(FrameProcessor):
        Settings = StandIn

        def __init__(self, **kw):
            super().__init__()
            out["settings"].append(kw["settings"].kw)
            for name in ("on_connection_error", "on_eager_end_of_turn", "on_turn_resumed"):
                self._register_event_handler(name)

        async def say(self, text):
            await self.push_frame(TranscriptionFrame(text, "caller", "", Language.EN))

        async def partly(self, text):
            await self.push_frame(InterimTranscriptionFrame(text, "caller", "", Language.EN))

        async def event(self, name, *args):
            await self._call_event_handler(name, *args)

        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            await self.push_frame(frame, direction)
            if isinstance(frame, StartFrame):
                self.create_task(script(self))

    class Voice(FrameProcessor):
        Settings = StandIn

        def __init__(self, **kw):
            super().__init__()

        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if isinstance(frame, InterruptionFrame):
                out["cuts"].append(len(out["spoken"]))
            if isinstance(frame, TTSSpeakFrame):
                out["spoken"].append(frame.text)
                out["at"].append(time.monotonic())
                samples = max(2400, int(len(frame.text) * per_char * 8000))
                if says_when_done:  # as the real voice does: the line knows when its words are over
                    await self.push_frame(TTSStartedFrame())
                await self.push_frame(TTSAudioRawFrame(audio=b"\0\0" * samples, sample_rate=8000, num_channels=1))
                if says_when_done:
                    await self.push_frame(TTSStoppedFrame())
                return
            await self.push_frame(frame, direction)

    async def deliver(kind, text, **extra):
        out["told"].append(text)

    async def no_warm(memory, call, env=None):
        return 0.0
    monkeypatch.setattr(dg, "DeepgramSTTService", Hearing)
    monkeypatch.setattr(dgf, "DeepgramFluxSTTService", Hearing)
    monkeypatch.setattr(el, "ElevenLabsTTSService", Voice)
    monkeypatch.setattr(calls, "voice_model", lambda memory, env=None, fetch=None: calls.TTS_MODEL)
    monkeypatch.setattr(calls, "hangup", lambda mem, uuid, env=None, fetch=None: out["hung"].append(uuid))
    monkeypatch.setattr(calls, "warm", no_warm)
    if per_char:
        monkeypatch.setattr(calls, "SPEAK_RATE", 1 / per_char)  # the code's guess matches how fast this voice speaks
    monkeypatch.setattr(calls, "_STREAMED", {})
    monkeypatch.setattr(server, "deliver", deliver)
    return server, out


async def _greeted(out, per_char=0.0):
    """Until Buddy's greeting has been said in full (a caller who speaks during it is talking over Buddy)."""
    while not out["spoken"]:
        await asyncio.sleep(0.05)
    await asyncio.sleep(max(0.3, len(out["spoken"][0]) * per_char) + 1.2)


def _ring(server, call, uuid, hang_up_after=None):
    """The caller's side of the line: audio in, Buddy's audio out, until Buddy ends the call (or, with
    `hang_up_after` seconds, the caller hangs up that long after Buddy's first words)."""
    from fastapi.testclient import TestClient
    with TestClient(server.app) as client:
        with client.websocket_connect(f"/calls/stream/{call['id']}/{call['token']}") as ws:
            ws.send_text(json.dumps({"event": "start", "start": {"streamId": "st", "callId": uuid}}))
            silence = base64.b64encode(b"\xff" * 160).decode()
            for _ in range(5):
                ws.send_text(json.dumps({"event": "media", "media": {"payload": silence}}))
            try:
                while True:
                    msg = json.loads(ws.receive_text())
                    if msg.get("event") == "playAudio":
                        if hang_up_after is not None:
                            time.sleep(hang_up_after)
                            ws.close()
                            break
                        ws.send_text(json.dumps({"event": "media", "media": {"payload": silence}}))
            except Exception:
                pass  # Buddy ended the call: the stream closes
            assert stream_over(server, call["id"])


def test_a_caller_who_hangs_up_mid_message_isnt_lost(monkeypatch, env):
    pytest.importorskip("pipecat")
    asked = []

    async def script(stt):
        await asyncio.sleep(1.0)
        await stt.say("Hi, it's Maria from Dr. Patel's office, please call us back about Thursday.")  # over the greeting

    async def think(memory, call, history, env=None, say_now=None):
        asked.append(history[-1]["content"])
        if "The caller has hung up" not in asked[-1]:
            await asyncio.sleep(30)  # Claude is still writing when the line drops
        return calls.parse(json.dumps({"say": "", "action": "end", "priority": "normal", "caller": "Maria",
                                       "outcome": "Maria from Dr. Patel's office wants a call back about Thursday; "
                                                  "she hung up before finishing."}))
    server, out = _stage(monkeypatch, script)
    monkeypatch.setattr(calls, "think", think)
    call = _answered(server.memory, "12015550999", "live-1")
    _ring(server, call, "live-1", hang_up_after=1.6)
    assert len(asked) == 2 and "Maria from Dr. Patel's office" in asked[1] and "The caller has hung up" in asked[1]
    assert len(out["told"]) == 1 and out["told"][0].startswith(
        "📞 Missed call from Maria (+12015550999). Maria from Dr. Patel's office wants a call back about Thursday; "
        "she hung up before finishing.")
    got = calls.get(server.memory, call["id"])
    assert got["status"] == "done" and got["who"] == "Maria" and out["hung"] == []
    assert calls.screen_hung_up(server.memory, {"CallUUID": "live-1", "BillDuration": "9"}) == ""  # told once


def test_a_silent_line_is_asked_once_then_ended(monkeypatch, env):
    pytest.importorskip("pipecat")

    async def script(stt):
        return None  # nobody says a word

    async def think(memory, call, history, env=None, say_now=None):
        raise AssertionError("nothing was said: nothing for Claude to answer")
    server, out = _stage(monkeypatch, script)
    monkeypatch.setattr(calls, "think", think)
    monkeypatch.setattr(calls, "STILL_THERE_S", 0.5)
    monkeypatch.setattr(calls, "GIVE_UP_S", 0.5)
    call = _answered(server.memory, "12015550222", "live-2")
    _ring(server, call, "live-2")
    assert out["spoken"][1:] == ["Hello? Are you still there?",
                                 "I can't hear anything, so I'll let Sam know you called. Bye for now."]
    assert out["hung"] == ["live-2"] and out["told"] == []  # an unknown number that said nothing: no message
    got = calls.get(server.memory, call["id"])
    assert got["status"] == "done" and got["outcome"] == "They said nothing after I answered."


def test_talking_over_buddy_stops_it_and_a_nod_doesnt(monkeypatch, env):
    pytest.importorskip("pipecat")
    long_answer = ("Sam's in a meeting until three this afternoon, and after that there's a call with the school, "
                   "so the best I can do is take a message and make sure it gets passed on today, or find a time "
                   "tomorrow morning when a call back would suit you.")  # about five seconds of speech
    moves = Moves({"say": long_answer, "action": "continue"},
                  {"say": "Got it, the invoice. Bye for now!", "action": "end", "priority": "normal",
                   "caller": "Maria", "outcome": "Maria called about the invoice."})

    async def script(stt):
        await _greeted(out, 0.02)
        await stt.say("Hi, is Sam there? It's Maria.")
        while len(out["spoken"]) < 2:                       # Buddy has started on its answer
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.6)
        await stt.say("Mm-hmm.")                            # listening: Buddy carries on (seconds of it still to say)
        await asyncio.sleep(0.5)
        await stt.partly("Wait, actually")                  # talking over it: Buddy stops
        await asyncio.sleep(0.3)
        await stt.say("Wait, actually it's about the invoice.")
    server, out = _stage(monkeypatch, lambda stt: script(stt), per_char=0.02)
    monkeypatch.setattr(calls, "think", moves)
    monkeypatch.setattr(calls, "CLOSE_WAIT_S", 0.2)
    call = _answered(server.memory, "12015550333", "live-3")
    _ring(server, call, "live-3")
    assert out["spoken"][1:] == [long_answer, "Got it, the invoice. Bye for now!"]
    assert out["cuts"] == [2]                               # once, while the long answer was being said
    assert len(moves.seen) == 2                             # the "mm-hmm" got no answer of its own
    last = moves.seen[1][-1]["content"]
    assert last.startswith("[They said] Wait, actually it's about the invoice.\n[Note for you: they spoke over you")
    assert out["hung"] == ["live-3"] and any("Maria called about the invoice." in t for t in out["told"])


def test_an_early_guess_is_answered_once_flux_is_sure_and_dropped_if_they_go_on(monkeypatch, env):
    pytest.importorskip("pipecat")
    monkeypatch.setenv("BUDDY_CALL_EAGER", "1")
    moves = Moves({"say": "We open at nine.", "action": "continue"},       # for the guess that was taken back
                  {"say": "Yes, at ten on Saturdays.", "action": "continue"},
                  {"say": "You're welcome. Bye!", "action": "end", "priority": "low", "outcome": "Asked the hours."})

    async def script(stt):
        await _greeted(out)
        await stt.event("on_eager_end_of_turn", "What time do you open")
        await asyncio.sleep(0.2)
        await stt.event("on_turn_resumed")                  # they went on
        await asyncio.sleep(0.2)
        await stt.event("on_eager_end_of_turn", "What time do you open on Saturdays")
        await asyncio.sleep(0.2)
        await stt.say("What time do you open on Saturdays")  # Flux is sure
        await asyncio.sleep(1.2)
        await stt.say("Great, thanks, bye")
    server, out = _stage(monkeypatch, lambda stt: script(stt))
    monkeypatch.setattr(calls, "think", moves)
    monkeypatch.setattr(calls, "CLOSE_WAIT_S", 0.2)
    call = _answered(server.memory, "12015550444", "live-4")
    _ring(server, call, "live-4")
    assert out["settings"][0]["eager_eot_threshold"] == 0.5
    assert out["spoken"][1:] == ["Yes, at ten on Saturdays.", "You're welcome. Bye!"]  # never "We open at nine."
    assert [h["content"] for h in moves.seen[1] if h["role"] == "user"][-1] == \
        "[They said] What time do you open on Saturdays"
    assert len(moves.seen) == 3 and out["hung"] == ["live-4"]


def test_a_quick_yes_isnt_kept_waiting_when_the_line_is_slow_to_notice_buddy_stopped(monkeypatch, env):
    """The line can take seconds to report that Buddy has stopped speaking. A "yes" said after Buddy's question is
    answered at once all the same: by their length, Buddy's words were over."""
    pytest.importorskip("pipecat")
    moves = Moves({"say": "Shall I take a message?", "action": "continue"},
                  {"say": "Go ahead, I'm listening.", "action": "continue"},
                  {"say": "Got it. Bye for now!", "action": "end", "priority": "normal", "outcome": "Call Maria back."})
    mark = {}

    async def script(stt):
        await _greeted(out, 0.02)
        await asyncio.sleep(2.0)                            # the line has noticed the greeting is over
        await stt.say("Is Sam around today?")
        await asyncio.sleep(2.3)                            # Buddy's short question is long over...
        mark["yes"] = time.monotonic()                      # ...but the line still thinks Buddy is speaking
        await stt.say("Yes.")
        await asyncio.sleep(2.5)
        await stt.say("Tell Sam that Maria called, thanks, bye.")
    server, out = _stage(monkeypatch, lambda stt: script(stt), per_char=0.02, says_when_done=False)
    monkeypatch.setattr(calls, "think", moves)
    monkeypatch.setattr(calls, "CLOSE_WAIT_S", 0.2)
    call = _answered(server.memory, "12015550888", "live-5")
    _ring(server, call, "live-5")
    assert out["spoken"][1:] == ["Shall I take a message?", "Go ahead, I'm listening.", "Got it. Bye for now!"]
    assert out["at"][2] - mark["yes"] < 1.0 and out["cuts"] == []


def test_a_yes_kept_for_after_buddys_sentence_joins_what_they_say_when_they_cut_in(monkeypatch, env):
    """Near the end of Buddy's sentence a "yeah" is kept, to be answered once Buddy has finished. If they then talk
    over Buddy, it isn't answered on its own in the gap: it goes with what they are saying."""
    pytest.importorskip("pipecat")
    answer = "Sam's in a meeting until three, shall I take a message?"   # about a second of speech
    moves = Moves({"say": answer, "action": "continue"},
                  {"say": "Got it, the invoice. Bye for now!", "action": "end", "priority": "normal",
                   "caller": "Maria", "outcome": "Maria called about the invoice."})

    async def script(stt):
        await _greeted(out, 0.02)
        await stt.say("Hi, is Sam there? It's Maria.")
        while len(out["spoken"]) < 2:
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.3)
        await stt.say("Yeah.")                              # under Buddy's last words: kept
        await asyncio.sleep(0.2)
        await stt.partly("Wait, actually")                  # and now they're talking over it
        await asyncio.sleep(1.2)                            # long enough for a kept word to be answered alone
        await stt.say("Wait, actually it's about the invoice.")
    server, out = _stage(monkeypatch, lambda stt: script(stt), per_char=0.02)
    monkeypatch.setattr(calls, "think", moves)
    monkeypatch.setattr(calls, "CLOSE_WAIT_S", 0.2)
    call = _answered(server.memory, "12015550777", "live-6")
    _ring(server, call, "live-6")
    assert len(moves.seen) == 2 and out["spoken"][1:] == [answer, "Got it, the invoice. Bye for now!"]
    assert moves.seen[1][-1]["content"].startswith("[They said] Yeah. Wait, actually it's about the invoice.")
