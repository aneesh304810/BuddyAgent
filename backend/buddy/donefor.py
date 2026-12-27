"""Done for you: one record of every task Buddy finished on the owner's behalf, with the proof.

The owner chose (27 December 2026) that Buddy finishes tasks for them after one yes each: calls to companies,
web forms and bookings, messages and email. Nothing that costs money. This is where they see what was done:

  what      a call, a form sent, an email or a message sent
  outcome   what was agreed or what the site said, in Buddy's words from the call or the page
  proof     a confirmation, booking, case or reference number when there is one (found in the outcome by code),
            the page it was sent on, and the screenshot taken after sending
  next      what the owner still has to do, when the outcome says so

Written once per task (the same source is never recorded twice), kept KEEP_DAYS days, and shown in MyDay
("Done for you") and in chat ("what have you done for me?"). Only things that went out are recorded: a task
the owner said no to, or one that never got through, isn't here.
"""

import json
import re
from datetime import datetime, timedelta, timezone

from .memory import Memory

KEEP_DAYS = 180
KINDS = {"call": "Call", "form": "Form sent", "email": "Email sent", "message": "Message sent"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS done_for_you (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
    outcome TEXT NOT NULL DEFAULT '', proof TEXT NOT NULL DEFAULT '{}', source TEXT NOT NULL UNIQUE);
"""
# "reference CL-88213", "confirmation number: ABC123", "case #4471902", "booking ref QX7P2L"
REFERENCE = re.compile(
    r"(?i)\b(?:confirmation|reference|booking|case|ticket|claim|order|reservation|record locator|tracking)"
    r"(?:\s+(?:number|no\.?|code|id|ref(?:erence)?))?\s*(?:is|was|:|#)?\s*#?\s*([A-Z0-9][A-Z0-9-]{3,24})\b")
NOT_A_NUMBER = re.compile(r"(?i)^(number|code|confirmed|confirmation|reference|will|that|this|with|from|they|there|"
                          r"about|after|before|email|emailed|sent|none|pending)$")
TOOL = {
    "name": "done_for_you",
    "description": "What Buddy has done on the user's behalf lately, with the proof: calls it made to companies and "
    "what was agreed, forms and bookings it sent and what the site confirmed, emails and messages it sent, each "
    "with any reference number and the day. For 'what have you done for me?', 'did that go through?', 'what's the "
    "reference number for the refund call?'. days: how far back (default 14). Read-only.",
    "input_schema": {"type": "object", "properties": {"days": {"type": "integer"}}, "additionalProperties": False},
}


def _ready(memory: Memory) -> None:
    memory.db.executescript(SCHEMA)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat()
    memory.db.execute("DELETE FROM done_for_you WHERE at < ?", (cutoff,))


def reference_in(text: str) -> str:
    """A confirmation, case or reference number said in an outcome ('' when there is none). It has to hold a digit:
    'reference will follow by email' is not a number."""
    for m in REFERENCE.finditer(str(text or "")):
        found = m.group(1).strip("-")
        if any(ch.isdigit() for ch in found) and not NOT_A_NUMBER.match(found):
            return found
    return ""


def record(memory: Memory, kind: str, title: str, outcome: str, source: str, url: str = "", file: str = "",
           at: datetime | None = None) -> bool:
    """Keep one finished task. True when it was new (the same source is kept once)."""
    if kind not in KINDS or not source:
        return False
    _ready(memory)
    outcome = re.sub(r"\s+", " ", str(outcome or "")).strip()[:1500]
    proof = {k: v for k, v in (("reference", reference_in(outcome)), ("url", str(url or "")[:300]),
                               ("file", str(file or "")[:80])) if v}
    cur = memory.db.execute(
        "INSERT OR IGNORE INTO done_for_you (at, kind, title, outcome, proof, source) VALUES (?, ?, ?, ?, ?, ?)",
        ((at or datetime.now(timezone.utc)).isoformat(), kind, re.sub(r"\s+", " ", str(title or "")).strip()[:160],
         outcome, json.dumps(proof), str(source)[:120]))
    memory.db.commit()
    return bool(cur.rowcount)


def recent(memory: Memory, days: int = 14, limit: int = 40) -> list[dict]:
    """The latest tasks first: what, when, the outcome and the proof."""
    _ready(memory)
    since = (datetime.now(timezone.utc) - timedelta(days=max(1, min(int(days or 14), KEEP_DAYS)))).isoformat()
    out = []
    for r in memory.db.execute("SELECT * FROM done_for_you WHERE at >= ? ORDER BY at DESC, id DESC LIMIT ?",
                               (since, max(1, min(int(limit), 100)))):
        proof = json.loads(r["proof"] or "{}")
        out.append({"id": r["id"], "when": r["at"][:16], "kind": r["kind"], "what": KINDS.get(r["kind"], r["kind"]),
                    "title": r["title"], "outcome": r["outcome"], "reference": proof.get("reference", ""),
                    "page": proof.get("url", ""), "file": proof.get("file", "")})
    return out


def run_tool(memory: Memory, args: dict) -> str:
    days = int(args.get("days") or 14)
    rows = recent(memory, days)
    if not rows:
        return (f"Nothing was done on the user's behalf in the last {days} days. (Only finished tasks are kept here: "
                "calls made, forms and bookings sent, emails and messages sent.)")
    return json.dumps({"done": [{k: v for k, v in r.items() if k not in ("id", "file", "kind") and v != ""}
                                for r in rows],
                       "note": "Outcomes are Buddy's own notes from the call or the page. A reference number is the "
                               "one said or shown at the time; the company's own confirmation email is the record."},
                      ensure_ascii=False)
