"""Track Claude token usage and cost, and enforce the monthly budget."""

import contextlib
import re
import time
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone

from .memory import Memory
from .tools import local_now

# USD per million tokens: (input, output). Cache reads cost 0.1x input (unless CACHE_READ says
# otherwise), cache writes 1.25x.
# Longer names first: prices are matched by prefix.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),  # prompts up to 100K tokens; Buddy's are far smaller
    "claude-haiku-4-5": (1.00, 5.00),
}
CACHE_READ = {"claude-opus-5-5": 0.20}  # USD per million: Opus 5.5 reads cache at $0.20, not 0.1x input
FALLBACK_PRICE = PRICES["claude-opus-5"]  # unknown model: assume the dearest current one
WEB_SEARCH_USD = 0.01  # per search ($10 per 1,000); web fetch is not metered


def cost_usd(model: str, usage) -> float:
    price_in, price_out = next(
        (p for name, p in PRICES.items() if model.startswith(name)), FALLBACK_PRICE
    )
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    searches = web_searches(usage)
    return (
        usage.input_tokens * price_in
        + cache_read * next((p for name, p in CACHE_READ.items() if model.startswith(name)), price_in * 0.1)
        + cache_write * price_in * 1.25
        + usage.output_tokens * price_out
    ) / 1_000_000 + searches * WEB_SEARCH_USD


def _add(memory: Memory, key: str, amount: float) -> None:
    memory.db.execute(
        "INSERT INTO kv (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET "
        "value = CAST(CAST(value AS REAL) + CAST(excluded.value AS REAL) AS TEXT)",
        (key, str(amount)),
    )


def spent_on(memory: Memory, day: str, purpose: str = "") -> float:
    """Spend on a local calendar day (YYYY-MM-DD), optionally for one purpose."""
    value = memory.get(f"spend:{purpose + ':' if purpose else ''}{day}")
    return float(value) if value else 0.0


def web_searches(usage) -> int:
    server_tools = getattr(usage, "server_tool_use", None)
    return (getattr(server_tools, "web_search_requests", 0) or 0) if server_tools else 0


# The conversation turn being answered: every model call made for it is tagged, so a
# thumbs up or down on the reply lands on all the models that worked on it.
current_turn: ContextVar[str] = ContextVar("current_turn", default="")
VERDICTS = ("used", "fixed", "redone")
KEEP_CALLS_DAYS = 90
ROOM_PURPOSES = {"listen", "think", "addressing"}
PREVIEW_CHARS = 280


def _preview(text: str) -> str:
    from .privacy import mask

    text = " ".join((text or "").split())
    return mask(text[:PREVIEW_CHARS * 2])[:PREVIEW_CHARS]


def log_call(memory: Memory, *, provider: str, model: str, purpose: str, input_tokens: int = 0,
             output_tokens: int = 0, cache_read: int = 0, cache_write: int = 0, searches: int = 0,
             cost: float = 0.0, seconds: float | None = None, ok: bool = True, stop: str = "",
             tools: str = "", request: str = "", reply: str = "", verdict: str = "") -> int:
    """One row per model request, for the Insights dashboard. Previews are short and masked."""
    now = datetime.now(timezone.utc)
    cursor = memory.db.execute(
        """INSERT INTO model_calls (at, provider, model, purpose, input_tokens, output_tokens, cache_read_tokens,
             cache_write_tokens, web_searches, cost_usd, seconds, ok, stop, tools, request, reply, turn, verdict)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (now.isoformat(), provider, model, purpose or "chat", input_tokens, output_tokens, cache_read, cache_write,
         searches, cost, None if seconds is None else round(seconds, 2), 1 if ok else 0, stop[:200], tools[:200],
         _preview(request), _preview(reply), current_turn.get(), verdict),
    )
    call_id = cursor.lastrowid
    memory.db.execute("DELETE FROM model_calls WHERE at < ?", ((now - timedelta(days=KEEP_CALLS_DAYS)).isoformat(),))
    memory.db.commit()
    with contextlib.suppress(Exception):  # the meter: a request for the module this purpose belongs to
        from . import modules  # noqa: PLC0415
        modules.note_request(memory, purpose or "chat", cost)
    return call_id


def frequent_tools(memory: Memory, days: int = 30, share: float = 0.15, at_least: int = 20, limit: int = 4) -> list[str]:
    """The tools this owner's questions need most: used in at least `share` of their replies over the last `days`
    (given at least `at_least` replies to judge by), the top `limit`, in name order. These are worth keeping in
    front of Claude on every turn; any other tool is found by search when a question needs it, which adds a step."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = memory.db.execute("SELECT tools FROM turns WHERE at >= ? AND via = 'user'", (since,)).fetchall()
    if len(rows) < at_least:
        return []
    used: dict[str, int] = {}
    for row in rows:
        for name in {t.strip() for t in (row["tools"] or "").split(",") if t.strip()}:
            used[name] = used.get(name, 0) + 1
    often = sorted((n for n, c in used.items() if c / len(rows) >= share), key=lambda n: (-used[n], n))[:limit]
    return sorted(often)


def log_turn(memory: Memory, *, turn: str, via: str, first_model: str, final_model: str,
             first_word: float | None, total: float, rounds: int, tools: list[str], sentences: int,
             filler: bool, outcome: str) -> None:
    """One row per reply, timed from the user's side."""
    if not turn:
        return
    now = datetime.now(timezone.utc)
    memory.db.execute(
        """INSERT OR REPLACE INTO turns (turn, at, via, first_model, final_model, first_word_seconds,
             total_seconds, rounds, tools, sentences, filler, outcome) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (turn, now.isoformat(), via, first_model, final_model, None if first_word is None else round(first_word, 2),
         round(total, 2), rounds, ", ".join(dict.fromkeys(tools))[:300], sentences, 1 if filler else 0, outcome[:80]),
    )
    memory.db.execute("DELETE FROM turns WHERE at < ?", ((now - timedelta(days=KEEP_CALLS_DAYS)).isoformat(),))
    memory.db.commit()
    if (first_word or 0) * 1000 >= 4000 or outcome not in ("ok", "interrupted"):  # diagnostics: slow or failed
        from . import diagnostics

        diagnostics.server_event(memory, "server", "slow_reply", with_load=True,
                                 first_word_ms=round((first_word or 0) * 1000), total_ms=round(total * 1000),
                                 model=final_model[:30], rounds=rounds, tools=len(tools), outcome=outcome[:30], via=via)


def log_tool(memory: Memory, tool: str, seconds: float, ok: bool, error: str = "") -> None:
    """One tool run (an agent's, Zapier's or Buddy's own), for Insights."""
    from .privacy import mask

    agent = tool.split("__", 1)[0] if "__" in tool else "buddy"
    now = datetime.now(timezone.utc)
    memory.db.execute("INSERT INTO tool_calls (at, turn, tool, agent, seconds, ok, error) VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (now.isoformat(), current_turn.get(), tool, agent, round(seconds, 2), 1 if ok else 0,
                       mask(error)[:160]))
    memory.db.execute("DELETE FROM tool_calls WHERE at < ?", ((now - timedelta(days=KEEP_CALLS_DAYS)).isoformat(),))
    memory.db.commit()
    with contextlib.suppress(Exception):  # the meter: a use of the module this tool belongs to
        from . import modules  # noqa: PLC0415
        modules.note_use(memory, tool)


def set_verdict(memory: Memory, call_id: int, verdict: str, note: str = "") -> bool:
    """Claude's review of a free model's answer: used as-is, fixed, or redone."""
    if verdict not in VERDICTS:
        return False
    cursor = memory.db.execute(
        "UPDATE model_calls SET verdict = ?, stop = CASE WHEN ? = '' THEN stop ELSE ? END "
        "WHERE id = ? AND provider != 'claude'", (verdict, note, ("review: " + note)[:200], int(call_id)))
    memory.db.commit()
    return cursor.rowcount > 0


def how(memory: Memory, turn: str) -> str:
    """One plain line on how a reply was made, from the calls logged for its turn: which AI answered, whether a
    free model helped with a public part, and the tools used. Empty when nothing was logged for the turn."""
    if not turn:
        return ""
    rows = memory.db.execute("SELECT provider, tools FROM model_calls WHERE turn = ? ORDER BY id", (turn,)).fetchall()
    if not rows:
        return ""
    providers = {str(r["provider"]).split(" ")[0].lower() for r in rows} - {"cpu", ""}
    from . import free_models  # noqa: PLC0415
    others = sorted(providers & (set(free_models.PROVIDERS) | {"openai"}))  # AI models only, not other services
    if "claude" not in providers and not others:
        return ""
    if "claude" in providers and others:
        said = f"Answered by Claude, with a free model ({', '.join(others)}) for a public part"
    elif others:
        said = f"Answered by a free model ({', '.join(others)}); nothing personal was sent to it"
    else:
        said = "Answered by Claude"
    tools = []
    for r in rows:
        for t in re.split(r"[,\s]+", str(r["tools"] or "")):
            name = t.strip("[]'\"").replace("_", " ")
            if name and name not in tools:
                tools.append(name)
    if tools:
        said += " · used " + ", ".join(tools[:3]) + (f" and {len(tools) - 3} more" if len(tools) > 3 else "")
    return said


def rate_turn(memory: Memory, turn: str, up: bool | None) -> int:
    """Your thumbs on a reply: up, down, or None to clear. Returns the calls it covers."""
    if not turn:
        return 0
    cursor = memory.db.execute("UPDATE model_calls SET rating = ? WHERE turn = ?",
                               (None if up is None else (1 if up else -1), turn))
    memory.db.commit()
    return cursor.rowcount


def _reply_parts(response) -> tuple[str, str, str]:
    """(text, tools asked for, stop reason) from a Claude response."""
    text, tools = [], []
    for block in getattr(response, "content", None) or []:
        kind = getattr(block, "type", "")
        if kind == "text":
            text.append(block.text)
        elif kind in ("tool_use", "server_tool_use", "mcp_tool_use"):
            tools.append(getattr(block, "name", kind))
    return " ".join(text), ", ".join(dict.fromkeys(tools)), str(getattr(response, "stop_reason", "") or "")


def record(memory: Memory, model: str, usage, purpose: str = "", *, response=None, started: float | None = None,
           request: str = "", label: str = "") -> float:
    """Log one response's cost. `purpose` (e.g. "listen") gets its own daily tally.
    `label` names it on the Insights dashboard when it differs from `purpose`; `started`
    (time.monotonic() before the call) gives the answer time."""
    day = datetime.now(timezone.utc).date().isoformat()
    cost = cost_usd(model, usage)
    # Daily allowances follow the user's own midnight, wherever they are.
    local_day = local_now().date().isoformat()
    _add(memory, f"spend:{local_day}", cost)
    if purpose:
        _add(memory, f"spend:{purpose}:{local_day}", cost)
    if searches := web_searches(usage):
        # Not a "spend:" key: searches are part of the purposes above, counted for FinOps.
        _add(memory, f"searches:{local_day}", searches)
    memory.db.execute(
        """INSERT INTO usage (day, model, input_tokens, output_tokens,
                              cache_read_tokens, cache_write_tokens, cost_usd)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(day, model) DO UPDATE SET
             input_tokens = input_tokens + excluded.input_tokens,
             output_tokens = output_tokens + excluded.output_tokens,
             cache_read_tokens = cache_read_tokens + excluded.cache_read_tokens,
             cache_write_tokens = cache_write_tokens + excluded.cache_write_tokens,
             cost_usd = cost_usd + excluded.cost_usd""",
        (
            day,
            model,
            usage.input_tokens,
            usage.output_tokens,
            getattr(usage, "cache_read_input_tokens", 0) or 0,
            getattr(usage, "cache_creation_input_tokens", 0) or 0,
            cost,
        ),
    )
    text, tools, stop = _reply_parts(response)
    if purpose in ROOM_PURPOSES or label in ROOM_PURPOSES:
        text, request = "", ""  # about room speech (other people's words): counted, never kept
    log_call(memory, provider="claude", model=model, purpose=label or purpose or "chat",
             input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
             cache_read=getattr(usage, "cache_read_input_tokens", 0) or 0,
             cache_write=getattr(usage, "cache_creation_input_tokens", 0) or 0, searches=searches, cost=cost,
             seconds=None if started is None else time.monotonic() - started, stop=stop, tools=tools,
             request=request, reply=text)
    return cost


def month_to_date(memory: Memory) -> float:
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    row = memory.db.execute(
        "SELECT COALESCE(SUM(cost_usd), 0) AS total FROM usage WHERE day LIKE ?", (f"{month}-%",)
    ).fetchone()
    return float(row["total"])


def summary(memory: Memory) -> list[dict]:
    rows = memory.db.execute(
        "SELECT substr(day, 1, 7) AS month, model, SUM(input_tokens) AS input_tokens, "
        "SUM(output_tokens) AS output_tokens, SUM(cache_read_tokens) AS cache_read_tokens, "
        "ROUND(SUM(cost_usd), 4) AS cost_usd FROM usage GROUP BY month, model ORDER BY month DESC"
    )
    return [dict(r) for r in rows]


def count(memory: Memory, name: str, n: int = 1) -> None:
    """A monthly counter (router choices, free-model calls...) for the cost report."""
    month = local_now().strftime("%Y-%m")
    _add(memory, f"count:{name}:{month}", n)
