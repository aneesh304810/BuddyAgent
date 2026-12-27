"""HTTP + WebSocket server. The phone connects to /ws and streams text both ways.

Protocol (JSON messages):
  phone -> server  {"type": "hello", "timezone": "America/Sao_Paulo"}  on connect
                   {"type": "user", "text": "..."}   something the user said
                   {"type": "interrupt"}              user started talking over Buddy
                   {"type": "ambient", "text": "...", "lang": "hi-IN"}
  phone -> server  {"type": "audio", "pcm": "<base64 16 kHz mono 16-bit>", "lang": "auto", "mode": "talk"}
  server -> phone  {"type": "heard", "text": "...", "lang": "es"}  (Whisper on the server)
  phone -> server  {"type": "rate", "turn": "a1b2c3", "up": true}  thumbs on a reply (null clears)
  phone -> server  {"type": "location", "lat": -12.12, "lng": -77.03, "accuracy": 50}  (when shared)
  server -> phone  {"type": "vocabulary", "words": [...]}  names and words to recognise (after hello)
  server -> phone  {"type": "thinking"}  the question arrived and Buddy is working on it
  server -> phone  {"type": "approval", "question": "..."}  Buddy is waiting for a yes:
                   show Approve / Decline; they send a user message "Yes, go ahead." / "No."
                                                      listen-in mode: speech around the user
                   {"type": "ambient_stop"}           listen-in mode switched off
                   {"type": "notification", "device", "app", "app_name", "title", "text",
                    "posted_at", "key"}               a notification on that phone
                   {"type": "phone_calendar", "device", "events": [{id, title, start,
                    end, calendar, location, all_day, busy_only}]}  the phone's next week
  server -> phone  {"type": "say", "text": "...", "filler": true?, "display": "..."?}  one sentence to speak
                                                      (display: what to show instead, e.g. English)
                                                      (filler: "hang on, checking" while tools run)
                   {"type": "cards", "turn": "a1b2c3", "cards": [...]}  results to show under the reply
                   {"type": "done", "turn": "a1b2c3", "how": "Answered by Claude · used calendar"} reply
                     finished (turn: for a thumbs rating; how: one line on how it was answered)
                   {"type": "nudge", "kind": "...", "text": "...", "job_id": 3, "id": "ab12", "category":
                    "Investing", "level": "alert" | "notify" | "quiet"}   (level: pop up and speak / silent
                                                      notification / chat only; id: for a thumbs rating, sent
                                                      back as {"type": "rate_nudge", "id": "ab12", "up": true})
                                                      Buddy speaking up (job_id: a finished
                                                      background job; see GET /api/jobs/{id})
                   {"type": "whisper", "kind": "...", "text": "..."}
                                                      listen-in: translation / about_you / correction
                   {"type": "open", "links": [{"app": "uber://...", "url": "https://...", "label": "..."}],
                    "compare": "id"}                  open Uber / Lyft with a trip filled in (the
                                                      first now, the next when Buddy is back in front);
                                                      with compare, the ride reader reads both prices
                   {"type": "form", "action": "read|scroll|fill", "id": "...", "fills": [...]}
                                                      the form helper: read / fill the browser form; the
                                                      phone answers {"type": "form_screen" | "form_result"}
                   {"type": "error", "text": "..."}
"""

import asyncio
import base64
import contextlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import anthropic
from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import health as healthcheck
from . import guard
from . import advisor, codejob, diagnostics, finance, plaid, travel, insights, thinking, makers, proactive, research, tutor, usage, vocabulary, voiceprint
from .agent import FILLERS, Conversation
from .agents import AgentRegistry, load_specs
from .ambient import AmbientListener, is_think_cue
from .config import settings
from .jobs import JobRunner
from .memory import Memory
from .connectors import ConnectorHub
from .connectors.phone import NotificationsConnector, PhoneCalendarConnector, should_announce
from .money import Money
from .rides import RideFollower, take_screen
from .privacy import SecretFilter, mask
from .bankfeed import BankFeed
from .builder import AgentBuilder
from .deals import PriceWatcher
from .finops import FinOps
from . import budgets, glasslink, liveears, modules, pausehabit
from . import lifelog
from .lifelog import LifeLog
from .library import Library, report as library_report
from .brain import Brain
from .location import Location
from . import addressee
from . import whisper as speech_to_text  # not `whisper`: that's Listen-in's whisper below
from .mailbrain import MailManager
from .thrift import Thrift
from .tools import ToolError, set_user_tz

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
for _handler in logging.getLogger().handlers:  # keys never reach the journal
    _handler.addFilter(SecretFilter())
# HTTP libraries log every request's full address at INFO, and some addresses carry secrets
# (an MCP link, a bank-feed link): only their warnings and errors are worth keeping.
for _name in ("httpx", "httpcore", "urllib3", "mcp.client.streamable_http", "mcp.client.sse"):
    logging.getLogger(_name).setLevel(logging.WARNING)

# Live trace of every message between the phone and Buddy, for troubleshooting
# (deploy/trace.sh). Off by default: conversations don't go to the system log.
trace_log = logging.getLogger("buddy.trace")
tracing = {"on": os.getenv("BUDDY_TRACE", "") == "1"}


def trace(direction: str, msg: dict) -> None:
    if not tracing["on"]:
        return
    kind = msg.get("type", "?")
    extra = msg.get("via") or msg.get("kind") or msg.get("lang") or ""
    text = msg.get("text") or msg.get("question") or ""
    if kind == "live" and msg.get("op") == "audio":
        return  # ten a second while you speak: the start and the end of a turn say enough
    if kind in ("audio", "live"):
        extra = msg.get("op") or extra
        text = f"{len(msg.get('pcm', '')) * 3 // 4 / 32000:.1f} s of audio"
    elif kind == "location":
        text = "location update"
    trace_log.info("%s %-12s %-8s %s", direction, kind, extra, mask(str(text))[:160])
log = logging.getLogger("buddy")
# "Talk mode" / "Listen-in mode" / "go to sleep" / "wake up": switched at once, no trip to Claude.
MODE_WORDS = re.compile(
    r"^(?:(?:hey|hi|ok|okay)[\s,]+)?(?:(?:buddy|bro|aliya|machaa)[\s,]+)?(?:please[\s,]+)?"
    r"(?:(?:switch|go|change|move|back)\s+(?:back\s+)?(?:to|into)\s+)?(?:the\s+)?"
    r"(?P<mode>talk|talking|listen[\s-]?in|listening|room|sleep)(?:\s+mode)?"
    r"(?:[\s,]+(?:please|buddy|bro))?[.!]*$", re.I)
WAKE_UP = re.compile(r"^(?:(?:hey|ok|okay)[\s,]+)?(?:buddy|bro|aliya|machaa)?[\s,]*(?:wake up|let'?s talk)"
                     r"(?:[\s,]+(?:buddy|bro))?[.!]*$", re.I)
GO_TO_SLEEP = re.compile(r"^(?:(?:hey|ok|okay)[\s,]+)?(?:buddy|bro|aliya|machaa)?[\s,]*(?:go to sleep|you can sleep"
                         r"(?: now)?|sleep now)\b.*$", re.I)


def speech_quality(memory, ns: str, confidence: float | None, kept: bool, unsure: bool) -> None:
    """Per clip, for Insights' noise-suppressor comparison: confidence, and whether it was used."""
    key = f"speechq:{ns}"
    usage.count(memory, f"{key}:clips")
    if confidence is not None:
        usage.count(memory, f"{key}:scored")
        usage.count(memory, f"{key}:conf_milli", int(round(confidence * 1000)))
    if not kept:
        usage.count(memory, f"{key}:dropped")
    elif unsure:
        usage.count(memory, f"{key}:unsure")


def unfinished(text: str) -> bool:
    """Does Whisper's text look cut off mid-sentence? '...', no closing punctuation, a trailing comma,
    or a last word that can't end a sentence. (Only for Whisper's text: the phone's has no punctuation.)"""
    t = text.strip()
    return bool(UNFINISHED.search(t) or DANGLING.search(t) or not FINISHED.search(t) or t.endswith(","))


def mode_command(text: str) -> str | None:
    """'talk' or 'listen' for a spoken mode switch, else None."""
    t = text.strip()
    if WAKE_UP.match(t):
        return "talk"
    if GO_TO_SLEEP.match(t):
        return "listen"
    m = MODE_WORDS.match(t)
    if not m:
        return None
    return "talk" if m.group("mode").lower().startswith("talk") else "listen"


# Whisper ends a sentence cut off by a pause with "..."; wait this long for the rest before answering.
UNFINISHED = re.compile(r"(\.\.\.|…)\s*$")
# ...or a sentence ending on a word that can't end one ("how Buddy is doing its", "the last resort, but.")
DANGLING = re.compile(r"\b(?:its|the|a|an|to|and|but|or|of|with|my|your|our|their|if|because|than|from)[\s,.]*$",
                      re.I)
FRAGMENT_WAIT_SECONDS = float(os.getenv("BUDDY_FRAGMENT_WAIT", "3"))
FINISHED = re.compile(r"[.?!।؟。]['\")\]]*\s*$")  # Whisper punctuates a complete sentence

memory = Memory(settings.db_path)
from . import privacygate as _privacygate  # noqa: E402  the Privacy Gateway keeps its record in this database
_privacygate.attach(memory)
from .persona import use_memory as _use_memory  # noqa: E402
_use_memory(memory)  # briefings and nudges follow the instructions the user gave too
registry = AgentRegistry(memory, load_specs(settings.agents_file))
if memory.get("timezone"):
    set_user_tz(memory.get("timezone"))  # last zone the phone reported
# Live connections, each with its own conversation.
connections: dict[WebSocket, Conversation] = {}


_recent_nudges: dict[tuple[str, str], float] = {}
REPEAT_HOURS = 12


# The conversation outlives one connection: phones reconnect all the time (network changes, the app in the
# background), and a fresh, empty conversation each time lost what was just said, and the reports Buddy sent.
CONVERSATION_KEEP_HOURS = 12
_last_conversation: dict = {"messages": [], "at": 0.0}


def _tail(messages: list, n: int = 60) -> list:
    """The last messages, starting at a plain user message (never mid tool call, which Claude would refuse)."""
    out = list(messages[-n:])
    while out and not (out[0].get("role") == "user" and not any(
            (b.get("type") if isinstance(b, dict) else getattr(b, "type", None)) == "tool_result"
            for b in (out[0]["content"] if isinstance(out[0]["content"], list) else []))):
        out.pop(0)
    return out


def _keep_conversation(convo) -> None:
    with contextlib.suppress(Exception):
        convo.log_new_messages()
    with contextlib.suppress(Exception):
        convo._repair_history()
        _last_conversation["messages"] = _tail(convo.messages, 20)
        _last_conversation["at"] = time.monotonic()


def _resume_conversation(convo) -> None:
    """A new connection carries on the conversation: from a connection still open (the phone often reconnects before
    the old socket is noticed as gone), else from the one that closed within the last 12 hours, else (Buddy
    restarted) from the saved chat log: its latest lines as text."""
    from . import convolog
    live = [c for c in connections.values() if getattr(c, "messages", None)]
    if live:
        messages = live[-1].messages
    elif _last_conversation["messages"] and \
            time.monotonic() - _last_conversation["at"] < CONVERSATION_KEEP_HOURS * 3600:
        messages = _last_conversation["messages"]
    else:
        messages = []
        with contextlib.suppress(Exception):
            messages = convolog.recent(memory, CONVERSATION_KEEP_HOURS, 20)
    if not messages:
        return
    convo.messages = _tail(messages, 20)
    with contextlib.suppress(Exception):  # already in the chat log: not again
        known = {(m.get("role", ""), convolog.text_of(m)) for m in convo.messages}
        convo._repair_history()
        convo._logged = known | {(m.get("role", ""), convolog.text_of(m)) for m in convo.messages}


async def deliver(kind: str, text: str, **extra) -> bool:
    if not connections:
        return False
    # A safety net: the same background message is never sent twice within 12 hours, whatever repeats it.
    now = time.monotonic()
    key = (kind, " ".join(text.split()))
    if kind not in ("ride", "notification") and now - _recent_nudges.get(key, -1e9) < REPEAT_HOURS * 3600:
        log.info("not repeating a %s message sent in the last %d hours", kind, REPEAT_HOURS)
        return True  # it was told: callers mark it done
    _recent_nudges[key] = now
    for old in [k for k, t in _recent_nudges.items() if now - t > REPEAT_HOURS * 3600]:
        del _recent_nudges[old]
    spoken, sep, shown = text.partition("||")  # "spoken || shown": short when read aloud, structured on screen
    display = shown.strip() if sep and spoken.strip() and shown.strip() else ""
    text = spoken.strip() if display else text.replace("||", " ").strip()
    # How loud this one is (attention.py): learned from the owner's thumbs per kind of message. A kind they've
    # shown they don't want is kept for the Alerts page and not sent.
    topic = extra.pop("topic", "")
    try:
        from . import attention  # noqa: PLC0415
        plan = attention.plan(memory, kind, text, display, topic)
    except Exception:
        log.exception("attention: planning a %s message failed", kind)
        plan = {"id": "", "category": "", "level": "alert"}
    if plan["level"] == "muted":
        log.info("a %s message kept for the Alerts page only (muted by the owner's thumbs)", plan.get("topic", kind))
        return True
    for ws, convo in list(connections.items()):
        with contextlib.suppress(Exception):
            trace("→", {"type": "nudge", "kind": kind, "text": text})
            message = {"type": "nudge", "kind": kind, "text": text, "id": plan["id"],
                       "category": plan["category"], "level": plan["level"], **extra}
            if display:
                message["display"] = display
            if extra.get("cards"):
                message["cards"] = _absolute(extra["cards"], ws)  # full links for this phone
            await ws.send_json(message)
            convo.note_proactive(text, kind)
            convo.log_new_messages()  # saved now: it survives a restart
    return True


async def _auto_reply(msg: dict, phone_request) -> None:
    """An incoming chat message that one of the user's auto-reply rules covers: send their away-message, tell them."""
    from .maps import Maps
    from .messaging import Messages
    try:
        msgs = Messages(memory)
        text = msgs.auto_reply_for(msg, await asyncio.to_thread(Maps(memory).situation))
        if not text:
            return
        chat = str(msg.get("title") or "")
        msgs.log_auto(chat, text)  # before sending: a second message can't trigger a second reply
        got = await phone_request({"type": "reply", "app": msg.get("app"), "chat": chat, "text": text})
        if got.get("ok"):
            await deliver("notification", f"Auto-replied to {chat}: \"{text}\"")
        else:
            log.info("auto-reply to %s not sent: %s", chat, got.get("error"))
    except Exception:
        log.exception("auto-reply failed")


def _ride_fare(app: str, fare: float, currency: str) -> None:
    """A finished ride's fare goes into spending, unless the email receipt already put it there."""
    money = Money(memory)
    if hub.is_enabled("email"):
        return  # the receipt email is read for money anyway: don't count the ride twice
    money.add_transaction(fare, currency, app, "transport", source=f"ride:{app}:{int(time.time() // 600)}")


async def job_finished(job: dict) -> bool:
    """Tell the user a background job is done (or why it failed)."""
    if job.get("status") == "done" and (job.get("report") or "").strip() and job.get("kind") not in ("code",):
        with contextlib.suppress(Exception):  # the brain grows: every finished report is knowledge Buddy can find
            from .brain import Brain  # noqa: PLC0415
            short = job.get("kind") in ("market_scan", "trends")  # prices and news go stale
            Brain(memory).add_note("research" if job.get("kind") == "research" else "report",
                                   job.get("title") or job.get("kind") or "Report", job["report"],
                                   f"{job.get('kind', 'job')} {job.get('id', '')}".strip(), 30 if short else None)
    if job["kind"] == "build_agent" and job["status"] == "done":
        name = (job.get("params") or {}).get("name", "")

        async def switch_on() -> str:
            return await builder.activate(name)

        question = "Shall I switch it on?"
        thrift.ask_action(question, switch_on)
        return await deliver("job_done", f"{job.get('summary') or ''} {question}".strip(), job_id=job["id"])
    if job["kind"] == "tutor":
        if job["status"] != "done":
            return await deliver("job_done", job.get("error") or "The English review didn't finish.", job_id=job["id"])
        return await deliver("job_done", f"Your English review is ready. {job.get('summary') or ''}".strip(),
                             job_id=job["id"])
    if job["kind"] == "browse":
        if job["status"] != "done":
            return await deliver("job_done", f"The browser task didn't finish: {job.get('error') or 'unknown error'}",
                                 job_id=job["id"])
        found = [str(f).split(":", 1)[1] for f in (job.get("findings") or []) if str(f).startswith("output:")]
        shots = [c for c in (makers.card_for(memory, fid) for fid in found) if c]
        text = job.get("summary") or "Done."
        pending = browse.pending_of(job)
        sent = browse.sent_of(job)
        if sent and not pending:  # it went out: the record of what Buddy did for the owner, with the proof
            with contextlib.suppress(Exception):
                from . import donefor  # noqa: PLC0415
                donefor.record(memory, "form", job.get("title") or "Web form", text, f"job:{job['id']}",
                               url=sent.get("url", ""), file=found[-1] if found else "")
        if pending:
            async def send_form() -> str:  # one yes per task: the same task carries on to the end
                return browse.go_on(jobs, job, pending)
            question = browse.ask(pending)
            thrift.ask_action(question, send_form)
            text = f"{text} {question}"
        return await deliver("job_done", text, job_id=job["id"], cards=shots)
    if job["kind"] == "code":
        if job["status"] != "done":
            return await deliver("job_done", f"The task didn't finish: {job.get('error') or 'unknown error'}",
                                 job_id=job["id"])
        text = f"Done: {job['title']}. {job.get('summary') or ''}".strip()
        found = [str(f).split(":", 1)[1] for f in (job.get("findings") or []) if str(f).startswith("output:")]
        results = [c for c in (makers.card_for(memory, fid) for fid in found) if c]
        failed_free = next((str(f).split(":", 1)[1] for f in (job.get("findings") or [])
                            if str(f).startswith("free_failed:")), "")
        if failed_free:
            # The free model couldn't do it: say so plainly, suggest the paid model, and wait for a yes.
            from . import model_advisor  # noqa: PLC0415
            params = dict(job.get("params") or {})
            choice = "sonnet" if model_advisor.size(params.get("task", "")) == "large" else "haiku"
            name, cost = model_advisor.PAID[choice]

            async def retry() -> str:
                jobs.submit("code", job["title"], {**params, "engine": f"claude:{choice}", "fresh": True})
                return f"Started again on {name}. I'll tell you when it's done."
            question = (f"The free model couldn't do this well: {failed_free}. None of the free models is good "
                        f"enough for this one, so nothing was kept. I suggest {name}, {cost}. Shall I redo it?")
            thrift.ask_action(question, retry)
            return await deliver("job_done", question, job_id=job["id"])
        if (job.get("params") or {}).get("repo") and "changed:yes" in str(job.get("findings")):
            from . import selfdeploy  # noqa: PLC0415
            if selfdeploy.is_self(job):
                # A fix to Buddy itself: the owner reviews it first; nothing is pushed until they ask.
                selfdeploy.mark_ready(memory, job)
                after = ("When you're happy, say \"deploy the fix\": I'll ask once more, then push it, and the "
                         "server re-tests, merges and deploys it." if selfdeploy.enabled() else
                         "When you're happy, say \"push the fix\" and I'll put it on a buddy branch for you to merge.")
                text = (f"My fix is ready for your review: {job['title']}\n\n{selfdeploy.review_text(job)}\n\n"
                        f"The full change (diff) is in Reports. {after}")
                return await deliver("job_done", text, job_id=job["id"], cards=results)
            else:
                async def push_it() -> str:
                    return await codejob.push(job)
                question = "Shall I push the changes to a new buddy branch on GitHub?"
                thrift.ask_action(question, push_it)
            text = f"{text} {question}"
        return await deliver("job_done", text, job_id=job["id"], cards=results)
    if job["status"] == "done":
        text = f"Your research on {job['title']} is ready. {job.get('summary') or ''}".strip()
        params = job.get("params") or {}
        if job.get("confidence") == "low" and params.get("depth") == "quick":
            # Not good enough: offer the next step up, and wait for a yes.
            async def go_deeper() -> str:
                jobs.submit("research", job["title"], {**params, "depth": "deep"})
                return "Okay, I've started the deep report. I'll tell you when it's done."

            question = ("I'm not fully confident in it, though. Want me to dig deeper with a "
                        "deep report, for about 1 to 3 dollars?")
            thrift.ask_action(question, go_deeper)
            text = f"{text} {question}"
    else:
        text = f"The research on {job['title']} didn't finish: {job.get('error') or 'unknown error'}"
    return await deliver("job_done", text, job_id=job["id"])


thrift = Thrift(memory)
hub = ConnectorHub(memory)
finops = FinOps(memory)
budgets.attach(memory)  # the Claude cutoff, checked before every Claude call
if memory.get("budget:fresh_start_v1") != "1":  # the owner let November's spending go: budgets count from the deploy
    memory.set("budget:fresh_start_v1", "1")
    budgets.start_fresh(memory)


async def _budget_alerts() -> None:
    """Every minute: the budget alerts (50%, 80%, 100%, heading over), each once a month, code only."""
    while True:
        try:
            report = None
            with contextlib.suppress(Exception):
                report = await finops.report()  # also keeps the committed costs current for the switch
            question = budgets.pace_check(memory)  # holds background paid work when a forecast passes a budget
            if question and not await deliver("money", question):
                budgets.not_delivered(memory)
            from . import selfdeploy  # noqa: PLC0415
            told = selfdeploy.take_result() if connections else ""  # after a self-deploy (I restarted meanwhile)
            if told:
                await deliver("job_done", told)
            if connections:
                for text in budgets.alerts(memory, report):
                    await deliver("money", text)
                from . import costwatch  # noqa: PLC0415
                await costwatch.run_daily(memory, deliver)  # the morning cost analysis (code only)
            if connections:
                from . import claudefix  # noqa: PLC0415
                await claudefix.check(memory, deliver, time.time())  # Claude Code finished a fix: say so once
            day = time.strftime("%Y-%m-%d")
            if memory.get("convolog:pruned") != day:  # the searchable chat log keeps 30 days
                from . import convolog  # noqa: PLC0415
                convolog.prune(memory)
                memory.set("convolog:pruned", day)
        except Exception:
            log.exception("budget alerts failed")
        await asyncio.sleep(60)  # cheap: costs are cached 30 minutes, alerts are once each
mail = MailManager(memory, deliver)


async def _offer_label_rules(items: list[dict]) -> bool:
    """The weekly label suggestions, as one batch question (one yes creates them all)."""
    if not connections:
        return False  # nobody to ask now: try again later
    for item in items:
        async def add(item=item) -> str:
            mail.add_rule(item["rule"], "label", item["label"])
            return f"Label rule set: {item['rule']} → {item['label']}."
        thrift.ask_action(f"Shall I label emails from {item['sender']} as {item['label']}?", add,
                          group="weekly_labels", item=item["say"], plural="email label rules")
    question = thrift.question()
    if not await deliver("mail", f"Weekly inbox tidy-up: {question}"):
        return False
    for ws in list(connections):  # show Approve / Decline on the phone
        with contextlib.suppress(Exception):
            await ws.send_json({"type": "approval", "question": question})
    return True


mail.suggest = _offer_label_rules
watcher = PriceWatcher(memory, deliver)
bank = BankFeed(memory, deliver)
jobs = JobRunner(memory, job_finished)
jobs.register("research", research.run_research)
builder = AgentBuilder(memory, registry)
jobs.register("build_agent", builder.build)
jobs.register("code", codejob.run_code_task)
from . import browse  # noqa: E402
jobs.register("browse", browse.run_browse)
jobs.register("tutor", tutor.run_review)
for _spec in builder.active_specs():  # agents built or connected earlier
    registry.specs.setdefault(_spec.name, _spec)


async def _index_brain() -> None:
    """Keep the meaning-search vectors up to date (new facts and passages every few minutes), and
    run the brain's overnight pass once a night."""
    await asyncio.sleep(30)  # let Buddy start answering first
    while True:
        try:
            added = await asyncio.to_thread(Brain(memory).index_pending)
            if added:
                log.info("brain: indexed %s passages and facts", added)
            if thinking.night_due(memory):
                await thinking.nightly(memory)
        except Exception:
            log.exception("brain indexing failed; trying again later")
        await asyncio.sleep(180)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    from . import social as social_module

    social_module.METER = lambda provider, endpoint: travel.log_call(memory, provider, endpoint, True, 0.0, "search")
    await registry.start()
    # The loop that speaks up on its own. Off only in the tests (BUDDY_PROACTIVE_LOOP=0), where its messages would
    # land in the middle of unrelated test conversations; the tests of the loop start it themselves.
    task = asyncio.create_task(proactive.run(memory, deliver, connected=lambda: bool(connections))
                               if os.getenv("BUDDY_PROACTIVE_LOOP", "1") != "0" else asyncio.sleep(10 ** 9))
    job_loop = asyncio.create_task(jobs.run())
    sync_loop = asyncio.create_task(hub.run())
    def loop_of(module: str, start):  # a module that is off has no background loop (modules.py)
        return asyncio.create_task(start() if modules.is_on(module) else asyncio.sleep(10 ** 9))

    mail_loop = loop_of("email", mail.run)
    watch_loop = loop_of("shopping", watcher.run)
    bank_loop = loop_of("money", bank.run)
    plaid_loop = loop_of("money", lambda: plaid.Plaid(memory).run(deliver))
    health_loop = asyncio.create_task(healthcheck.run(memory, finops, deliver))
    from . import selfcheck  # noqa: PLC0415  Buddy reads its own log and server state every few hours
    from .connectors.phone import in_quiet_hours  # noqa: PLC0415
    selfcheck_loop = asyncio.create_task(selfcheck.run(memory, deliver, quiet=in_quiet_hours))
    tutor_loop = loop_of("learning", lambda: tutor.run(memory, jobs))
    brain_loop = asyncio.create_task(_index_brain())
    asyncio.create_task(_link_inbound_calls())
    budget_loop = asyncio.create_task(_budget_alerts())
    try:  # the copies of a repeating market scan (one report per day stays, the newest)
        from .finance import purge_reports
        from .jobs import SCHEMA as JOBS_SCHEMA
        memory.db.executescript(JOBS_SCHEMA)
        purge_reports(memory)
    except Exception:
        log.exception("report cleanup failed")
    if memory.get("merchants:cleaned") != "1":  # once: every stored transaction gets a clean merchant name
        from .merchants import Merchants

        async def _clean_merchants() -> None:
            try:
                Money(memory)  # adds the merchant_raw column on older databases
                changed = await asyncio.to_thread(Merchants(memory).reclean)
                memory.set("merchants:cleaned", "1")
                log.info("merchant names cleaned: %d transactions regrouped", changed)
            except Exception:
                log.exception("merchant cleaning failed")
        asyncio.create_task(_clean_merchants())
    if os.getenv("BUDDY_COMPANY_DOCS", "1") not in ("", "0"):
        from . import companydocs

        async def _company_docs() -> None:  # Buddy Labs' documents into the library, for questions
            try:
                await asyncio.to_thread(companydocs.sync, memory)
            except Exception:
                log.exception("company documents sync failed")
        asyncio.create_task(_company_docs())

    async def _file_prices() -> None:
        """File any backlog of prices and deals under their products once, here, so that no page waits on it."""
        try:
            from . import pricebook  # noqa: PLC0415
            for _ in range(50):
                if not await asyncio.to_thread(pricebook.identify, memory):
                    break
        except Exception:
            log.exception("filing the price book's backlog failed")
    asyncio.create_task(_file_prices())
    try:
        yield
    finally:
        task.cancel()
        await jobs.close()
        job_loop.cancel()
        sync_loop.cancel()
        mail_loop.cancel()
        watch_loop.cancel()
        bank_loop.cancel()
        plaid_loop.cancel()
        health_loop.cancel()
        selfcheck_loop.cancel()
        tutor_loop.cancel()
        brain_loop.cancel()
        budget_loop.cancel()
        await registry.close()


# No public API docs: the only callers are Buddy's own apps.
app = FastAPI(title="Buddy", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(Exception)
async def unexpected(request: Request, exc: Exception):
    """A page's request that fails says why, so the page can show more than "Error 500". Only for Buddy's own
    pages (/api/, which all need the owner's token); the full error is in the server log either way."""
    from fastapi.responses import JSONResponse

    from . import gateway  # noqa: PLC0415

    log.error("unhandled error on %s: %s", request.url.path, type(exc).__name__, exc_info=exc)
    if not request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "Internal Server Error"}, status_code=500)
    reason = gateway._redact(" ".join(f"{type(exc).__name__}: {exc}".split()))[:220]
    return JSONResponse({"detail": f"Buddy hit an error here: {reason}"}, status_code=500)


@app.middleware("http")
async def protect(request: Request, call_next):
    """Lockout, access log and security headers for every page and API call (guard.py)."""
    from fastapi.responses import JSONResponse

    path = request.url.path
    ip, user = guard.client(request.client.host if request.client else None, request.headers)
    started = time.monotonic()
    wait = guard.guard.locked(ip) if path != "/health" else 0
    if wait:
        response = JSONResponse({"detail": "Too many failed sign-ins from this address. Try again later."},
                                status_code=429, headers={"Retry-After": str(wait)})
    else:
        response = await call_next(request)
    if response.status_code == 401 and not wait:
        guard.guard.failed(ip, user, path)
    if guard.wants_log(path, response.status_code):
        guard.guard.record("http", ip, user, request.method, _HideTokens.TOKEN.sub(r"\1***", path), response.status_code,
                           int((time.monotonic() - started) * 1000))
    existing = {k.lower() for k in response.headers.keys()}
    for name, value in guard.security_headers(path, request.headers.get("host", ""), existing).items():
        response.headers[name] = value
    return response


class _HideTokens(logging.Filter):
    """The phone connects with ?token=...: keep it out of the server's logs."""

    TOKEN = re.compile(r"(token=|code=|state=|/calls/[a-z]+/\d+/)[^&/\s\"']+")  # calls: theirs in the path

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(self.TOKEN.sub(r"\1***", a) if isinstance(a, str) else a for a in record.args)
        if isinstance(record.msg, str):
            record.msg = self.TOKEN.sub(r"\1***", record.msg)
        return True


for _name in ("uvicorn.access", "uvicorn.error", "uvicorn"):
    logging.getLogger(_name).addFilter(_HideTokens())
    logging.getLogger(_name).addFilter(SecretFilter())  # uvicorn's own handlers skip the root filter


def _base_url(headers) -> str:
    host = headers.get("x-forwarded-host") or headers.get("host") or ""
    scheme = "http" if host.startswith(("127.", "localhost", "testserver")) else "https"
    return f"{scheme}://{host}" if host else ""


def _absolute(items: list[dict], ws: WebSocket) -> list[dict]:
    """Links to Buddy's own files (/api/files/...) as full addresses, so the phone can load them."""
    host = ws.headers.get("x-forwarded-host") or ws.headers.get("host") or ""
    scheme = "http" if host.startswith(("127.", "localhost")) else "https"
    out = []
    for card in items:
        card = dict(card)
        for key in ("url", "image"):
            if str(card.get(key, "")).startswith("/api/files/") and host:
                card[key] = f"{scheme}://{host}{card[key]}"
        out.append(card)
    return out


@app.get("/api/files/{file_id}")
def api_file(file_id: str, exp: str = "", sig: str = "", authorization: str | None = Header(default=None)):
    """A diagram, chart, image or document Buddy made. The chat's links carry a signature that
    expires in 30 days; the access token works too."""
    from fastapi.responses import FileResponse

    token = (authorization or "").removeprefix("Bearer ").strip()
    if not (makers.link_ok(file_id, exp, sig) or authorized(token or None)):
        raise HTTPException(status_code=401, detail="This link has expired or isn't valid.")
    if file_id.startswith("lib-"):  # a library document the owner opened (its link was made after their tap)
        from fastapi.responses import Response

        from . import library as lib_module
        if not makers.link_ok(file_id, exp, sig):
            raise HTTPException(status_code=401, detail="Open it from the app again.")
        try:
            data, row = lib_module.original(memory, file_id[4:])
        except ToolError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        kind = lib_module.IMAGES.get(row["ext"]) or {"pdf": "application/pdf", "txt": "text/plain"}.get(
            row["ext"], "application/octet-stream")
        return Response(data, media_type=kind, headers={
            "Content-Disposition": f'inline; filename="{row["name"]}"', "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff"})
    found = makers.find(memory, file_id)
    if not found:
        raise HTTPException(status_code=404, detail="That file is gone.")
    path, row = found
    return FileResponse(path, media_type=makers.MIME[row["ext"]], filename=f"{row['name']}.{row['ext']}",
                        content_disposition_type="inline" if row["ext"] in ("png", "jpg") else "attachment",
                        headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


@app.get("/health")
def health() -> dict:
    return {"ok": True, "whisper": speech_to_text.available(), "live": liveears.available()}


# How speech recognition mishears "Buddy" ("Budo, Buddy, why…"); only these count on their own.
NAME_SOUNDS = {"buddy", "buddie", "budo", "buddo", "buddi", "budy", "baddy", "baddie", "bodi", "bodhi", "buddha"}
GREETINGS = {"hey", "hi", "hello", "ok", "okay", "yo"}


def addressed_to_buddy(text: str) -> str | None:
    """If speech starts with the assistant's name (or how it's misheard, or "hey" and the name),
    return the rest as a command."""
    names = NAME_SOUNDS | {settings.assistant_name.lower(), f"hey{settings.assistant_name.lower()}"}
    words = text.split()
    clean = [w.lower().strip(",.!?:;") for w in words]
    skip = 0
    if clean and clean[0] in GREETINGS and len(clean) > 1 and (clean[1] in names or clean[1] in ("body", "birdie")):
        skip = 2
    elif clean and clean[0] in names:
        skip = 1
    if not skip:
        return None
    while skip < len(clean) and clean[skip] in names:  # "Budo, Buddy, why…"
        skip += 1
    rest = " ".join(words[skip:]).lstrip(",.!?: ")
    return rest or None


def brain_error(e: anthropic.APIError) -> str:
    """Say why Claude can't be reached, in words the user can act on."""
    text = str(e).lower()
    if isinstance(e, anthropic.AuthenticationError):
        return "I can't reach my brain: the Claude API key is missing or wrong. Check ANTHROPIC_API_KEY in the server settings file."
    if "credit balance" in text or "billing" in text:
        return "I can't reach my brain: the Claude account is out of credit. Add some in the Claude Console under Billing."
    if isinstance(e, anthropic.PermissionDeniedError):
        return "I can't reach my brain: this Claude API key isn't allowed to do that. Check the key's workspace in the Claude Console."
    if isinstance(e, anthropic.NotFoundError):
        return "I can't reach my brain: the model I'm set to use isn't available on this account."
    if isinstance(e, anthropic.RateLimitError):
        return "I'm being rate limited by Claude. Give me a minute."
    if isinstance(e, anthropic.APIConnectionError):
        return "I can't reach my brain: the server can't connect to Claude right now."
    if isinstance(e, anthropic.InternalServerError) or getattr(e, "status_code", 0) in (500, 529):
        return "Claude is overloaded or having trouble right now. Try again in a minute."
    code = getattr(e, "status_code", None)
    return f"I can't reach my brain right now (error {code}). The server log has the details." if code \
        else "I can't reach my brain right now."


def require_admin(authorization: str | None = Header(default=None)) -> None:
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not authorized(token or None):
        raise HTTPException(status_code=401, detail="bad token")


# --- admin: only you, with the token, over your private network ------------
@app.get("/admin/agents", dependencies=[Depends(require_admin)])
def admin_agents() -> list[dict]:
    return registry.status()


@app.post("/admin/agents/{name}/{action}", dependencies=[Depends(require_admin)])
def admin_agent_switch(name: str, action: str) -> dict:
    if action not in ("enable", "disable"):
        raise HTTPException(status_code=404)
    if name not in registry.specs:
        raise HTTPException(status_code=404, detail="no such agent")
    registry.set_enabled(name, action == "enable")
    note = " Restart Buddy to connect it." if action == "enable" and name not in registry.clients else ""
    return {"name": name, "enabled": action == "enable", "note": note.strip()}


@app.get("/admin/connectors", dependencies=[Depends(require_admin)])
def admin_connectors() -> list[dict]:
    return hub.status()


@app.get("/admin/modules", dependencies=[Depends(require_admin)])
def admin_modules(month: str = "", text: int = 0):
    """This server's modules and a month's statement. Read-only: the switch is the setting BUDDY_MODULES."""
    if text:
        return PlainTextResponse(modules.list_text() + "\n\n" + modules.statement_text(memory, month))
    return {"modules": modules.overview(), "statement": modules.statement(memory, month)}


@app.get("/admin/pricebook", dependencies=[Depends(require_admin)])
async def admin_pricebook(text: int = 0):
    """Can the price book be read (deploy/pricebook.sh check)? Changes nothing."""
    from . import pricebook  # noqa: PLC0415
    if text:
        return PlainTextResponse(await asyncio.to_thread(pricebook.check_text, memory))
    return await asyncio.to_thread(pricebook.check, memory)


@app.post("/admin/pricebook/rebuild", dependencies=[Depends(require_admin)])
async def admin_pricebook_rebuild() -> dict:
    """Write the price book into a new file, keeping the old one beside it (deploy/pricebook.sh rebuild)."""
    from . import pricebook  # noqa: PLC0415
    try:
        return {"ok": True, **await asyncio.to_thread(pricebook.rebuild, memory)}
    except Exception as e:
        return {"ok": False, "why": f"{type(e).__name__}: {' '.join(str(e).split())[:300]}"}


@app.get("/admin/glasses", dependencies=[Depends(require_admin)])
def admin_glasses() -> dict:
    """The glasses connected to this server right now."""
    return {"connected": glasslink.link.status(), "version": glasslink.VERSION}


@app.post("/admin/glasses/test", dependencies=[Depends(require_admin)])
async def admin_glasses_test() -> dict:
    """Show one line on the connected glasses and say what reached the wearer (the Glasses page's Test button)."""
    said = await glasslink.run_tool("glasses_show", {"title": "Buddy", "lines": ["Your glasses are connected to Buddy."]})
    try:
        return {"ok": True, **json.loads(said)}
    except ValueError:
        return {"ok": False, "why": said}


@app.post("/admin/connectors/{name}/{action}", dependencies=[Depends(require_admin)])
async def admin_connector_action(name: str, action: str) -> dict:
    if name not in hub.connectors or action not in ("enable", "disable", "sync"):
        raise HTTPException(status_code=404)
    if action == "sync":
        try:
            return {"name": name, "result": await hub.sync(name)}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
    hub.set_enabled(name, action == "enable")
    return {"name": name, "enabled": action == "enable"}


@app.get("/admin/audit", dependencies=[Depends(require_admin)])
def admin_audit(limit: int = 100) -> list[dict]:
    return registry.audit_log(min(limit, 1000))


@app.get("/admin/access-log", dependencies=[Depends(require_admin)])
def admin_access_log(limit: int = 200, failures: bool = False) -> dict:
    """Who called Buddy, from where, and the result (guard.py); failures=true: failed sign-ins and lockouts."""
    return {"stats": guard.guard.stats(30), "entries": guard.guard.recent(limit, only_failures=failures)}


# --- SOC 2 readiness: the assessment and its Word document (compliance.py) --------------------
@app.get("/api/compliance", dependencies=[Depends(require_admin)])
def api_compliance() -> dict:
    """The controls and their status right now, without saving a report."""
    from . import compliance

    ev = compliance.evidence(memory)
    items = compliance.controls(ev)
    return {"score": compliance.score(items), "summary": compliance.summary(items), "controls": items,
            "notice": compliance.NOTICE, "checked_at": ev["check_at"]}


@app.post("/api/compliance/report", dependencies=[Depends(require_admin)])
def api_compliance_report(request: Request) -> dict:
    """Make the report: saved in Reports, with a link to download the Word document."""
    from . import compliance

    base = _base_url(request.headers)
    if base.startswith("https://"):
        with contextlib.suppress(Exception):
            memory.set("server:base_url", base)
    try:
        out = compliance.generate(memory)
    except ToolError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return {**out, "download": base + out["url"] if base else out["url"]}


@app.get("/admin/usage", dependencies=[Depends(require_admin)])
def admin_usage() -> dict:
    return {
        "month_to_date_usd": round(usage.month_to_date(memory), 4),
        "monthly_budget_usd": settings.monthly_budget_usd,
        "allowances": thrift.status(),
        "by_month_and_model": usage.summary(memory),
    }


@app.post("/admin/trace", dependencies=[Depends(require_admin)])
def admin_trace(on: bool) -> dict:
    """Switch the live message trace on or off (deploy/trace.sh), without a restart."""
    tracing["on"] = on
    return {"tracing": on}


@app.post("/api/health/sync", dependencies=[Depends(require_admin)])
async def health_sync(body: dict) -> dict:
    """Daily totals from Health Connect on the phone (the owner's permission): kept on this server, 90 days."""
    from . import health_data  # noqa: PLC0415
    return {"ok": True, "days": await asyncio.to_thread(health_data.ingest, memory, body)}


# --- phone calls (calls.py): /calls/* is all Tailscale Funnel makes public -----------------------------------------
async def _link_inbound_calls() -> None:
    """At start: point Buddy's Plivo number at /calls/inbound, so calls forwarded from the owner's phone reach it."""
    from . import calls  # noqa: PLC0415
    if not calls.ready():  # calls are set up: load the call engine now, so the first "Hello?" isn't kept waiting
        await asyncio.to_thread(calls.prewarm)
    try:
        await asyncio.to_thread(calls.link_inbound, memory)
    except Exception as e:
        log.warning("couldn't link Buddy's number for incoming calls: %s", e)


async def _plivo_inbound(request: Request, key: str, what: str) -> dict:
    """A request about a call forwarded to Buddy's number: the address's key and Plivo's signature, or 403."""
    from . import calls  # noqa: PLC0415
    want = calls.inbound_key()
    form = {k: str(v) for k, v in (await request.form()).items()}
    if not want or not hmac.compare_digest(want, key or "") or not calls.signature_ok(
            calls.inbound_url(what), form, request.headers.get("x-plivo-signature-v3-nonce", ""),
            request.headers.get("x-plivo-signature-v3", "")):
        raise HTTPException(403, "no")
    return form


@app.post("/calls/inbound/0/{key}")
async def call_inbound(key: str, request: Request):
    """Someone called the owner, who didn't pick up; the carrier forwarded the call here. Buddy answers it."""
    from . import calls  # noqa: PLC0415
    form = await _plivo_inbound(request, key, "inbound")
    if calls.owner_calling(form):  # the owner phoning Buddy: their whole assistant, once it's sure it's them
        how, mine = await asyncio.to_thread(calls.owner_inbound, memory, form)
        if how == "talk":
            return _xml(calls.answer_xml(memory, mine, form))
        if how == "callback":
            async def ring_back() -> None:
                await asyncio.sleep(5)  # their line clears first
                try:
                    await asyncio.to_thread(calls.dial, memory, mine)
                except Exception as e:  # noqa: BLE001
                    log.warning("couldn't call the owner back: %s", e)
                    await deliver("call", "📞 A call showing your number reached me, but the carrier couldn't "
                                          "confirm it and I couldn't ring you back. If that was you, try again or "
                                          "say \"call me\" here.")
            asyncio.create_task(ring_back())
        return _xml(calls.callback_xml(limit=how == "limit"))
    call = await asyncio.to_thread(calls.screen_call, memory, form)
    if call is None:  # today's limit of answered calls reached: let it go
        return _xml('<?xml version="1.0" encoding="UTF-8"?><Response><Hangup reason="busy"/></Response>')
    return _xml(calls.answer_xml(memory, call, form))


@app.post("/calls/missed/0/{key}")
async def call_inbound_ended(key: str, request: Request):
    from . import calls  # noqa: PLC0415
    form = await _plivo_inbound(request, key, "missed")
    message = await asyncio.to_thread(calls.screen_hung_up, memory, form)
    if message:
        await deliver("call", message)
    return {"ok": True}

_call_streams: set[int] = set()


async def _plivo_call(request: Request, call_id: int, token: str, what: str, *, ended_ok: bool = False):
    """The call a Plivo request is for, after checking its token and Plivo's signature; 403 otherwise."""
    from . import calls  # noqa: PLC0415
    call = calls.token_ok(memory, call_id, token, ended_ok=ended_ok)
    form = {k: str(v) for k, v in (await request.form()).items()}
    if not call or not calls.signature_ok(calls.url_for(call, what), form,
                                          request.headers.get("x-plivo-signature-v3-nonce", ""),
                                          request.headers.get("x-plivo-signature-v3", "")):
        raise HTTPException(403, "no")
    return call, form


def _xml(text: str):
    from fastapi.responses import Response  # noqa: PLC0415
    return Response(content=text, media_type="application/xml")


@app.post("/calls/answer/{call_id}/{token}")
async def call_answer(call_id: int, token: str, request: Request):
    from . import calls  # noqa: PLC0415
    call, form = await _plivo_call(request, call_id, token, "answer")
    return _xml(calls.answer_xml(memory, call, form))


@app.post("/calls/connect/{call_id}/{token}")
async def call_connect(call_id: int, token: str, request: Request):
    from . import calls  # noqa: PLC0415
    call, _form = await _plivo_call(request, call_id, token, "connect")
    return _xml(calls.connect_xml(call))


@app.post("/calls/whisper/{call_id}/{token}")
async def call_whisper(call_id: int, token: str, request: Request):
    """A screened call being put through: what the owner hears on picking up (who, why, press 1)."""
    from . import calls  # noqa: PLC0415
    call, _form = await _plivo_call(request, call_id, token, "whisper")
    return _xml(calls.whisper_xml(call))


@app.post("/calls/transferred/{call_id}/{token}")
async def call_transferred(call_id: int, token: str, request: Request):
    """After trying to put a caller through: goodbye, or that the message was passed on."""
    from . import calls  # noqa: PLC0415
    call, form = await _plivo_call(request, call_id, token, "transferred")
    xml, note = calls.transferred_xml(memory, call, form)
    if note:
        await deliver("call", note)
    return _xml(xml)


@app.post("/calls/hangup/{call_id}/{token}")
async def call_hangup(call_id: int, token: str, request: Request):
    from . import calls  # noqa: PLC0415
    call, form = await _plivo_call(request, call_id, token, "hangup", ended_ok=True)
    message = calls.hung_up(memory, call, form)
    _call_streams.discard(call_id)
    if message:
        await deliver("call", message)
    return {"ok": True}


@app.websocket("/calls/stream/{call_id}/{token}")
async def call_stream(websocket: WebSocket, call_id: int, token: str):
    """The call's live audio (Plivo's stream): one stream per answered call, nothing else."""
    from . import calls  # noqa: PLC0415
    call = calls.token_ok(memory, call_id, token)
    if not call or call["status"] != "answered" or call_id in _call_streams:
        await websocket.close(code=1008)
        return
    _call_streams.add(call_id)
    await websocket.accept()
    try:
        await calls.run_stream(memory, websocket, call, deliver, make_convo=lambda: Conversation(
            memory, registry, jobs, thrift, hub, finops, mail, watcher, builder))  # the owner's calls: whole brain
    except Exception:
        log.exception("call %s: the call's audio stopped", call_id)
        with contextlib.suppress(Exception):
            if calls.get(memory, call_id)["status"] == "answered" and call["kind"] == calls.SCREEN:
                await deliver("call", f"📞 A call from {call['who'] or call['number']} ({call['number']}) broke off "
                                      "on my side before I could take a message. You may want to call them back.")
            elif calls.get(memory, call_id)["status"] == "answered":
                await deliver("call", f"My call to {call['who']} broke off on my side; nothing was settled. "
                                      "Want me to try again?")
    finally:
        _call_streams.discard(call_id)


@app.get("/api/voice", dependencies=[Depends(require_admin)])
async def voice_status() -> dict:
    """The app's natural voice (appvoice.py): chosen or not, usable or not, what's left of today's allowance."""
    from . import appvoice  # noqa: PLC0415
    return await asyncio.to_thread(appvoice.status, memory)


@app.post("/api/voice", dependencies=[Depends(require_admin)])
async def voice_choose(body: dict) -> dict:
    """The owner picks the natural voice, or the phone's own, in the app's settings."""
    from . import appvoice  # noqa: PLC0415
    await asyncio.to_thread(appvoice.choose, memory, bool((body or {}).get("natural")))
    return await asyncio.to_thread(appvoice.status, memory)


@app.post("/api/voice/say", dependencies=[Depends(require_admin)])
async def voice_say(body: dict):
    """One sentence of a reply as audio. A POST, so the words never land in a URL or an access log. 204 with the
    reason when the natural voice won't say it (off, about the owner's health, personal details, today's limit):
    the phone's own voice says it instead."""
    from fastapi.responses import Response  # noqa: PLC0415

    from . import appvoice, gateway  # noqa: PLC0415
    text = str((body or {}).get("text") or "")
    why = await asyncio.to_thread(appvoice.declined, memory, text)
    if why:
        return Response(status_code=204, headers={"X-Buddy-Voice": why.replace(" ", "-")})
    try:
        audio = await asyncio.to_thread(appvoice.say, memory, text)
    except gateway.ConnectError as e:
        log.warning("the natural voice couldn't say a sentence (%s)", str(e)[:200])
        return Response(status_code=204, headers={"X-Buddy-Voice": "voice-service-trouble"})
    return Response(content=audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/contacts/sync", dependencies=[Depends(require_admin)])
async def contacts_sync(body: dict) -> dict:
    """The phone's contacts (names and numbers only, the owner's permission): who's calling, for phone calls."""
    from . import contacts, gateway  # noqa: PLC0415
    n = await asyncio.to_thread(contacts.ingest, memory, body)
    gateway.report(memory, "phone_contacts", True)
    return {"ok": True, "numbers": n}


@app.post("/api/contacts/lookup", dependencies=[Depends(require_admin)])
async def contacts_lookup(body: dict) -> dict:
    """Find a contact by name or number, {"q": ...} (the synced phone contacts and Buddy's saved callers). A POST, so
    the name or number never lands in a URL or an access log."""
    from . import contacts  # noqa: PLC0415
    return {"contacts": await asyncio.to_thread(contacts.find, memory, str((body or {}).get("q") or ""))}


@app.delete("/api/contacts", dependencies=[Depends(require_admin)])
async def contacts_delete(saved: bool = False) -> dict:
    """"Share contacts" turned off in the app: delete the synced list (and saved callers too with ?saved=true)."""
    from . import contacts  # noqa: PLC0415
    n = await asyncio.to_thread(contacts.forget_all, memory, saved)
    return {"ok": True, "deleted": n}


@app.get("/admin/connections", dependencies=[Depends(require_admin)])
async def admin_connections() -> dict:
    """Buddy Connect: every outside service, set up or not, its last result, calls and cost this month."""
    from . import gateway  # noqa: PLC0415
    services = await asyncio.to_thread(gateway.status, memory)
    return {"services": services, "sections": gateway.arrange(services)}


@app.get("/admin/keys", dependencies=[Depends(require_admin)])
async def admin_keys() -> PlainTextResponse:
    """Every key tested with one small real request, as text, for deploy/keys.sh. Run here, inside Buddy, so the
    sign-ins Buddy holds (Oura, Nest) are used. Keys are never shown."""
    from . import keytest  # noqa: PLC0415
    mark = usage.current_turn.set("owner:key test")  # the owner asked for this: the pace hold is for background work
    try:
        rows = await asyncio.to_thread(keytest.report, dict(os.environ), memory)
    finally:
        usage.current_turn.reset(mark)
    return PlainTextResponse("\n".join(rows) + "\n")


@app.post("/admin/connections/test", dependencies=[Depends(require_admin)])
async def admin_connection_test(body: dict) -> dict:
    """One small real request to one service, for the app's Test button."""
    from . import gateway  # noqa: PLC0415
    name = str(body.get("name") or "")
    if name not in gateway.CATALOG:
        raise HTTPException(404, "unknown service")
    mark = usage.current_turn.set("owner:connection test")  # the owner tapped Test: not background work
    try:
        ok, said = await asyncio.to_thread(gateway.health, name, memory)
    except budgets.BudgetStop as e:  # a budget that is reached stops the owner's requests too
        ok, said = False, f"Not tested: Buddy's own budget stopped this request ({e})"
    finally:
        usage.current_turn.reset(mark)
    return {"name": name, "ok": ok, "said": said}


@app.post("/admin/connections/link", dependencies=[Depends(require_admin)])
async def admin_connection_link(body: dict) -> dict:
    """The sign-in link for a service each user connects to their own account (the app's Connect button)."""
    from . import gateway  # noqa: PLC0415
    name = str(body.get("name") or "")
    if not gateway.CATALOG.get(name, {}).get("link"):
        raise HTTPException(404, "not a service you connect by signing in")
    try:
        return await asyncio.to_thread(gateway.start_link, name, memory)
    except gateway.ConnectError as e:
        raise HTTPException(400, str(e)) from e


def _linked_page(title: str, ok: bool, said: str) -> str:
    import html  # noqa: PLC0415
    colour = "#1f6f5c" if ok else "#b3261e"
    return ("<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,"
            "initial-scale=1'><title>Buddy</title></head><body style='font-family:system-ui,sans-serif;margin:0;"
            "padding:48px 24px;background:#f6f4ef;color:#16181d;text-align:center'>"
            f"<div style='font-size:56px;color:{colour}'>{'&#10003;' if ok else '&#10007;'}</div>"
            f"<h1 style='font-size:22px'>{html.escape(title)}</h1><p style='font-size:16px;line-height:1.5'>"
            f"{html.escape(said)}</p></body></html>")


@app.get("/connect/{name}/linked")
async def connect_linked(name: str, code: str = "", state: str = "", error: str = ""):
    """Where a service's sign-in sends the browser back (on the private tailnet only): the one-time state is checked,
    the code swapped for the user's tokens, kept in the encrypted database."""
    from fastapi.responses import HTMLResponse  # noqa: PLC0415

    from . import gateway  # noqa: PLC0415
    headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    entry = gateway.CATALOG.get(name) or {}
    if not entry.get("link"):
        return HTMLResponse(_linked_page("Not found", False, "Buddy doesn't know that service."), 404, headers)
    title = entry["title"]
    if error:
        return HTMLResponse(_linked_page(f"{title} wasn't connected", False,
                                         "Access wasn't allowed. You can try again from Buddy: Connections, Connect."),
                            400, headers)
    try:
        await asyncio.to_thread(gateway.finish_link, name, memory, code, state)
    except gateway.ConnectError as e:
        return HTMLResponse(_linked_page(f"{title} wasn't connected", False, str(e)), 400, headers)
    mod = gateway._link_module(name)
    if hasattr(mod, "sync_if_due"):  # the first data now, in the background
        asyncio.get_running_loop().run_in_executor(None, mod.sync_if_due, memory)
    return HTMLResponse(_linked_page(f"{title} is connected", True,
                                     "You can close this page and go back to Buddy."), 200, headers)


@app.get("/admin/budgets", dependencies=[Depends(require_admin)])
async def admin_budgets() -> dict:
    """The Claude cutoff and the overall monthly budget, with this month's spend and forecast."""
    report = None
    with contextlib.suppress(Exception):
        report = await finops.report()
    return budgets.status(memory, report)


@app.post("/admin/budgets", dependencies=[Depends(require_admin)])
async def admin_set_budget(body: dict) -> dict:
    """Set one budget from the app (which: claude | all_in, usd; 0 turns it off)."""
    which = body.get("which")
    if which not in ("claude", "all_in"):
        raise HTTPException(status_code=400, detail="which: claude or all_in")
    try:
        said = budgets.set_budget(memory, which, body.get("usd"))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"said": said, **(await admin_budgets())}


@app.post("/admin/budgets/fresh", dependencies=[Depends(require_admin)])
async def admin_budget_fresh() -> dict:
    """Let this month's spending so far go: the budgets count from now."""
    said = budgets.start_fresh(memory)
    return {"said": said, **(await admin_budgets())}


@app.post("/admin/budgets/pace", dependencies=[Depends(require_admin)])
async def admin_budget_pace(body: dict) -> dict:
    """The user's answer to the pace question from the app: approve (background work resumes) or stay in saver."""
    said = budgets.approve_pace(memory, bool(body.get("approve")))
    return {"said": said, **(await admin_budgets())}


@app.post("/admin/request_trace", dependencies=[Depends(require_admin)])
def admin_trace_file(request: Request, period: str = "today", days: int = 0) -> dict:
    """The request trace (Excel: every call, what it cost and why), as a signed link the app opens."""
    from . import trace as request_trace
    file = request_trace.make(memory, days, "" if period == "since_reset" else period)
    return {"url": makers.link(file["id"]), "name": file["name"]}


@app.get("/admin/costs", dependencies=[Depends(require_admin)])
async def admin_costs(fresh: bool = False) -> dict:
    """Everything running Buddy costs this month: Claude, DigitalOcean, Zapier, fixed costs."""
    return await finops.report(fresh)


@app.get("/admin/insights", dependencies=[Depends(require_admin)])
def admin_insights(days: int = 7, recent: int = 60, model: str = "", purpose: str = "", since_reset: bool = False) -> dict:
    """Every model request: what it was for, which model, tokens, cost, answer time and a short preview.
    since_reset: from the last cost reset (Budgets, start fresh) to now."""
    return insights.report(memory, days=days, recent=recent, model=model, purpose=purpose, since_reset=since_reset)


@app.get("/admin/health", dependencies=[Depends(require_admin)])
def admin_health(history: int = 30) -> dict:
    """The latest daily health check (what got worse, what to fix) and the trend over past checks."""
    return {"latest": healthcheck.latest(memory), "history": healthcheck.history(memory, min(history, 365))}


@app.post("/admin/health/run", dependencies=[Depends(require_admin)])
async def admin_health_run() -> dict:
    """Run the health check now."""
    try:
        costs = await finops.report()
    except Exception:
        costs = None
    report = healthcheck.check(memory, finops_report=costs)
    report["id"] = healthcheck.save(memory, report)
    return report


@app.get("/admin/insights/export", dependencies=[Depends(require_admin)])
def admin_insights_export(table: str = "calls", days: int = 30):
    """CSV of the request log (calls) or reply timings (turns), to study or share for fixes.
    Previews are already short and masked."""
    import csv
    import io

    from fastapi.responses import Response

    name = {"calls": "model_calls", "turns": "turns"}.get(table)
    if not name:
        raise HTTPException(status_code=400, detail="table is calls or turns")
    since = (datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 365)))).isoformat()
    rows = memory.db.execute(f"SELECT * FROM {name} WHERE at >= ? ORDER BY at", (since,)).fetchall()  # nosec B608
    out = io.StringIO()
    writer = csv.writer(out)
    if rows:
        writer.writerow(rows[0].keys())
        writer.writerows([tuple(r) for r in rows])
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="buddy-{table}.csv"'})


# --- life log: files uploaded from the phone (Timeline, Takeout, Airbnb...) ----
@app.post("/api/import", dependencies=[Depends(require_admin)])
async def api_import(request: Request, name: str = "upload.json") -> dict:
    """The raw file is the body (no form encoding); ?name= keeps its file name."""
    limit = lifelog.MAX_UPLOAD_BYTES
    if int(request.headers.get("content-length") or 0) > limit:
        raise HTTPException(status_code=413, detail="That file is too big (150 MB at most).")
    chunks, size = [], 0
    async for chunk in request.stream():  # stop reading as soon as it's too big
        size += len(chunk)
        if size > limit:
            raise HTTPException(status_code=413, detail="That file is too big (150 MB at most).")
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise HTTPException(status_code=400, detail="empty file")
    try:
        return await LifeLog(memory).import_file(name, data)
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# --- the library: documents, photos, PDFs, spreadsheets, CSV, JSON from the phone ----
@app.post("/api/library", dependencies=[Depends(require_admin)])
async def api_library(request: Request, name: str = "upload", note: str = "", vault: bool = False) -> dict:
    """The raw file is the body; ?name= its file name, ?note= what it is, ?vault=true to keep it locked.
    Answers at once; Buddy reads it in the background and says what it found in the chat."""
    from . import library as lib_module

    if int(request.headers.get("content-length") or 0) > lib_module.MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="That file is over 25 MB.")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > lib_module.MAX_UPLOAD:
            raise HTTPException(status_code=413, detail="That file is over 25 MB.")
        chunks.append(chunk)
    data = b"".join(chunks)
    lib = Library(memory)
    try:
        item = lib.add(name, data, note=note, vault=vault)
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if item.get("duplicate"):
        await deliver("library", library_report(item))
        return {"id": item["id"], "status": "duplicate"}

    async def read_it() -> None:
        try:
            done = await lib.ingest(item["id"], data)
        except Exception:
            log.exception("library: reading %s failed", item["name"])
            await deliver("library", f"Saved {item['name']}, but I couldn't read it just now.")
            return
        text = library_report(done)
        with contextlib.suppress(Exception):  # searchable by meaning straight away (else the loop does it)
            await asyncio.to_thread(Brain(memory).index_pending)
        if finance.looks_like_statement(done):
            try:  # a card statement: the card's dates and amounts, its charges, a bill to remind
                got = await finance.Finance(memory).import_statement(done["id"], first_filing=True)
                if got.get("imported"):
                    text += finance.statement_line(got)
            except Exception:
                log.exception("finance: reading the statement failed")
        if done["important"]:
            facts = done["important"]

            async def keep() -> str:
                return lib.save_facts(done["id"], facts)
            thrift.ask_action("Shall I remember these?", keep)
            text += " I found: " + "; ".join(facts) + ". Shall I remember these?"
        elif not done.get("vault"):
            try:  # a research paper shared from the phone: offered to the research library (a yes adds it)
                from . import researchadd  # noqa: PLC0415
                offer = await asyncio.to_thread(researchadd.offer_library_item, memory, done["id"],
                                                done.get("title") or done.get("name") or "It")
                if offer:
                    text += " " + offer
            except Exception:
                log.exception("research: offering a shared paper failed")
        await deliver("library", text)
    asyncio.create_task(read_it())
    return {"id": item["id"], "status": "reading", "name": item["name"]}


@app.get("/api/library", dependencies=[Depends(require_admin)])
def api_library_list(q: str = "", kind: str = "") -> dict:
    """The Library screen: recent items, or the items that match a search (by meaning and words)."""
    lib = Library(memory)
    if q.strip():
        seen, items = set(), []
        for hit in lib.search(q, limit=20):
            if hit["id"] not in seen:
                seen.add(hit["id"])
                items.append({**[i for i in lib.recent(limit=500) if i["id"] == hit["id"]][0], "match": hit["text"][:300]})
        return {"items": items, "people": []}
    return {"items": lib.recent(kind, limit=200), "people": Brain(memory).people()[:30]}


@app.get("/api/library/{item_id}", dependencies=[Depends(require_admin)])
def api_library_item(item_id: str) -> dict:
    try:
        return Library(memory).open(item_id)
    except ToolError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post("/api/library/{item_id}/unlock", dependencies=[Depends(require_admin)])
def api_library_unlock(item_id: str) -> dict:
    """The owner tapping Unlock in their own app is the yes a vault item needs."""
    try:
        return {"ok": True, "text": Library(memory).unlock(item_id)}
    except ToolError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.delete("/api/library/{item_id}", dependencies=[Depends(require_admin)])
def api_library_forget(item_id: str) -> dict:
    try:
        return {"ok": True, "text": Library(memory).forget(item_id)}
    except ToolError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post("/api/library/{item_id}/link", dependencies=[Depends(require_admin)])
def api_library_link(item_id: str) -> dict:
    """The owner tapping Open on a document (a ticket in the vault, say) in their own app: that tap is the yes a
    vault item needs; a link valid for 10 minutes opens it in the phone's browser."""
    import time as _time

    try:
        if not memory.db.execute("SELECT 1 FROM library_items WHERE id = ?", (item_id,)).fetchone():
            raise ToolError("No such document.")
        Library(memory).unlock(item_id)
    except ToolError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    expires = int(_time.time()) + 600
    fid = "lib-" + item_id
    return {"url": f"/api/files/{fid}?exp={expires}&sig={makers.sign(fid, expires)}"}


@app.get("/api/library/{item_id}/file", dependencies=[Depends(require_admin)])
def api_library_file(item_id: str):
    from fastapi.responses import Response

    from . import library as lib_module

    lib = Library(memory)
    try:
        data, row = lib_module.original(memory, item_id)
    except ToolError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    if row["vault"] and not lib.unlocked(item_id):
        raise HTTPException(status_code=403, detail="Vault item: unlock it first.")
    kind = lib_module.IMAGES.get(row["ext"]) or {"pdf": "application/pdf", "csv": "text/csv", "json": "application/json",
                                                 "txt": "text/plain"}.get(row["ext"], "application/octet-stream")
    return Response(data, media_type=kind, headers={"Content-Disposition": f'inline; filename="{row["name"]}"'})


@app.get("/api/people", dependencies=[Depends(require_admin)])
def api_people(name: str = "") -> dict:
    brain_ = Brain(memory)
    if name:
        found = brain_.person(name)
        if not found:
            raise HTTPException(status_code=404, detail="No one by that name.")
        return found
    return {"people": brain_.people(), "status": brain_.status()}


@app.get("/api/finance", dependencies=[Depends(require_admin)])
def api_finance(stopped: bool = False) -> dict:
    """The Money screen: subscriptions with totals, and the card calendar."""
    fin = finance.Finance(memory)
    use = {c["id"]: c for c in fin.credit_use()}
    cards = [{**c, **({"balance_now": use[c["id"]]["balance_now"], "used_now": use[c["id"]]["used_now"],
                       "pay_to_get_under_30": use[c["id"]]["pay_to_get_under_30"]} if c["id"] in use else {})}
             for c in fin.cards()]
    adv = advisor.Advisor(memory)
    adv.apply_presets()
    return {**fin.subscriptions(include_stopped=stopped), "cards": cards, "best_card_for": adv.best_cards(),
            "rewards": adv.rewards(), "goals": adv.goals()}


@app.post("/api/finance/subscriptions/{sub_id}", dependencies=[Depends(require_admin)])
def api_finance_decide(sub_id: int, status: str) -> dict:
    try:
        sub = finance.Finance(memory).decide(str(sub_id), status)
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "status": sub["status"]}


@app.get("/api/subscriptions/cancels", dependencies=[Depends(require_admin)])
async def api_subscription_cancels() -> dict:
    """Cancellations in progress and how each ended, and what they save (potential vs saved)."""
    from . import subcancel  # noqa: PLC0415
    return await asyncio.to_thread(subcancel.status, memory)


@app.get("/api/debt", dependencies=[Depends(require_admin)])
async def api_debt(view: str = "overview", card: str = "", kind: str = "balance_transfer") -> dict:
    """Debt & Interest: overview (default), plan, offers (kind), transfers (the best offers for each card), negotiate
    (card: the call script; none: the cards worth asking about), savings, opportunities (one ranked list), decisions,
    payoff (the payoff plan: 0% cards anyone can apply for, everyday changes in dollars, loan and cash checks, the
    month-by-month schedule, on track)."""
    from . import debt  # noqa: PLC0415

    def _payoff_plan() -> dict:
        from . import payoff  # noqa: PLC0415
        return payoff.plan(memory)
    if view in ("offers", "transfers", "opportunities"):
        await asyncio.to_thread(debt.ensure_offers, memory)    # loaded now when they aren't on file yet
    views = {"overview": lambda: debt.overview(memory), "plan": lambda: debt.plan(memory),
             "offers": lambda: {"offers": debt.offers(memory, kind if kind in ("balance_transfer", "purchase", "loan")
                                                      else "balance_transfer"), "fed_averages": debt.fed_averages(memory)},
             "transfers": lambda: {"cards": debt.best_transfers(memory)},
             "negotiate": lambda: debt.script(memory, card[:80]) if card else
             {"worth_asking": debt.negotiation_candidates(memory)},
             "savings": lambda: debt.savings(memory), "opportunities": lambda: debt.opportunities(memory),
             "decisions": lambda: {"decisions": debt.decisions(memory)}, "payoff": lambda: _payoff_plan()}
    if view not in views:
        raise HTTPException(status_code=404, detail="no such view")
    try:
        return await asyncio.to_thread(views[view])
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/myday", dependencies=[Depends(require_admin)])
async def api_myday(view: str = "today", month: str = "", trip: str = "", start: str = "", ids: str = "") -> dict:
    """MyDay: today (the assistant's hand-over), week, month (YYYY-MM), trips, trip (key), email (needs you)."""
    from . import myday  # noqa: PLC0415
    try:
        if view == "today":
            return await asyncio.to_thread(myday.today_view, memory)
        if view == "week":
            first = datetime.fromisoformat(start).date() if start else None
            return await asyncio.to_thread(myday.week, memory, first)
        if view == "month":
            return await asyncio.to_thread(myday.month, memory, month[:7])
        if view == "trips":
            got = await asyncio.to_thread(myday.trips, memory)
            return {"trips": [{k: t[k] for k in ("key", "title", "start", "end", "days", "status", "places")} for t in got],
                    "forwards_waiting": myday.held(memory)}
        if view == "trip":
            return await asyncio.to_thread(myday.trip_plan, memory, trip[:80])
        if view == "email":
            return await asyncio.to_thread(myday.attention, memory)
        if view == "learn":
            from . import mydaylearn  # noqa: PLC0415
            return await asyncio.to_thread(mydaylearn.view, memory)
        if view == "ratings":  # one place's ratings today, live from each source by its kept ID (their terms)
            from . import placereviews  # noqa: PLC0415
            try:
                wanted = json.loads(ids or "{}")
            except ValueError:
                wanted = {}
            wanted = {k: str(v)[:120] for k, v in (wanted if isinstance(wanted, dict) else {}).items()
                      if k in ("google", "tripadvisor", "yelp") and v}
            mark = usage.current_turn.set("owner:myday ratings")  # the owner tapped
            try:
                return {"ratings": await asyncio.to_thread(placereviews.ratings, memory, wanted)}
            finally:
                usage.current_turn.reset(mark)
        if view == "body":  # meals and water: by code from Oura and the day, never given to an AI model
            from . import daymeals  # noqa: PLC0415
            return await asyncio.to_thread(daymeals.view, memory)
    except (ToolError, ValueError) as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    raise HTTPException(status_code=404, detail="no such view")


@app.post("/api/myday", dependencies=[Depends(require_admin)])
async def api_myday_act(body: dict) -> dict:
    """The owner's taps in MyDay (see _myday_act). A tap is the owner asking: the pace hold is for background work,
    so "Refresh the advice" or "Plan my day" runs even while background AI work is paused."""
    mark = usage.current_turn.set(f"owner:myday {str(body.get('action') or '')[:20]}")
    try:
        return await _myday_act(body)
    finally:
        usage.current_turn.reset(mark)


async def _myday_act(body: dict) -> dict:
    """done (key, done), advise (trip), plan (scope: day|tomorrow|week; Claude writes it as a personal assistant),
    refresh (read new booking emails), approve / reject (who: a forwarder), pin / unpin (who), home (who).
    The owner's feedback: correct (what: done|hide|not_trip|not_urgent|group, key, title, value, sender, kind) one
    item, with the rule it might teach asked back; put_back (what, key); answer (id, yes) a question; undo_rule (id);
    review (text: the evening review in their own words). Water: water (ml), water_undo, water_limit (ml, 0 to
    clear: a fluid limit from the owner's doctor)."""
    from . import myday, mydaylearn  # noqa: PLC0415
    action = str(body.get("action") or "")
    try:
        if action == "correct":
            return await asyncio.to_thread(
                mydaylearn.act, memory, str(body.get("what") or ""), str(body.get("key") or "")[:160],
                str(body.get("title") or "")[:200], str(body.get("value") or "")[:60],
                str(body.get("sender") or "")[:200], str(body.get("kind") or "")[:30])
        if action == "put_back":
            return await asyncio.to_thread(mydaylearn.undo_item, memory, str(body.get("what") or ""),
                                           str(body.get("key") or "")[:160])
        if action == "answer":
            return await asyncio.to_thread(mydaylearn.answer, memory, int(body.get("id") or 0), bool(body.get("yes")))
        if action == "undo_rule":
            return await asyncio.to_thread(mydaylearn.undo, memory, int(body.get("id") or 0))
        if action == "review":
            return await mydaylearn.review(memory, str(body.get("text") or "")[:2000])
        if action == "home":
            return {"said": await asyncio.to_thread(myday.set_home, memory, str(body.get("who") or ""))}
        if action in ("water", "water_undo", "water_limit"):
            from . import daymeals  # noqa: PLC0415
            if action == "water":
                return await asyncio.to_thread(daymeals.log_water, memory, int(body.get("ml") or 0))
            if action == "water_undo":
                return await asyncio.to_thread(daymeals.undo_water, memory)
            said = await asyncio.to_thread(daymeals.set_limit, memory, int(body.get("ml") or 0))
            return {"said": said, **await asyncio.to_thread(daymeals.water, memory)}
        if action == "done":
            return await asyncio.to_thread(myday.mark, memory, str(body.get("key") or "")[:160], bool(body.get("done", True)))
        if action == "advise":
            return await myday.advise(memory, str(body.get("trip") or "")[:80], force=True)
        if action == "plan":
            return {"plan": await myday.write_plan(memory, str(body.get("scope") or "day"))}
        if action == "refresh":
            return {"said": await myday.scan(memory)}
        if action in ("approve", "reject"):
            said = await asyncio.to_thread(myday.approve, memory, str(body.get("who") or "")[:120], action == "approve")
            if action == "approve":
                await myday.scan(memory)
            return {"said": said}
        if action in ("pin", "unpin"):
            return {"said": await asyncio.to_thread(myday.set_people, memory, str(body.get("who") or ""), action == "pin"),
                    "pinned": myday.people(memory)}
    except (ToolError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    raise HTTPException(status_code=400, detail="unknown action")


@app.get("/api/cardintel", dependencies=[Depends(require_admin)])
async def api_cardintel(request: str = "status", card: str = "", cards: str = "", spending: str = "", days: int = 30,
                        program: str = "", query: str = "") -> dict:
    """Card intelligence (read-only): one answer shape for the owner's cards, benefits, points, offers and the
    catalog. `cards`: names separated by | (for compare)."""
    from . import cardintel  # noqa: PLC0415
    try:
        return await asyncio.to_thread(
            cardintel.ask, memory, request[:40], None, card=card[:120], cards=[c for c in cards[:600].split("|") if c.strip()],
            spending=spending[:120], days=days, program=program[:80], query=query[:120])
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/cardbook", dependencies=[Depends(require_admin)])
async def api_cardbook(view: str = "status", what: str = "") -> dict:
    """Buddy's own card catalog: status, best (new cards for the owner's spending), card (what), search (what),
    lists (the "best cards for…" lists there are), best_for (what: one list's key or a few words)."""
    from . import cardbook  # noqa: PLC0415
    if view == "best":
        return await asyncio.to_thread(cardbook.best_new, memory)
    if view in ("lists", "best_for"):
        from . import cardbest  # noqa: PLC0415
        if view == "lists" or not what.strip():
            return {"lists": cardbest.lists()}
        try:
            return await asyncio.to_thread(cardbest.best_for, memory, what[:60])
        except ToolError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
    if view == "card":
        got = await asyncio.to_thread(cardbook.card, memory, what[:120])
        if got is None:
            raise HTTPException(status_code=404, detail="No card in the catalog matches that.")
        return got
    if view == "search":
        return {"found": await asyncio.to_thread(cardbook.search, memory, what[:120], 12)}
    return await asyncio.to_thread(cardbook.status, memory)


@app.post("/api/cardbook", dependencies=[Depends(require_admin)])
async def api_cardbook_act(body: dict) -> dict:
    """add (what: a card's name, to the front of the queue), read (what: read that card's page now), refresh (the
    survey's list now), import (what: a shared catalog file's name; the latest one when left out)."""
    from . import cardbook  # noqa: PLC0415
    action, what = str(body.get("action") or ""), str(body.get("what") or "")[:120]
    try:
        if action == "add":
            return {**await asyncio.to_thread(cardbook.add, memory, what),
                    "catalog": await asyncio.to_thread(cardbook.status, memory)}
        if action == "read":
            return await cardbook.read_now(memory, what)
        if action == "refresh":
            await asyncio.to_thread(cardbook.refresh_list, memory, None, None, True)
            return await asyncio.to_thread(cardbook.status, memory)
        if action == "import":
            return await asyncio.to_thread(cardbook.import_file, memory, what)
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    raise HTTPException(status_code=400, detail="unknown action")


@app.get("/api/cardapi", dependencies=[Depends(require_admin)])
async def api_cardapi(view: str = "status", what: str = "") -> dict:
    """The CardAPI catalog: status (with the owner's card matches), best (new cards for their spending), card (what)."""
    from . import cardapi  # noqa: PLC0415
    try:
        if view == "best":
            return await asyncio.to_thread(cardapi.best_new, memory)
        if view == "card":
            return await asyncio.to_thread(cardapi.card_info, memory, what[:120])
        return await asyncio.to_thread(cardapi.status, memory)
    except ToolError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post("/api/cardapi", dependencies=[Depends(require_admin)])
async def api_cardapi_act(body: dict) -> dict:
    """confirm (card_id, slug optional) or reject (card_id) a match; refresh (today's round within the budget)."""
    from . import cardapi  # noqa: PLC0415
    action = str(body.get("action") or "")
    try:
        if action in ("confirm", "reject"):
            await asyncio.to_thread(cardapi.decide, memory, int(body.get("card_id") or 0),
                                    "yes" if action == "confirm" else "no", str(body.get("slug") or "")[:120])
            return await asyncio.to_thread(cardapi.status, memory)
        if action == "refresh":
            await asyncio.to_thread(cardapi.refresh, memory)
            return await asyncio.to_thread(cardapi.status, memory)
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    raise HTTPException(status_code=400, detail="unknown action")


@app.post("/api/debt", dependencies=[Depends(require_admin)])
async def api_debt_act(body: dict) -> dict:
    """The debt tool's actions from the Money page (set_budget, set_apr, add_loan, add_offer, transfer, loan,
    purchase, record_negotiation, record_transfer, decide); every number by Buddy's code."""
    from . import debt  # noqa: PLC0415
    action = str(body.get("action") or "")
    if action not in ("set_budget", "set_apr", "add_loan", "add_offer", "transfer", "loan", "purchase",
                      "record_negotiation", "record_transfer", "decide", "plan", "carries"):
        raise HTTPException(status_code=400, detail="unknown action")
    allowed = set(debt.TOOL["input_schema"]["properties"])
    args = {k: v for k, v in body.items() if k in allowed}
    try:
        out = await asyncio.to_thread(debt.run_tool, memory, args)
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    try:
        return json.loads(out)
    except (TypeError, ValueError):
        return {"said": out}


@app.get("/api/finance/subscriptions/{sub_id}/cancel", dependencies=[Depends(require_admin)])
def api_finance_cancel_page(sub_id: int) -> dict:
    try:
        return finance.Finance(memory).cancel_page(str(sub_id))
    except ToolError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


# --- Travel: the app's Travel screen
@app.get("/api/travel", dependencies=[Depends(require_admin)])
def api_travel() -> dict:
    t = travel.Travel(memory)
    from .travel_saved import SavedSearches
    return {"sources": t.sources(), "profile": t.profile(), "learned": t.learned(), "searches": t.searches(),
            "watches": t.watches(), "saved": SavedSearches(memory, t).saved()}


@app.post("/api/travel/saved", dependencies=[Depends(require_admin)])
def api_travel_save(body: dict) -> dict:
    """Save & track: re-run this search every morning and alert on a deal (optional target price)."""
    from .travel_saved import SavedSearches
    try:
        return SavedSearches(memory).save(str(body.get("search_id") or ""), body.get("target"))
    except (ToolError, TypeError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.delete("/api/travel/saved/{saved_id}", dependencies=[Depends(require_admin)])
def api_travel_unsave(saved_id: int) -> dict:
    from .travel_saved import SavedSearches
    try:
        return {"result": SavedSearches(memory).remove(saved_id)}
    except ToolError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post("/api/travel/saved/{saved_id}/check", dependencies=[Depends(require_admin)])
async def api_travel_saved_check(saved_id: int) -> dict:
    """Check one saved search now (one live search)."""
    from .travel_saved import SavedSearches
    saved = SavedSearches(memory)
    alerts = await saved.check(saved_id, force=True)
    for a in alerts:
        saved.told(a)
    item = next((x for x in saved.saved() if x["id"] == saved_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail="No such saved search.")
    return {**item, "text": alerts[0]["text"] if alerts else "Checked: no deal yet."}


@app.get("/api/travel/alerts", dependencies=[Depends(require_admin)])
async def api_travel_alerts() -> dict:
    """Transit alerts for the Travel screen: the lines the user watches, and what applies where they are now."""
    from . import transit
    return await asyncio.to_thread(transit.nearby, memory)


@app.post("/api/travel/search", dependencies=[Depends(require_admin)])
async def api_travel_search(body: dict) -> dict:
    t = travel.Travel(memory)
    try:
        if body.get("kind") == "hotels":
            result = await t.hotels(str(body.get("place", "")), str(body.get("check_in", "")),
                                    str(body.get("check_out", "")), int(body.get("adults") or 2))
        else:
            result = await t.flights(str(body.get("origin", "")), str(body.get("destination", "")),
                                     str(body.get("depart", "")), str(body.get("return", "") or ""),
                                     int(body.get("adults") or 1))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return t.search(result["search_id"])


@app.get("/api/travel/searches/{search_id}", dependencies=[Depends(require_admin)])
def api_travel_get(search_id: str) -> dict:
    try:
        return travel.Travel(memory).search(search_id)
    except ToolError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post("/api/travel/searches/{search_id}/offers/{offer_id}/refresh", dependencies=[Depends(require_admin)])
async def api_travel_refresh(search_id: str, offer_id: str) -> dict:
    try:
        return await travel.Travel(memory).refresh(search_id, offer_id)
    except (ToolError, travel.SourceError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/travel/searches/{search_id}/offers/{offer_id}/chose", dependencies=[Depends(require_admin)])
def api_travel_chose(search_id: str, offer_id: str) -> dict:
    """The app's 'Open to book' tap: Buddy learns from the choice."""
    try:
        return travel.Travel(memory).chose(search_id, offer_id)
    except ToolError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get("/api/travel/watches", dependencies=[Depends(require_admin)])
def api_travel_watches() -> list[dict]:
    return travel.Travel(memory).watches()


@app.post("/api/travel/watches", dependencies=[Depends(require_admin)])
def api_travel_watch(body: dict) -> dict:
    try:
        return travel.Travel(memory).watch(str(body.get("origin", "")), str(body.get("destination", "")),
                                           str(body.get("month", "")), body.get("target") or None,
                                           str(body.get("return_month") or ""))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.delete("/api/travel/watches/{watch_id}", dependencies=[Depends(require_admin)])
def api_travel_unwatch(watch_id: int) -> dict:
    try:
        return {"result": travel.Travel(memory).unwatch(str(watch_id))}
    except ToolError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post("/api/travel/profile", dependencies=[Depends(require_admin)])
def api_travel_profile(body: dict) -> dict:
    return travel.Travel(memory).set_profile(**{k: body.get(k) for k in travel.DEFAULT_PROFILE})


# --- card benefits dashboard (web/cards.html): every card, its credits, and each credit's details
@app.get("/api/cards/dashboard", dependencies=[Depends(require_admin)])
async def api_cards_dashboard() -> dict:
    from . import benefits
    from .card_optimizer import Optimizer
    view = await asyncio.to_thread(lambda: Optimizer(benefits.Benefits(memory)).view())
    return json.loads(json.dumps(view, default=str))


@app.get("/api/rewards", dependencies=[Depends(require_admin)])
async def api_rewards() -> dict:
    """Welcome bonuses with their progress, points and miles with their value, and whether award search is set up."""
    from . import awards
    from .rewards import Rewards
    view = await asyncio.to_thread(lambda: Rewards(memory).view())
    a = awards.Awards(memory)
    view["awards"] = {"ready": a.ready(), "left_today": max(0, a.per_day() - a.used_today()), "setup": awards.NOT_SET_UP}
    return json.loads(json.dumps(view, default=str))


@app.post("/api/rewards/action", dependencies=[Depends(require_admin)])
async def api_rewards_action(body: dict) -> dict:
    """The Rewards tab's buttons: the same actions as the chat tool (bonus_add, bonus_spent, bonus_done,
    bonus_drop, balance, forget, value, awards). Award searches come back as data too."""
    from . import awards, rewards
    action = str(body.get("action") or "")
    args = {k: v for k, v in body.items() if v not in (None, "")}
    try:
        if action == "awards":
            got = await awards.Awards(memory).search(
                str(body.get("origin") or ""), str(body.get("destination") or ""), str(body.get("depart") or ""),
                str(body.get("depart_to") or ""), str(body.get("cabin") or ""))
            return {"ok": True, "text": awards.text_of(got), "result": json.loads(json.dumps(got, default=str))}
        if action not in ("bonus_add", "bonus_spent", "bonus_done", "bonus_drop", "bonus_track", "bonus_skip",
                          "balance", "forget", "value"):
            raise ToolError("Unknown action.")
        return {"ok": True, "text": await rewards.run_tool(memory, args)}
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/cards/credit/{benefit_id}", dependencies=[Depends(require_admin)])
async def api_cards_credit(benefit_id: int) -> dict:
    from . import benefits
    try:
        return json.loads(json.dumps(await asyncio.to_thread(benefits.Benefits(memory).credit_detail, benefit_id),
                                     default=str))
    except (KeyError, TypeError, ToolError) as e:
        raise HTTPException(status_code=404, detail="No such credit.") from e


@app.get("/api/news", dependencies=[Depends(require_admin)])
async def api_news() -> dict:
    """The News tab: watched topics, suggestions, and the latest trending stories per topic (trends.py)."""
    from . import techradar, trends
    feed = await asyncio.to_thread(trends.Trends(memory).feed)
    try:  # the section "Technology that matters for Buddy" (techradar.py)
        feed["tech"] = await asyncio.to_thread(techradar.page, memory)
    except Exception:
        log.exception("tech radar page failed")
        feed["tech"] = {"items": [], "by_area": {}, "last_run": "", "note": ""}
    try:  # the section "Themes moving in the evidence" (themes.py)
        from . import themes
        feed["themes"] = await asyncio.to_thread(themes.news, memory)
    except Exception:
        log.exception("themes for the news page failed")
        feed["themes"] = []
    return feed


@app.post("/api/news/tech", dependencies=[Depends(require_admin)])
async def api_news_tech(body: dict) -> dict:
    """Mark a technology idea interested, dismissed or done; or run the nightly sort now (scan: true)."""
    from . import techradar
    try:
        if body.get("scan"):
            got = await techradar.run(memory)
            text = f"Read {got['read']} stories; {got['kept']} matter for Buddy, {len(got['new'])} new."
        else:
            text = await asyncio.to_thread(techradar.rate, memory, body.get("id"), str(body.get("status") or ""))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"text": text, "tech": await asyncio.to_thread(techradar.page, memory)}


@app.post("/api/news/topics", dependencies=[Depends(require_admin)])
async def api_news_topics(body: dict) -> dict:
    """add (name) · remove (name): the News tab's topic picker. A new topic gets its first stories right away."""
    from . import trends
    t = trends.Trends(memory)
    name = " ".join(str(body.get("name") or "").split())[:60]
    try:
        if body.get("action") == "remove":
            text = t.unwatch(name)
        elif body.get("action") == "add":
            text = t.watch(name)
            topic = next((x for x in t.topics() if x["name"].lower() == name.lower()), None)
            if topic:
                await t.brief(topic)
        else:
            raise ToolError("Unknown action.")
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "text": text, **(await asyncio.to_thread(t.feed))}


@app.post("/api/news/feedback", dependencies=[Depends(require_admin)])
async def api_news_feedback(body: dict) -> dict:
    """👍 / 👎 on a story (up: true, false, or null to clear): Buddy learns what news the user wants."""
    from . import trends
    up = body.get("up")
    text = await asyncio.to_thread(trends.Trends(memory).feedback, str(body.get("topic") or ""),
                                   str(body.get("title") or ""), str(body.get("url") or ""),
                                   body.get("sources") if isinstance(body.get("sources"), list) else [],
                                   None if up is None else bool(up))
    return {"ok": True, "text": text}


@app.post("/api/news/refresh", dependencies=[Depends(require_admin)])
async def api_news_refresh(body: dict) -> dict:
    """Fresh stories for one topic now (the News tab's refresh)."""
    from . import trends
    t = trends.Trends(memory)
    topic = next((x for x in t.topics() if x["name"].lower() == str(body.get("topic") or "").lower()), None)
    if topic is None:
        raise HTTPException(status_code=404, detail="Not a watched topic.")
    await t.brief(topic)
    return await asyncio.to_thread(t.feed)


# --- investments (web/invest.html): trade strategy, market trends, Plaid investment accounts, the watchlist
@app.get("/api/invest", dependencies=[Depends(require_admin)])
async def api_invest() -> dict:
    from . import invest
    return await asyncio.to_thread(invest.dashboard, memory)


# --- Buddy Intelligence Platform (web/intel.html): emerging technologies, convergence, stages, sources
@app.get("/api/intel", dependencies=[Depends(require_admin)])
async def api_intel() -> dict:
    from . import bip
    return await asyncio.to_thread(bip.overview, memory)


@app.get("/api/intel/technology", dependencies=[Depends(require_admin)])
async def api_intel_technology(id: str = "") -> dict:
    from . import bip
    try:
        return await asyncio.to_thread(bip.technology, memory, id)
    except ToolError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


# The platform's API for other agents and apps: read-only, public data only. It accepts the owner's token or a
# separate read-only key (BUDDY_INTEL_API_KEY) that opens nothing else in Buddy.
def require_intel(authorization: str | None = Header(default=None)) -> None:
    token = (authorization or "").removeprefix("Bearer ").strip()
    key = (os.getenv("BUDDY_INTEL_API_KEY") or "").strip()
    if authorized(token or None) or (len(key) >= 32 and token and secrets.compare_digest(token, key)):
        return
    raise HTTPException(status_code=401, detail="bad token")


@app.get("/api/intel/v1/{what}", dependencies=[Depends(require_intel)])
async def api_intel_v1(what: str, id: str = "", name: str = "", q: str = "", limit: int = 20) -> dict:
    from . import bip
    limit = max(1, min(limit, 50))
    try:
        if what == "describe":
            return bip.describe()
        if what == "overview":
            got = await asyncio.to_thread(bip.overview, memory)
            got["technologies"], got["convergences"] = got["technologies"][:limit], got["convergences"][:limit]
            return got
        if what == "technologies":
            return {"technologies": (await asyncio.to_thread(bip.technologies, memory))[:limit]}
        if what == "technology":
            return await asyncio.to_thread(bip.technology, memory, id)
        if what == "convergences":
            return {"convergences": await asyncio.to_thread(bip.convergences, memory, None, limit)}
        if what == "organisation":
            return await asyncio.to_thread(bip.organisation, memory, name)
        if what == "relationships":
            return {"relationships": await asyncio.to_thread(bip._links, memory, id, name)}
        if what == "search":
            return {"records": await asyncio.to_thread(bip.search, memory, q, limit)}
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    raise HTTPException(status_code=404, detail="Unknown endpoint. See /api/intel/v1/describe.")


@app.post("/api/intel/switch", dependencies=[Depends(require_admin)])
async def api_intel_switch(body: dict) -> dict:
    from . import bip
    try:
        await asyncio.to_thread(bip.switch, memory, str(body.get("sector") or ""), bool(body.get("on")))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return await asyncio.to_thread(bip.overview, memory)


@app.post("/api/intel/scan", dependencies=[Depends(require_admin)])
async def api_intel_scan() -> dict:
    """Start a collection now, in the background (it takes a few minutes); the page reloads to see it."""
    from . import bip

    async def go() -> None:
        try:
            got = await bip.run(memory)
            text = bip.message(got)
            if text:
                await deliver("news", text, topic="news:intelligence")
        except Exception:
            log.exception("intelligence scan failed")
    asyncio.create_task(go())
    return {"text": "Collecting now. It takes a few minutes; pull to refresh."}


# --- security (web/security.html): the daily threat watch, by layer, with what is open and what was fixed
@app.get("/api/privacy", dependencies=[Depends(require_admin)])
async def api_privacy() -> dict:
    """The Privacy Gateway: its rules, what it has blocked, cut or withheld, and its record (no content is kept)."""
    from . import privacygate  # noqa: PLC0415
    return await asyncio.to_thread(privacygate.status, memory)


# --- health (web/health.html): the owner's own numbers by rules, the plan, habits and meals. No model is involved.
@app.get("/api/health/page", dependencies=[Depends(require_admin)])
async def api_health_page(days: int = 30) -> dict:
    from . import healthpage  # noqa: PLC0415
    return await asyncio.to_thread(healthpage.view, memory, days)


@app.post("/api/health/page", dependencies=[Depends(require_admin)])
async def api_health_act(body: dict) -> dict:
    """Tick a habit, note a meal, save or forget the plan, read the ring now."""
    from . import healthpage  # noqa: PLC0415
    try:
        return await asyncio.to_thread(healthpage.act, memory, body)
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        log.info("health page: %s failed: %s", str(body.get("action"))[:20], type(e).__name__)
        raise HTTPException(status_code=502, detail="That could not be done just now. Try again in a minute.") from e


@app.get("/api/health/labs", dependencies=[Depends(require_admin)])
async def api_health_labs() -> dict:
    """The lab results the owner kept, by test, and the reports they came from. Shown to the owner only."""
    from . import labs  # noqa: PLC0415

    def view() -> dict:
        return {"results": labs.results(memory), "reports": labs.reports(memory), "ranges_on": labs.on(),
                "ranges_how": f"sudo bash /opt/buddy/deploy/set.sh {labs.SETTING}"}
    return await asyncio.to_thread(view)


@app.post("/api/health/labs", dependencies=[Depends(require_admin)])
async def api_health_labs_act(body: dict) -> dict:
    """read (a PDF, base64): what code read from it, for the owner to check; save: keep what they ticked; cancel;
    delete (a report, confirm: true)."""
    from . import labs  # noqa: PLC0415
    action = str(body.get("action") or "")
    try:
        if action == "read":
            import base64 as b64  # noqa: PLC0415
            try:
                data = b64.b64decode(str(body.get("data") or ""), validate=True)
            except ValueError:
                raise ToolError("The file didn't arrive whole: try again.") from None
            return {"draft": await labs.read_report(memory, str(body.get("name") or ""), data)}
        if action == "save":
            text = await asyncio.to_thread(labs.save, memory, str(body.get("draft") or ""), body.get("results") or [],
                                           str(body.get("collected") or ""))
            return {"text": text}
        if action == "cancel":
            return {"text": labs.cancel(memory, str(body.get("draft") or ""))}
        if action == "delete" and body.get("confirm") is True:
            return {"text": await asyncio.to_thread(labs.delete_report, memory, int(body.get("report") or 0))}
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    raise HTTPException(400, "unknown action")


@app.post("/api/health/mychart", dependencies=[Depends(require_admin)])
async def api_health_mychart(body: dict) -> dict:
    """Patient portals: find (Epic's directory), connect (the sign-in link for one), sync, disconnect, or list."""
    from . import fhirlabs, gateway  # noqa: PLC0415
    action = str(body.get("action") or "list")
    try:
        if action == "find":
            return {"found": await asyncio.to_thread(fhirlabs.directory, memory, str(body.get("q") or ""))}
        if action == "connect":
            return await asyncio.to_thread(fhirlabs.start_link, memory, None, str(body.get("base") or ""),
                                           str(body.get("name") or ""))
        if action == "sync":
            return {"text": await asyncio.to_thread(fhirlabs.sync_now, memory)}
        if action == "disconnect" and body.get("confirm") is True:
            return {"text": await asyncio.to_thread(fhirlabs.disconnect, memory, str(body.get("base") or ""))}
    except gateway.ConnectError as e:
        raise HTTPException(400, str(e)) from None
    if action == "list":
        return {"portals": fhirlabs.portals(memory), "set_up": gateway.configured("mychart"),
                "back": fhirlabs.redirect_uri(memory)}
    raise HTTPException(400, "unknown action")


@app.get("/api/health/labs/report/{report_id}", dependencies=[Depends(require_admin)])
async def api_health_lab_file(report_id: int):
    """The report as it was uploaded (kept encrypted in Buddy's database)."""
    from fastapi.responses import Response  # noqa: PLC0415

    from . import labs  # noqa: PLC0415
    got = await asyncio.to_thread(labs.report_file, memory, report_id)
    if not got:
        raise HTTPException(404, "not found")
    return Response(got[1], media_type="application/pdf",
                    headers={"Content-Disposition": "inline; filename=report.pdf", "Cache-Control": "no-store"})


def _swaps(**given) -> dict:
    return {m: max(0, min(int(v or 0), 50)) for m, v in given.items()}


@app.get("/api/freshness", dependencies=[Depends(require_admin)])
async def api_freshness() -> dict:
    """Whether the health rules' sources have a newer version, and whether a newer Buddy is ready to deploy."""
    from . import freshness  # noqa: PLC0415
    return await asyncio.to_thread(freshness.view, memory)


@app.post("/api/freshness", dependencies=[Depends(require_admin)])
async def api_freshness_check() -> dict:
    """Check now (at most hourly)."""
    from . import freshness  # noqa: PLC0415
    try:
        return await asyncio.to_thread(freshness.check_now, memory)
    except ToolError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/health/diet", dependencies=[Depends(require_admin)])
async def api_health_diet(b: int = 0, l: int = 0, d: int = 0, s: int = 0) -> dict:  # noqa: E741
    """Today's menu fitted to the owner's targets (code only); b/l/d/s rotate a meal to the next option."""
    from . import dietplan  # noqa: PLC0415
    return await asyncio.to_thread(dietplan.menu, memory, None, _swaps(b=b, l=l, d=d, s=s))


@app.post("/api/health/diet", dependencies=[Depends(require_admin)])
async def api_health_diet_act(body: dict) -> dict:
    """prefs (goal, eats, us and india cuisines, where); eat (meal b/l/d/s, the rotation the page shows)."""
    from . import dietplan  # noqa: PLC0415
    action = str(body.get("action") or "")
    swap = _swaps(**{m: (body.get("swap") or {}).get(m) for m in "blds"})
    try:
        if action == "prefs":
            await asyncio.to_thread(dietplan.set_prefs, memory, str(body.get("goal") or ""), body.get("eats") or [],
                                    body.get("us") or [], body.get("india") or [], str(body.get("where") or "auto"))
            text = "Saved."
        elif action == "eat":
            menu = await asyncio.to_thread(dietplan.menu, memory, None, swap)
            meal = next((x for x in menu["meals"] if x["meal"] == body.get("meal")), None)
            if meal is None:
                raise ToolError("That meal isn't on today's menu.")
            await asyncio.to_thread(dietplan.eat, memory, meal)
            text = f"{meal['name']} added to today's meals."
        else:
            raise HTTPException(400, "unknown action")
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    return {"text": text, **await asyncio.to_thread(dietplan.menu, memory, None, swap)}


def _body_all() -> dict:
    from . import activity, bodylog, healthnow, prevent  # noqa: PLC0415
    return {"now": healthnow.view(memory), "bp": bodylog.bp_view(memory), "body": bodylog.body_view(memory),
            "risk": prevent.estimate(memory, keep=False), "week": activity.week(memory),
            "targets": activity.targets(memory), "visits": _visits()}


def _visits() -> list[dict]:
    try:
        from . import msgplans  # noqa: PLC0415  sessions and visits the owner said they went to
        return msgplans.visits(memory, 120)[:12]
    except Exception:  # noqa: BLE001
        return []


@app.get("/api/health/body", dependencies=[Depends(require_admin)])
async def api_health_body() -> dict:
    """Your health now, blood pressure, weight and waist, the PREVENT risk and the week's activity (code only)."""
    return await asyncio.to_thread(_body_all)


@app.post("/api/health/body", dependencies=[Depends(require_admin)])
async def api_health_body_act(body: dict) -> dict:
    """bp (systolic, diastolic, pulse), bp_delete (id), weight/waist (value, unit), targets, strength (on: bool)."""
    from . import activity, bodylog  # noqa: PLC0415
    action, said = str(body.get("action") or ""), {}
    try:
        if action == "bp":
            said = await asyncio.to_thread(bodylog.add_bp, memory, body.get("systolic"), body.get("diastolic"),
                                           body.get("pulse"))
        elif action == "bp_delete":
            await asyncio.to_thread(bodylog.delete_bp, memory, int(body.get("id") or 0))
        elif action in ("weight", "waist"):
            await asyncio.to_thread(bodylog.add_measure, memory, action, body.get("value"), str(body.get("unit") or ""))
        elif action == "targets":
            await asyncio.to_thread(activity.set_targets, memory, body.get("targets") or {})
        elif action == "strength":
            await asyncio.to_thread(activity.log_strength if body.get("on", True) else activity.unlog_strength, memory)
        elif action == "forget":
            said = {"deleted": await asyncio.to_thread(bodylog.forget, memory)}
        else:
            raise HTTPException(400, "unknown action")
    except (ToolError, ValueError) as e:
        raise HTTPException(400, str(e)) from None
    if action == "bp":
        from . import prevent  # noqa: PLC0415  a new week's average may change the estimate: keep today's
        await asyncio.to_thread(prevent.estimate, memory)
    return {"said": said, **await asyncio.to_thread(_body_all)}


@app.post("/api/health/verdict", dependencies=[Depends(require_admin)])
async def api_health_verdict(body: dict) -> dict:
    """Is this product good for me? One serving judged by code against the owner's own numbers (foodverdict);
    keep=true also keeps it in the scanned list."""
    from . import foodverdict  # noqa: PLC0415
    food = body.get("food") if isinstance(body.get("food"), dict) else {}
    try:
        got = await asyncio.to_thread(foodverdict.judge, memory, food)
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    if body.get("keep"):
        got["id"] = await asyncio.to_thread(foodverdict.keep, memory, food, got["verdict"])
    return got


@app.get("/api/health/where", dependencies=[Depends(require_admin)])
async def api_health_where(scan: int = 0) -> dict:
    """After a scan: eating (log it) or shopping (the verdict only), by where the phone is, compared on the server
    with home, work and the places the owner marked (scanmeal); at home, by whether the scan is in My kitchen. The
    comparison sends the position nowhere."""
    from . import scanmeal  # noqa: PLC0415
    got = await asyncio.to_thread(scanmeal.where, memory, None, None, scan)
    return got | {"places": await asyncio.to_thread(scanmeal.places, memory)}


@app.post("/api/health/where", dependencies=[Depends(require_admin)])
async def api_health_where_act(body: dict) -> dict:
    """remember (kind store|eat, name): mark where the phone is now; forget (id, or all)."""
    from . import scanmeal  # noqa: PLC0415
    action = str(body.get("action") or "")
    try:
        if action == "remember":
            return {"places": await asyncio.to_thread(scanmeal.remember, memory, str(body.get("kind") or ""),
                                                       str(body.get("name") or ""))}
        if action == "forget":
            await asyncio.to_thread(scanmeal.forget_place, memory, int(body.get("id") or 0) or None)
            return {"places": await asyncio.to_thread(scanmeal.places, memory)}
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    raise HTTPException(400, "unknown action")


@app.get("/api/health/groceries", dependencies=[Depends(require_admin)])
async def api_health_groceries() -> dict:
    """The shopping list (the organiser's "shopping" list) and My kitchen, judged again with today's numbers."""
    from . import groceries  # noqa: PLC0415
    return await asyncio.to_thread(groceries.lists, memory)


@app.get("/api/health/groceries/deals", dependencies=[Depends(require_admin)])
async def api_health_grocery_deals(scan: int = 0, q: str = "") -> dict:
    """Lower prices seen lately for a scanned product (scan) or words (q): store emails and order prices in the price
    book, each with the store's own link."""
    from . import foodverdict, groceries  # noqa: PLC0415
    name, brand = q[:120], ""
    if scan:
        foodverdict._ready(memory)
        row = memory.db.execute("SELECT name, brand FROM food_scans WHERE id = ?", (scan,)).fetchone()
        if row:
            name, brand = row["name"], row["brand"] or ""
    return {"deals": await asyncio.to_thread(groceries.deals_for, memory, name, brand) if name else []}


@app.post("/api/health/groceries", dependencies=[Depends(require_admin)])
async def api_health_groceries_act(body: dict) -> dict:
    """buy (text, who), unbuy (id), bought (id: ticked by hand); keep (scan, anyway, who): a scan into My kitchen,
    ticking off the list; ate (id): a serving into the meal for the time; finished (id); people (names): the household;
    who (id, who); expires (id, date or days, how read|set)."""
    from . import groceries  # noqa: PLC0415
    action, n = str(body.get("action") or ""), int(body.get("id") or 0)
    try:
        if action == "buy":
            return {"to_buy": await asyncio.to_thread(groceries.add_buy, memory, str(body.get("text") or ""),
                                                      str(body.get("who") or ""))}
        if action == "people":
            names = body.get("names") if isinstance(body.get("names"), list) else []
            return {"people": await asyncio.to_thread(groceries.set_people, memory, names)}
        if action == "who":
            return {"kitchen": await asyncio.to_thread(groceries.set_who, memory, n, str(body.get("who") or ""))}
        if action == "expires":
            days = body.get("days")
            return {"kitchen": await asyncio.to_thread(
                groceries.set_expires, memory, n, str(body.get("date") or ""),
                int(days) if isinstance(days, (int, float)) and not isinstance(days, bool) else None,
                str(body.get("how") or "set"))}
        if action == "unbuy":
            return {"to_buy": await asyncio.to_thread(groceries.remove_buy, memory, n)}
        if action == "bought":
            return await asyncio.to_thread(groceries.bought, memory, n)
        if action == "keep":
            return await asyncio.to_thread(groceries.keep, memory, int(body.get("scan") or 0), bool(body.get("anyway")),
                                           body.get("who") if isinstance(body.get("who"), str) else None,
                                           str(body.get("expires") or "")[:10])
        if action == "ate":
            return await asyncio.to_thread(groceries.ate, memory, n)
        if action == "finished":
            return {"kitchen": await asyncio.to_thread(groceries.finish, memory, n)}
        if action == "add":  # typed: "eggs x12, milk use by Friday, spinach for Ishaan"
            items = groceries.parse_items(str(body.get("text") or "")[:1000], groceries.people(memory))
            got = await asyncio.to_thread(groceries.add_by_name, memory, items)
            return got | {"said": groceries.said(got)}
        if action == "refood":  # the right USDA food for an item added by name
            food = body.get("food") if isinstance(body.get("food"), dict) else {}
            return {"kitchen": await asyncio.to_thread(groceries.refood, memory, n, food)}
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    raise HTTPException(400, "unknown action")


@app.get("/api/health/ontrack", dependencies=[Depends(require_admin)])
async def api_health_ontrack() -> dict:
    """Today's fat, saturated fat, sodium, added sugar and ultra-processed foods against the owner's limits, what to
    change, and a lighter next meal from the day's menus. Code only (scanmeal)."""
    from . import scanmeal  # noqa: PLC0415
    return await asyncio.to_thread(scanmeal.ontrack, memory)


@app.get("/api/health/scans", dependencies=[Depends(require_admin)])
async def api_health_scans() -> dict:
    """The products the owner scanned, each judged again with today's numbers."""
    from . import foodverdict  # noqa: PLC0415
    return {"scans": await asyncio.to_thread(foodverdict.scans, memory)}


@app.post("/api/health/scans", dependencies=[Depends(require_admin)])
async def api_health_scans_act(body: dict) -> dict:
    """compare (ids), delete (id) or forget (all); eat (id, servings), uneat (meal), recount (meal, servings)."""
    from . import foodverdict, groceries, scanmeal  # noqa: PLC0415
    action = str(body.get("action") or "")
    try:
        if action == "compare":
            ids = [int(i) for i in body.get("ids") or [] if str(i).isdigit()][:6]
            return await asyncio.to_thread(foodverdict.compare, memory, ids)
        if action == "eat":  # a scan noted as eaten (label servings), in the meal for the time of day
            got = await asyncio.to_thread(scanmeal.eat, memory, int(body.get("id") or 0), body.get("servings") or 1,
                                          None, "", None, True)
            if got.get("again"):  # the same scan a moment ago: that meal, counted once
                return got
            return got | {"from_kitchen": await asyncio.to_thread(groceries.note_eaten, memory, int(body.get("id") or 0))}
        if action == "uneat":
            return await asyncio.to_thread(scanmeal.uneat, memory, int(body.get("meal") or 0))
        if action == "recount":
            return await asyncio.to_thread(scanmeal.recount, memory, int(body.get("meal") or 0), body.get("servings") or 1)
        if action in ("delete", "forget"):
            n = await asyncio.to_thread(foodverdict.forget, memory, int(body.get("id") or 0) if action == "delete" else None)
            return {"deleted": n, "scans": await asyncio.to_thread(foodverdict.scans, memory)}
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    raise HTTPException(400, "unknown action")


@app.post("/api/health/fit", dependencies=[Depends(require_admin)])
async def api_health_fit(body: dict) -> dict:
    """Does this food, at this portion, fit the owner's goal and plan? Worked out by code on the server (dietcheck)."""
    from . import dietcheck  # noqa: PLC0415
    per100 = body.get("per100") if isinstance(body.get("per100"), dict) else {}
    allergens = body.get("allergens") if isinstance(body.get("allergens"), list) else []
    try:
        return await asyncio.to_thread(dietcheck.check, memory, str(body.get("what") or ""), per100, body.get("grams"),
                                       str(body.get("ingredients") or ""), allergens)
    except ToolError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/papers", dependencies=[Depends(require_admin)])
async def api_papers(q: str = "", source: str = "", offset: int = 0) -> dict:
    """The paper library: every research paper Buddy found, from every source, kept until the owner deletes it."""
    from . import paperlib  # noqa: PLC0415
    try:
        return await asyncio.to_thread(paperlib.search, memory, q[:120], source, 30, offset)
    except ToolError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/research", dependencies=[Depends(require_admin)])
async def api_research(view: str = "", collection: str = "", q: str = "", kind: str = "", full: bool = False,
                       offset: int = 0, key: str = "") -> dict:
    """The research library: its collections and progress, papers (view=papers), or one paper (key)."""
    from . import researchlib  # noqa: PLC0415
    try:
        if key:
            return await asyncio.to_thread(researchlib.paper, memory, key[:300])
        if view == "papers":
            return await asyncio.to_thread(researchlib.papers, memory, collection, q[:120], kind[:40], full, offset)
        if view == "yours":  # worth reading this week, the owner's topics, the papers they added
            from . import researchadd  # noqa: PLC0415
            return {"digest": researchadd.digest(memory), "topics": researchadd.topics(memory),
                    "mine": researchadd.mine(memory), "collections": [{"key": k, "title": c["title"]}
                                                                     for k, c in researchlib.COLLECTIONS.items()]}
        return await asyncio.to_thread(researchlib.status, memory)
    except ToolError as e:
        raise HTTPException(400, str(e)) from None


@app.post("/api/research/pdf", dependencies=[Depends(require_admin)])
async def api_research_pdf(request: Request, name: str = "paper.pdf", collection: str = "") -> dict:
    """A paper's PDF the owner downloaded themselves (the raw file is the body): looked up by the DOI in it, kept
    encrypted for them, and searched with the rest of the research library."""
    from . import library as lib_module, researchadd  # noqa: PLC0415
    data = await request.body()
    if len(data) > lib_module.MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="That file is over 25 MB.")
    if not data.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="That isn't a PDF.")
    try:
        return await asyncio.to_thread(researchadd.add_pdf, memory, name[:120], data, collection[:40])
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/research/evidence", dependencies=[Depends(require_admin)])
async def api_research_evidence(q: str = "", area: str = "health") -> dict:
    """The strongest papers in the research library on a recommendation's topic (its words, never the owner's
    numbers), for "What the research says": health, money, invest or travel. Code only."""
    from . import researchlib  # noqa: PLC0415
    papers = await asyncio.to_thread(researchlib.evidence_for, memory, q[:120], 3,
                                     researchlib.AREAS.get(area, researchlib.HEALTH_COLLECTIONS))
    return {"topic": q[:120], "papers": papers,
            "note": "The strongest papers in your research library on this topic (guidelines and meta-analyses "
                    "first), found by Buddy's code. " + ("The recommendation itself follows the guidelines and your "
                    "own numbers" if area == "health" else "The recommendation itself is worked out by Buddy's code "
                    "from your own figures") + "; research describes groups of people, not you."}


@app.get("/api/research/ideas", dependencies=[Depends(require_admin)])
async def api_research_ideas() -> dict:
    """This month's ideas from research for money, investing and travel (each with the papers it rests on)."""
    from . import researchlib  # noqa: PLC0415
    return await asyncio.to_thread(researchlib.ideas_view, memory)


@app.post("/api/research", dependencies=[Depends(require_admin)])
async def api_research_act(body: dict) -> dict:
    """summarise (key), answer (question, collection), pause, resume, grow (one night's round now); the owner's
    own: add (text: a DOI or link, collection?), add_topic / remove_topic / restore_topic (collection, topic),
    digest (make this week's now)."""
    from . import researchlib, researchadd  # noqa: PLC0415
    action = str(body.get("action") or "")
    try:
        if action == "add":
            return await asyncio.to_thread(researchadd.add, memory, str(body.get("text") or "")[:600],
                                           str(body.get("collection") or "")[:40])
        if action in ("add_topic", "remove_topic", "restore_topic"):
            said = await asyncio.to_thread(getattr(researchadd, action), memory, str(body.get("collection") or "")[:40],
                                           str(body.get("topic") or "")[:80])
            return {"said": said, "topics": researchadd.topics(memory)}
        if action == "digest":
            return await asyncio.to_thread(researchadd.make_digest, memory)
        if action == "summarise":
            return await researchlib.summarise(memory, str(body.get("key") or "")[:300])
        if action == "answer":
            return await researchlib.answer(memory, str(body.get("question") or "")[:500],
                                            str(body.get("collection") or "")[:40])
        if action in ("pause", "resume"):
            researchlib.set_paused(memory, action == "pause")
            return await asyncio.to_thread(researchlib.status, memory)
        if action == "dismiss_idea":
            return await asyncio.to_thread(researchlib.dismiss_idea, memory, int(body.get("n") or 0))
        if action == "to_lab":  # "Make a strategy": read into a rule now, replayed; it waits for the owner's yes
            from . import labtool  # noqa: PLC0415
            return await labtool.make(memory, str(body.get("key") or "")[:300], deliver)
        if action == "grow":
            async def round_now() -> None:
                try:
                    await asyncio.to_thread(researchlib.nightly, memory)
                except Exception:
                    log.exception("research library: round failed")
            asyncio.create_task(round_now())
            return {"started": True, **(await asyncio.to_thread(researchlib.status, memory))}
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    raise HTTPException(400, "unknown action")


@app.post("/api/papers", dependencies=[Depends(require_admin)])
async def api_papers_act(body: dict) -> dict:
    """forget (one paper by its key) or forget_all."""
    from . import paperlib  # noqa: PLC0415
    action = str(body.get("action") or "")
    if action == "forget" and str(body.get("key") or ""):
        n = await asyncio.to_thread(paperlib.forget, memory, str(body["key"])[:300])
    elif action == "forget_all":
        n = await asyncio.to_thread(paperlib.forget, memory, "")
    else:
        raise HTTPException(400, "unknown action")
    return {"deleted": n}


@app.get("/api/health/research", dependencies=[Depends(require_admin)])
async def api_health_research(pmid: str = "") -> dict:
    """The research digest (topics, papers by evidence), or one paper's abstract with pmid."""
    from . import evidence  # noqa: PLC0415
    try:
        if pmid:
            return await asyncio.to_thread(evidence.abstract, memory, pmid)
        return await asyncio.to_thread(evidence.view, memory)
    except ToolError as e:
        raise HTTPException(400, str(e)) from None


@app.post("/api/health/research", dependencies=[Depends(require_admin)])
async def api_health_research_act(body: dict) -> dict:
    """topics (presets, custom, strong, people), then a first look; refresh (at most hourly)."""
    from . import evidence  # noqa: PLC0415
    action = str(body.get("action") or "")
    try:
        if action == "topics":
            await asyncio.to_thread(evidence.choose, memory, body.get("presets") or [], body.get("custom") or [],
                                    body.get("strong", True) is not False, body.get("people", True) is not False)
            got = await asyncio.to_thread(evidence.refresh, memory)
        elif action == "refresh":
            got = await asyncio.to_thread(evidence.refresh_now, memory)
        else:
            raise HTTPException(400, "unknown action")
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    text = f"{got['found']} papers, {got['new']} new." if got["found"] else "Nothing new in the last %d days." % got["days"]
    return {"text": text, **await asyncio.to_thread(evidence.view, memory)}


@app.get("/api/health/facts", dependencies=[Depends(require_admin)])
async def api_health_facts(kind: str, q: str = "") -> dict:
    """Public facts the owner looks up: food (USDA), supplement (NIH label database), label (one supplement's
    label by its number), medicine (openFDA). Only the words typed go out."""
    from . import foodfacts  # noqa: PLC0415
    try:
        if kind == "food":
            return {"foods": await asyncio.to_thread(foodfacts.foods, memory, q),
                    "source": "USDA FoodData Central (public domain)"}
        if kind == "barcode":  # foods, key (to remember a name under), label: named | store | ""
            return await asyncio.to_thread(foodfacts.scanned, memory, q)
        if kind == "supplement":
            return {"products": await asyncio.to_thread(foodfacts.supplements, memory, q),
                    "source": "NIH Office of Dietary Supplements, Dietary Supplement Label Database"}
        if kind == "label":
            return await asyncio.to_thread(foodfacts.label, memory, q)
        if kind == "medicine":
            return await asyncio.to_thread(foodfacts.medicine, memory, q)
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    raise HTTPException(400, "unknown kind")


@app.get("/api/health/checkups", dependencies=[Depends(require_admin)])
async def api_health_checkups() -> dict:
    """The screenings that apply to the owner, what to ask about, and where their numbers sit (shown to them only)."""
    from . import prevention  # noqa: PLC0415
    return await asyncio.to_thread(prevention.view, memory)


@app.post("/api/health/checkups", dependencies=[Depends(require_admin)])
async def api_health_checkups_act(body: dict) -> dict:
    """profile (the owner's answers); done (key, month YYYY-MM, method); undo (key); forget (confirm: true)."""
    from . import prevention  # noqa: PLC0415
    action = str(body.get("action") or "")
    try:
        if action == "profile":
            await asyncio.to_thread(prevention.save_profile, memory, body.get("answers") or {})
            text = "Saved."
        elif action == "done":
            text = await asyncio.to_thread(prevention.mark_done, memory, str(body.get("key") or ""),
                                           str(body.get("month") or ""), str(body.get("method") or ""))
        elif action == "undo":
            text = await asyncio.to_thread(prevention.unmark, memory, str(body.get("key") or ""))
        elif action == "forget" and body.get("confirm") is True:
            text = await asyncio.to_thread(prevention.forget, memory)
        else:
            raise HTTPException(400, "unknown action")
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    return {"text": text, **await asyncio.to_thread(prevention.view, memory)}


@app.get("/api/health/mood", dependencies=[Depends(require_admin)])
async def api_health_mood(days: int = 30) -> dict:
    """The owner's mood and stress journal (their own entries; shown to them only)."""
    from . import moodlog  # noqa: PLC0415
    return await asyncio.to_thread(moodlog.view, memory, max(1, min(int(days), 365)))


@app.post("/api/health/mood", dependencies=[Depends(require_admin)])
async def api_health_mood_act(body: dict) -> dict:
    """add (mood, stress, energy 1-5, tags, note); delete (id); forget (confirm: true)."""
    from . import moodlog  # noqa: PLC0415
    action = str(body.get("action") or "add")
    try:
        if action == "add":
            await asyncio.to_thread(moodlog.add, memory, body.get("mood"), body.get("stress"), body.get("energy"),
                                    body.get("tags") or [], str(body.get("note") or ""), str(body.get("day") or ""))
            text = "Noted."
        elif action == "delete":
            text = await asyncio.to_thread(moodlog.delete, memory, int(body.get("id") or 0))
        elif action == "forget" and body.get("confirm") is True:
            text = await asyncio.to_thread(moodlog.forget, memory)
        elif action == "checkin":  # the evening check-in in chat, on or off
            from . import checkin  # noqa: PLC0415
            await asyncio.to_thread(checkin.switch, memory, body.get("on") is True)
            text = f"The evening check-in is {'on' if body.get('on') is True else 'off'}."
        else:
            raise HTTPException(400, "unknown action")
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    return {"text": text, **await asyncio.to_thread(moodlog.view, memory)}


@app.get("/api/health/patterns", dependencies=[Depends(require_admin)])
async def api_health_patterns() -> dict:
    """What the personal model last learned (patterns and models; no daily values). Shown to the owner only."""
    from . import healthmodel  # noqa: PLC0415
    return {"latest": healthmodel.latest(memory)}


@app.post("/api/health/patterns", dependencies=[Depends(require_admin)])
async def api_health_patterns_act(body: dict) -> dict:
    """learn: now; forget (confirm: true): every run kept."""
    from . import healthmodel  # noqa: PLC0415
    action = str(body.get("action") or "")
    if action == "learn":
        return {"latest": await asyncio.to_thread(healthmodel.learn, memory)}
    if action == "forget" and body.get("confirm") is True:
        await asyncio.to_thread(healthmodel.forget, memory)
        return {"latest": {}, "text": "Forgot what was learned. It learns again on Sunday night, or when you ask."}
    raise HTTPException(400, "unknown action")


@app.get("/api/health/sources", dependencies=[Depends(require_admin)])
async def api_health_sources() -> dict:
    """Where the owner's health data comes from: each source's state, syncs, what it sends and how it's obtained."""
    from . import healthrecords  # noqa: PLC0415
    return {"sources": await asyncio.to_thread(healthrecords.sources, memory)}


@app.post("/api/health/sources", dependencies=[Depends(require_admin)])
async def api_health_source_act(body: dict) -> dict:
    """Sync a source now, delete what it gave Buddy, or disconnect it (the last two only with confirm: true)."""
    from . import connecthub, healthrecords  # noqa: PLC0415
    action, connector = str(body.get("action") or ""), str(body.get("connector") or "")
    if connector not in connecthub.SOURCES or action not in ("sync", "forget", "disconnect"):
        raise HTTPException(400, "unknown source or action")
    if action != "sync" and body.get("confirm") is not True:
        raise HTTPException(400, "confirm first")
    job = {"sync": connecthub.sync_now, "forget": connecthub.forget, "disconnect": connecthub.disconnect}[action]
    try:
        text = await asyncio.to_thread(job, memory, connector)
    except Exception as e:  # the source's own words (Oura refused, not connected): said on the page
        log.info("health source %s %s: %s", connector, action, type(e).__name__)
        text = f"That didn't work: {str(e)[:200]}"
    return {"text": text, "sources": await asyncio.to_thread(healthrecords.sources, memory)}


@app.get("/api/money/in-out", dependencies=[Depends(require_admin)])
async def api_money_in_out(period: str = "this_month") -> dict:
    """Money in and out for each linked card and bank account."""
    from . import ledger  # noqa: PLC0415
    try:
        return await asyncio.to_thread(ledger.flow, memory, period)
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/refunds", dependencies=[Depends(require_admin)])
async def api_refunds(days: int = 180) -> dict:
    """Money back on the cards (refunds, statement credits), refunds the owner is waiting for, and which cards
    Buddy can't see refunds for."""
    from . import refunds  # noqa: PLC0415

    def page() -> dict:
        posted = refunds.match(memory)  # said here, on the page, since it's open
        return {"credits": refunds.credits(memory, days)[:100], "owed": refunds.owed(memory),
                "coverage": refunds.coverage(memory), "posted": posted}
    return await asyncio.to_thread(page)


@app.post("/api/refunds", dependencies=[Depends(require_admin)])
async def api_refunds_act(body: dict) -> dict:
    """expect (merchant, amount, card, by, note), received (id), cancel (id)."""
    from . import refunds  # noqa: PLC0415
    act = str(body.get("action") or "")
    try:
        if act == "expect":
            await asyncio.to_thread(refunds.expect, memory, str(body.get("merchant") or ""), body.get("amount"),
                                    "USD", str(body.get("card") or ""), str(body.get("by") or ""),
                                    str(body.get("note") or ""))
        elif act in ("received", "cancel"):
            await asyncio.to_thread(getattr(refunds, act), memory, int(body.get("id") or 0))
        else:
            raise HTTPException(400, "unknown action")
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return await api_refunds()


@app.get("/api/security", dependencies=[Depends(require_admin)])
async def api_security() -> dict:
    from . import securitywatch
    return await asyncio.to_thread(securitywatch.report, memory)


@app.post("/api/security/scan", dependencies=[Depends(require_admin)])
async def api_security_scan() -> dict:
    from . import securitywatch
    got = await asyncio.to_thread(securitywatch.scan, memory)
    return {"new": len(got["new"]), "fixed": len(got["fixed"]),
            **await asyncio.to_thread(securitywatch.report, memory)}


@app.post("/api/security/device", dependencies=[Depends(require_admin)])
async def api_security_device(body: dict) -> dict:
    """The Buddy app, on opening: the phone's security patch date and web view version (no personal data), so an
    exploited flaw the phone's own update has fixed doesn't stay open on the Security page."""
    from . import securitywatch
    return {"device": await asyncio.to_thread(securitywatch.set_device, memory, body or {})}


@app.post("/api/security/service", dependencies=[Depends(require_admin)])
async def api_security_service(body: dict) -> dict:
    """Disconnect or reconnect one outside service (the owner's own tap on the Security page)."""
    from . import gateway, securitywatch
    try:
        text = gateway.set_off(memory, str(body.get("name") or ""), bool(body.get("off")), "from the Security page")
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"text": text, **await asyncio.to_thread(securitywatch.report, memory)}


@app.post("/api/security/accept", dependencies=[Depends(require_admin)])
async def api_security_accept(body: dict) -> dict:
    from . import securitywatch
    try:
        text = await asyncio.to_thread(securitywatch.accept, memory, body.get("id"), str(body.get("reason") or ""))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"text": text, **await asyncio.to_thread(securitywatch.report, memory)}


@app.get("/api/intel/strategies", dependencies=[Depends(require_admin)])
async def api_intel_strategies() -> dict:
    """The strategy repository: every collected investment strategy by family, with its source and its tests."""
    from . import stratrepo  # noqa: PLC0415
    return await asyncio.to_thread(stratrepo.view, memory)


@app.post("/api/intel/strategies", dependencies=[Depends(require_admin)])
async def api_intel_strategies_do(body: dict) -> dict:
    """discover: read the public directory of strategy papers and queue the ones daily data can test."""
    from . import stratrepo  # noqa: PLC0415
    if body.get("action") != "discover":
        raise HTTPException(status_code=400, detail="Unknown action.")
    try:
        got = await asyncio.to_thread(stratrepo.discover, memory)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"The paper list could not be read: {str(e)[:160]}") from e
    return {"text": f"{got['found']} testable papers in the list; {got['added']} new in the research queue "
                    "(Money, Invest, Trading). Nothing is read into a rule or traded until you pick one.",
            **await asyncio.to_thread(stratrepo.view, memory)}


@app.get("/api/intel/predict", dependencies=[Depends(require_admin)])
async def api_intel_predict() -> dict:
    """The three prediction engines: what each learns from, its judged calls, and whether a tested model is in use."""
    from . import factors
    return await asyncio.to_thread(factors.overview, memory)


_history_job: asyncio.Task | None = None


async def _load_history() -> None:
    """Collect the past records, replay the rules, then train the theme model if there is enough."""
    from . import modeltrain, themes
    try:
        got = await asyncio.to_thread(themes.backfill, memory)
        text = (f"History loaded: {got['records']} past records and {got['events']} past events with their results.")
        if modeltrain.readiness(memory, "theme")["train_now"]:
            text += " || " + modeltrain.message("theme", await modeltrain.train(memory, "theme")).split(" || ")[-1]
        await deliver("news", text, topic="news:themes")
    except Exception:
        log.exception("loading the theme history failed")


@app.post("/api/intel/predict", dependencies=[Depends(require_admin)])
async def api_intel_predict_do(body: dict) -> dict:
    """{history: true} loads the past records and replays the rules (runs in the background, once at a time)."""
    global _history_job
    from . import factors
    if body.get("history"):
        if _history_job and not _history_job.done():
            text = "The history is already loading. It takes a while; Buddy will message when it is done."
        else:
            _history_job = asyncio.create_task(_load_history())
            text = "Loading the history in the background. It takes a while; Buddy will message when it is done."
    else:
        raise HTTPException(400, "Nothing to do.")
    return {"text": text, **await asyncio.to_thread(factors.overview, memory)}


@app.get("/api/maestro", dependencies=[Depends(require_admin)])
async def api_orchestra() -> dict:
    """Buddy Maestro: every AI provider, what each may see, which does each job, spending and test results."""
    from . import maestro
    return await asyncio.to_thread(maestro.page, memory)


@app.get("/api/maestro/usage", dependencies=[Depends(require_admin)])
async def api_maestro_usage(days: int = 30, component: str = "", purpose: str = "", since_reset: int = 0) -> dict:
    """Buddy Maestro's spending view: totals, by day, by component, and the drill-down to single requests."""
    from . import maestro_usage
    try:
        return await asyncio.to_thread(maestro_usage.view, memory, days, component, purpose, None, bool(since_reset))
    except ToolError as e:
        raise HTTPException(400, str(e)) from None


@app.post("/api/maestro/usage", dependencies=[Depends(require_admin)])
async def api_maestro_usage_reset(body: dict) -> dict:
    """{reset: true} marks now as the start of 'since reset'; {clear: true} removes the mark. Nothing is deleted."""
    from . import maestro_usage
    if body.get("reset"):
        text = maestro_usage.reset(memory)
    elif body.get("clear"):
        text = maestro_usage.clear_reset(memory)
    else:
        raise HTTPException(400, "Nothing to do.")
    return {"text": text, **await asyncio.to_thread(maestro_usage.view, memory, 30, "", "", None, bool(body.get("reset")))}


@app.get("/api/maestro/models", dependencies=[Depends(require_admin)])
async def api_maestro_models(task: str = "", q: str = "", limit: int = 12) -> dict:
    """The model finder: models that suit a task or match a search, with prices from the public list."""
    from . import maestro
    if not maestro.catalog(memory)["models"]:
        try:
            await asyncio.to_thread(maestro.refresh_catalog, memory)
        except Exception as e:
            raise HTTPException(502, f"The public price list could not be read ({type(e).__name__}).") from None
    return await asyncio.to_thread(maestro.find, memory, task, q, limit)


@app.post("/api/maestro", dependencies=[Depends(require_admin)])
async def api_orchestra_set(body: dict) -> dict:
    """Set a job's model ({job, choice}), the monthly limit ({cap}), run the test on a choice ({test}), add a
    provider ({add: {name, base, model, price_in, price_out}}) or remove one ({remove: name})."""
    from . import maestro
    try:
        if body.get("test"):
            got = await maestro.test(memory, str(body["test"]))
            text = f"{got['title']}: {got['right']} of {got['headlines']} right, ${got['usd']:.4f}, {got['seconds']:.0f} seconds."
        elif "cap" in body:
            text = maestro.set_cap(memory, body.get("cap"))
        elif body.get("add"):
            new = body["add"] if isinstance(body["add"], dict) else {}
            text = maestro.add_provider(memory, new.get("name"), new.get("base"), new.get("model"),
                                          new.get("price_in") or 0, new.get("price_out") or 0, new.get("title") or "")
        elif body.get("remove"):
            text = maestro.remove_provider(memory, str(body["remove"]))
        elif body.get("check"):
            got = await asyncio.to_thread(maestro.check_key, memory, str(body["check"]))
            return {"text": got["says"], "checked": got, **await asyncio.to_thread(maestro.page, memory)}
        elif body.get("refresh"):
            got = await asyncio.to_thread(maestro.refresh_catalog, memory)
            text = f"The price list now has {len(got['models'])} models."
        else:
            text = maestro.set_choice(memory, str(body.get("job") or ""), str(body.get("choice") or ""))
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    return {"text": text, **await asyncio.to_thread(maestro.page, memory)}


@app.get("/api/invest/themes", dependencies=[Depends(require_admin)])
async def api_invest_themes() -> dict:
    """The Intelligence Platform's evidence joined to the market: themes, pattern events, the practice record."""
    from . import themes
    return await asyncio.to_thread(themes.page, memory)


_positioning_read: asyncio.Task | None = None
POSITIONING_KEY = "positioning:read_status"


@app.get("/api/invest/positioning", dependencies=[Depends(require_admin)])
async def api_invest_positioning() -> dict:
    """Who holds the futures (CFTC, weekly) and short selling in the watchlist (FINRA, personal use only)."""
    from . import cftc, finra  # noqa: PLC0415

    def both() -> dict:
        return {"cftc": cftc.page(memory), "finra": finra.page(memory),
                "reading": bool(_positioning_read and not _positioning_read.done()),
                "status": json.loads(memory.get(POSITIONING_KEY) or "{}")}
    return await asyncio.to_thread(both)


@app.post("/api/invest/positioning/read", dependencies=[Depends(require_admin)])
async def api_invest_positioning_read() -> dict:
    """Read both now, in the background (FINRA's first read is a month of daily files, about a minute)."""
    global _positioning_read
    from . import cftc, finra  # noqa: PLC0415
    if _positioning_read and not _positioning_read.done():
        return {"reading": True}

    def read() -> None:
        said = {"at": datetime.now(timezone.utc).isoformat()}
        for name, job in (("cftc", lambda: cftc.pull(memory)),
                          ("finra", lambda: {"volume": finra.pull_volume(memory),
                                             "interest": finra.pull_interest(memory)})):
            try:
                said[name] = job()
            except Exception as e:  # one service down: the other is still read, and the page says which
                said[name] = {"failed": str(e)[:200]}
        memory.set(POSITIONING_KEY, json.dumps(said))
    _positioning_read = asyncio.create_task(asyncio.to_thread(read))
    return {"reading": True}


@app.get("/api/invest/practice", dependencies=[Depends(require_admin)])
async def api_invest_practice(fresh: int = 0) -> dict:
    """Buddy's paper trades with their reasons, the day's moves across markets, and how crypto moves with them."""
    from . import crossmarket
    return await asyncio.to_thread(crossmarket.dashboard, memory, None, bool(fresh))


@app.post("/api/invest/watch", dependencies=[Depends(require_admin)])
async def api_invest_watch(body: dict) -> dict:
    """add (symbol) · remove (symbol): the watchlist, scanned every weekday."""
    from . import invest
    from .markets import Markets
    mk = Markets(memory)
    try:
        if body.get("action") == "add":
            text = mk.watch(str(body.get("symbol") or ""))
        elif body.get("action") == "remove":
            text = mk.unwatch(str(body.get("symbol") or ""))
        else:
            raise ToolError("Unknown action.")
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "text": text, "watchlist": await asyncio.to_thread(invest.watchlist, memory, mk)}


@app.post("/api/invest/lab", dependencies=[Depends(require_admin)])
async def api_invest_lab() -> dict:
    """Run the strategy lab now (it also runs by itself each weekday morning): close and open its paper trades."""
    from . import stratlab  # noqa: PLC0415
    ran = await asyncio.to_thread(stratlab.run, memory)
    lab = await asyncio.to_thread(stratlab.view, memory)
    return {"ran": ran, "said": stratlab.said(ran, len(lab["open"])), "lab": lab}


@app.get("/api/portfolio", dependencies=[Depends(require_admin)])
async def api_portfolio(view: str = "") -> dict:
    """My portfolio (portfolio.py): the $100,000 paper pot, its positions, mix and closed trades, the lab apart.
    view=card: the Home card, from the kept prices only."""
    from . import portfolio  # noqa: PLC0415
    if view == "card":
        return {"card": await asyncio.to_thread(portfolio.card, memory)}
    return {"portfolio": await asyncio.to_thread(portfolio.view, memory)}


@app.get("/api/invest/pros", dependencies=[Depends(require_admin)])
async def api_invest_pros() -> dict:
    """Copy the pros (pros.py): the tracked firms' latest 13F filings and what several of them bought."""
    from . import pros  # noqa: PLC0415
    return {"pros": await asyncio.to_thread(pros.view, memory)}


@app.post("/api/invest/pros", dependencies=[Depends(require_admin)])
async def api_invest_pros_do(body: dict) -> dict:
    """refresh: read new filings now (in the background) · add (cik, name?) · remove (cik)."""
    from . import pros  # noqa: PLC0415
    action = body.get("action")
    try:
        if action == "refresh":
            async def run_refresh() -> None:
                try:
                    got = await asyncio.to_thread(pros.refresh, memory)
                    log.info("pros: %d new filings", got["new_filings"])
                except Exception:
                    log.exception("reading the pros' filings failed")
            asyncio.create_task(run_refresh())
            text = "Reading the firms' 13F filings at the SEC: the first time takes a few minutes. Refresh to see them."
        elif action == "add":
            text = pros.add_fund(memory, str(body.get("cik") or ""), str(body.get("name") or ""))
        elif action == "remove":
            text = pros.remove_fund(memory, str(body.get("cik") or ""))
        else:
            raise HTTPException(status_code=400, detail="Unknown action.")
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"text": text, "pros": await asyncio.to_thread(pros.view, memory)}


@app.get("/api/invest/model-export", dependencies=[Depends(require_admin)])
async def api_invest_model_export():
    """The strategy lab's model and the rows it learns from, as a zip: model.json (its weights, tests and result),
    rows.csv (each closed lab trade or tracked pick: when, its figures, whether it made money after costs, the
    market then) and README.txt. Public market figures and pretend trades only: nothing about the owner."""
    import csv  # noqa: PLC0415
    import io  # noqa: PLC0415
    import zipfile  # noqa: PLC0415
    from . import modeltrain, stratlab  # noqa: PLC0415

    def build() -> bytes:
        rows = stratlab.model_rows(memory)
        names = sorted({k for r in rows for k in r["x"]})
        table = io.StringIO()
        w = csv.writer(table)
        w.writerow(["when", "opened", "made_money", "regime", *names])
        for r in rows:
            w.writerow([r["when"], r.get("opened", ""), r["y"], r.get("regime", ""), *[r["x"].get(n, "") for n in names]])
        last = modeltrain.latest(memory, "lab")
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("model.json", json.dumps(last or {"status": "not trained yet"}, indent=1, default=str))
            z.writestr("rows.csv", table.getvalue())
            z.writestr("README.txt", "Buddy's strategy-lab model and its training rows.\n"
                       "rows.csv: one row per closed lab trade or tracked pick (live and replayed over past prices): "
                       "the figures it was opened on, the rule (rule_* = 1), the market then, and made_money "
                       "(1 if it made money after the 0.2% costs).\n"
                       "model.json: the latest training run: its status, the tests it passed or failed, and the "
                       "model's weights.\nPublic market figures and pretend trades only.\n")
        return out.getvalue()
    from fastapi.responses import Response  # noqa: PLC0415
    data = await asyncio.to_thread(build)
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="buddy-lab-model.zip"'})


@app.get("/api/invest/readiness", dependencies=[Depends(require_admin)])
async def api_invest_readiness() -> dict:
    """Ready for real money? Each paper-trading rule against the tests, worked out by code (readiness.py)."""
    from . import readiness  # noqa: PLC0415
    return {"readiness": await asyncio.to_thread(readiness.check, memory)}


@app.get("/api/invest/lab", dependencies=[Depends(require_admin)])
async def api_invest_lab_view() -> dict:
    from . import stratlab  # noqa: PLC0415
    lab = await asyncio.to_thread(stratlab.view, memory)
    return {"lab": lab, "ideas": await asyncio.to_thread(stratlab.ideas, memory, None, lab["strategies"])}


@app.get("/api/invest/newsdesk", dependencies=[Depends(require_admin)])
async def api_invest_newsdesk() -> dict:
    """The stories behind the companies Buddy is acting on, their source ratings, and the paid slot's record."""
    from . import newsdesk  # noqa: PLC0415
    return {"newsdesk": await asyncio.to_thread(newsdesk.view, memory)}


@app.post("/api/invest/newsdesk", dependencies=[Depends(require_admin)])
async def api_invest_newsdesk_do(body: dict) -> dict:
    """limit (calls): the month's limit on paid checks · review: look for unclear stories now."""
    from . import newsdesk  # noqa: PLC0415
    text = ""
    if body.get("action") == "limit":
        try:
            text = f"At most {newsdesk.set_cap(memory, int(body.get('calls')))} paid checks a month."
        except (TypeError, ValueError) as e:
            raise HTTPException(status_code=400, detail="Give the limit as a number.") from e
    elif body.get("action") == "review":
        got = await asyncio.to_thread(newsdesk.review, memory)
        text = (f"{got['stories']} stories on {got['companies']} companies; {got['unclear']} newly unclear: "
                f"{got['settled']} settled by the free model, {got['free']} confirmed by free news, "
                f"{got['asked']} checked with a paid-slot service, "
                f"{got['would_ask']} noted as would have asked.")
    return {"text": text, "newsdesk": await asyncio.to_thread(newsdesk.view, memory)}


@app.get("/api/invest/lab/setup", dependencies=[Depends(require_admin)])
async def api_invest_lab_setup() -> dict:
    """What the trading engine's data holds, source by source, and how each last load went."""
    from . import labsetup  # noqa: PLC0415
    return {"setup": await asyncio.to_thread(labsetup.status, memory)}


@app.post("/api/invest/lab/setup", dependencies=[Depends(require_admin)])
async def api_invest_lab_setup_run() -> dict:
    """Load every source now, one after another, in the background."""
    from . import labsetup  # noqa: PLC0415
    return {"text": labsetup.load_in_background(memory), "setup": await asyncio.to_thread(labsetup.status, memory)}


@app.post("/api/invest/lab/upload", dependencies=[Depends(require_admin)])
async def api_invest_lab_upload(body: dict) -> dict:
    """A strategy document (name + data as base64, or name + text): read into a proposed rule. Nothing trades
    until the owner approves it."""
    import base64  # noqa: PLC0415
    from . import stratlab, stratrules  # noqa: PLC0415
    name = str(body.get("name") or "pasted text")[:120]
    try:
        if body.get("data"):
            raw = base64.b64decode(str(body["data"]), validate=True)
            if len(raw) > 8_000_000:
                raise ToolError("That file is over 8 MB. Upload the part that describes the strategy.")
            from . import docread  # noqa: PLC0415  the file is opened in the sandbox, not in Buddy
            got = await docread.read(name, raw)
            if got["error"] and not got["text"]:
                raise ToolError(f"Buddy could not read that file ({got['error']}).")
            text = got["text"]
        elif body.get("url"):  # one public page the owner pointed to, fetched once at their request
            rule = await stratrules.propose_from_page(memory, str(body["url"]))
            return {"rule": rule, "lab": await asyncio.to_thread(stratlab.view, memory)}
        else:
            text = str(body.get("text") or "")
        rule = await stratrules.propose(memory, name, text)
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail="That upload could not be read.") from e
    return {"rule": rule, "lab": await asyncio.to_thread(stratlab.view, memory)}


@app.post("/api/invest/lab/rule", dependencies=[Depends(require_admin)])
async def api_invest_lab_rule(body: dict) -> dict:
    """approve · pause · remove an added strategy. Approving replays it over past prices in the background."""
    from . import stratlab, stratrules  # noqa: PLC0415
    try:
        rule = await asyncio.to_thread(stratrules.decide, memory, str(body.get("key") or ""), str(body.get("action") or ""))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    text = stratlab.replay_in_background(memory, [rule["key"]]) if rule["status"] == "active" else ""
    return {"rule": rule, "text": text, "lab": await asyncio.to_thread(stratlab.view, memory)}


@app.post("/api/invest/lab/replay", dependencies=[Depends(require_admin)])
async def api_invest_lab_replay() -> dict:
    """Replay every rule over past prices (in the background)."""
    from . import stratlab  # noqa: PLC0415
    return {"text": stratlab.replay_in_background(memory), "lab": await asyncio.to_thread(stratlab.view, memory)}


@app.get("/api/invest/research", dependencies=[Depends(require_admin)])
async def api_invest_research() -> dict:
    """The research queue, the factor yardsticks and the stock lists (the Trading tab)."""
    from . import benchmarks, researchdesk  # noqa: PLC0415
    return {"research": await asyncio.to_thread(researchdesk.view, memory),
            "benchmarks": await asyncio.to_thread(benchmarks.view, memory)}


@app.post("/api/invest/research", dependencies=[Depends(require_admin)])
async def api_invest_research_do(body: dict) -> dict:
    """search (arXiv now) · github (url) · read (id) · dismiss (id) · factors · holdings (on) · fetch_list (name) ·
    upload_list (name, filename, data) · use_list (name)."""
    import base64  # noqa: PLC0415
    from . import benchmarks, researchdesk, stratlab  # noqa: PLC0415
    action, text = str(body.get("action") or ""), ""
    try:
        if action == "search":
            n = await asyncio.to_thread(researchdesk.arxiv_new, memory)
            text = f"{n} new paper{'s' if n != 1 else ''} queued from arXiv."
        elif action == "github":
            got = await asyncio.to_thread(researchdesk.github_add, memory, str(body.get("url") or ""))
            text = f"{got['added']} file{'s' if got['added'] != 1 else ''} queued ({got['licence']} licence)."
        elif action == "read":
            rule = await researchdesk.read(memory, int(body.get("id") or 0))
            text = f"Read into a proposed rule: {rule['name']}. Approve it below to start testing."
        elif action == "dismiss":
            await asyncio.to_thread(researchdesk.dismiss, memory, int(body.get("id") or 0))
        elif action == "company_figures":
            from . import fundamentals  # noqa: PLC0415
            got = await asyncio.to_thread(fundamentals.refresh, memory, stratlab.universe(memory))
            text = got.get("note") or f"Company figures: asked {got['asked']}, kept {got['kept']}, failed {got['failed']}."
        elif action == "factors":
            text = f"{await benchmarks.refresh_factors(memory):,} month-values of factor returns are held."
        elif action == "holdings":
            memory.set(benchmarks.HOLDINGS_ON_KEY, "1" if body.get("on") else "0")
            text = "Fund holdings will be fetched weekly." if body.get("on") else "Fund holdings will not be fetched."
        elif action == "fetch_list":
            if memory.get(benchmarks.HOLDINGS_ON_KEY) != "1":
                raise ToolError("Switch fund holdings on first.")
            got = await benchmarks.fetch_holdings(memory, str(body.get("name") or ""))
            text = f"{got['symbols']} symbols kept in the {got['name']} list, dated {got['day']}."
        elif action == "upload_list":
            raw = base64.b64decode(str(body.get("data") or ""), validate=True)
            got = await benchmarks.upload_list(memory, str(body.get("name") or ""), str(body.get("filename") or "list.csv"), raw)
            text = f"{got['symbols']} symbols kept in the {got['name']} list, dated {got['day']}."
        elif action == "use_list":
            text = await asyncio.to_thread(benchmarks.use_in_lab, memory, str(body.get("name") or ""))
        else:
            raise ToolError("Unknown action.")
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail="That could not be read.") from e
    return {"text": text, "research": await asyncio.to_thread(researchdesk.view, memory),
            "benchmarks": await asyncio.to_thread(benchmarks.view, memory),
            "lab": await asyncio.to_thread(stratlab.view, memory)}


@app.get("/api/invest/picks", dependencies=[Depends(require_admin)])
async def api_invest_picks() -> dict:
    """Buddy's recommended watchlist from the Intelligence evidence, and its archive, grouped by sector."""
    from . import watchpicks  # noqa: PLC0415
    return await asyncio.to_thread(watchpicks.view, memory)


@app.post("/api/invest/picks", dependencies=[Depends(require_admin)])
async def api_invest_picks_decide(body: dict) -> dict:
    """dismiss (symbol) · restore (symbol) · refresh: the recommended watchlist."""
    from . import watchpicks  # noqa: PLC0415
    try:
        if body.get("action") == "refresh":
            await asyncio.to_thread(watchpicks.refresh, memory)
            return await asyncio.to_thread(watchpicks.view, memory)
        return await asyncio.to_thread(watchpicks.decide, memory, str(body.get("symbol") or ""), str(body.get("action") or ""))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/invest/analyze", dependencies=[Depends(require_admin)])
async def api_invest_analyze(body: dict) -> dict:
    """One symbol now: trend, RSI, levels, any setup with its plan, and what people are saying (ideas, not advice)."""
    from .markets import Markets
    try:
        return await asyncio.to_thread(Markets(memory).analyze, str(body.get("symbol") or ""))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/invest/sold", dependencies=[Depends(require_admin)])
async def api_invest_sold(body: dict) -> dict:
    """The user sold a tracked trade (they trade themselves; this only stops Buddy watching it)."""
    from .markets import Markets
    price = body.get("price")
    try:
        text = Markets(memory).sold(str(body.get("symbol") or ""), float(price) if price not in (None, "") else None)
    except (ToolError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "text": text}


@app.post("/api/cards/action", dependencies=[Depends(require_admin)])
async def api_cards_action(body: dict) -> dict:
    """track (card, name, anniversary?) · untrack (id) · used (id, amount?): from the dashboard's buttons."""
    from . import benefits
    b = benefits.Benefits(memory)
    action = str(body.get("action") or "")
    try:
        if action == "track":
            text = b.add_from_catalog(str(body.get("card") or ""), [str(body.get("name") or "")],
                                      str(body.get("anniversary") or ""))
        elif action == "untrack":
            text = b.remove(str(body.get("id") or ""))
        elif action == "used":
            amount = body.get("amount")
            text = b.mark_used(str(body.get("id") or ""), float(amount) if amount not in (None, "") else None,
                               "marked on the dashboard")
        elif action == "lookup":  # one tap on a card that shows nothing: read its issuer's page now
            got = await b.lookup(str(body.get("card") or ""), fresh=True)
            text = (f"Found {len(got['benefits'])} credit{'s' if len(got['benefits']) != 1 else ''} and "
                    f"{len(got['perks'])} perk{'s' if len(got['perks']) != 1 else ''} for "
                    f"{got.get('card_name') or body.get('card')} on the issuer's site.")
        else:
            raise ToolError("Unknown action.")
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "text": text}


# --- deals (web/deals.html): deals from the feeds and the deals inbox, with each item's price history
@app.get("/api/deals", dependencies=[Depends(require_admin)])
async def api_deals(days: int = 7, domain: str = "", q: str = "", by: str = "", group: str | None = None,
                    sort: str = "", crazy: bool = False) -> dict:
    """The deals list. by + group: one group's deals (a category, a brand, a route...); sort: new, saving or
    price; crazy: only the crazy deals (pricebook.CRAZY_OFF says what that means)."""
    from . import dealcollector, pricebook  # noqa: PLC0415
    out = await asyncio.to_thread(pricebook.deals_page, memory, days, domain, q, 300, by, group,
                                  sort if sort in ("saving", "price") else "", crazy, "exclude")  # groceries: own page
    try:  # when the feeds and the inbox were last read and what they said: why a list is empty, if it is
        out["collector"] = dealcollector.page_status(memory)
    except Exception:
        log.warning("deals page: the collector's status could not be read", exc_info=True)
    return out


@app.get("/api/groceries/savings", dependencies=[Depends(require_admin)])
async def api_grocery_savings() -> dict:
    """The Groceries page's savings parts: this week's plan with advice per item, grocery deals, coupons, savings."""
    from . import grocerysavings  # noqa: PLC0415
    return await asyncio.to_thread(grocerysavings.page, memory)


@app.post("/api/groceries/savings", dependencies=[Depends(require_admin)])
async def api_grocery_savings_act(body: dict) -> dict:
    """coupon (key, state: clipped | used | dismissed | found, title, store); trip_cost (dollars)."""
    from . import grocerysavings  # noqa: PLC0415
    action = str(body.get("action") or "")
    try:
        if action == "coupon":
            await asyncio.to_thread(grocerysavings.mark_coupon, memory, str(body.get("key") or ""),
                                    str(body.get("state") or ""), str(body.get("title") or ""),
                                    str(body.get("store") or ""))
        elif action == "trip_cost":
            await asyncio.to_thread(grocerysavings.set_trip_cost, memory, body.get("dollars"))
        else:
            raise HTTPException(400, "unknown action")
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    return await asyncio.to_thread(grocerysavings.page, memory)


@app.get("/api/wishlist", dependencies=[Depends(require_admin)])
async def api_wishlist() -> dict:
    from . import grocerysavings  # noqa: PLC0415
    return {"wishlist": await asyncio.to_thread(grocerysavings.wishlist, memory)}


@app.post("/api/wishlist", dependencies=[Depends(require_admin)])
async def api_wishlist_act(body: dict) -> dict:
    """add (what, target); remove (id). Things to buy that aren't groceries: buy now or wait, from the price book."""
    from . import grocerysavings  # noqa: PLC0415
    try:
        if body.get("action") == "add":
            got = await asyncio.to_thread(grocerysavings.wish_add, memory, str(body.get("what") or ""), body.get("target"))
        elif body.get("action") == "remove":
            got = await asyncio.to_thread(grocerysavings.wish_remove, memory, int(body.get("id") or 0))
        else:
            raise HTTPException(400, "unknown action")
    except ToolError as e:
        raise HTTPException(400, str(e)) from None
    return {"wishlist": got}


@app.get("/api/deals/groups", dependencies=[Depends(require_admin)])
async def api_deals_groups(domain: str = "product", by: str = "category", days: int = 7, q: str = "") -> dict:
    """One kind of deal counted by group: products by category, brand or product; flights by route or airline;
    hotels by place or chain."""
    from . import pricebook  # noqa: PLC0415
    try:
        return await asyncio.to_thread(pricebook.deal_groups, memory, days, domain, by, q, 200, "exclude")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/deals/sources", dependencies=[Depends(require_admin)])
async def api_deals_sources() -> dict:
    """Where deals come from: the feeds with what each said last, the feeds on offer, the other ways in."""
    from . import dealcollector  # noqa: PLC0415
    return await asyncio.to_thread(dealcollector.sources, memory)


@app.post("/api/deals/sources/add", dependencies=[Depends(require_admin)])
async def api_deals_sources_add(body: dict) -> dict:
    """Add a deal feed. It is read once first; one that does not answer with a feed is not added."""
    from . import dealcollector  # noqa: PLC0415
    url, kind = str(body.get("url", "")).strip(), str(body.get("kind", "product"))
    try:
        tried = await asyncio.to_thread(dealcollector.try_feed, memory, url, kind)
        said = await asyncio.to_thread(dealcollector.add_feed, memory, url, str(body.get("name", ""))[:60], kind)
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"added": said, "tried": tried, **await asyncio.to_thread(dealcollector.sources, memory)}


@app.post("/api/deals/sources/remove", dependencies=[Depends(require_admin)])
async def api_deals_sources_remove(body: dict) -> dict:
    from . import dealcollector  # noqa: PLC0415
    try:
        said = await asyncio.to_thread(dealcollector.remove_feed, memory, str(body.get("url", "")))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"removed": said, **await asyncio.to_thread(dealcollector.sources, memory)}


@app.get("/api/deals/calls", dependencies=[Depends(require_admin)])
async def api_deals_calls() -> dict:
    """Buddy's open buy-now-or-wait calls for products, flights and hotels (the For you view)."""
    from . import whentobuy  # noqa: PLC0415
    return await asyncio.to_thread(whentobuy.open_calls, memory)


@app.get("/api/deals/predicted", dependencies=[Depends(require_admin)])
async def api_deals_predicted(days: int = 45) -> dict:
    from . import dealcollector, dealforecast  # noqa: PLC0415
    out = await asyncio.to_thread(dealforecast.predicted_page, memory, max(7, min(days, 120)))
    try:  # sale news from the news feeds the owner added (which ads are out, when a sale starts)
        out["news"] = await asyncio.to_thread(dealcollector.news, memory)
    except Exception:
        log.warning("deals page: the sale news could not be read", exc_info=True)
        out["news"] = []
    return out


# --- today: the strip on the app's home screen and the number on the bell
@app.get("/api/today", dependencies=[Depends(require_admin)])
async def api_today() -> dict:
    from . import today  # noqa: PLC0415
    return await asyncio.to_thread(today.strip, memory)


@app.post("/api/today/seen", dependencies=[Depends(require_admin)])
async def api_today_seen() -> dict:
    """The Alerts screen was opened: the bell counts from now."""
    from . import today  # noqa: PLC0415
    return await asyncio.to_thread(today.seen, memory)


# --- alerts (web/alerts.html): what Buddy sent on its own, grouped by category, with thumbs and levels
@app.get("/api/alerts", dependencies=[Depends(require_admin)])
async def api_alerts(days: int = 14) -> dict:
    from . import attention  # noqa: PLC0415
    return await asyncio.to_thread(attention.inbox, memory, max(1, min(days, 60)))


@app.post("/api/alerts/rate", dependencies=[Depends(require_admin)])
async def api_alerts_rate(body: dict) -> dict:
    from . import attention  # noqa: PLC0415
    try:
        up = body.get("up")
        return await asyncio.to_thread(attention.rate, memory, str(body.get("id", "")), None if up is None else bool(up))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/alerts/level", dependencies=[Depends(require_admin)])
async def api_alerts_level(body: dict) -> dict:
    from . import attention  # noqa: PLC0415
    try:
        said = await asyncio.to_thread(attention.set_level, memory, str(body.get("topic", "")), str(body.get("level", "")))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"said": said, "topics": attention.topics(memory)}


@app.get("/api/deals/signals", dependencies=[Depends(require_admin)])
async def api_deals_signals() -> dict:
    from . import recommend  # noqa: PLC0415
    return await asyncio.to_thread(recommend.page, memory)


@app.post("/api/deals/signals/switch", dependencies=[Depends(require_admin)])
async def api_deals_signals_switch(body: dict) -> dict:
    from . import recommend  # noqa: PLC0415
    try:
        await asyncio.to_thread(recommend.switch, memory, [str(body.get("category", ""))], bool(body.get("on")))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"categories": recommend.categories(memory)}


@app.get("/api/deals/history", dependencies=[Depends(require_admin)])
async def api_deals_history(item: str, domain: str = "product") -> dict:
    from . import pricebook  # noqa: PLC0415
    return await asyncio.to_thread(pricebook.chart, memory, item, domain)


# --- money dashboard (web/money.html): numbers per period, and the transactions behind any slice
@app.get("/api/money/dashboard", dependencies=[Depends(require_admin)])
async def api_money_dashboard(period: str = "last_month") -> dict:
    from . import review
    try:
        return await asyncio.to_thread(review.dashboard, memory, period)
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# --- the email map (web/mail.html): the kinds of email that arrive and what Buddy does with each -----------------
_mail_scan: asyncio.Task | None = None


@app.post("/api/mail/read", dependencies=[Depends(require_admin)])
async def mail_read(body: dict):
    """One email, for the owner to read in the app: {"url": the link on its card}. Gmail's Android app opens such
    a link on the inbox, not on the email, so the app shows the email itself. Read-only, and the email stays
    unread in Gmail. A POST, so the email's id never lands in a URL or an access log. Its words go to the owner's
    screen and to no model."""
    from fastapi.responses import JSONResponse  # noqa: PLC0415

    from .email_accounts import email_accounts, gmail_link_parts  # noqa: PLC0415
    from .mailbrain import _gmail_mailbox  # noqa: PLC0415
    address, message_id = gmail_link_parts(str((body or {}).get("url") or ""))
    if not address or not message_id:
        return JSONResponse({"detail": "That isn't a link to one of your emails."}, status_code=400)
    if address.lower() not in {a.address.lower() for a in email_accounts()}:
        return JSONResponse({"detail": f"{address} isn't one of the email accounts connected to Buddy."},
                            status_code=404)
    try:
        box = await asyncio.to_thread(_gmail_mailbox, address)
        return await asyncio.to_thread(box.open_one, message_id)
    except Exception as e:  # noqa: BLE001
        known = type(e).__name__ in ("MailError", "ToolError", "LookupError")
        if not known:
            log.warning("couldn't open an email for the app (%s)", type(e).__name__)
        return JSONResponse({"detail": str(e) if known else "Gmail couldn't be reached just now. Try again in a "
                                                              "moment."}, status_code=404 if known else 502)


@app.get("/api/mail/map", dependencies=[Depends(require_admin)])
async def api_mail_map() -> dict:
    from . import mailmap  # noqa: PLC0415
    return await asyncio.to_thread(mailmap.view, memory)


@app.post("/api/mail/map/scan", dependencies=[Depends(require_admin)])
async def api_mail_map_scan() -> dict:
    """Start the scan (headers only, read-only); the page asks how it is going."""
    global _mail_scan
    from . import mailmap  # noqa: PLC0415
    if _mail_scan and not _mail_scan.done():
        return {"state": "scanning"}

    async def scan() -> None:
        try:
            await asyncio.to_thread(mailmap.scan, memory)
        except Exception as e:  # no account, or every account failed: the page says why
            memory.set(mailmap.STATUS_KEY, json.dumps({"state": "failed", "why": str(e)[:200],
                                                       "at": datetime.now(timezone.utc).isoformat()}))
    _mail_scan = asyncio.create_task(scan())
    return {"state": "scanning"}


@app.post("/api/mail/map/choose", dependencies=[Depends(require_admin)])
async def api_mail_map_choose(body: dict) -> dict:
    from . import mailmap  # noqa: PLC0415
    on = body.get("on")
    try:
        return await asyncio.to_thread(mailmap.choose, memory, str(body.get("target") or ""), body.get("importance"),
                                       body.get("use"), None if on is None else bool(on), body.get("category"))
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/mail/map/forget", dependencies=[Depends(require_admin)])
async def api_mail_map_forget() -> dict:
    from . import mailmap  # noqa: PLC0415
    return {"said": await asyncio.to_thread(mailmap.forget, memory)}


@app.get("/api/money/payments", dependencies=[Depends(require_admin)])
async def api_money_payments(days: int = 90) -> dict:
    """Payments to and from people read from the payment apps' emails (not part of what was spent)."""
    from . import paymail  # noqa: PLC0415
    return await asyncio.to_thread(paymail.payments, memory, max(1, min(days, 365)))


@app.get("/api/money/offers", dependencies=[Depends(require_admin)])
async def api_money_offers() -> dict:
    """The offers on the owner's cards (read from the card issuers' emails), soonest ending first."""
    from . import dealmail  # noqa: PLC0415
    rows = await asyncio.to_thread(dealmail.offers, memory)
    rows.sort(key=lambda r: (r["ends"] or "9999", r["merchant"].lower()))
    return {"offers": [{"issuer": r["issuer"], "merchant": r["merchant"], "reward": dealmail.offer_short(r),
                        "ends": r["ends"], "seen_on": r["seen_on"]} for r in rows]}


@app.get("/api/money/transactions", dependencies=[Depends(require_admin)])
async def api_money_transactions(start: str, end: str, category: str = "", detail: str = "", merchant: str = "",
                                 card: str = "", transfer: str = "", recipient: str = "") -> dict:
    from . import review
    try:
        return await asyncio.to_thread(review.drill, memory, start, end, category, detail, merchant, card, transfer,
                                       recipient)
    except ToolError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# --- Plaid: linking a bank (the page is opened in the phone's browser; its one-time state authenticates it)
@app.get("/api/plaid", dependencies=[Depends(require_admin)])
def api_plaid() -> dict:
    p = plaid.Plaid(memory)
    return {"configured": p.configured(), "banks": p.status()}


@app.post("/api/plaid/link", dependencies=[Depends(require_admin)])
async def api_plaid_link(request: Request) -> dict:
    try:
        return await asyncio.to_thread(plaid.Plaid(memory).start_link, _base_url(request.headers))
    except (ToolError, plaid.PlaidError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.delete("/api/plaid/{item_id}", dependencies=[Depends(require_admin)])
async def api_plaid_unlink(item_id: str) -> dict:
    try:
        return {"result": await asyncio.to_thread(plaid.Plaid(memory).unlink, item_id)}
    except (ToolError, plaid.PlaidError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/plaid/link")
def plaid_link_page(state: str = ""):
    from fastapi.responses import HTMLResponse

    link = plaid.Plaid(memory).pending(state)
    if not link:
        return HTMLResponse(plaid.error_page("This link expired or was already used. Ask Buddy to connect the bank "
                                             "again."), status_code=403)
    return HTMLResponse(plaid.link_page(link["token"], link["state"]), headers={"Cache-Control": "no-store",
                                                                                "Referrer-Policy": "no-referrer"})


@app.get("/plaid/oauth")
def plaid_oauth_page(oauth_state_id: str = ""):
    """Banks that sign in on their own site come back here; Link picks up where it left off."""
    from fastapi.responses import HTMLResponse

    link = plaid.Plaid(memory).pending()
    if not link or not oauth_state_id:
        return HTMLResponse(plaid.error_page("This link expired. Ask Buddy to connect the bank again."), status_code=403)
    return HTMLResponse(plaid.link_page(link["token"], link["state"], oauth=True),
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@app.post("/plaid/exchange")
async def plaid_exchange(body: dict) -> dict:
    p = plaid.Plaid(memory)
    try:
        got = await asyncio.to_thread(p.finish_link, str(body.get("state", "")), str(body.get("public_token", "")),
                                      str(body.get("institution", "")))
    except (ToolError, plaid.PlaidError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    async def first_sync() -> None:
        try:
            done = await asyncio.to_thread(p.sync, True, got["item_id"])  # just this bank, once
            await deliver("money", f"Connected {got['institution'] or 'your bank'}: {done['added']} transactions"
                          + (f" and {done['cards']} card{'s' if done['cards'] != 1 else ''} with due dates, minimums "
                             "and APRs" if done["cards"] else "") + ". Your subscriptions and card calendar are updated.")
        except Exception:
            log.exception("plaid: first sync failed")
            await deliver("money", f"Connected {got['institution'] or 'your bank'}, but the first sync failed; "
                          "I'll try again shortly.")
    asyncio.create_task(first_sync())
    return {"ok": True}


# --- Diagnostics: experience health, setup test, export (diagnostics.py; BUDDY_DIAGNOSTICS=0 turns it off)
@app.get("/api/diagnostics", dependencies=[Depends(require_admin)])
def api_diagnostics(days: int = 7) -> dict:
    since = (datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 30)))).isoformat()
    return diagnostics.health(memory, since)


@app.get("/api/diagnostics/export", dependencies=[Depends(require_admin)])
def api_diagnostics_export(days: int = 30, format: str = "csv"):
    from fastapi.responses import Response

    since = (datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 30)))).isoformat()
    body, kind = diagnostics.export(memory, since, "json" if format == "json" else "csv")
    name = f"buddy-diagnostics-{datetime.now(timezone.utc):%Y%m%d}.{'json' if format == 'json' else 'csv'}"
    return Response(body, media_type=kind, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/api/diagnostics/stt", dependencies=[Depends(require_admin)])
async def api_diagnostics_stt(body: dict) -> dict:
    """'Test my setup': turn the test sentence into text and say how long it took (not kept)."""
    started = time.monotonic()
    meta: dict = {}
    try:
        text, lang = await speech_to_text.transcribe(base64.b64decode(str(body.get("pcm", ""))),
                                                     str(body.get("lang", "")), "", mode="talk", meta=meta)
    except speech_to_text.WhisperUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return {"text": text, "lang": lang, "ms": round((time.monotonic() - started) * 1000),
            "engine": meta.get("engine", "local"), "confidence": meta.get("confidence")}


@app.post("/api/diagnostics/test", dependencies=[Depends(require_admin)])
def api_diagnostics_test(body: dict) -> dict:
    return diagnostics.rate_test(memory, body)


@app.get("/api/brain", dependencies=[Depends(require_admin)])
def api_brain() -> dict:
    """What Buddy has learned about the user: preferences, dates it watches, questions waiting."""
    brain_ = Brain(memory)
    return {"status": brain_.status(), "preferences": brain_.preferences(), "dates": brain_.dates(),
            "questions": brain_.conflicts()}


@app.delete("/api/brain/preferences/{pref_id}", dependencies=[Depends(require_admin)])
def api_forget_preference(pref_id: int) -> dict:
    if not Brain(memory).forget_preference(str(pref_id)):
        raise HTTPException(status_code=404, detail="No such preference.")
    return {"ok": True}


@app.post("/api/brain/questions/{conflict_id}", dependencies=[Depends(require_admin)])
def api_resolve(conflict_id: int, keep: str) -> dict:
    return {"result": Brain(memory).resolve(conflict_id, keep)}


# --- background job reports: the phone apps show them -----------------------
REPORT_TYPES = {"research": "Research", "money_weekly": "Money", "money_monthly": "Money", "money_review": "Money",
                "tutor": "English", "soc_report": "Security", "card_benefits": "Money",
                "code": "Code", "build_agent": "Agents"}
ARCHIVE_AFTER_DAYS = 7


@app.get("/api/jobs", dependencies=[Depends(require_admin)])
def api_jobs(limit: int = 300) -> list[dict]:
    """Reports newest first, each with its type and whether it's archived (older than a week)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=ARCHIVE_AFTER_DAYS)).isoformat()
    out = []
    for j in jobs.list(limit=min(limit, 500)):
        when = j.get("finished_at") or j.get("created_at") or ""
        out.append({**j, "type": REPORT_TYPES.get(j.get("kind", ""), "Other"),
                    "archived": j.get("status") in ("done", "failed", "cancelled") and when < cutoff})
    return out


@app.get("/api/jobs/{job_id}", dependencies=[Depends(require_admin)])
def api_job(job_id: int) -> dict:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="no such job")
    return job


def authorized(token: str | None) -> bool:
    if not settings.access_token:
        return settings.dev_mode  # no token set: closed, except on a developer's machine
    return token is not None and secrets.compare_digest(token, settings.access_token)


@app.websocket("/ws/glasses")
async def glasses_door(ws: WebSocket) -> None:
    """Where the glasses runtime on the phone joins (glasslink.py): the same access check as the phone's own
    connection, then the contract's hello."""
    ip, user = guard.client(ws.client.host if ws.client else None, ws.headers)
    if guard.guard.locked(ip):
        guard.guard.record("ws", ip, user, "WS", "/ws/glasses", 429)
        await ws.close(code=4429)
        return
    if not authorized(ws.query_params.get("token")):
        guard.guard.record("ws", ip, user, "WS", "/ws/glasses", 401)
        guard.guard.failed(ip, user, "/ws/glasses")
        await ws.close(code=4401)
        return
    guard.guard.record("ws", ip, user, "WS", "/ws/glasses", 101)
    await ws.accept()
    session = None
    try:
        hello = await asyncio.wait_for(ws.receive_json(), timeout=15)
        try:
            session = glasslink.link.attach(memory, hello, ws.send_json)
        except glasslink.Refused as e:
            await ws.send_json({"op": "refused", "why": str(e)})
            await ws.close(code=4403)
            return
        await ws.send_json({"op": "welcome", "version": glasslink.VERSION, "session": session.id})
        while glasslink.link.heard(session, await ws.receive_json()):
            pass
    except (WebSocketDisconnect, asyncio.TimeoutError, ValueError, RuntimeError):
        pass  # gone, silent, or not speaking JSON: the session ends
    finally:
        if session is not None:
            glasslink.link.detach(session)
        with contextlib.suppress(Exception):
            await ws.close()


@app.websocket("/ws")
async def talk(ws: WebSocket) -> None:
    ip, user = guard.client(ws.client.host if ws.client else None, ws.headers)
    if guard.guard.locked(ip):
        guard.guard.record("ws", ip, user, "WS", "/ws", 429)
        await ws.close(code=4429)
        return
    if not authorized(ws.query_params.get("token")):
        guard.guard.record("ws", ip, user, "WS", "/ws", 401)
        guard.guard.failed(ip, user, "/ws")
        await ws.close(code=4401)
        return
    guard.guard.record("ws", ip, user, "WS", "/ws", 101)
    await ws.accept()
    convo = Conversation(memory, registry, jobs, thrift, hub, finops, mail, watcher, builder)
    _resume_conversation(convo)  # the phone reconnected: carry on the same conversation (and what Buddy said meanwhile)
    connections[ws] = convo
    session_started = time.monotonic()
    diagnostics.server_event(memory, "network", "phone_connected")
    with contextlib.suppress(Exception):  # the address the phone reaches Buddy at, for links like the Plaid page
        memory.set("server:base_url", _base_url(ws.headers))
    jobs.wake.set()  # results that finished while the phone was away go out now
    current: asyncio.Task | None = None
    last_exchange = {"at": -1e9, "said": ""}  # when Buddy last answered, and what it said
    trace("·", {"type": "connected"})

    async def send(message: dict) -> None:
        trace("→", message)
        await ws.send_json(message)

    async def say(text: str) -> None:
        # "Hang on, checking" while a tool works: spoken, but shown as a status line, not an answer.
        if text in FILLERS:
            return await send({"type": "say", "text": text, "filler": True})
        # Two-language replies: "spoken || shown" (e.g. Malayalam spoken, English on screen).
        spoken, sep, shown = text.partition("||")
        if sep and spoken.strip() and shown.strip():
            return await send({"type": "say", "text": spoken.strip(), "display": shown.strip()})
        await send({"type": "say", "text": text.replace("||", " ").strip()})

    async def whisper(kind: str, text: str) -> None:
        await send({"type": "whisper", "kind": kind, "text": text})
        convo.note_proactive(text, "listen_in")  # in view for "why?", never in the saved chat log

    listener = AmbientListener(memory, whisper, thrift)
    convo.room = listener.recent  # "what are they talking about?" in Listen-in

    async def switch_mode(mode: str) -> None:  # "sleep until I say Hey Buddy" -> Listen-in
        await send({"type": "mode", "mode": mode})

    convo.switch_mode = switch_mode

    async def open_links(links: list[dict], compare: str = "") -> None:  # Uber / Lyft with the trip filled in
        await send({"type": "open", "links": links, **({"compare": compare} if compare else {})})

    convo.open_links = open_links

    replies: dict[str, asyncio.Future] = {}  # requests to the phone waiting for its answer (the form helper)

    async def phone_request(message: dict, timeout: float = 25) -> dict:
        request_id = secrets.token_hex(4)
        replies[request_id] = asyncio.get_running_loop().create_future()
        try:
            await send({**message, "id": request_id})
            return await asyncio.wait_for(replies[request_id], timeout)
        except asyncio.TimeoutError:
            return {"error": "no answer from the phone (is the Buddy app open and up to date?)"}
        finally:
            replies.pop(request_id, None)

    convo.phone_request = phone_request

    async def say_now(text: str) -> None:  # "Open Credit Karma now", while the tool waits for it
        await send({"type": "whisper", "kind": "info", "text": text})

    convo.say_now = say_now
    convo.deliver_later = deliver  # background work a tool started (strategy_lab make) reports in the app

    async def speech_hint(days: int = 3) -> None:  # a misheard word was corrected: Automatic prefers Whisper a while
        await send({"type": "speech_hint", "days": days})

    convo.speech_hint = speech_hint

    pending: dict = {"text": "", "task": None, "at": 0.0}  # a sentence cut off by a pause, waiting for its end
    last_heard = [-1e9]  # when Whisper last sent text back
    last_user: list = ["", -1e9]  # the last thing said to Buddy, and when
    unsure_heard: dict[str, float] = {}  # room lines Whisper wasn't sure of (text -> when)

    async def start_answer(text: str, via: str) -> None:
        nonlocal current
        await stop_current()  # new speech always wins over an old reply
        await send({"type": "thinking"})  # "got it": the phone plays a soft tone
        current = asyncio.create_task(answer(text, via))

    async def answer_unfinished(via: str) -> None:
        """No rest of the sentence came: answer what there is."""
        await asyncio.sleep(pausehabit.wait_seconds(memory, FRAGMENT_WAIT_SECONDS))  # learned per owner
        text = pending["text"]
        pending.update(text="", task=None)
        if text:
            await start_answer(text, via)

    enroll_clips: list[bytes] = []

    async def send_voice_status() -> None:
        print_ = voiceprint.stored(memory)
        await send({"type": "voice", "installed": voiceprint.available(), "enrolled": bool(print_),
                    "on": voiceprint.on(memory), "sentences": voiceprint.ENROLL_SENTENCES,
                    "consent_version": voiceprint.POLICY_VERSION, "policy_url": voiceprint.POLICY_URL})

    async def switch_now(mode: str) -> None:
        await stop_current()
        await send({"type": "say", "text": "Listen-in mode." if mode == "listen" else "Talk mode."})
        await send({"type": "mode", "mode": mode})
        await send({"type": "done", "turn": ""})

    audio_tasks: set[asyncio.Task] = set()
    room_slot: dict = {"waiting": None, "worker": None}

    async def hear_room() -> None:
        while room_slot["waiting"] is not None:
            msg, room_slot["waiting"] = room_slot["waiting"], None
            await hear_audio(msg)

    async def hear_audio(msg: dict) -> None:
        """Speech recognition on this server (Whisper): send back the text; the phone routes it
        like its own recognizer's (talk, Listen-in, "Hey Buddy")."""
        try:
            started = time.monotonic()
            pcm = base64.b64decode(msg["pcm"])
            if msg.get("mode") == "talk" and voiceprint.on(memory):
                # Talk mode answers only the user's own voice; when unsure, stay quiet.
                try:
                    who, score = await asyncio.to_thread(voiceprint.check, memory, pcm,
                                                         time.monotonic() - last_exchange["at"])
                except voiceprint.VoiceMatchUnavailable:
                    who, score = "you", None
                if score is not None:  # the scores, to see where the user's voice sits and tune the bar
                    usage.count(memory, "voice:you" if who == "you" else "voice:not_you")
                if who == "you" and score is not None:
                    trace("·", {"type": "voice_ok", "text": f"voice {score:.2f}"})
                if who != "you":
                    trace("·", {"type": "not_you", "text": f"voice {'too short' if score is None else f'{score:.2f}'}"})
                    usage.count(memory, "voice:ignored")
                    # The phone is waiting to know: say it was heard but not taken (it tells the user).
                    await send({"type": "heard", "text": "", "missed": "not_you", "id": msg.get("id"),
                                "stt_ms": round((time.monotonic() - started) * 1000), "engine": "voice match"})
                    return
            mine = False  # conversation coaching: is this Listen-in clip the user's own voice? (voice match, strict)
            if msg.get("mode") != "talk" and tutor.room_on(memory) and voiceprint.stored(memory):
                try:
                    who, score = await asyncio.to_thread(voiceprint.check, memory, pcm, 9_999.0, learn=False)
                    mine = who == "you" and score is not None and score >= voiceprint.THRESHOLD + 0.05
                except voiceprint.VoiceMatchUnavailable:
                    mine = False
            stats: dict | None = {} if msg.get("mode") == "talk" and tutor.ON else None
            meta: dict = {}
            heard, lang = await speech_to_text.transcribe(
                base64.b64decode(msg["pcm"]), str(msg.get("lang", "")), vocabulary.whisper_prompt(memory),
                **({"stats": stats} if stats is not None else {}), mode=str(msg.get("mode") or ""), meta=meta)
            if stats:
                tutor.log_speech(memory, stats, lang)
            log.info("whisper (%s) took %.1fs", meta.get("engine", "local"), time.monotonic() - started)
            usage.count(memory, f"speech:{meta.get('engine', 'local')}")
            if meta.get("groq_skipped"):
                usage.count(memory, "speech:groq_skipped")
                if wait := speech_to_text.groq_limit_seconds():  # the phone uses its own recognizer meanwhile
                    await send({"type": "speech_limit", "seconds": wait})
            if meta.get("engine") == "groq":  # in Insights with Buddy's other model calls (no text kept)
                usage.log_call(memory, provider="groq", model=speech_to_text.groq_model(), purpose="speech",
                               seconds=meta["seconds"], cost=speech_to_text.groq_cost(meta["audio_seconds"]))
                with contextlib.suppress(Exception):
                    modules.record(memory, "voice", "minute", float(meta["audio_seconds"]) / 60)
            mode = "talk" if msg.get("mode") == "talk" else "room"
            verdict = speech_to_text.judge(mode, meta.get("confidence"), len(base64.b64decode(msg["pcm"])) / 32000)
            for group in ["on" if msg.get("ns") else "off"] + (
                    [f"mic-{msg.get('mic')}"] if mode == "room" and msg.get("mic") in ("phone", "headset") else []):
                speech_quality(memory, group, meta.get("confidence"),
                               kept=bool(heard) and verdict != "drop", unsure=verdict == "unsure")
            if mine and heard and verdict != "drop":  # your own line in a conversation, for your English coach
                tutor.log_utterance(memory, heard, "room")
            if heard and verdict == "drop":  # Talk: TV or other people, not you; not answered
                log.info("whisper: dropped an unsure %s clip (%.2f)", mode, meta.get("confidence") or 0)
                heard = ""
            stt_ms = round((time.monotonic() - started) * 1000)
            if msg.get("_got") and (started - msg["_got"]) > 0.3:  # diagnostics: waited behind other clips
                diagnostics.server_event(memory, "server", "clip_queued", wait_ms=round((started - msg["_got"]) * 1000),
                                         mode=mode)
            diagnostics.server_event(memory, "speech", "stt", with_load=stt_ms > 1500, engine=meta.get("engine", "local"),
                                     ms=stt_ms, confidence=meta.get("confidence"), lang=lang or "", mode=mode,
                                     verdict=verdict or "", heard=bool(heard))
            if meta.get("groq_skipped"):
                diagnostics.server_event(memory, "speech", "groq_fallback", error=str(meta.get("groq_skipped"))[:40])
            if heard:
                last_heard[0] = time.monotonic()
                if verdict == "unsure":
                    unsure_heard[heard] = time.monotonic()  # Listen-in: kept, but marked as unclear
                await send({"type": "heard", "text": heard, "lang": lang, "id": msg.get("id"), "stt_ms": stt_ms,
                            "engine": meta.get("engine", "local")})
            elif mode == "talk":  # nothing usable: tell the phone, so it can say so instead of waiting
                await send({"type": "heard", "text": "", "missed": "unclear" if verdict == "drop" else "nothing",
                            "id": msg.get("id"), "stt_ms": stt_ms, "engine": meta.get("engine", "local")})
        except speech_to_text.WhisperUnavailable as e:
            await send({"type": "error", "text": str(e)})
        except Exception:
            log.exception("whisper failed")

    async def hear_clip(msg: dict) -> None:
        """A live turn that live hearing couldn't finish: heard the way a clip is, beside the conversation."""
        task = asyncio.create_task(hear_audio(msg))
        audio_tasks.add(task)
        task.add_done_callback(audio_tasks.discard)

    async def voice_ok(pcm: bytes) -> str:
        """Talk mode answers only the owner's voice: "you", "not_you", or "off" when voice match isn't in use."""
        if not voiceprint.on(memory):
            return "off"
        try:
            who, score = await asyncio.to_thread(voiceprint.check, memory, pcm, time.monotonic() - last_exchange["at"])
        except voiceprint.VoiceMatchUnavailable:
            return "you"
        if score is not None:
            usage.count(memory, "voice:you" if who == "you" else "voice:not_you")
        if who != "you":
            trace("·", {"type": "not_you", "text": f"voice {'too short' if score is None else f'{score:.2f}'}"})
            usage.count(memory, "voice:ignored")
            return "not_you"
        return "you"

    async def heard_live(message: dict) -> None:
        if message.get("type") == "heard" and message.get("text"):
            last_heard[0] = time.monotonic()  # spoken, not typed
        await send(message)

    live = liveears.LiveTalk(memory, heard_live, hear_clip, voice_ok,
                             terms=[w for w in vocabulary.words(memory) if len(w) > 2][:50])

    async def answer(text: str, via: str = "user") -> None:
        try:
            agent_asks = set(registry.pending)
            thrift_asks = thrift.pending.id if thrift.pending else None
            spoken: list[str] = []

            async def say_and_keep(sentence: str) -> None:
                spoken.append(sentence)
                await say(sentence)

            started = time.monotonic()
            await convo.reply(text, say_and_keep, via)
            with contextlib.suppress(Exception):
                convo.log_new_messages()  # saved as soon as it's said: a restart doesn't lose it
            log.info("reply took %.1fs (%d sentences)", time.monotonic() - started, len(spoken))
            last_exchange.update(at=time.monotonic(), said=" ".join(spoken))
            # Buddy just asked for a yes (to send, book, spend...): the phone shows
            # Approve and Decline buttons, which answer "yes" or "no" for the user.
            new_thrift = thrift.pending is not None and thrift.pending.id != thrift_asks
            if new_thrift or set(registry.pending) - agent_asks:
                question = thrift.question() if new_thrift else " ".join(spoken)[-400:]
                await send({"type": "approval", "question": question})
            if convo.cards.picked:
                await send({"type": "cards", "turn": convo.turn_key,
                            "cards": _absolute(convo.cards.picked, ws)})
            how = ""
            with contextlib.suppress(Exception):
                how = usage.how(memory, convo.turn_key)
            await send({"type": "done", "turn": convo.turn_key, "how": how})
        except asyncio.CancelledError:
            raise
        except anthropic.APIError as e:
            log.warning("Claude API error: %s", e)
            await send({"type": "error", "text": brain_error(e)})

    async def room_or_buddy(text: str, lang: str) -> None:
        """No "Hey Buddy": decide from context whether it's said to Buddy or to the room."""
        nonlocal current
        since = time.monotonic() - last_exchange["at"]
        room = [t for _, _, t in list(listener.segments)]
        if addressee.worth_checking(text, since) and await addressee.is_for_buddy(
                memory, text, last_exchange["said"], since, room):
            trace("·", {"type": "for_buddy", "text": text})
            await stop_current()
            await send({"type": "thinking"})
            current = asyncio.create_task(answer(text, "room"))
        else:
            listener.hear(text, lang)

    async def stop_current() -> None:
        if current and not current.done():
            current.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await current

    try:
        while True:
            msg = await ws.receive_json()
            trace("←", msg)
            if msg.get("type") == "hello":
                tz = str(msg.get("timezone", ""))
                if tz and set_user_tz(tz):
                    memory.set("timezone", tz)
                # Names and words to recognise: the phone's recogniser biases towards them.
                await send({"type": "vocabulary", "words": vocabulary.words(memory)})
                await send_voice_status()
            elif msg.get("type") == "voice_enroll" and msg.get("pcm"):
                # Settings -> Teach Buddy my voice: one sentence at a time, the voiceprint after the last.
                enroll_clips.append(base64.b64decode(msg["pcm"]))
                if int(msg.get("index", 0)) + 1 >= int(msg.get("total", len(voiceprint.ENROLL_SENTENCES))):
                    clips, enroll_clips[:] = list(enroll_clips), []
                    try:
                        result = await asyncio.to_thread(voiceprint.enroll, memory, clips)
                    except voiceprint.VoiceMatchUnavailable as e:
                        result = {"ok": False, "why": str(e)}
                    await send({"type": "voice_enrolled", **result})
                    await send_voice_status()
            elif msg.get("type") == "voice_enroll_start":
                enroll_clips.clear()
                if msg.get("consent"):  # the consent screen's "I agree", for this policy version
                    voiceprint.record_consent(memory, str(msg["consent"]))
            elif msg.get("type") == "voice_set":  # Settings switch / forget button
                voiceprint.run_tool(memory, {"action": "forget" if msg.get("forget") else
                                             ("turn_on" if msg.get("on") else "turn_off")})
                await send_voice_status()
            elif msg.get("type") == "interrupt":
                if current and not current.done():
                    with contextlib.suppress(Exception):
                        pausehabit.record_interrupt(memory)
                await stop_current()
            elif msg.get("type") == "user" and msg.get("text", "").strip():
                via = "room" if msg.get("via") == "room" else "user"  # "Hey Buddy" heard in Listen-in
                text = msg["text"].strip()
                if text == last_user[0] and time.monotonic() - last_user[1] < 3:
                    continue  # the same words twice in a row within seconds: a duplicate, not a new question
                last_user[:] = [text, time.monotonic()]
                if pending["task"]:  # the rest of a sentence cut off by a pause: put it back together
                    pending["task"].cancel()
                    with contextlib.suppress(Exception):  # learn how long this owner pauses mid-thought
                        pausehabit.record_gap(memory, time.monotonic() - pending["at"])
                    text = f"{pending['text']} {text}"
                    pending.update(text="", task=None)
                if switch := mode_command(text):  # "Listen-in mode", "go to sleep", "wake up"
                    await switch_now(switch)
                    continue
                spoken = time.monotonic() - last_heard[0] < 3  # just heard by Whisper, not typed
                if via == "user" and spoken and unfinished(text) and len(text) < 400 and not live.just_heard(text):
                    # "Why can't we use..." then a pause to think: wait a moment for the rest.
                    pending["text"] = UNFINISHED.sub("", text).strip().rstrip(".")
                    pending["at"] = time.monotonic()
                    pending["task"] = asyncio.create_task(answer_unfinished(via))
                    await send({"type": "waiting"})  # the app shows "Go on…"
                    continue
                await start_answer(text, via)
            elif msg.get("type") == "ambient" and msg.get("text", "").strip():
                text = msg["text"].strip()
                for old_line in [k for k, t in unsure_heard.items() if time.monotonic() - t > 120]:
                    unsure_heard.pop(old_line, None)
                unclear = unsure_heard.pop(text, None) is not None
                command = addressed_to_buddy(text)
                if command and (switch := mode_command(command)):
                    await switch_now(switch)
                elif command:  # "Buddy, what did he just say?" is a command, not ambient talk
                    await stop_current()
                    await send({"type": "thinking"})
                    current = asyncio.create_task(answer(command, "room"))
                elif is_think_cue(text):  # "let me think": whisper them an answer now
                    listener.hear(text, str(msg.get("lang", "")))
                    listener.think()
                elif unclear:  # Whisper wasn't sure: room talk, marked, never taken as said to Buddy
                    listener.hear(text, str(msg.get("lang", "")), unclear=True)
                else:
                    asyncio.create_task(room_or_buddy(text, str(msg.get("lang", ""))))
            elif msg.get("type") == "notification":
                added = hub.ingest("notifications", [NotificationsConnector.to_record(msg)])
                if added and msg.get("can_reply"):  # the user's own auto-reply rules (messaging.py), not blocking
                    asyncio.create_task(_auto_reply(msg, phone_request))
                if RideFollower.is_ride(msg):  # Uber / Lyft: follow the trip, say what matters
                    # (not `say`: that's this connection's speaking function)
                    ride_news, card = RideFollower(memory, record_fare=_ride_fare).update(msg)
                    if ride_news:  # the moments that matter; the rest is there for "where's my Uber?"
                        await deliver("ride", ride_news, cards=[card] if card else [])
                elif added and should_announce(msg):
                    who = str(msg.get("title", "")).strip()
                    said = mask(str(msg.get("text", "")).strip())[:200]
                    app_name = str(msg.get("app_name") or "a notification")
                    await deliver("notification", f"{app_name}{', ' + who if who else ''}: {said}")
            elif msg.get("type") in ("form_screen", "form_result", "reply_result", "calendar_result"):  # phone_request
                waiting = replies.get(str(msg.get("id", "")))
                if waiting is not None and not waiting.done():
                    waiting.set_result(msg)
            elif msg.get("type") == "ride_screen":  # the ride reader: Uber's or Lyft's prices on screen
                news, ride_cards = take_screen(memory, msg)
                if news:
                    await deliver("ride", news, cards=ride_cards)
            elif msg.get("type") == "phone_calendar":
                device = str(msg.get("device", "phone"))
                records = PhoneCalendarConnector.to_records(msg)
                # Each phone's push replaces only that phone's events.
                hub.memory.db.execute(
                    "DELETE FROM records WHERE source = 'phone_calendar' AND body LIKE ?", (f"[{device}]%",)
                )
                hub.ingest("phone_calendar", records)
            elif msg.get("type") == "diag":  # the phone's diagnostics batch (no audio, no words)
                if diagnostics.enabled():
                    diagnostics.record_batch(memory, msg.get("events") or [])
                else:
                    await send({"type": "diag_off"})
            elif msg.get("type") == "diag_ping":  # the phone times the round trip
                await send({"type": "diag_pong", "t": msg.get("t")})
            elif msg.get("type") == "live":  # Talk mode, heard as you speak (liveears.py)
                await live.handle(msg)
            elif msg.get("type") == "audio" and msg.get("pcm"):
                msg["_got"] = time.monotonic()
                # Speech recognition on this server (Whisper) runs beside the conversation, so the
                # phone's other messages aren't held up. Room talk that's piling up is skipped
                # (it's stale by then); what you say in Talk mode never is.
                if msg.get("mode") == "talk":
                    task = asyncio.create_task(hear_audio(msg))
                    audio_tasks.add(task)
                    task.add_done_callback(audio_tasks.discard)
                    continue
                # Room audio: one clip transcribing, one waiting, and the waiting one is always the
                # newest (often you saying "Hey Buddy"); an older one still waiting is dropped.
                if room_slot["waiting"] is not None:
                    log.info("whisper busy: dropped an older room clip for a newer one")
                room_slot["waiting"] = msg
                if room_slot["worker"] is None or room_slot["worker"].done():
                    room_slot["worker"] = asyncio.create_task(hear_room())
            elif msg.get("type") == "location":
                # The user shares where they are (Settings -> Share my location); only the latest is kept.
                with contextlib.suppress(TypeError, ValueError):
                    await asyncio.to_thread(Location(memory).update, float(msg["lat"]), float(msg["lng"]),
                                            msg.get("accuracy"))
            elif msg.get("type") == "voice_timing":  # how long each step of one utterance took, for Insights
                with contextlib.suppress(Exception):
                    insights.record_voice_timing(memory, msg)
            elif msg.get("type") == "rate_nudge" and msg.get("id"):  # thumbs on something Buddy sent on its own
                from . import attention  # noqa: PLC0415
                with contextlib.suppress(Exception):
                    up = msg.get("up")
                    attention.rate(memory, str(msg["id"]), None if up is None else bool(up))
            elif msg.get("type") == "rate" and msg.get("turn"):
                up = msg.get("up")
                usage.rate_turn(memory, str(msg["turn"])[:32], None if up is None else bool(up))
            elif msg.get("type") == "location_off":
                Location(memory).forget()
            elif msg.get("type") == "ambient_stop":
                listener.stop()
    except WebSocketDisconnect as e:
        trace("·", {"type": "disconnected", "text": f"code {e.code}"})
    finally:
        diagnostics.server_event(memory, "network", "phone_disconnected",
                                 session_s=round(time.monotonic() - session_started))
        listener.stop()
        with contextlib.suppress(Exception):
            await live.close()
        connections.pop(ws, None)
        await stop_current()
        _keep_conversation(convo)


# The voice client (works in phone browsers today; native apps come later).
# The glasses framework's own files, for the Glasses page (web/glasses.html) that runs it in the phone's browser.
_xr = Path(settings.web_dir).resolve().parent / "xr"
for _part in ("src", "vendor"):
    if (_xr / _part).is_dir():
        app.mount(f"/xr/{_part}", StaticFiles(directory=_xr / _part), name=f"xr-{_part}")
class _Pages(StaticFiles):
    """The app's own pages and scripts: a saved copy is always checked with the server before it is used, so an
    update shows the next time a page is opened (a file that hasn't changed still isn't downloaded again)."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response


app.mount("/", _Pages(directory=settings.web_dir, html=True), name="web")
