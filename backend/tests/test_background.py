"""Buddy's background loop: one job that fails or drags on can't hold up the others, or a reminder."""
import ast
import asyncio
import inspect
from datetime import datetime, timezone

from buddy import proactive
from buddy.memory import Memory


def test_every_background_job_has_its_own_guard():
    """One job that raised used to end the whole pass: every job after it waited, and while it kept raising (a bank
    refresh that fails all day) they never ran at all. Each job is now inside its own try; a new one must be too."""
    jobs = ast.parse(inspect.getsource(proactive._jobs)).body[0]
    loop = next(n for n in jobs.body if isinstance(n, ast.While))
    outer = next(n for n in loop.body if isinstance(n, ast.Try))
    bare = [ast.unparse(s).split("\n")[0][:60] for s in outer.body if not isinstance(s, (ast.Try, ast.Assign))]
    assert bare == [], "give these their own try/except in proactive._jobs"
    assert len([s for s in outer.body if isinstance(s, ast.Try)]) >= 30


def test_a_reminder_is_on_time_even_while_another_job_drags_on(monkeypatch):
    m = Memory(":memory:")
    m.add_reminder("call Amma", datetime(2020, 1, 1, tzinfo=timezone.utc))
    told = []

    async def nudge(memory, reminder):
        return f"Time to {reminder['text']}."

    async def stuck(memory, deliver, connected=None):
        await asyncio.sleep(3600)  # a report that takes an hour to write

    async def deliver(kind, text, **_):
        told.append((kind, text))
        return True
    monkeypatch.setattr(proactive, "reminder_nudge", nudge)
    monkeypatch.setattr(proactive, "_jobs", stuck)

    async def a_moment():
        task = asyncio.create_task(proactive.run(m, deliver))
        await asyncio.sleep(0.3)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.sleep(0)
        return [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
    left = asyncio.run(a_moment())
    assert told and told[0][0] == "reminder" and "call Amma" in told[0][1]
    assert m.due_reminders() == [] and left == []  # delivered once, and nothing keeps running after Buddy stops
