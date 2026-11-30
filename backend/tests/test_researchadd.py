"""The owner's own way into the research library (researchadd.py): add a paper by DOI or link, a PDF or a shared
library document; their own topics, searched first; the week's worth reading; and papers from links they share,
offered and added only on a yes."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from buddy import daytalk, library, researchadd, researchlib
from buddy.connectors import ConnectorHub
from buddy.memory import Memory
from buddy.tools import local_now


@pytest.fixture
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "LIB_DIR", tmp_path / "library")
    m = Memory(tmp_path / "buddy.db")
    ConnectorHub(m)
    library.Library(m)
    return m


def work(title="Resistance training in older adults: a meta-analysis of randomized trials", doi="10.1136/bmj.x1",
         lic="cc-by", cited=180):
    return {"id": "https://openalex.org/W123", "doi": f"https://doi.org/{doi}", "display_name": title,
            "publication_date": "2023-05-01", "authorships": [{"author": {"display_name": "A. Lee"}}],
            "primary_location": {"source": {"display_name": "BMJ"}, "landing_page_url": "https://www.bmj.com/x"},
            "best_oa_location": {"license": lic, "pdf_url": "https://www.bmj.com/x.pdf"},
            "abstract_inverted_index": {"Strength": [0], "training": [1], "improves": [2], "muscle": [3],
                                        "function": [4], "in": [5], "1,204": [6], "participants": [7]},
            "type": "article", "cited_by_count": cited, "is_retracted": False}


def openalex(calls, works=None):
    def fetch(url, data=None, headers=None):
        calls.append(url)
        if "/works/" in url:
            return json.dumps(works or work()).encode()
        return json.dumps({"results": [work("Hypertrophy and strength gains after 40", "10.1234/y", cited=90)]}).encode()
    return fetch


def test_identifiers_in_links_and_text():
    assert researchadd.identify("https://doi.org/10.1136/bmj.x1.") == {"doi": "10.1136/bmj.x1"}
    assert researchadd.identify("see arxiv.org/abs/2401.01234v2") == {"arxiv": "2401.01234"}
    assert researchadd.identify("https://pubmed.ncbi.nlm.nih.gov/31234567/") == {"pmid": "31234567"}
    assert researchadd.identify("PMC7654321 is open") == {"pmcid": "PMC7654321"}
    assert researchadd.identify("no paper here") is None


def test_add_a_paper_by_doi_filed_where_it_fits(mem):
    calls = []
    got = researchadd.add(mem, "add this https://doi.org/10.1136/bmj.x1", fetch=openalex(calls))
    assert "/works/doi:10.1136/bmj.x1" in calls[0]
    assert got["collection"] in ("health", "longevity")  # strength, training, muscle: by the collection's words
    assert got["said"].startswith("Added “Resistance training in older adults") and "meta-analysis, 2023" in got["said"]
    assert "full text is free to keep" in got["said"]
    meta = mem.db.execute("SELECT kind, sample, cited FROM research_meta WHERE key = ?", (got["key"],)).fetchone()
    assert (meta["kind"], meta["sample"], meta["cited"]) == ("meta-analysis", "1,204 participants", 180)
    assert researchadd.mine(mem)[0]["how"] == "you added"
    shut = researchadd.add(mem, "10.1234/closed", "health", fetch=openalex([], work("A closed study", "10.1234/closed", "")))
    assert shut["collection"] == "health" and "Only its title, abstract and link" in shut["said"]
    with pytest.raises(Exception):
        researchadd.add(mem, "nothing to add", fetch=openalex([]))


def test_your_own_pdf_is_kept_encrypted_and_searched(mem, monkeypatch):
    monkeypatch.setattr(researchlib, "_pdf_pages", lambda data: [
        "A trial of creatine in older adults\nAbstract: Creatine with resistance training increased lean mass in "
        "312 participants over 12 weeks.\nIntroduction ...", "Results: lean mass rose. References ..."])
    got = researchadd.add_pdf(mem, "creatine.pdf", b"%PDF-1.4 fake", fetch=openalex([]))
    assert got["title"] == "A trial of creatine in older adults" and "kept encrypted" in got["said"]
    assert mem.db.execute("SELECT COUNT(*) FROM research_passages WHERE key = ?", (got["key"],)).fetchone()[0] >= 2
    assert (library.LIB_DIR / "papers").exists() and any((library.LIB_DIR / "papers").iterdir())
    assert mem.db.execute("SELECT full_text_note FROM research_meta WHERE key = ?", (got["key"],)).fetchone()[0] == \
        "your own copy"


def test_your_topics_are_searched_first_and_defaults_can_be_dropped(mem):
    assert "searches it first tonight" in researchadd.add_topic(mem, "health", "strength training after 40")
    mine, defaults = researchadd.searches(mem, "health")
    assert mine == ["strength training after 40"] and "statin therapy" in defaults
    researchadd.remove_topic(mem, "health", "statin therapy")
    assert "statin therapy" not in researchadd.searches(mem, "health")[1]
    researchadd.restore_topic(mem, "health", "statin therapy")
    assert "statin therapy" in researchadd.searches(mem, "health")[1]
    urls = []

    def fetch(url, data=None, headers=None):
        urls.append(url)
        return json.dumps({"resultList": {"result": [{
            "title": "Resistance exercise after 40: a systematic review", "abstractText": "Strength training helps.",
            "pubTypeList": {"pubType": ["Systematic Review"]}, "journalInfo": {"journal": {"title": "Sports Med"}},
            "firstPublicationDate": "2022-01-01", "pmid": "35000001", "id": "35000001", "source": "MED",
            "citedByCount": 40}]}, "nextCursorMark": "x"} if "europepmc" in url else {"results": []}).encode()
    researchlib.grow(mem, fetch=fetch, per_night=5)
    first = next(u for u in urls if "europepmc" in u)
    assert "strength+training+after+40" in first  # the owner's topic first
    assert researchadd.mine(mem)[0]["how"] == "your topic" and researchadd.mine(mem)[0]["topic"] == \
        "strength training after 40"


def test_the_weeks_worth_reading(mem):
    researchadd.add(mem, "10.1136/bmj.x1", fetch=openalex([]))
    researchlib._keep(mem, "health", title="Statins: an observational study", url="https://e/1", doi="10.9999/obs",
                      kind="observational", cited=5000)
    researchlib._keep(mem, "health", title="Hypertension: a guideline", url="https://e/2", doi="10.9999/g",
                      kind="guideline", cited=300)
    mem.db.commit()
    d = researchadd.make_digest(mem)
    titles = [p["title"] for p in d["picks"]]
    assert titles[0].startswith("Resistance training")  # the one the owner added, first
    assert titles.index("Hypertension: a guideline") < titles.index("Statins: an observational study")
    assert "you added" in d["picks"][0]["why"] and not researchadd.digest_due(mem)
    assert researchadd.digest_due(mem, datetime.now(timezone.utc) + timedelta(days=8))


def test_a_shared_link_is_offered_and_added_on_yes(mem):
    calls = []
    fetch = openalex(calls)
    now = local_now()
    said = researchadd.chat_hook(mem, "Remember this: https://doi.org/10.1136/bmj.x1", now, fetch)
    assert said.startswith("That's a research paper: “Resistance training") and said.endswith("research library?")
    assert researchadd.mine(mem) == []  # nothing without a yes
    said = researchadd.chat_hook(mem, "yes", now + timedelta(minutes=2), fetch)
    assert said.startswith("Added") and researchadd.mine(mem)[0]["how"] == "from a link you shared"
    assert researchadd.chat_hook(mem, "add this paper https://doi.org/10.1234/y", now, fetch).startswith("Added")
    assert researchadd.chat_hook(mem, "what's the weather?", now, fetch) is None
    # a news article: the study it cites, found in the page
    got = researchadd.from_link(mem, "https://news.example/story", fetch,
                                read=lambda url: (url, '<html><title>Lifting helps</title><body><article>A study in '
                                                       'the BMJ (<a href="https://doi.org/10.1136/bmj.x1">doi</a>)'
                                                       '</article></body></html>'))
    assert got["papers"][0]["title"].startswith("Resistance training") and got["text"] == ""
    none = researchadd.from_link(mem, "https://news.example/other", fetch,
                                 read=lambda url: (url, "<html><title>Coffee and you</title><body><article>Researchers "
                                                        "at Harvard found coffee drinkers live longer.</article>"
                                                        "</body></html>"))
    assert none["papers"] == [] and "Harvard" in none["text"]  # Claude names the study, then find


def test_a_shared_pdf_that_is_a_paper_is_offered(mem):
    now = datetime.now(timezone.utc).isoformat()
    mem.db.execute("INSERT INTO library_items (id, name, ext, kind, size, sha256, title, vault, status, added_at) "
                   "VALUES ('i1', 'paper.pdf', 'pdf', 'document', 10, 'h', 'Creatine trial', 0, 'ready', ?)", (now,))
    mem.db.execute("INSERT INTO library_items (id, name, ext, kind, size, sha256, title, vault, status, added_at) "
                   "VALUES ('i2', 'menu.pdf', 'pdf', 'document', 10, 'h2', 'Lunch menu', 0, 'ready', ?)", (now,))
    mem.db.execute("INSERT INTO library_chunks (item_id, n, text) VALUES ('i1', 1, 'A trial of creatine. Abstract: "
                   "creatine helped. Introduction. Methods. Results. References.')")
    mem.db.execute("INSERT INTO library_chunks (item_id, n, text) VALUES ('i2', 1, 'Soup of the day')")
    mem.db.commit()
    assert researchadd.offer_library_item(mem, "i2", "Lunch menu") is None
    assert researchadd.offer_library_item(mem, "i1", "Creatine trial").startswith("“Creatine trial” looks like a")
    said = researchadd.chat_hook(mem, "yes please", local_now(), openalex([]))
    assert said.startswith("Added “A trial of creatine.") and researchadd.mine(mem)[0]["how"] == "your PDF"
