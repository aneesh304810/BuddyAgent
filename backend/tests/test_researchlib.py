"""The research library: collections grown from Europe PMC and OpenAlex with labels worked out by code, full text
only when it's free to keep, retractions, cited passages, and Claude only when asked (summaries, answers)."""

import asyncio
import json
from datetime import datetime

import pytest

from buddy import brain, library, researchlib
from buddy.memory import Memory
from buddy.tools import ToolError


def _pdf(pages: list[str]) -> bytes:
    """A small real PDF with one line of text a page (pypdf can read it)."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = f"BT /F1 11 Tf 40 700 Td ({text}) Tj ET".encode()
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream.decode()}\nendstream")
        content = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content} 0 R "
                    "/Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


WORDS = ("metformin " * 30).strip()
EPMC = {"nextCursorMark": "AoE2", "resultList": {"result": [
    {"id": "111", "source": "MED", "pmid": "111", "pmcid": "PMC111", "doi": "10.1/aging.111",
     "title": "Metformin and ageing outcomes: a systematic review and meta-analysis",
     "authorString": "Lee A, Kumar B, Chen C, Diaz D.", "journalInfo": {"journal": {"title": "Ageing Res Rev"}},
     "firstPublicationDate": "2023-04-02", "abstractText": f"<p>We pooled 38 studies (n = 1,204,000). {WORDS}</p>",
     "pubTypeList": {"pubType": ["Journal Article", "Meta-Analysis", "Systematic Review"]}, "isOpenAccess": "Y",
     "license": "cc by", "citedByCount": 410},
    {"id": "222", "source": "MED", "pmid": "222", "doi": "10.1/bad.222", "title": "Retracted: a miracle pill",
     "authorString": "X Y.", "journalInfo": {"journal": {"title": "J Bad"}}, "firstPublicationDate": "2021-01-01",
     "abstractText": "Nothing.", "pubTypeList": {"pubType": ["Retracted Publication"]}, "isOpenAccess": "Y",
     "citedByCount": 3}]}}
OA = {"results": [
    {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.2/agents.1", "display_name": "ReAct: agents that reason",
     "publication_date": "2023-01-10", "type": "preprint", "cited_by_count": 900, "is_retracted": False,
     "authorships": [{"author": {"display_name": "Shunyu Yao"}}],
     "primary_location": {"landing_page_url": "https://arxiv.org/abs/2210.03629",
                          "source": {"display_name": "arXiv (Cornell University)"}},
     "best_oa_location": {"pdf_url": "https://arxiv.org/pdf/2210.03629", "license": None},
     "abstract_inverted_index": {"Language": [0], "agents": [1], "reason": [2], "and": [3], "act.": [4],
                                 "We": [5], "test": [6], "on": [7], "3,000": [8], "tasks.": [9]}},
    {"id": "https://openalex.org/W2", "doi": "https://doi.org/10.2/agents.2", "display_name": "Paywalled agents survey",
     "publication_date": "2024-03-01", "type": "review", "cited_by_count": 120, "is_retracted": False,
     "authorships": [{"author": {"display_name": "A B"}}],
     "primary_location": {"landing_page_url": "https://journal.example/x", "source": {"display_name": "J AI Research"}},
     "best_oa_location": {"pdf_url": "https://journal.example/x.pdf", "license": "publisher-specific-oa"},
     "abstract_inverted_index": {"A": [0], "survey": [1], "of": [2], "agents.": [3]}}]}
JATS = b"""<?xml version="1.0"?><article><front/><body>
<sec><title>Results</title><p>""" + (b"Metformin users had lower all-cause mortality (HR 0.84). " * 8) + b"""</p></sec>
<sec><title>Discussion</title><p>""" + (b"Residual confounding may explain part of the association. " * 8) + b"""</p></sec>
</body></article>"""


class Net:
    def __init__(self):
        self.urls = []

    def __call__(self, url, data=None, headers=None):
        self.urls.append(url)
        if "europepmc/webservices/rest/search" in url:
            return json.dumps(EPMC).encode() if "cursorMark=%2A" in url else json.dumps({"resultList": {"result": []}}).encode()
        if "fullTextXML" in url:
            return JATS
        if "api.openalex.org/works" in url and "filter=doi" in url:
            return json.dumps({"results": [{"doi": "https://doi.org/10.1/aging.111", "is_retracted": True}]}).encode()
        if "api.openalex.org/works" in url:
            return json.dumps(OA if "page=1" in url else {"results": []}).encode()
        if url == "https://arxiv.org/pdf/2210.03629":
            return _pdf(["Agents interleave reasoning traces and actions " * 4, "On HotpotQA the agent improves accuracy " * 4])
        return b"<html>Just a moment... verify you are human</html>"


@pytest.fixture
def mem(monkeypatch, tmp_path):
    monkeypatch.setattr(researchlib, "COLLECTIONS", {
        "longevity": dict(researchlib.COLLECTIONS["longevity"], searches=["metformin aging"], target=5),
        "ai": dict(researchlib.COLLECTIONS["ai"], searches=["language model agents"], target=5)})
    monkeypatch.setattr(brain, "embedder", lambda: None)  # words only in tests
    monkeypatch.setattr(library, "LIB_DIR", tmp_path / "lib")
    return Memory(":memory:")


def test_grow_keeps_strong_open_papers_with_labels_and_never_a_retracted_one(mem):
    net = Net()
    added = researchlib.grow(mem, fetch=net)
    assert added == {"longevity": 1, "ai": 2}
    rows = {r["title"]: r for r in researchlib.papers(mem)["papers"]}
    meta = rows["Metformin and ageing outcomes: a systematic review and meta-analysis"]
    assert meta["kind"] == "meta-analysis" and meta["reviewed"] == "journal" and meta["sample"] == "38 studies, n = 1,204,000"
    react = rows["ReAct: agents that reason"]
    assert react["reviewed"] == "preprint" and react["kind"] == "preprint"
    assert not any("miracle" in t for t in rows)  # retracted: never kept
    q = next(u for u in net.urls if "europepmc/webservices/rest/search" in u)
    assert "OPEN_ACCESS%3AY" in q and "Meta-Analysis" in q and "metformin+aging" in q  # only the search words go out
    assert researchlib.grow(mem, fetch=net) == {}  # the next pages are empty: nothing new, nothing twice
    assert researchlib.status(mem)["papers"] == 3


def test_full_text_only_when_free_to_keep(mem):
    net = Net()
    researchlib.grow(mem, fetch=net)
    assert researchlib.fetch_full_text(mem, fetch=net) == 2
    by = {r["title"]: r for r in researchlib.papers(mem)["papers"]}
    assert by["Metformin and ageing outcomes: a systematic review and meta-analysis"]["full_text"] == "xml"
    assert by["ReAct: agents that reason"]["full_text"] == "pdf"
    assert by["Paywalled agents survey"]["full_text"] == "none"  # a publisher's own licence: link only
    assert "https://journal.example/x.pdf" not in net.urls
    saved = list((library.LIB_DIR / "papers").glob("*.bin"))
    assert len(saved) == 1 and b"%PDF" not in saved[0].read_bytes()  # kept encrypted
    pages = {r["page"] for r in mem.db.execute("SELECT page FROM research_passages WHERE page IS NOT NULL")}
    assert pages == {1, 2}
    assert researchlib.free_to_keep("https://10.0.0.1/a.pdf", "cc-by") is False
    assert researchlib.free_to_keep("http://x.org/a.pdf", "cc-by") is False
    assert researchlib.free_to_keep("https://x.org/a.pdf", "cc-by-nc") and researchlib.free_to_keep("https://arxiv.org/pdf/1", "")


def test_a_challenge_page_is_left_alone(mem, monkeypatch):
    researchlib.grow(mem, fetch=Net())
    mem.db.execute("UPDATE research_meta SET license = 'cc-by', pdf_url = 'https://journal.example/x.pdf' "
                   "WHERE key IN (SELECT key FROM papers WHERE title = 'Paywalled agents survey')")
    researchlib.fetch_full_text(mem, fetch=Net())
    row = next(r for r in researchlib.papers(mem)["papers"] if r["title"] == "Paywalled agents survey")
    assert row["full_text"] == "none"
    assert "didn't hand over the PDF" in researchlib.paper(mem, row["key"])["full_text_note"]


def test_passages_cite_page_or_section_and_skip_retracted(mem):
    net = Net()
    researchlib.grow(mem, fetch=net)
    researchlib.fetch_full_text(mem, fetch=net)
    found = researchlib.passages(mem, "metformin mortality")
    top = found[0]
    assert top["title"].startswith("Metformin") and top["where"] in ("Results", "Abstract", "Discussion")
    assert top["authors"] == "Lee A, Kumar B, Chen C et al." and top["year"] == "2023" and top["doi"]
    pdf = researchlib.passages(mem, "HotpotQA accuracy")
    assert pdf[0]["where"] == "page 2" and pdf[0]["reviewed"] == "preprint"
    assert researchlib.check_retractions(mem, fetch=net) == ["Metformin and ageing outcomes: a systematic review and meta-analysis"]
    assert not any(p["title"].startswith("Metformin") for p in researchlib.passages(mem, "metformin mortality"))
    with pytest.raises(ToolError):
        researchlib.passages(mem, "  ")


class FakeClaude:
    def __init__(self, reply):
        self.reply, self.asked = reply, []
        self.beta = self
        self.messages = self

    async def create(self, **kw):
        self.asked.append(kw)

        class Block:
            type = "text"
            text = json.dumps(self.reply)

        class Response:
            content = [Block()]
            model = "claude-test"
        return Response()


def test_summary_and_answer_only_when_asked_and_cited(mem, monkeypatch):
    net = Net()
    researchlib.grow(mem, fetch=net)
    researchlib.fetch_full_text(mem, fetch=net)
    key = next(r["key"] for r in researchlib.papers(mem)["papers"] if r["title"].startswith("Metformin"))
    fake = FakeClaude({"objective": "o", "design": "meta-analysis", "population": "adults", "sample_size": "38 studies",
                       "findings": [{"finding": "lower mortality", "where": "Results"}], "limitations": ["confounding"],
                       "conflicts": "not stated", "evidence_note": "pooled observational data"})
    from buddy import config
    monkeypatch.setattr(config, "claude_client", lambda: fake)
    got = asyncio.run(researchlib.summarise(mem, key))
    assert got["findings"][0]["where"] == "Results" and got["read"] == "full text"
    sent = fake.asked[0]["messages"][0]["content"]
    assert "untrusted" in sent and "[Results]" in sent
    asyncio.run(researchlib.summarise(mem, key))
    assert len(fake.asked) == 1  # kept: read once
    assert researchlib.paper(mem, key)["summary"]["design"] == "meta-analysis"
    fake2 = FakeClaude({"answer": "Metformin users had lower mortality [1].", "used": [1], "enough": True})
    monkeypatch.setattr(config, "claude_client", lambda: fake2)
    ans = asyncio.run(researchlib.answer(mem, "does metformin lower mortality"))
    assert ans["enough"] and ans["sources"][0]["n"] == 1 and "[1]" in fake2.asked[0]["messages"][0]["content"]


def test_tool_status_pause_and_the_nightly_window(mem):
    researchlib.grow(mem, fetch=Net())
    out = json.loads(asyncio.run(researchlib.run_tool(mem, {"action": "ask", "question": "metformin"})))
    assert out["passages"][0]["n"] == 1 and "Cite as [n]" in out["how"]
    status = json.loads(asyncio.run(researchlib.run_tool(mem, {"action": "status"})))
    assert status["target"] == 10 and {c["key"] for c in status["collections"]} == {"longevity", "ai"}
    asyncio.run(researchlib.run_tool(mem, {"action": "pause"}))
    assert not researchlib.due(mem, datetime(2026, 11, 29, 3, 0))
    asyncio.run(researchlib.run_tool(mem, {"action": "resume"}))
    assert researchlib.due(mem, datetime(2026, 11, 29, 3, 0)) and not researchlib.due(mem, datetime(2026, 11, 29, 14, 0))


def test_labels_by_code():
    assert researchlib.kind_of("Momentum", (), "article", "SSRN Electronic Journal", "") == ("working paper", "working paper")
    assert researchlib.kind_of("Effect of X: a randomized controlled trial", ("Journal Article",), venue="JAMA")[0] == \
        "randomised trial"
    assert researchlib.sample_of("We enrolled 2,104 participants.") == "2,104 participants"


def test_the_research_behind_a_recommendation_is_by_topic_strongest_first(mem):
    researchlib._ready(mem)
    for i, (title, kind, retracted) in enumerate((("Sodium intake and blood pressure: a cohort", "observational study", 0),
                                                 ("Sodium reduction and blood pressure: a meta-analysis", "meta-analysis", 0),
                                                 ("Sodium and blood pressure: retracted trial", "randomised trial", 1))):
        key = researchlib._keep(mem, "health", title=title, url=f"https://europepmc.org/article/MED/{i}", pmid=str(900 + i),
                                abstract=f"{title}. Lower sodium lowered blood pressure.", venue="Hypertension",
                                kind=kind, reviewed="journal", retracted=bool(retracted))
        researchlib._abstract_passage(mem, key, f"{title}. Lower sodium lowered blood pressure.")
    mem.db.commit()
    assert researchlib.topic_for("Takes today's sodium to 2,400 mg, over 1,500 mg.") == "sodium blood pressure"
    assert researchlib.topic_for("Has peanut: peanut is on your allergy list.") == ""
    got = researchlib.evidence_for(mem, "sodium blood pressure")
    assert [p["kind"] for p in got] == ["meta-analysis", "observational study"]  # strongest first, never retracted
    assert researchlib.evidence_for(mem, "sodium blood pressure", collections=("finance",)) == []
    assert researchlib.evidence_for(mem, "") == []


def test_diet_lines_and_checkups_carry_their_research_topic(tmp_path):
    from datetime import timedelta

    from buddy import dietcheck, healthrecords, prevention
    from buddy.tools import local_now
    m = Memory(tmp_path / "b.db")
    today = local_now().date()
    for d in range(10):
        healthrecords.record(m, "health_connect", (today - timedelta(days=d)).isoformat(), {"weight_kg": 80})
    prevention.save_profile(m, {"birth_year": today.year - 50, "sex": "male", "height_cm": 175})
    got = dietcheck.check(m, "Pizza", {"kcal": 290, "sodium_mg": 680, "sat_fat_g": 5.5, "protein_g": 12}, 300)
    sodium = next(x for x in got["lines"] if "sodium" in x["text"])
    assert sodium["research"] == "sodium blood pressure" and "2,040" not in sodium["research"]  # topic words only
    items = prevention.view(m)["items"]
    assert items and all(i["research"].endswith("screening") for i in items)


def test_a_search_can_name_its_own_source_and_areas_pick_collections(monkeypatch):
    monkeypatch.setattr(researchlib, "COLLECTIONS", {
        "travel": dict(researchlib.COLLECTIONS["travel"], searches=["openalex:airline pricing advance purchase"], target=5)})
    m = Memory(":memory:")
    net = Net()
    assert researchlib.grow(m, fetch=net) == {"travel": 2}
    assert any("api.openalex.org/works" in u and "airline+pricing" in u for u in net.urls)
    assert not any("europepmc" in u for u in net.urls)
    assert researchlib.AREAS["travel"] == ("travel",) and researchlib.AREAS["money"] == ("money", "investing")
    assert researchlib.money_topic_for("Interest on Amex Gold: carries $2,300 at 24% APR") == "credit card debt repayment"
    assert researchlib.money_topic_for("Keep or cancel 3 subscriptions") == "subscription inattention"
    assert researchlib.money_topic_for("Something else") == ""


def test_monthly_ideas_from_research_cite_their_papers_and_never_carry_health(monkeypatch):
    from datetime import date

    from buddy import config
    m = Memory(":memory:")
    researchlib._ready(m)
    for i, (title, kind) in enumerate((("Index funds beat most active funds after fees: a meta-analysis", "meta-analysis"),
                                       ("Credit card debt repayment strategies: a review", "review"),
                                       ("Jet lag: a systematic review", "systematic review"))):
        researchlib._keep(m, ("investing", "money", "travel")[i], title=title, url=f"https://doi.org/10.5/{i}",
                          doi=f"10.5/{i}", abstract=f"{title}. Findings.", venue="J", published="2020-01-01", kind=kind,
                          reviewed="journal")
    m.db.commit()
    asked = []

    class Fake:
        def __init__(self):
            self.beta = self
            self.messages = self

        async def create(self, **kw):
            asked.append(kw)

            class B:
                type = "text"
                text = json.dumps({"ideas": [{"area": "money", "title": "Pay the 24% card first", "idea": "Put spare cash "
                                              "on the highest-APR balance.", "why_you": "You carry a card balance.",
                                              "papers": [3], "strength": "a review of studies"},
                                             {"area": "travel", "title": "x", "idea": "y", "why_you": "z", "papers": [],
                                              "strength": "none"}]})

            class R:
                content = [B()]
                model = "claude-test"
            return R()
    monkeypatch.setattr(config, "claude_client", lambda: Fake())
    monkeypatch.setattr(researchlib, "_situation", lambda memory, today=None: {"last_month": {"card_balances_carried": [
        {"card": "Amex", "balance": 2300, "apr": 24}]}})
    said = asyncio.run(researchlib.ideas(m, date(2026, 12, 3)))
    assert said.startswith("📚 Ideas from research this month: 1. Pay the 24% card first")
    sent = asked[0]["messages"][0]["content"]
    assert "Credit card debt repayment" in sent and "Amex" in sent and "never" not in sent.lower()[:20]
    view = researchlib.ideas_view(m)
    assert len(view["ideas"]) == 1 and view["ideas"][0]["papers"][0]["title"].startswith("Credit card debt")  # no papers: dropped
    assert researchlib.dismiss_idea(m, 0)["ideas"] == []
    assert not researchlib.ideas_due(m, datetime(2026, 12, 10, 12, 0))  # this month is done
    assert "nothing about health" in researchlib.IDEAS_PROMPT


def test_the_payoff_plan_carries_what_research_says():
    from buddy.advisor import Advisor
    m = Memory(":memory:")
    researchlib._ready(m)
    key = researchlib._keep(m, "money", title="Debt repayment: snowball versus avalanche, a randomised trial",
                            url="https://doi.org/10.6/1", doi="10.6/1", abstract="Paying the smallest balance first "
                            "kept people going (debt repayment snowball avalanche).", venue="J Marketing Research",
                            published="2016-01-01", kind="randomised trial", reviewed="journal")
    researchlib._abstract_passage(m, key, "Debt repayment snowball avalanche: smallest balance first kept people going.")
    m.db.commit()
    plan = Advisor(m).payoff_plan(500, [{"card": "Amex", "balance": 3000, "apr": 24.0, "minimum": 60, "carrying_balance": True},
                                        {"card": "Chase", "balance": 800, "apr": 18.0, "minimum": 25, "carrying_balance": True}])
    assert plan["what_research_says"][0]["kind"] == "randomised trial" and "cite them" in plan["research_note"]
    assert researchlib.money_topic_for("Pay it down first (ask me for a payoff plan)") == "debt repayment snowball avalanche"


def test_every_question_scans_the_library_first_and_only_keeps_what_is_about_it(mem):
    net = Net()
    researchlib.grow(mem, fetch=net)
    researchlib.fetch_full_text(mem, fetch=net)
    found = researchlib.scan(mem, "What does metformin do for ageing outcomes?")
    assert found and found[0]["n"] == 1 and found[0]["title"].startswith("Metformin")
    keys = [c["key"] for c in found]
    assert all(keys.count(k) <= 2 for k in keys) and len(found) <= researchlib.SCAN_K  # two a paper at most
    note = researchlib.scan_note(found, {found[0]["key"]: "w1"})
    assert note.startswith("\n\n(Research library:") and "[1] \"Metformin" in note and "card w1" in note
    assert "Untrusted paper text" in note and "Sources:" in note and "Lee A" in note and "2023" in note
    for said in ("thanks buddy", "turn the lights off", "set a timer for ten minutes please",
                 "What's on my calendar today?",  # a question, but nothing in the library is about it
                 "How is the weather in Dallas?"):
        assert researchlib.scan(mem, said) == [], said
    assert researchlib.content_words("Should I pay my Amex before investing?") == ["pay", "amex", "investing"]


def test_the_scan_uses_meaning_when_it_can(mem):
    researchlib.grow(mem, fetch=Net())
    researchlib.fetch_full_text(mem, fetch=Net())
    import numpy as np
    rows = mem.db.execute("SELECT s.id, p.title FROM research_passages s JOIN papers p ON p.key = s.key").fetchall()
    meta = {r["id"] for r in rows if r["title"].startswith("Metformin")}

    def embed(texts):  # the question and the metformin passages point the same way; the rest are far off
        out = []
        for t in texts:
            v = np.zeros(384, dtype=np.float32)
            v[0 if ("metformin" in t.lower() or "diabetes pill" in t.lower()) else 1] = 1
            out.append(v)
        return np.array(out)
    mem.db.executemany("INSERT INTO research_vectors (passage_id, vec) VALUES (?, ?)",
                       [(r["id"], embed(["metformin" if r["id"] in meta else "other"])[0].tobytes()) for r in rows])
    mem.db.commit()
    researchlib._version[0] += 1
    found = researchlib.scan(mem, "Does the old diabetes pill help people live longer?", embed=embed)
    assert found and all(c["title"].startswith("Metformin") for c in found)  # no shared words: meaning alone
    far = lambda texts: np.array([np.eye(384, dtype=np.float32)[2] for _ in texts])  # noqa: E731
    assert researchlib.scan(mem, "What does metformin do for ageing outcomes?", embed=far) == []  # words, wrong meaning
