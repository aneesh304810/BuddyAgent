"""The strategy lab in conversation: "which strategies are waiting for me?", "approve the momentum strategy",
"pause it", "make a strategy from the time-series momentum paper".

  waiting   rules read from papers that passed their test on past prices and wait for the owner's yes
  list      every strategy: built-in and the owner's, with its record on past prices and live (paper trades)
  approve   after the owner's yes (asked here, with what it buys and its record): it paper-trades from the next
            weekday. Pretend money only: no real order is ever placed
  pause     stops opening new paper trades (its record is kept); remove deletes the rule and its trades, after a yes
  make      a paper from the research library (its words or key) is read into a rule by Claude and tested on past
            prices now; the result is told in the app (or here, when there's no app to tell)

Strategy records are public market figures; nothing here is personal. Code only, except the reading in make.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re

from .memory import Memory
from .tools import ToolError

log = logging.getLogger(__name__)


def _strategies(memory: Memory) -> list[dict]:
    from . import stratrepo, stratrules  # noqa: PLC0415
    mine = {r["key"] for r in stratrules.rules(memory)}  # the owner's rules (from papers and documents)
    out = []
    for s in stratrepo.view(memory)["strategies"]:
        h, live = s.get("history") or {}, s.get("live") or {}
        out.append({"key": s["key"], "name": s["name"], "buys": s.get("rule", ""), "status": s.get("status", ""),
                    "yours": s["key"] in mine, "source": s.get("source", ""),
                    "test_on_past_prices": s.get("verdict", ""), "why": "; ".join(s.get("reasons") or [])[:240],
                    "past_trades": h.get("trades"), "past_vs_market_per_trade": h.get("average_vs_market"),
                    "live_trades": live.get("trades"), "live_vs_market_per_trade": live.get("average_vs_market"),
                    "live_state": (s.get("watch") or {}).get("says", "")})
    return out


def _find(memory: Memory, what: str, yours_only: bool = True) -> dict:
    words = [w for w in re.findall(r"[a-z0-9]{3,}", str(what or "").lower()) if w not in ("strategy", "rule", "the")]
    pool = [s for s in _strategies(memory) if s["yours"] or not yours_only]
    exact = [s for s in pool if s["key"] == what or s["name"].lower() == str(what or "").strip().lower()]
    hits = exact or [s for s in pool if words and all(w in f"{s['name']} {s['key']}".lower() for w in words)]
    if not hits:
        raise ToolError(f"No strategy of yours matches \"{what}\". Say 'which strategies are waiting' to see them.")
    if len(hits) > 1:
        raise ToolError("Which one? " + "; ".join(f"{s['name']} ({s['key']})" for s in hits[:6]))
    return hits[0]


def _record(s: dict) -> str:
    if s["past_trades"]:
        vs = s["past_vs_market_per_trade"]
        return (f"on past prices {s['past_trades']} trades"
                + (f", {vs:+.1%} a trade against the S&P 500" if isinstance(vs, (int, float)) else ""))
    return "not tested on past prices (it reads figures with no history)"


async def make(memory: Memory, key: str, deliver=None) -> dict:
    """Queue a research-library paper for the lab and read and test it now. With deliver, in the background (the
    result is told in the app); without, here."""
    from . import researchdesk, researchlib, stratauto  # noqa: PLC0415
    got = await asyncio.to_thread(researchlib.send_to_lab, memory, key)
    if got["status"] != "new" or got["item_id"] is None:
        got["said"] = "It was already read for the lab: see it in Intelligence → Strategies."
        return got

    async def run() -> str:
        items = await asyncio.to_thread(lambda: [i for i in researchdesk.queue(memory, "new", 200)
                                                 if i["id"] == got["item_id"]])
        done = await stratauto.daily(memory, items=items)
        said = stratauto.message(done) or (
            f"📚 Read \"{got['title'][:90]}\" for the strategy lab: "
            + ("it became a rule, but its test on past prices didn't pass, so it was removed."
               if done["removed"] else "no testable rule came out of it (it needs figures Buddy doesn't measure "
               "from daily prices).") + " Details in Intelligence → Strategies.")
        if deliver is not None:
            await deliver("news", said)
        return said

    if deliver is None:
        got["said"] = await run()
        return got

    async def background() -> None:
        try:
            await run()
        except Exception:
            log.exception("strategy lab: making a strategy failed")
    asyncio.create_task(background())
    got["said"] = ("Reading it into a rule and testing it on past prices now: I'll tell you in the app in a minute or "
                   "two. If it passes, it waits for your yes.")
    return got


TOOL = {
    "name": "strategy_lab",
    "description": "Buddy's strategy lab (paper trading only: pretend money, no real order ever). waiting: the rules "
    "read from papers that passed their test on past prices and wait for the owner's yes. list: every strategy with "
    "its record on past prices and live. approve (what = its name or key): starts it paper trading after the "
    "owner's yes (the tool asks). pause (what): stops it opening new trades. remove (what): deletes it and its trades "
    "(the tool asks). make (paper = a research-library paper's key, or words from its title): Claude reads it into a "
    "rule and it's tested on past prices; the result comes in the app. Say records as they are: a test on past prices "
    "flatters (today's list of companies), live paper trades are the real test. ready: \"are we ready for real money / real trading?\": each rule and the owner's $100,000 Signals book against the tests (finished trades, after costs, against the S&P 500, rising and falling markets, time, the replay) and the models, with one verdict; say the verdict and what is missing. Buddy never places a real order. pros: 'what did Buffett buy?', 'copy the pros': the tracked investment firms' latest 13F filings (new, added, sold, biggest positions) and what several bought; filings come up to 45 days after the quarter.",
    "input_schema": {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["waiting", "list", "approve", "pause", "remove", "make", "ready", "pros"]},
        "what": {"type": "string"}, "paper": {"type": "string"}},
        "required": ["action"], "additionalProperties": False},
}


async def run_tool(memory: Memory, args: dict, thrift=None, deliver=None) -> str:
    from . import stratrules  # noqa: PLC0415
    action = args.get("action")
    if action == "pros":
        from . import pros  # noqa: PLC0415
        got = await asyncio.to_thread(pros.view, memory)
        return json.dumps({"firms": [{k: f.get(k) for k in ("firm", "investor", "filed", "period", "new", "added", "sold",
                                                            "top", "check", "error")} for f in got["firms"]],
                           "bought_by_several": got["together"][:15], "note": got["note"]}, ensure_ascii=False)
    if action == "ready":
        from . import readiness  # noqa: PLC0415
        got = await asyncio.to_thread(readiness.check, memory)
        brief = lambda x: {"name": x["name"], "passed": f"{x['passed']} of {x['of']}", "missing": x["missing"],  # noqa: E731
                           "finished_trades": x["finished"]["closed"],
                           "per_trade_vs_sp500": x["finished"]["average_vs_market"],
                           **({"fast_track": f"{x['fast']['passed']} of {x['fast']['of']}",
                               "fast_track_missing": x["fast"]["missing"], "trading": x["trading"]}
                              if "fast" in x else {})}
        return json.dumps({"verdict": got["verdict"], "fast_track": got["fast_track"],
                           "focus": (got.get("focus") or {}).get("keys"), "your_100000": got["signals"]["pot"],
                           "signals_book": brief(got["signals"]), "lab_rules": [brief(r) for r in got["rules"]],
                           "models": got["models"], "notes": got["notes"], "how": got["how"]}, ensure_ascii=False)
    if action in ("waiting", "list"):
        rows = await asyncio.to_thread(_strategies, memory)
        if action == "waiting":
            rows = [s for s in rows if s["yours"] and s["status"] == "proposed"]
            rows.sort(key=lambda s: s["test_on_past_prices"] != "passed")  # the ones that passed their test first
            if not rows:
                return "No strategies are waiting for your yes."
        return json.dumps({"strategies": rows, "note": "Paper trading only. A test on past prices uses today's list of "
                           "companies (those that failed are missing), so it flatters; live trades are the real test."},
                          ensure_ascii=False)
    if action == "make":
        from . import researchlib  # noqa: PLC0415
        paper = str(args.get("paper") or "").strip()
        if not paper:
            raise ToolError("Which paper? Its title words, or open it on the Research page and tap Make a strategy.")
        key = paper
        if not await asyncio.to_thread(lambda: memory.db.execute("SELECT 1 FROM papers WHERE key = ?", (paper,)).fetchone()):
            found = (await asyncio.to_thread(researchlib.papers, memory, "finance", paper))["papers"] or \
                (await asyncio.to_thread(researchlib.papers, memory, "", paper))["papers"]
            if not found:
                raise ToolError(f"No paper in the research library matches \"{paper}\".")
            key = found[0]["key"]
        got = await make(memory, key, deliver)
        return json.dumps({"paper": got["title"], "said": got["said"]}, ensure_ascii=False)
    s = await asyncio.to_thread(_find, memory, str(args.get("what") or ""))
    if action == "pause":
        await asyncio.to_thread(stratrules.decide, memory, s["key"], "pause")
        return f"Paused {s['name']}: it opens no new paper trades; its record is kept. Say approve to start it again."
    if thrift is None:
        return "I need your yes for that, and I can't ask right now."
    if action == "approve":
        if s["status"] == "active":
            return f"{s['name']} is already paper trading."

        async def go() -> str:
            await asyncio.to_thread(stratrules.decide, memory, s["key"], "approve")
            return (f"Approved {s['name']}: it paper-trades from the next weekday with pretend money, with its own "
                    "record against the S&P 500. Nothing real is bought.")
        return thrift.ask_action(f"Approve {s['name']} for paper trading? It buys: {s['buys']}. Its record: "
                                 f"{_record(s)}. Pretend money only.", go)
    if action == "remove":
        async def gone() -> str:
            await asyncio.to_thread(stratrules.decide, memory, s["key"], "remove")
            return f"Removed {s['name']} and its paper trades."
        return thrift.ask_action(f"Remove {s['name']} and its paper trades for good?", gone)
    raise ToolError("Unknown action.")
