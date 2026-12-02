"""Copy the pros: what well-known investment firms hold and newly bought, from their quarterly 13F filings at the SEC.

A firm managing more than $100 million in US stocks files a 13F within 45 days of each quarter's end, listing its
US stock positions (not short positions, not most foreign holdings). Buddy reads the filings of the firms below
through SEC EDGAR, the SEC's official site (the firm's SEC number is all that is sent, with the contact email SEC
asks every app for), and keeps:

  holdings   each filing's positions, named by ticker (the issuer's name matched to SEC's own list of companies
             and tickers; options and names that do not match are left out, and counted)
  moves      against the firm's filing before: a new position, or one added to by a quarter or more
  dates      every filing is known only from the day it was filed, never from the quarter it covers, so the
             strategy lab's ten-year replay uses nothing before it was public

What the lab reads (stratlab.py): pros_buying, how many tracked firms newly bought or added to a stock in their
latest filing (counted for 135 days after it was filed, until the next is due), and pros_holding, how many hold it.
The "Copy the pros" rule buys what two or more of them bought. Ten years of filings are read so the replay can
test it. A firm's own name as SEC has it is shown beside each one, so a wrong SEC number is easy to see.

No AI model is involved, and nothing is bought: these are paper picks like every other rule's.
"""

from __future__ import annotations

import json
import logging
import re
from bisect import bisect_right
from datetime import date, datetime, timedelta

from .memory import Memory
from .tools import ToolError, local_now

log = logging.getLogger(__name__)

FUNDS = {  # SEC number (CIK) -> (the firm, its best-known investor)
    "0001067983": ("Berkshire Hathaway", "Warren Buffett"),
    "0001336528": ("Pershing Square Capital Management", "Bill Ackman"),
    "0001649339": ("Scion Asset Management", "Michael Burry"),
    "0001536411": ("Duquesne Family Office", "Stanley Druckenmiller"),
    "0001061768": ("Baupost Group", "Seth Klarman"),
    "0001079114": ("Greenlight Capital", "David Einhorn"),
    "0001040273": ("Third Point", "Dan Loeb"),
    "0001167483": ("Tiger Global Management", "Chase Coleman"),
    "0001709323": ("Himalaya Capital Management", "Li Lu"),
}
QUARTERS, FRESH_DAYS, ADDED, WEEK_DAYS = 40, 135, 0.25, 7
EXTRA_KEY, OFF_KEY, STATE_KEY = "pros:extra_funds", "pros:removed_funds", "pros:state"
SCHEMA = """
CREATE TABLE IF NOT EXISTS pro_filings (
    accession TEXT PRIMARY KEY,
    cik TEXT NOT NULL,
    filed TEXT NOT NULL,            -- the day it became public
    period TEXT NOT NULL DEFAULT '',
    positions INTEGER NOT NULL DEFAULT 0,
    unmatched INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pro_holdings (
    accession TEXT NOT NULL,
    ticker TEXT NOT NULL,
    issuer TEXT NOT NULL DEFAULT '',
    shares REAL NOT NULL DEFAULT 0,
    value REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (accession, ticker)
);
"""
SUFFIXES = {"INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "LTD", "LIMITED", "PLC", "LLC", "LP",
            "SA", "NV", "AG", "SE", "THE", "NEW", "DEL", "HLDGS", "HOLDINGS", "COM", "CL", "A", "B", "C"}


def _ready(memory: Memory) -> None:
    memory.db.executescript(SCHEMA)


def _norm(name: str) -> str:
    words = re.sub(r"[^A-Z0-9 ]", " ", (name or "").upper().replace("&", " AND ")).split()
    while words and words[-1] in SUFFIXES:
        words.pop()
    return " ".join(w for w in words if w != "THE")


def funds(memory: Memory) -> dict[str, tuple[str, str]]:
    """The tracked firms: the built-in ones less any removed, plus any the owner added by SEC number."""
    try:
        extra = json.loads(memory.get(EXTRA_KEY) or "{}")
        off = set(json.loads(memory.get(OFF_KEY) or "[]"))
    except ValueError:
        extra, off = {}, set()
    out = {k: v for k, v in FUNDS.items() if k not in off}
    out.update({k: tuple(v) for k, v in extra.items()})
    return out


def add_fund(memory: Memory, cik: str, name: str = "") -> str:
    digits = re.sub(r"\D", "", str(cik))
    if not digits or len(digits) > 10:
        raise ToolError("Give the firm's SEC number (CIK), the digits on its EDGAR page.")
    cik = digits.zfill(10)
    extra = json.loads(memory.get(EXTRA_KEY) or "{}")
    extra[cik] = [name.strip()[:80] or f"Firm {int(cik)}", ""]
    memory.set(EXTRA_KEY, json.dumps(extra))
    off = [c for c in json.loads(memory.get(OFF_KEY) or "[]") if c != cik]
    memory.set(OFF_KEY, json.dumps(off))
    return f"Following SEC number {int(cik)}: its 13F filings are read at the next refresh."


def remove_fund(memory: Memory, cik: str) -> str:
    cik = re.sub(r"\D", "", str(cik)).zfill(10)
    extra = json.loads(memory.get(EXTRA_KEY) or "{}")
    extra.pop(cik, None)
    memory.set(EXTRA_KEY, json.dumps(extra))
    if cik in FUNDS:
        off = set(json.loads(memory.get(OFF_KEY) or "[]")) | {cik}
        memory.set(OFF_KEY, json.dumps(sorted(off)))
    return "Stopped following that firm. Its filings already read stay in the replay's history."


def parse_info_table(xml: bytes | str) -> list[dict]:
    """The positions in a 13F information table (namespaces ignored; read with text rules, not an XML parser)."""
    text = xml.decode("utf-8", "replace") if isinstance(xml, bytes) else xml
    out = []
    for block in re.findall(r"<(?:\w+:)?infoTable>(.*?)</(?:\w+:)?infoTable>", text, re.S | re.I):
        def tag(name: str) -> str:
            m = re.search(rf"<(?:\w+:)?{name}>\s*(.*?)\s*</(?:\w+:)?{name}>", block, re.S | re.I)
            return m.group(1).strip() if m else ""
        try:
            shares = float(tag("sshPrnamt") or 0)
            value = float(tag("value") or 0)
        except ValueError:
            continue
        out.append({"issuer": tag("nameOfIssuer"), "class": tag("titleOfClass"), "cusip": tag("cusip"),
                    "value": value, "shares": shares, "kind": tag("sshPrnamtType").upper() or "SH",
                    "option": tag("putCall")})
    return out


def _tickers(memory: Memory, env=None, fetch=None) -> dict[str, str]:
    """SEC's own list of companies: their normalised name -> ticker (the first listed, e.g. GOOGL before GOOG)."""
    from . import market_school  # noqa: PLC0415
    try:
        market_school._cik(memory, "AAPL", env, fetch)  # loads or refreshes SEC's list (kept 30 days)
    except ToolError:
        pass
    saved = json.loads(memory.get(market_school.TICKERS_KEY) or "{}").get("map", {})
    out: dict[str, str] = {}
    for ticker, (_, title) in saved.items():
        out.setdefault(_norm(title), ticker)
    return out


def _call(memory: Memory, url: str, env=None, fetch=None, raw: bool = False):
    from . import gateway, market_school  # noqa: PLC0415
    return gateway.call_url(memory, "sec", [url], headers=market_school._sec_headers(env), fetch=fetch, raw=raw,
                            purpose="copy the pros")


def refresh(memory: Memory, env=None, fetch=None, quarters: int = QUARTERS) -> dict:
    """Read new 13F filings of every tracked firm (up to ten years back the first time)."""
    _ready(memory)
    names = _tickers(memory, env, fetch)
    state = {"at": local_now().isoformat(timespec="minutes"), "funds": {}, "new_filings": 0}
    for cik, (firm, _) in funds(memory).items():
        try:
            sub = _call(memory, f"https://data.sec.gov/submissions/CIK{cik}.json", env, fetch) or {}
        except Exception as e:  # noqa: BLE001 - one firm failing never stops the rest
            state["funds"][cik] = {"error": f"{type(e).__name__}: {str(e)[:120]}"}
            continue
        def thirteen_f(page: dict) -> list[tuple]:
            return [(f, a, d, p) for f, a, d, p in zip(page.get("form") or [], page.get("accessionNumber") or [],
                                                         page.get("filingDate") or [], page.get("reportDate") or [])
                    if f == "13F-HR"]
        rows = thirteen_f((sub.get("filings") or {}).get("recent") or {})
        for older in (sub.get("filings") or {}).get("files") or []:  # a busy filer's older filings are on more pages
            if len(rows) >= quarters or not older.get("name"):
                break
            try:
                rows += thirteen_f(_call(memory, f"https://data.sec.gov/submissions/{older['name']}", env, fetch) or {})
            except Exception:  # noqa: BLE001 - the recent ones still count
                log.info("pros: an older submissions page could not be read", exc_info=True)
                break
        rows = rows[:quarters]
        sec_name = str(sub.get("name") or "")
        first = (firm.split() or [""])[0].upper()
        state["funds"][cik] = {"sec_name": sec_name, "filings": len(rows),
                               "check": bool(first) and first not in sec_name.upper()}
        for _, acc, filed, period in rows:
            if memory.db.execute("SELECT 1 FROM pro_filings WHERE accession = ?", (acc,)).fetchone():
                continue
            try:
                folder = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}"
                index = _call(memory, folder + "/index.json", env, fetch) or {}
                files = [i.get("name", "") for i in (index.get("directory") or {}).get("item") or []]
                table = next((n for n in files if n.lower().endswith(".xml") and n.lower() != "primary_doc.xml"), None)
                if not table:
                    continue
                held = parse_info_table(_call(memory, f"{folder}/{table}", env, fetch, raw=True) or b"")
            except Exception:  # noqa: BLE001 - this filing is tried again next time
                log.info("pros: filing %s could not be read", acc, exc_info=True)
                continue
            got: dict[str, dict] = {}
            unmatched = 0
            for h in held:
                if h["option"] or h["kind"] != "SH":
                    continue  # options and bonds are not positions in the stock
                ticker = names.get(_norm(h["issuer"]))
                if not ticker:
                    unmatched += 1
                    continue
                g = got.setdefault(ticker, {"issuer": h["issuer"], "shares": 0.0, "value": 0.0})
                g["shares"] += h["shares"]
                g["value"] += h["value"]
            memory.db.execute("INSERT OR REPLACE INTO pro_filings (accession, cik, filed, period, positions, unmatched) "
                              "VALUES (?, ?, ?, ?, ?, ?)", (acc, cik, filed, period or "", len(got), unmatched))
            memory.db.executemany("INSERT OR REPLACE INTO pro_holdings (accession, ticker, issuer, shares, value) VALUES "
                                  "(?, ?, ?, ?, ?)", [(acc, t, g["issuer"][:80], g["shares"], g["value"])
                                                      for t, g in got.items()])
            memory.db.commit()
            state["new_filings"] += 1
    memory.set(STATE_KEY, json.dumps(state))
    return state


def due(memory: Memory, now: datetime | None = None) -> bool:
    now = now or local_now()
    try:
        last = json.loads(memory.get(STATE_KEY) or "{}").get("at", "")
        return not last or datetime.fromisoformat(last) < now - timedelta(days=WEEK_DAYS)
    except (ValueError, TypeError):
        return True


def _book(memory: Memory) -> dict[str, list[tuple[str, dict[str, float]]]]:
    """cik -> [(filed, {ticker: shares})] oldest first."""
    _ready(memory)
    held: dict[str, dict[str, float]] = {}
    for r in memory.db.execute("SELECT accession, ticker, shares FROM pro_holdings"):
        held.setdefault(r["accession"], {})[r["ticker"]] = r["shares"]
    out: dict[str, list] = {}
    for r in memory.db.execute("SELECT accession, cik, filed FROM pro_filings ORDER BY filed"):
        out.setdefault(r["cik"], []).append((r["filed"], held.get(r["accession"], {})))
    return out


def timeline(memory: Memory):
    """A function: day (YYYY-MM-DD) -> {ticker: (firms buying, firms holding)}, from each firm's latest filing made
    by that day and no more than 135 days old. A firm's first filing on record counts as holding, not buying."""
    book = _book(memory)
    days = {cik: [f for f, _ in rows] for cik, rows in book.items()}
    cache: dict[tuple, dict] = {}

    def at(day: str) -> dict[str, tuple[int, int]]:
        oldest = (date.fromisoformat(day[:10]) - timedelta(days=FRESH_DAYS)).isoformat()
        pick = []
        for cik, rows in book.items():
            i = bisect_right(days[cik], day[:10]) - 1
            if i >= 0 and rows[i][0] >= oldest:
                pick.append((cik, i))
        key = tuple(sorted(pick))
        if key not in cache:
            got: dict[str, list[int]] = {}
            for cik, i in pick:
                now, before = book[cik][i][1], (book[cik][i - 1][1] if i > 0 else None)
                for ticker, shares in now.items():
                    g = got.setdefault(ticker, [0, 0])
                    g[1] += 1
                    if before is not None and (ticker not in before or shares >= before[ticker] * (1 + ADDED)):
                        g[0] += 1
            cache[key] = {t: (b, h) for t, (b, h) in got.items()}
        return cache[key]
    return at


def symbols(memory: Memory, limit: int = 120) -> list[str]:
    """The stocks the lab should watch for this rule: every stock two or more firms bought at any filing on record
    (so the replay is not limited to what they hold today), then today's most held."""
    try:
        line, book = timeline(memory), _book(memory)
    except Exception:  # noqa: BLE001
        return []
    seen: dict[str, tuple[int, int]] = {}
    for day in sorted({f for rows in book.values() for f, _ in rows}):
        for t, (b, h) in line(day).items():
            if b >= 2 or h >= 2:
                old = seen.get(t, (0, 0))
                seen[t] = (max(old[0], b), max(old[1], h))
    return [t for t, _ in sorted(seen.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))][:limit]


def view(memory: Memory, today: date | None = None) -> dict:
    """For the Invest page: each firm's latest filing (its biggest positions, new and added ones, what it sold), and
    what several of them bought."""
    today = today or local_now().date()
    _ready(memory)
    try:
        state = json.loads(memory.get(STATE_KEY) or "{}")
    except ValueError:
        state = {}
    rows = {}
    for r in memory.db.execute("SELECT * FROM pro_filings ORDER BY filed"):
        rows.setdefault(r["cik"], []).append(dict(r))
    firms = []
    for cik, (firm, investor) in funds(memory).items():
        mine = rows.get(cik) or []
        info = (state.get("funds") or {}).get(cik) or {}
        item = {"cik": str(int(cik)), "firm": firm, "investor": investor, "sec_name": info.get("sec_name", ""),
                "check": bool(info.get("check")), "error": info.get("error", ""), "filings": len(mine)}
        if mine:
            last, prev = mine[-1], (mine[-2] if len(mine) > 1 else None)
            now = {r["ticker"]: dict(r) for r in memory.db.execute(
                "SELECT ticker, issuer, shares, value FROM pro_holdings WHERE accession = ?", (last["accession"],))}
            before = {r["ticker"]: r["shares"] for r in memory.db.execute(
                "SELECT ticker, shares FROM pro_holdings WHERE accession = ?", (prev["accession"],))} if prev else None
            total = sum(h["value"] for h in now.values()) or 1.0
            top = sorted(now.values(), key=lambda h: -h["value"])[:10]
            item.update({"filed": last["filed"], "period": last["period"], "positions": last["positions"],
                         "unmatched": last["unmatched"],
                         "top": [{"ticker": h["ticker"], "issuer": h["issuer"], "share": round(h["value"] / total, 4)}
                                 for h in top]})
            if before is not None:
                item["new"] = sorted(t for t in now if t not in before)
                item["added"] = sorted(t for t, h in now.items() if t in before and before[t] and
                                       h["shares"] >= before[t] * (1 + ADDED))
                item["sold"] = sorted(t for t in before if t not in now)
        firms.append(item)
    line = timeline(memory)(today.isoformat())
    together = sorted(((t, b, h) for t, (b, h) in line.items() if b >= 2 or h >= 3), key=lambda x: (-x[1], -x[2], x[0]))
    return {"firms": firms, "together": [{"ticker": t, "buying": b, "holding": h} for t, b, h in together[:30]],
            "checked": state.get("at", ""), "new_filings": state.get("new_filings", 0),
            "note": "From the firms' 13F filings at the SEC, which come up to 45 days after each quarter and show only US "
                    "stock positions held long. They may have sold since. Paper picks only: nothing is bought."}
