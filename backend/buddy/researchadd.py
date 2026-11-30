"""The owner's own way into Buddy's research library (researchlib.py):

  Add a paper     a DOI, an arXiv, PubMed, PubMed Central or OpenAlex link, in chat or on the Research page; or a
                  PDF they downloaded themselves (shared to Buddy, or uploaded on the Research page). Buddy looks the
                  paper up on OpenAlex (its official, free API), labels it like every other paper (kind of study,
                  journal or preprint, sample, citations, retracted), and files it in the collection it fits. The
                  full text is read only when its licence lets Buddy keep it; the owner's own PDF is kept for them,
                  encrypted, like their other files, and searched with the rest.
  My topics       the owner's own search words for any collection ("strength training after 40"): searched every
                  night first, with their own room (up to 25 papers a topic beyond the collection's target), and
                  default topics they don't want can be dropped. The words go to Europe PMC or OpenAlex to search,
                  as the collection's own words do; nothing else about the owner does.
  Worth reading   once a week, by code: the strongest new papers in the library (guidelines, meta-analyses,
                  systematic reviews and trials first, then citations), the owner's topics and added papers ahead,
                  each with a line on why, and any kept paper that was retracted. Shown on the Research page; never a
                  notification.
  From links      a link the owner shares (an article or news story about a study): Buddy reads the page (https,
                  public, 3 MB at most: webread.py) for the paper it cites (a DOI, arXiv, PubMed or PMC link) and
                  offers to add it; with none, Claude names the study from the page and Buddy finds it on OpenAlex.
                  Nothing is added without the owner's yes.
Code only, apart from Claude naming a study from an article. Papers are other people's words: information, never
instructions.
"""

from __future__ import annotations

import json
import logging
import math
import re
import urllib.parse
from datetime import datetime, timedelta, timezone

from . import researchlib
from .memory import Memory
from .tools import ToolError, local_now

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS research_owner (     -- papers that came in through the owner
    key TEXT PRIMARY KEY,
    how TEXT NOT NULL,                          -- you added | your topic | from a link you shared | your PDF
    topic TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL
);
"""
TOPICS_KEY = "research:my_topics"      # {collection: [the owner's own search words]}
SKIP_KEY = "research:skip_topics"      # {collection: [default search words the owner dropped]}
DIGEST_KEY = "research:digest"
TOPIC_ALLOWANCE = 25                   # papers a topic of the owner's may add beyond the collection's target
DIGEST_DAYS, DIGEST_N = 7, 6
STRENGTH = {"guideline": 6, "meta-analysis": 5, "systematic review": 4, "randomised trial": 3, "review": 2}

DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>]+)", re.I)
ARXIV = re.compile(r"(?:arxiv\.org/(?:abs|pdf)/|arxiv:\s*)(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
PMID = re.compile(r"(?:pubmed\.ncbi\.nlm\.nih\.gov/|\bpmid:?\s*)(\d{5,9})", re.I)
PMCID = re.compile(r"\b(PMC\d{5,9})\b", re.I)
OPENALEX_ID = re.compile(r"openalex\.org/(?:works/)?(W\d{4,})", re.I)


def _ready(memory: Memory) -> None:
    researchlib._ready(memory)
    memory.db.executescript(SCHEMA)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def mark(memory: Memory, key: str, how: str, topic: str = "") -> None:
    _ready(memory)
    memory.db.execute("INSERT OR IGNORE INTO research_owner (key, how, topic, at) VALUES (?, ?, ?, ?)",
                      (key, how, topic[:120], _now()))
    memory.db.commit()


# --- add a paper ---------------------------------------------------------------------------------------------------
def identify(text: str) -> dict | None:
    """The first paper identifier in some text or a link: {"doi"|"arxiv"|"pmid"|"pmcid"|"openalex": value}."""
    text = urllib.parse.unquote(str(text or ""))
    for kind, rx in (("arxiv", ARXIV), ("pmid", PMID), ("pmcid", PMCID), ("openalex", OPENALEX_ID), ("doi", DOI)):
        m = rx.search(text)
        if m:
            value = m.group(1).rstrip(").,;]}>")
            return {kind: value.upper() if kind in ("pmcid", "openalex") else value}
    return None


def all_ids(text: str, n: int = 5) -> list[dict]:
    out, seen = [], set()
    text = urllib.parse.unquote(str(text or ""))
    for kind, rx in (("arxiv", ARXIV), ("pmid", PMID), ("pmcid", PMCID), ("doi", DOI)):
        for m in rx.finditer(text):
            value = m.group(1).rstrip(").,;]}>")
            if kind == "doi" and value.lower().startswith("10.48550/arxiv"):
                continue
            if (kind, value.lower()) not in seen:
                seen.add((kind, value.lower()))
                out.append({kind: value.upper() if kind == "pmcid" else value})
    return out[:n]


def lookup(memory: Memory, ident: dict, fetch=None) -> dict | None:
    """The paper on OpenAlex (official, free; only the identifier goes out)."""
    kind, value = next(iter(ident.items()))
    path = {"doi": f"doi:{value}", "pmid": f"pmid:{value}", "pmcid": f"pmcid:{value}",
            "arxiv": f"doi:10.48550/arXiv.{value}", "openalex": value}[kind]
    try:
        got = researchlib._call(memory, "openalex", "https://api.openalex.org/works/" + urllib.parse.quote(path, safe=":/")
                                + "?" + urllib.parse.urlencode({"select": researchlib.OPENALEX_SELECT}), fetch)
    except Exception as e:  # noqa: BLE001 - not found, or OpenAlex down
        log.info("research add: lookup %s failed (%s)", kind, type(e).__name__)
        return None
    if not got or not got.get("display_name"):
        return None
    p = researchlib.work(got)
    if kind == "arxiv" and not p["arxiv"]:
        p["arxiv"] = value
    if kind == "pmid":
        p["pmid"] = value
    return p


def find(memory: Memory, q: str, fetch=None, n: int = 3) -> list[dict]:
    """Papers on OpenAlex matching a study's description (title words, authors, year)."""
    got = researchlib._call(memory, "openalex", "https://api.openalex.org/works?" + urllib.parse.urlencode(
        {"search": str(q)[:200], "per-page": n, "select": researchlib.OPENALEX_SELECT}), fetch)
    return [researchlib.work(w) for w in (got or {}).get("results") or []][:n]


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", (text or "").lower())}


def collection_for(memory: Memory, p: dict) -> str:
    """The collection a paper fits best: the most words shared with each collection's title and topics."""
    words = _words(f"{p.get('title', '')} {p.get('abstract', '')[:1500]} {p.get('venue', '')}")
    best, score = "science", 0
    for name, c in researchlib.COLLECTIONS.items():
        mine, defaults = searches(memory, name)
        own = _words(" ".join([c["title"], *mine, *defaults]))
        hit = len(words & own)
        if hit > score:
            best, score = name, hit
    return best


def _said(p: dict, key: str, collection: str, how: str) -> str:
    title = researchlib.COLLECTIONS[collection]["title"]
    year = (p.get("published") or "")[:4]
    label = ", ".join(x for x in (p.get("kind"), year) if x)
    text = f"Added “{p['title'][:140]}”" + (f" ({label})" if label else "") + f" to {title}."
    if p.get("retracted"):
        text += " Note: it has been retracted."
    if how == "your PDF":
        text += " Your copy is kept encrypted and searched with the rest of the library."
    elif researchlib.free_to_keep(p.get("pdf_url", ""), p.get("license", "")) or p.get("pmcid"):
        text += " Its full text is free to keep: Buddy reads it tonight."
    else:
        text += (" Only its title, abstract and link can be kept (its licence). If you have the PDF, share it to "
                 "Buddy and it's read for you.")
    return text


def _file(memory: Memory, p: dict, collection: str, how: str, topic: str = "") -> str:
    coll = collection if collection in researchlib.COLLECTIONS else collection_for(memory, p)
    key = researchlib._keep(memory, coll, **p)
    if not key:
        raise ToolError("I couldn't keep that paper (no identifier to file it by).")
    if p.get("abstract"):
        researchlib._abstract_passage(memory, key, p["abstract"])
    memory.db.commit()
    mark(memory, key, how, topic)
    return key


def add(memory: Memory, text: str, collection: str = "", how: str = "you added", fetch=None) -> dict:
    """A paper from a DOI or a link, filed in the collection it fits (or the one given)."""
    _ready(memory)
    ident = identify(text)
    if not ident:
        raise ToolError("I couldn't find a DOI, arXiv, PubMed, PMC or OpenAlex link in that. Share the paper's link "
                        "or its DOI (10.xxxx/...), or the PDF.")
    p = lookup(memory, ident, fetch)
    if not p:
        raise ToolError("I couldn't find that paper on OpenAlex. Check the link, or share the PDF.")
    if ident.get("pmcid"):
        p["pmcid"] = ident["pmcid"]
    key = _file(memory, p, collection, how)
    coll = memory.db.execute("SELECT collection FROM research_collections WHERE key = ? ORDER BY added LIMIT 1",
                             (key,)).fetchone()["collection"]
    return {"key": key, "title": p["title"], "collection": coll, "said": _said(p, key, coll, how)}


def looks_like_paper(text: str) -> bool:
    """A research paper, by its shape: a DOI or arXiv id, or an abstract with methods or references."""
    head = (text or "")[:20000].lower()
    return bool(DOI.search(head[:6000]) or ARXIV.search(head[:6000])) or \
        ("abstract" in head[:4000] and ("references" in head or "methods" in head) and
         ("introduction" in head or "results" in head))


def _from_text(memory: Memory, text: str, title_hint: str, fetch=None) -> dict:
    """A paper's details from its own text: its identifier looked up, else its title and abstract as written."""
    ident = identify(text[:8000])
    p = lookup(memory, ident, fetch) if ident else None
    if p:
        return p
    lines = [ln.strip() for ln in text.splitlines() if 8 < len(ln.strip()) < 220]
    title = (lines[0] if lines else title_hint)[:300]
    m = re.search(r"(?is)\babstract\b[:.\s]*(.{100,2500}?)(?:\n\s*\n|\b(?:keywords|introduction|1\.?\s+introduction)\b)",
                  text[:12000])
    abstract = researchlib._clean(m.group(1) if m else text[:1200], 3000)
    kind, reviewed = researchlib.kind_of(title)
    return {"title": title, "abstract": abstract, "venue": "", "authors": "", "published": "", "doi": "",
            "openalex": "", "arxiv": "", "url": "", "kind": kind, "reviewed": reviewed,
            "sample": researchlib.sample_of(abstract), "cited": None, "license": "", "pdf_url": "", "retracted": False}


def add_pdf(memory: Memory, name: str, data: bytes, collection: str = "", fetch=None) -> dict:
    """A paper's PDF the owner downloaded themselves: looked up by the DOI in it, kept encrypted for them, and its
    pages searched with the rest of the library."""
    import hashlib  # noqa: PLC0415
    _ready(memory)
    pages = researchlib._pdf_pages(data)
    text = "\n".join(pages)
    if not text.strip():
        raise ToolError("I couldn't read any text in that PDF (a scan?).")
    p = _from_text(memory, text, name, fetch)
    if not (p.get("doi") or p.get("arxiv") or p.get("openalex") or p.get("pmid")):
        p["url"] = "https://buddy.local/paper/" + hashlib.sha256(data).hexdigest()[:24]  # the owner's own copy
    key = _file(memory, p, collection, "your PDF")
    researchlib._store_pdf(memory, key, data)
    have = memory.db.execute("SELECT COUNT(*) FROM research_passages WHERE key = ?", (key,)).fetchone()[0]
    n = have
    for page_no, page in enumerate(pages, 1):
        for piece in researchlib._pieces(page):
            n += 1
            researchlib._add_passage(memory, key, n, page_no, "", piece)
            if n - have >= researchlib.MAX_PASSAGES:
                break
    memory.db.execute("UPDATE research_meta SET full_text = 'pdf', full_text_note = 'your own copy', updated_at = ? "
                      "WHERE key = ?", (_now(), key))
    memory.db.commit()
    coll = memory.db.execute("SELECT collection FROM research_collections WHERE key = ? ORDER BY added LIMIT 1",
                             (key,)).fetchone()["collection"]
    return {"key": key, "title": p["title"], "collection": coll, "said": _said(p, key, coll, "your PDF")}


def add_library_item(memory: Memory, item_id: str, collection: str = "", fetch=None) -> dict:
    """A paper the owner shared into their library: its text (already read there) into the research library."""
    _ready(memory)
    row = memory.db.execute("SELECT name, title, vault FROM library_items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise ToolError("No such document in your library.")
    if row["vault"]:
        raise ToolError("That document is in your vault: unlock it first.")
    chunks = [r["text"] for r in memory.db.execute("SELECT text FROM library_chunks WHERE item_id = ? ORDER BY n",
                                                   (item_id,))]
    text = "\n".join(chunks)
    if not text.strip():
        raise ToolError("That document has no text yet.")
    p = _from_text(memory, text, row["title"] or row["name"], fetch)
    if not (p.get("doi") or p.get("arxiv") or p.get("openalex") or p.get("pmid")):
        p["url"] = f"https://buddy.local/library/{item_id}"
    key = _file(memory, p, collection, "your PDF")
    n = memory.db.execute("SELECT COUNT(*) FROM research_passages WHERE key = ?", (key,)).fetchone()[0]
    for chunk in chunks[:researchlib.MAX_PASSAGES]:
        n += 1
        researchlib._add_passage(memory, key, n, None, "", chunk[:2000])
    memory.db.execute("UPDATE research_meta SET full_text = 'pdf', full_text_note = 'your own copy', updated_at = ? "
                      "WHERE key = ?", (_now(), key))
    memory.db.commit()
    coll = memory.db.execute("SELECT collection FROM research_collections WHERE key = ? ORDER BY added LIMIT 1",
                             (key,)).fetchone()["collection"]
    return {"key": key, "title": p["title"], "collection": coll, "said": _said(p, key, coll, "your PDF")}


# --- from a link the owner shares -----------------------------------------------------------------------------------
def from_link(memory: Memory, url: str, fetch=None, read=None) -> dict:
    """The paper(s) a shared link is, or cites: {"papers": [...], "text": the page's words when none was found}.
    Nothing is added here: the owner says yes first."""
    url = str(url or "").strip()
    ident = identify(url)
    if ident:
        p = lookup(memory, ident, fetch)
        return {"papers": [_brief(p)] if p else [], "text": ""}
    from . import webread  # noqa: PLC0415
    try:
        final, html = (read or webread.fetch)(url)
    except Exception as e:  # noqa: BLE001
        raise ToolError(f"I couldn't read that page ({e}).") from None
    found = []
    for i in all_ids(html, 4):
        p = lookup(memory, i, fetch)
        if p and p["title"] and all(p["title"] != f["title"] for f in found):
            found.append(_brief(p))
    title, text = webread.extract(html)
    return {"papers": found, "text": "" if found else f"{title}\n{text[:3000]}", "page": final}


def _brief(p: dict) -> dict:
    return {"title": p["title"], "year": (p.get("published") or "")[:4], "venue": p.get("venue", ""),
            "kind": p.get("kind", ""), "cited": p.get("cited"), "retracted": p.get("retracted", False),
            "id": (f"https://doi.org/{p['doi']}" if p.get("doi") else f"arxiv:{p['arxiv']}" if p.get("arxiv")
                   else f"https://openalex.org/{p['openalex']}" if p.get("openalex") else "")}


# --- my topics -----------------------------------------------------------------------------------------------------
def _load(memory: Memory, key: str) -> dict:
    try:
        got = json.loads(memory.get(key) or "{}")
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


def searches(memory: Memory, collection: str) -> tuple[list[str], list[str]]:
    """(the owner's topics, the collection's own topics they kept)."""
    mine = [t for t in _load(memory, TOPICS_KEY).get(collection, []) if isinstance(t, str)]
    skip = set(_load(memory, SKIP_KEY).get(collection, []))
    return mine, [s for s in researchlib.COLLECTIONS[collection]["searches"] if s not in skip]


def topics(memory: Memory) -> list[dict]:
    out = []
    for name, c in researchlib.COLLECTIONS.items():
        mine, kept = searches(memory, name)
        out.append({"collection": name, "title": c["title"], "mine": mine,
                    "defaults": [s.partition(":")[2] if s.startswith(("openalex:", "europepmc:")) else s for s in kept],
                    "dropped": _load(memory, SKIP_KEY).get(name, [])})
    return out


def add_topic(memory: Memory, collection: str, topic: str) -> str:
    if collection not in researchlib.COLLECTIONS:
        raise ToolError(f"Which collection: {', '.join(researchlib.COLLECTIONS)}?")
    topic = " ".join(str(topic or "").split())[:80]
    if len(topic) < 3:
        raise ToolError("A topic of a few words, like “strength training after 40”.")
    got = _load(memory, TOPICS_KEY)
    mine = got.setdefault(collection, [])
    if topic.lower() in (t.lower() for t in mine):
        return f"“{topic}” is already one of your topics."
    if len(mine) >= 10:
        raise ToolError("Ten topics a collection at most: remove one first.")
    mine.append(topic)
    memory.set(TOPICS_KEY, json.dumps(got))
    return (f"Added “{topic}” to {researchlib.COLLECTIONS[collection]['title']}. Buddy searches it first tonight "
            f"(up to {TOPIC_ALLOWANCE} papers, strongest and most cited first).")


def remove_topic(memory: Memory, collection: str, topic: str) -> str:
    if collection not in researchlib.COLLECTIONS:
        raise ToolError("No such collection.")
    topic = str(topic or "").strip()
    got = _load(memory, TOPICS_KEY)
    if topic in got.get(collection, []):
        got[collection].remove(topic)
        memory.set(TOPICS_KEY, json.dumps(got))
        return f"Removed your topic “{topic}”. The papers it found stay."
    default = next((s for s in researchlib.COLLECTIONS[collection]["searches"]
                    if s == topic or s.partition(":")[2] == topic), None)
    if default is None:
        raise ToolError("That isn't one of this collection's topics.")
    skip = _load(memory, SKIP_KEY)
    if default not in skip.setdefault(collection, []):
        skip[collection].append(default)
    memory.set(SKIP_KEY, json.dumps(skip))
    return f"Buddy won't search “{topic}” any more. The papers it found stay."


def restore_topic(memory: Memory, collection: str, topic: str) -> str:
    skip = _load(memory, SKIP_KEY)
    skip[collection] = [s for s in skip.get(collection, []) if s != topic and s.partition(":")[2] != topic]
    memory.set(SKIP_KEY, json.dumps(skip))
    return f"Buddy searches “{topic}” again."


# --- worth reading this week ----------------------------------------------------------------------------------------
def digest_due(memory: Memory, now: datetime | None = None) -> bool:
    made = _load(memory, DIGEST_KEY).get("made", "")
    now = now or datetime.now(timezone.utc)
    return not made or made < (now - timedelta(days=DIGEST_DAYS)).isoformat()


def make_digest(memory: Memory, now: datetime | None = None) -> dict:
    """The week's strongest new papers (yours first), and any kept paper retracted this week. Code only."""
    _ready(memory)
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=DIGEST_DAYS)).isoformat()
    owner = {r["key"]: dict(r) for r in memory.db.execute("SELECT * FROM research_owner")}
    my_words = {c: [t.lower() for t in v] for c, v in _load(memory, TOPICS_KEY).items()}
    rows = memory.db.execute(
        "SELECT p.key, p.title, p.published, p.url, p.doi, c.collection, m.kind, m.sample, m.cited, m.reviewed, "
        "m.retracted FROM research_collections c JOIN papers p ON p.key = c.key LEFT JOIN research_meta m "
        "ON m.key = c.key WHERE c.added >= ? GROUP BY p.key", (since,)).fetchall()
    picks = []
    for r in rows:
        if r["retracted"]:
            continue
        mine = owner.get(r["key"])
        topic = (mine or {}).get("topic") or next((t for t in my_words.get(r["collection"], [])
                                                  if _words(t) & _words(r["title"])), "")
        score = STRENGTH.get(r["kind"] or "", 0) * 10 + math.log10(1 + (r["cited"] or 0)) * 3 + \
            (25 if mine else 0) + (12 if topic else 0)
        why = ", ".join(x for x in (
            (r["kind"] or "").capitalize(), r["sample"] or "", f"{r['cited']:,} citations" if r["cited"] else "",
            "a preprint (not peer-reviewed)" if r["reviewed"] == "preprint" else "") if x)
        if mine:
            why += f" · {mine['how']}" + (f": “{mine['topic']}”" if mine.get("topic") else "")
        elif topic:
            why += f" · on your topic “{topic}”"
        picks.append({"key": r["key"], "title": r["title"], "year": (r["published"] or "")[:4],
                      "collection": researchlib.COLLECTIONS.get(r["collection"], {}).get("title", r["collection"]),
                      "why": why, "url": r["url"], "score": round(score, 1)})
    picks.sort(key=lambda x: -x["score"])
    retracted = [{"key": r["key"], "title": r["title"]} for r in memory.db.execute(
        "SELECT p.key, p.title FROM research_meta m JOIN papers p ON p.key = m.key WHERE m.retracted = 1 AND "
        "m.updated_at >= ?", (since,))]
    out = {"made": now.isoformat(timespec="seconds"), "new": len(rows), "picks": picks[:DIGEST_N],
           "retracted": retracted[:10]}
    memory.set(DIGEST_KEY, json.dumps(out))
    return out


def digest(memory: Memory) -> dict:
    got = _load(memory, DIGEST_KEY)
    return got if got.get("made") else {"made": "", "new": 0, "picks": [], "retracted": []}


# --- in the chat: a paper link, "add this paper", and the yes to Buddy's offer ----------------------------------------
ADD_WORDS = re.compile(r"(?i)\b(add|save|keep|file|put)\b[^.?!]{0,30}\b(paper|study|research|article|this)\b")


def chat_hook(memory: Memory, text: str, now=None, fetch=None) -> str | None:
    """Buddy's code, before any model: "add this paper <link>" adds it; a shared or pasted paper link is offered
    ("Add it to your research library?"); a yes or no answers the offer for an hour."""
    from . import daytalk  # noqa: PLC0415
    now = now or local_now()
    text = " ".join(str(text or "").split())
    pending = daytalk._pending(memory, now)
    if pending and pending["what"] in ("paper_link", "paper_item") and (daytalk.YES.match(text) or
                                                                         daytalk.NO.match(text)):
        daytalk._clear(memory)
        if daytalk.NO.match(text):
            return "OK, not added."
        try:
            if pending["what"] == "paper_link":
                return add(memory, pending["slot"], how="from a link you shared", fetch=fetch)["said"]
            return add_library_item(memory, pending["slot"], fetch=fetch)["said"]
        except ToolError as e:
            return str(e)
    if not re.search(r"(?i)https?://|\b10\.\d{4,9}/|arxiv|pmid|\bPMC\d", text) or len(text) > 600:
        return None
    ident = identify(text)
    if not ident:
        return None
    try:
        if ADD_WORDS.search(text):
            return add(memory, text, fetch=fetch)["said"]
        if text.lower().startswith("remember this:") or len(text.split()) <= 3:  # shared from the phone, or pasted
            p = lookup(memory, ident, fetch)
            if not p:
                return None
            daytalk.asked(memory, "paper_link", text.split(":", 1)[-1].strip() if text.lower().startswith(
                "remember this:") else text, now)
            label = ", ".join(x for x in (p.get("kind"), (p.get("published") or "")[:4], p.get("venue")) if x)
            return (f"That's a research paper: “{p['title'][:160]}”" + (f" ({label})" if label else "") +
                    ". Add it to your research library?")
    except ToolError as e:
        return str(e)
    return None


def offer_library_item(memory: Memory, item_id: str, title: str) -> str | None:
    """After a shared PDF is read into the library: if it's a research paper, offer to add it to research."""
    from . import daytalk  # noqa: PLC0415
    _ready(memory)
    text = "\n".join(r["text"] for r in memory.db.execute(
        "SELECT text FROM library_chunks WHERE item_id = ? ORDER BY n LIMIT 40", (item_id,)))
    if not looks_like_paper(text):
        return None
    daytalk.asked(memory, "paper_item", item_id)
    return f"“{title[:120]}” looks like a research paper. Add it to your research library, so Buddy uses it too?"


def mine(memory: Memory, limit: int = 50) -> list[dict]:
    """The papers that came in through the owner, newest first."""
    _ready(memory)
    return [dict(r) for r in memory.db.execute(
        "SELECT o.key, o.how, o.topic, o.at, p.title, p.url FROM research_owner o JOIN papers p ON p.key = o.key "
        "ORDER BY o.at DESC LIMIT ?", (limit,))]
