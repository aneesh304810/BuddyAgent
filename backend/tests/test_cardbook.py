"""Buddy's own card catalog (cardbook.py): the list from the CFPB's public survey, each issuer's own page read
slowly and within its site's rules, and what is worked out from it (a card's facts, the best new card)."""

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from buddy import benefits as bmod
from buddy import cardapi, cardbook, webread
from buddy.benefits import Benefits
from buddy.cardbook import Unreadable
from buddy.finance import Finance
from buddy.memory import Memory
from buddy.money import Money
from buddy.plaid import Plaid
from buddy.rewards import Rewards
from buddy.tools import ToolError

TODAY = date(2026, 12, 25)
PAGE = ('<html><a href="/documents/1/cfpb_tccp-survey-user-guide.pdf">guide</a>'
        '<a href="https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_2026-06.csv">Download the data</a></html>')
# The survey's real column names (cfpb.py); rates and percentage fees are fractions, as the CFPB publishes them.
HEAD = ("Institution Name,Issued by Top 25 Institution,Product Name,Report Date,Availability of Credit Card Plan,"
        "Secured Card,Purchase APR min,Purchase APR median,Purchase APR max,Periodic Fee Type,Annual Fee,Rewards,"
        "Other Rewards,Services,Other Services,Card Features,Foreign Transaction Fees?,Foreign Transaction Fee (%),"
        "Website for Consumer")
ROWS = [
    'Discover Bank,True,Discover it Cash Back,2026-06-30,National,No,0.1824,,0.2724,,,Cashback rewards,,"Credit card '
    'registration; Extension on manufacturer\'s warranty",,Chip card,No,,'
    'https://www.discover.com/credit-cards/cash-back/it-card.html',
    '"JPMorgan Chase Bank, National Association",True,Chase Sapphire Preferred,2026-06-30,National,No,0.1999,,0.2824,'
    'Annual,95,Travel-related rewards; Other rewards,Dining points,Automobile rental insurance,,'
    'Fee-free foreign transactions,No,,creditcards.chase.com/rewards-credit-cards/sapphire/preferred',
    'Lakeside Credit Union,False,Visa Platinum Rewards,2026-06-30,One State/Territory,No,,0.145,,,,None,,None,,,Yes,0.01,'
    'http://www.lakesidecu.org/cards/platinum',
    'Lakeside Credit Union,False,Share Secured Visa,2026-06-30,One State/Territory,Yes,0.179,,0.179,Annual,25,None,,None,'
    ',,,,N/A',
    'Lakeside Credit Union,False,Visa Platinum Rewards,2026-06-30,Regional,No,,0.145,,,,None,,None,,,Yes,0.01,',   # twice
    'Old Town Bank,False,Classic Mastercard,2025-12-31,National,No,0.20,,0.25,Annual,39,None,,None,,,Yes,0.03,'
    'https://www.oldtown.bank/classic',
]
CSV = (HEAD + "\n" + "\n".join(ROWS) + "\n").encode()
DISCOVER = "https://www.discover.com/credit-cards/cash-back/it-card.html"
FACTS = {"card_name": "Discover it Cash Back", "annual_fee": 0, "benefits": [],
         "perks": [{"name": "No foreign transaction fee", "what": "Purchases abroad cost no extra fee.", "source": DISCOVER},
                   {"name": "Free lounge", "source": "https://www.somebody-else.com/blog"}],           # not its issuer's site
         "earn_rates": [{"category": "rotating quarterly categories", "rate": 5, "unit": "percent", "reward": "cash back",
                         "note": "up to the quarterly maximum, when activated", "source": DISCOVER},
                        {"category": "all other purchases", "rate": 1, "unit": "percent", "reward": "cash back",
                         "source": DISCOVER}],
         "welcome_offer": {"reward": "Cashback Match", "unit": "dollars", "source": DISCOVER}, "foreign_fee_pct": 0}
TEXT = "<html><body><main>" + "".join(f"<p>Benefit {n}: earn 5% cash back in rotating categories and 1% on all other "
                                      f"purchases, with no annual fee.</p>" for n in range(20)) + "</main></body></html>"


@pytest.fixture
def mem(monkeypatch):
    now = lambda: datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)  # noqa: E731
    for mod in (cardbook, bmod, cardapi):
        monkeypatch.setattr(mod, "local_now", now)
    for name in ("BUDDY_CARDAPI", "BUDDY_CARDBOOK_PER_DAY", "BUDDY_CARDBOOK_CLAUDE", "BUDDY_POINT_CENTS"):
        monkeypatch.delenv(name, raising=False)
    m = Memory(":memory:")
    Plaid(m, env={})
    Money(m)
    Finance(m)
    return m


def survey(calls, csv=CSV, page=PAGE):
    def fetch(url, data=None, headers=None):
        calls.append(url)
        return page.encode() if url.endswith("/terms-credit-card-plans-survey/") else csv
    return fetch


def site(pages: dict, robots: str | None = "", calls=None):
    """A stand-in for Buddy's page reader: the pages it has, its robots.txt (None: the site has none)."""
    def fetch(url):
        if calls is not None:
            calls.append(url)
        if url.endswith("/robots.txt"):
            if robots is None:
                raise webread.PageError("The page answered HTTP 404.")
            return url, robots
        got = pages.get(url)
        if isinstance(got, Exception):
            raise got
        if got is None:
            raise webread.PageError("The page answered HTTP 404.")
        return got if isinstance(got, tuple) else (url, got)
    return fetch


def row(mem, slug):
    return dict(mem.db.execute("SELECT * FROM cb_cards WHERE slug = ?", (slug,)).fetchone())


def test_the_surveys_file_becomes_one_row_a_current_plan():
    plans, why = cardbook.parse_plans(CSV)
    assert why == "" and [(p["issuer"], p["name"]) for p in plans] == [
        ("Discover Bank", "Discover it Cash Back"),
        ("JPMorgan Chase Bank, National Association", "Chase Sapphire Preferred"),
        ("Lakeside Credit Union", "Share Secured Visa"), ("Lakeside Credit Union", "Visa Platinum Rewards")]
    d, chase, secured, plat = plans                                    # the December 2025 plan isn't in this survey
    assert d["annual_fee"] == 0 and (d["apr_low"], d["apr_high"]) == (18.24, 27.24) and d["period"] == "2026-06-30"
    assert d["rewards"] == ["Cashback rewards"] and d["services"] == ["Credit card registration",
                                                                     "Extension on manufacturer's warranty"]
    assert chase["url"] == "https://creditcards.chase.com/rewards-credit-cards/sapphire/preferred"   # made a link
    assert chase["rewards"] == ["Travel-related rewards", "Other rewards", "Dining points"] and chase["annual_fee"] == 95
    assert secured["secured"] and secured["url"] == "" and secured["annual_fee"] == 25               # "N/A" is no link
    assert plat["url"] == "https://www.lakesidecu.org/cards/platinum" and plat["rewards"] == []      # the row with a page
    assert (plat["apr_low"], plat["apr_high"], plat["foreign_fee_pct"]) == (14.5, 14.5, 1)           # only a median given
    assert cardbook.parse_plans(b"a,b\n1,2\n") == ([], "the survey file's columns weren't recognised (need the "
                                                   "institution and the product name)")


def test_the_list_is_fetched_once_a_month_and_a_dropped_plan_is_marked_gone(mem):
    calls = []
    st = cardbook.refresh_list(mem, survey(calls), TODAY)
    assert st["list"] == "loaded" and st["rows"] == 4 and st["period"] == "2026-06-30" and len(calls) == 2
    assert calls[1] == "https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_2026-06.csv"
    chase = row(mem, "jpmorgan-chase-bank-national-association-chase-sapphire-preferred")
    assert (chase["domain"], chase["rank"], chase["status"]) == ("chase.com", 1, "listed")
    assert row(mem, "lakeside-credit-union-visa-platinum-rewards")["rank"] == 2
    assert row(mem, "lakeside-credit-union-share-secured-visa")["rank"] == 3                          # secured: last
    cardbook.refresh_list(mem, survey(calls), TODAY + timedelta(days=3))
    assert len(calls) == 2                                                                             # this month: done
    st = cardbook.refresh_list(mem, survey(calls), date(2027, 1, 2))
    assert st["list"] == "up to date" and len(calls) == 3                                              # the same file
    newer = PAGE.replace("2026-06", "2026-12")
    fewer = (HEAD + "\n" + "\n".join(r.replace("2026-06-30", "2026-12-31") for r in ROWS[:2]) + "\n").encode()
    mem.db.execute("UPDATE cb_cards SET details = ?, status = 'read', read_at = '2026-12-25T10:00:00+00:00' WHERE slug = "
                   "'discover-bank-discover-it-cash-back'", (json.dumps(bmod.clean_catalog(FACTS)),))
    st = cardbook.refresh_list(mem, survey(calls, fewer, newer), date(2027, 2, 1))
    assert st["list"] == "loaded" and st["gone"] == 2 and st["period"] == "2026-12-31"
    assert row(mem, "lakeside-credit-union-visa-platinum-rewards")["status"] == "gone"
    assert row(mem, "discover-bank-discover-it-cash-back")["status"] == "read"                        # what was read stays
    assert cardbook.status(mem)["cards"] == 2 and cardbook.card(mem, "Lakeside Visa Platinum") is None


def test_a_survey_that_cant_be_fetched_is_tried_again_the_next_day_not_guessed(mem):
    def down(url, data=None, headers=None):
        raise OSError("no route")
    st = cardbook.refresh_list(mem, down, TODAY)
    assert st["list"] == "couldn't reach the CFPB (ConnectError)" and "checked" not in st
    calls = []
    assert cardbook.refresh_list(mem, survey(calls), TODAY)["list"].startswith("couldn't reach")       # once a day
    assert calls == []
    assert cardbook.refresh_list(mem, survey(calls), TODAY + timedelta(days=1))["list"] == "loaded"
    odd = cardbook.refresh_list(mem, survey([], b"x,y\n1,2\n", PAGE.replace("2026-06", "2027-06")), date(2027, 7, 1))
    assert "weren't recognised" in odd["list"] and cardbook.status(mem)["cards"] == 4                  # the old list stays
    none = cardbook.refresh_list(mem, survey([], CSV, "<html>no file here</html>"), date(2027, 8, 1))
    assert none["list"] == "the survey page had no data file link"


def test_a_cards_page_is_read_by_buddy_and_only_its_issuers_own_words_are_kept(mem):
    cardbook.refresh_list(mem, survey([]), TODAY)
    r = row(mem, "discover-bank-discover-it-cash-back")
    seen, asked = [], []

    async def extract(memory, card, url, text):
        asked.append((card, url, len(text) > 500))
        return json.loads(json.dumps(FACTS))
    got = asyncio.run(cardbook.read_page(mem, r, fetch=site({DISCOVER: TEXT}, "User-agent: *\nDisallow: /account/\n", seen),
                                         extract=extract))
    assert seen == ["https://www.discover.com/robots.txt", DISCOVER]                    # its rules first, then one page
    assert asked == [("Discover it Cash Back (issuer: Discover Bank)", DISCOVER, True)]
    assert [p["name"] for p in got["perks"]] == ["No foreign transaction fee"]          # the other site's "perk" is dropped
    assert got["welcome_offer"]["reward"] == "Cashback Match" and got["foreign_fee_pct"] == 0 and got["by"] == "a free model"
    done = asyncio.run(cardbook.read_card(mem, r["slug"], reader=lambda m, x: cardbook.read_page(
        m, x, fetch=site({DISCOVER: TEXT}), extract=extract)))
    assert done == {"slug": r["slug"], "read": True, "card": "Discover it Cash Back"}
    v = cardbook.card(mem, "discover it cash back")
    assert v["in_catalog"] == "read" and v["annual_fee"] == 0 and v["read_by"] == "a free model"
    assert v["from_survey"] == {"survey_date": "2026-06-30", "purchase_apr": [18.24, 27.24], "offered": "National",
                                "rewards_reported": ["Cashback rewards"],
                                "services_reported": ["Credit card registration", "Extension on manufacturer's warranty"],
                                "features_reported": ["Chip card"], "foreign_fee_pct": 0}
    assert v["earn_rates"][1] == {"rate": "1% cash back on all other purchases", "note": "", "source": DISCOVER}
    assert v["welcome_offer"]["text"] == "Cashback Match" and v["foreign_fee"] == "none" and v["read_on"]


def test_robots_rules_are_obeyed_and_a_refused_reader_goes_on_to_claudes_web_search(mem):
    cardbook.refresh_list(mem, survey([]), TODAY)
    r = row(mem, "discover-bank-discover-it-cash-back")
    webbed = []

    async def web(memory, card, url, domains):
        webbed.append((url, domains))
        return json.loads(json.dumps(FACTS))

    async def nothing(memory, card, url, text):
        return None
    read = lambda **kw: asyncio.run(cardbook.read_page(mem, r, extract=nothing, web=web, **kw))  # noqa: E731
    clear = lambda: mem.db.execute("DELETE FROM kv WHERE key LIKE 'cardbook:robots:%'")  # noqa: E731
    SKIP = {"BUDDY_CARDBOOK_REFUSED": "skip"}
    with pytest.raises(Unreadable, match="robots rules don't allow"):                 # a no in its rules: no route reads it
        read(fetch=site({DISCOVER: TEXT}, "User-agent: *\nDisallow: /credit-cards/\n"))
    clear()
    moved = site({DISCOVER: ("https://www.cards-partner.com/discover-it", TEXT)}, None)
    with pytest.raises(Unreadable, match=r"another site \(cards-partner.com\)"):
        read(fetch=moved)
    assert webbed == []
    refused = site({DISCOVER: webread.PageError("The site refused (HTTP 403); try web_fetch for this page.")}, None)
    got = read(fetch=refused)                                                          # the owner's choice: Claude's web search
    assert webbed == [(DISCOVER, ["discover.com"])] and got["by"] == "Claude's web tools"
    clear()
    got = read(fetch=_refusing_robots({DISCOVER: TEXT}))                               # the site won't even show its rules
    assert len(webbed) == 2 and got["by"] == "Claude's web tools"
    with pytest.raises(Unreadable, match="refused Buddy's reader"):                    # the stricter rule, when chosen
        read(fetch=_refusing_robots({DISCOVER: TEXT}), env=SKIP)
    clear()
    with pytest.raises(Unreadable, match="refused Buddy's reader"):
        read(fetch=refused, env=SKIP)
    with pytest.raises(Unreadable, match="refused Buddy's reader"):                    # and with Claude off altogether
        read(fetch=refused, env={"BUDDY_CARDBOOK_CLAUDE": "off"})
    assert len(webbed) == 2
    asked = {**r, "rank": 0}                                                           # a card the owner asked for by name
    assert asyncio.run(cardbook.read_page(mem, asked, fetch=refused, extract=nothing, web=web, env=SKIP))["by"] == (
        "Claude's web tools")

    async def empty(memory, card, url, domains):
        return {"card_name": "Discover it", "benefits": [], "perks": [], "earn_rates": []}
    with pytest.raises(Unreadable, match="refused Buddy's reader, and Claude's web search found nothing either"):
        asyncio.run(cardbook.read_page(mem, r, fetch=refused, extract=nothing, web=empty))


def test_claudes_reads_stop_at_the_months_limit_and_the_card_waits(mem):
    from buddy import usage
    cardbook.refresh_list(mem, survey([]), TODAY)
    slug = "discover-bank-discover-it-cash-back"
    refused = site({DISCOVER: webread.PageError("The site refused (HTTP 403); try web_fetch for this page.")}, None)
    webbed = []

    async def web(memory, card, url, domains):
        webbed.append(url)
        return json.loads(json.dumps(FACTS))
    reader = lambda m, x: cardbook.read_page(m, x, fetch=refused, web=web, env={"BUDDY_CARDBOOK_MAX_USD": "5"})  # noqa: E731
    usage._add(mem, f"spend:card_catalog:{cardbook.local_now().date().isoformat()}", 5.25)   # this month's reads so far
    assert cardbook.claude_spent(mem) == 5.25
    done = asyncio.run(cardbook.read_card(mem, slug, reader=reader))
    assert done["waiting"] and "this month's $5 limit on Claude reading card pages is reached" in done["why"]
    r = row(mem, slug)
    assert (r["status"], r["tries"], r["tried_at"]) == ("listed", 0, None) and webbed == []     # it waits: not a try
    got = asyncio.run(cardbook.work(mem, TODAY, reader, survey([]), env={"BUDDY_CARDBOOK_PER_DAY": "5"}))
    assert got["read"] == 0 and got["used_today"] == 0 and "limit" in got["waiting"]
    assert cardbook.status(mem)["waiting"] == got["waiting"]
    asked = lambda m, x: cardbook.read_page(m, {**x, "rank": 0}, fetch=refused, web=web,  # noqa: E731
                                            env={"BUDDY_CARDBOOK_MAX_USD": "5"})
    assert asyncio.run(cardbook.read_card(mem, slug, reader=asked))["read"] and len(webbed) == 1  # asked for: read anyway
    st = cardbook.status(mem, {"BUDDY_CARDBOOK_MAX_USD": "5"})
    assert (st["claude_spent_this_month"], st["claude_month_limit"], st["refused_go_to_claude"]) == (5.25, 5.0, True)


def test_cards_set_aside_for_a_refusal_come_back_once_when_refusals_go_to_claude(mem):
    cardbook.refresh_list(mem, survey([]), TODAY)
    mem.db.execute("UPDATE cb_cards SET status = 'unreadable', why = ?, tried_at = '2026-12-24T10:00:00+00:00', tries = 1 "
                   "WHERE name = 'Discover it Cash Back'", (cardbook.REFUSED,))
    mem.db.execute("UPDATE cb_cards SET status = 'unreadable', why = ?, tried_at = '2026-12-24T10:00:00+00:00', tries = 1 "
                   "WHERE name = 'Chase Sapphire Preferred'", (cardbook.DISALLOWED,))
    read = []

    async def reader(memory, r):
        read.append(r["name"])
        raise Unreadable(cardbook.REFUSED)
    go = lambda env: asyncio.run(cardbook.work(mem, TODAY, reader, survey([]), per_run=1, env=env))  # noqa: E731
    go({"BUDDY_CARDBOOK_REFUSED": "skip"})
    assert read == ["Visa Platinum Rewards"]                                           # the refused one stays set aside
    go({})
    assert read[-1] == "Discover it Cash Back"                                         # back in the queue, once
    go({})
    assert read[-1] != "Discover it Cash Back" and row(mem, "discover-bank-discover-it-cash-back")["status"] == "unreadable"
    assert row(mem, "jpmorgan-chase-bank-national-association-chase-sapphire-preferred")["status"] == "unreadable"


def _refusing_robots(pages):
    def fetch(url):
        if url.endswith("/robots.txt"):
            raise webread.PageError("The site refused (HTTP 403); try web_fetch for this page.")
        return url, pages[url]
    return fetch


def test_a_page_drawn_in_the_browser_goes_to_claudes_web_tools_on_that_site_only_unless_switched_off(mem, monkeypatch):
    cardbook.refresh_list(mem, survey([]), TODAY)
    r = row(mem, "discover-bank-discover-it-cash-back")
    webbed = []

    async def web(memory, card, url, domains):
        webbed.append(domains)
        return json.loads(json.dumps(FACTS))
    thin = site({DISCOVER: "<html><body><div id='app'></div></body></html>"}, None)
    got = asyncio.run(cardbook.read_page(mem, r, fetch=thin, web=web))
    assert webbed == [["discover.com"]] and got["by"] == "Claude's web tools" and got["earn_rates"]
    with pytest.raises(Unreadable, match="drawn in the browser"):
        asyncio.run(cardbook.read_page(mem, r, fetch=thin, web=web, env={"BUDDY_CARDBOOK_CLAUDE": "off"}))
    gone = site({}, None)                                                              # its page answers 404: not a no
    assert asyncio.run(cardbook.read_page(mem, r, fetch=gone, web=web))["by"] == "Claude's web tools"

    async def free(memory, card, url, text):                                           # no free model: Claude reads the text
        return None

    async def small(memory, card, url, text):
        return json.loads(json.dumps(FACTS))
    monkeypatch.setattr(cardbook, "_from_text_free", free)
    monkeypatch.setattr(cardbook, "_from_text_claude", small)
    assert asyncio.run(cardbook.read_page(mem, r, fetch=site({DISCOVER: TEXT}, None)))["by"] == "Claude"

    async def empty(memory, card, url, text):
        return {"card_name": "Discover it", "benefits": [], "perks": [], "earn_rates": []}
    with pytest.raises(Unreadable, match="states no benefits Buddy could confirm"):
        asyncio.run(cardbook.read_page(mem, r, fetch=site({DISCOVER: TEXT}, None), extract=empty))


def test_the_round_reads_a_few_cards_a_day_asked_for_first_then_large_issuers_in_turn(mem):
    more = (HEAD + "\n" + "\n".join(ROWS[:4] + [
        'Discover Bank,True,Discover it Miles,2026-06-30,National,No,0.18,,0.27,,,Travel-related rewards,,None,,,No,,'
        'https://www.discover.com/credit-cards/travel/',
    ]) + "\n").encode()
    read = []

    async def reader(memory, r):
        read.append(r["name"])
        if r["name"] == "Visa Platinum Rewards":
            raise Unreadable("its site refused Buddy's reader")
        return {**bmod.clean_catalog(FACTS), "by": "a free model", "page": r["url"]}
    env = {"BUDDY_CARDBOOK_PER_DAY": "3"}
    go = lambda day: asyncio.run(cardbook.work(mem, day, reader, survey([], more), env=env))  # noqa: E731
    assert asyncio.run(cardbook.work(mem, TODAY, reader, survey([], more), env={"BUDDY_CARDBOOK_PER_DAY": "0"})) == {
        "read": 0, "status": "switched off (BUDDY_CARDBOOK_PER_DAY is 0)"}
    assert cardbook.status(mem)["cards"] == 0
    cardbook.refresh_list(mem, survey([], more), TODAY)
    assert cardbook.add(mem, "Lakeside Share Secured Visa")["new"] is False            # asked for: to the front
    assert go(TODAY) == {"read": 2, "tried": 2, "used_today": 2, "per_day": 3}         # two a round
    assert read == ["Share Secured Visa", "Discover it Cash Back"]
    assert go(TODAY)["used_today"] == 3 and read[2] == "Chase Sapphire Preferred"      # Chase before Discover's second card
    assert go(TODAY) == {"read": 0, "tried": 0, "used_today": 3, "per_day": 3}         # the day's three are done
    assert go(TODAY + timedelta(days=1))["tried"] == 2 and read[3:] == ["Discover it Miles", "Visa Platinum Rewards"]
    lake = row(mem, "lakeside-credit-union-visa-platinum-rewards")
    assert (lake["status"], lake["why"], lake["tries"]) == ("unreadable", "its site refused Buddy's reader", 1)
    st = cardbook.status(mem, env)
    assert (st["cards"], st["read"], st["could_not_be_read"], st["waiting_now"], st["days_to_finish"]) == (5, 4, 1, 0, 0)
    assert go(TODAY + timedelta(days=2))["tried"] == 0                                 # nothing waits
    old = (datetime.now(timezone.utc) - timedelta(days=cardbook.RETRY_DAYS + 1)).isoformat()
    mem.db.execute("UPDATE cb_cards SET tried_at = ? WHERE slug = ?", (old, lake["slug"]))
    assert [r["name"] for r in cardbook._queue(mem, datetime.now(timezone.utc).date())] == ["Visa Platinum Rewards"]
    mem.db.execute("UPDATE cb_cards SET read_at = ? WHERE name = 'Discover it Miles'",
                   ((datetime.now(timezone.utc) - timedelta(days=bmod.REFRESH_DAYS + 1)).isoformat(),))
    assert [r["name"] for r in cardbook._queue(mem, datetime.now(timezone.utc).date())] == [
        "Discover it Miles", "Visa Platinum Rewards"]                                  # a year on: read again


def test_a_read_that_breaks_off_keeps_the_card_in_the_queue_but_not_for_today(mem):
    cardbook.refresh_list(mem, survey([]), TODAY)

    async def broken(memory, r):
        raise OSError("connection reset")
    slug = "discover-bank-discover-it-cash-back"
    done = asyncio.run(cardbook.read_card(mem, slug, reader=broken))
    assert done == {"slug": slug, "read": False, "why": "the read broke off (OSError)"}
    r = row(mem, slug)
    assert r["status"] == "listed" and r["tries"] == 1
    today = datetime.now(timezone.utc).date()
    assert slug not in [q["slug"] for q in cardbook._queue(mem, today)]
    assert slug in [q["slug"] for q in cardbook._queue(mem, today + timedelta(days=cardbook.AGAIN_DAYS + 1))]

    def down(url):                                                     # its site is down: not a no
        raise webread.PageError("The page answered HTTP 503." if url.endswith("/robots.txt") else
                                "www.discover.com doesn't exist or isn't reachable.")
    again = asyncio.run(cardbook.read_card(mem, slug, reader=lambda m, x: cardbook.read_page(m, x, fetch=down)))
    assert again["why"] == "the read broke off (PageError)" and row(mem, slug)["status"] == "listed"
    assert mem.get("cardbook:robots:www.discover.com") is None        # nothing is remembered as its rules

    def unreachable(url):
        if url.endswith("/robots.txt"):
            raise webread.PageError("The page answered HTTP 404.")
        raise webread.PageError("www.discover.com doesn't exist or isn't reachable.")
    third = asyncio.run(cardbook.read_card(mem, slug, reader=lambda m, x: cardbook.read_page(m, x, fetch=unreachable)))
    assert third["why"] == "its site couldn't be reached (3 tries)"   # three broken reads: set aside for 90 days
    assert row(mem, slug)["status"] == "unreadable"


def test_a_card_the_owner_names_is_added_read_now_and_found_by_its_words(mem):
    cardbook.refresh_list(mem, survey([]), TODAY)
    VENTURE = "https://www.capitalone.com/credit-cards/venture-x/"

    async def reader(memory, r):
        assert r["url"] == "" and r["rank"] == 0                                       # not in the survey: an issuer search
        return {**bmod.clean_catalog({"card_name": "Venture X", "annual_fee": 395, "benefits": [
            {"name": "Travel credit", "amount": 300, "period": "annual", "source": VENTURE}], "perks": [], "earn_rates": [
            {"category": "all other purchases", "rate": 2, "unit": "miles", "reward": "Capital One miles", "source": VENTURE}],
            "welcome_offer": {"reward": "75,000 miles", "amount": 75000, "unit": "miles", "spend": 4000, "months": 3,
                              "source": VENTURE}}), "by": "issuer search", "page": VENTURE}
    with pytest.raises(ToolError, match="Which card"):
        cardbook.add(mem, "x")
    got = asyncio.run(cardbook.read_now(mem, "Capital One Venture X", reader))
    assert got["card"] == "Capital One Venture X" and got["page"] == VENTURE and got["annual_fee"] == 395
    assert got["welcome_offer"]["text"] == "75,000 miles after $4,000 in 3 months"
    assert got["credits"] == [{"name": "Travel credit", "amount": 300.0, "period": "annual", "source": VENTURE}]
    assert row(mem, "capital-one-venture-x")["domain"] == "capitalone.com"
    assert cardbook.card(mem, "venture x")["card"] == "Capital One Venture X"
    assert cardbook.card(mem, "chase sapphire")["card"] == "Chase Sapphire Preferred"   # every word found; a prefix counts
    assert "hasn't been read yet" in cardbook.card(mem, "sapphire preferred")["note"]
    assert cardbook.card(mem, "sapphire reserve") is None
    assert [c["card"] for c in cardbook.search(mem, "lakeside visa")] == ["Visa Platinum Rewards", "Share Secured Visa"]
    assert [c["card"] for c in cardbook.search(mem)] == ["Capital One Venture X"]      # no words: the ones read last
    said = json.loads(asyncio.run(cardbook.run_tool(mem, {"action": "add", "what": "Discover it Cash Back"})))
    assert said["said"] == "Discover it Cash Back is at the front of the queue." and said["new"] is False
    with pytest.raises(ToolError, match='No card in the catalog is "Sapphire Reserve". Close: Chase Sapphire Preferred'):
        asyncio.run(cardbook.run_tool(mem, {"action": "card", "what": "Sapphire Reserve"}))

    async def refused(memory, r):
        raise Unreadable("its site refused Buddy's reader")
    with pytest.raises(ToolError, match="couldn't read Discover it Cash Back's page: its site refused"):
        asyncio.run(cardbook.read_now(mem, "Discover it Cash Back", refused))


def spend(memory, n, day, amount, card, category, merchant="Shop"):
    memory.db.execute(
        "INSERT INTO transactions (day, amount, currency, merchant, category, card, source, created_at) "
        "VALUES (?, ?, 'USD', ?, ?, ?, ?, ?)", (day, amount, merchant, category, card, f"t:{n}", day))


def put(mem, issuer, name, url, facts, listed=None):
    cardbook._ready(mem)
    mem.db.execute("INSERT INTO cb_cards (slug, issuer, name, url, domain, listed, details, status, read_at, listed_at) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, 'read', '2026-12-20T09:00:00+00:00', '2026-12-01')",
                   (cardbook._slug(issuer, name), issuer, name, url, cardbook.site_of(url), json.dumps(listed or {}),
                    json.dumps(bmod.clean_catalog(facts, [cardbook.site_of(url)]))))


def test_the_best_new_card_is_worked_out_from_buddys_own_catalog_on_the_owners_real_spending(mem):
    CITI, SAV, LAKE = "https://www.citi.com/double-cash", "https://www.savor.capitalone.com/x", "https://www.lakesidecu.org/s"
    mem.db.execute("INSERT INTO plaid_items (item_id, access_token, institution, added_at, env) VALUES "
                   "('i','t','Citi','2026-01-01','production')")
    mem.db.execute("INSERT INTO plaid_accounts (account_id, item_id, name, mask, type) VALUES "
                   "('i1','i','Double Cash','7001','credit')")

    async def search(memory, card):
        return {"card_name": "Double Cash", "annual_fee": 0, "benefits": [], "perks": [{"name": "Protection", "source": CITI}],
                "earn_rates": [{"category": "everything else", "rate": 2, "unit": "percent", "reward": "cash back",
                                "source": CITI}]}
    asyncio.run(Benefits(mem, search=search).lookup("Double Cash"))
    for n in range(12):                                                                # $6,000 dining, $2,400 other a year
        spend(mem, n, f"2026-{n + 1:02d}-10", 500, "7001", "food")
        spend(mem, 100 + n, f"2026-{n + 1:02d}-12", 200, "7001", "shopping")
    rate = lambda cat, r, src, **kw: {"category": cat, "rate": r, "unit": "percent", "reward": "cash back",  # noqa: E731
                                      "source": src, **kw}
    put(mem, "Capital One, National Association", "Savor Rewards", SAV, {
        "card_name": "Savor", "annual_fee": 0, "earn_rates": [rate("dining", 3, SAV), rate("all other purchases", 1, SAV)],
        "welcome_offer": {"reward": "$200 cash bonus", "amount": 200, "unit": "dollars", "spend": 500, "months": 3,
                          "source": SAV}})
    put(mem, "Citibank, N.A.", "Citi Double Cash Card", CITI, {                        # the card they already have
        "card_name": "Double Cash", "annual_fee": 0, "earn_rates": [rate("dining", 9, CITI)]})
    put(mem, "Lakeside Credit Union", "Share Secured Visa", LAKE, {                    # a secured card is never suggested
        "card_name": "Secured", "annual_fee": 0, "earn_rates": [rate("dining", 9, LAKE)]}, {"secured": True})
    put(mem, "Lakeside Credit Union", "Dining Elite", LAKE, {                          # its fee eats what it adds
        "card_name": "Elite", "annual_fee": 250, "earn_rates": [rate("dining", 4, LAKE)]})
    put(mem, "Lakeside Credit Union", "Portal Card", LAKE, {                           # a portal-only rate isn't its rate
        "card_name": "Portal", "annual_fee": 0, "earn_rates": [rate("dining booked through the portal", 10, LAKE)]})
    got = cardbook.best_new(mem, TODAY)
    assert [c["card"] for c in got["cards"]] == ["Savor Rewards"]
    top = got["cards"][0]
    assert top["extra_a_year"] == 62.57 and top["where_it_wins"] == ["dining"]         # 3% - 2% on a year's dining
    assert top["welcome_offer"] == "$200 cash bonus after $500 in 3 months" and top["page"] == SAV
    assert top["verified"] == "2026-12-20" and top["catalog"] == "Buddy's own card catalog"
    assert "Buddy never applies" in got["note"] and "Compared with the best of your own cards" in got["note"]
    assert (top["more_rewards_a_year"], top["credits_you_would_use"], top["perk_count"]) == (62.57, 0, 0)
    assert cardapi.best_new(mem, TODAY)["cards"] == got["cards"]                       # CardAPI is off: Buddy's own catalog
    GOLD = "https://www.lakesidecu.org/gold"
    put(mem, "Lakeside Credit Union", "Dining Gold", GOLD, {                           # a fee card whose credits fit them
        "card_name": "Gold", "annual_fee": 200, "earn_rates": [rate("dining", 4, GOLD)], "benefits": [
            {"name": "Dining credit", "amount": 10, "period": "monthly", "kind": "dining", "source": GOLD},
            {"name": "Resort credit", "amount": 100, "period": "annual", "kind": "hotel", "source": GOLD},   # they don't travel
            {"name": "Store credit", "amount": 50, "period": "quarterly", "kind": "store", "source": GOLD},  # can't be known
            {"name": "Rideshare credit", "amount": 200, "period": "once", "kind": "rides", "source": GOLD}],
        "perks": [{"name": "Lounge access", "source": GOLD}, {"name": "Trip delay cover", "source": GOLD}]})
    put(mem, "Lakeside Credit Union", "Dining Platinum", GOLD + "2", {                 # more credits than they spend there
        "card_name": "Platinum", "annual_fee": 95, "earn_rates": [rate("all other purchases", 2.5, GOLD + "2")], "benefits": [
            {"name": "Restaurant credit", "amount": 9000, "period": "annual", "kind": "dining", "source": GOLD + "2"}]})
    ranked = {c["card"]: c for c in cardbook.best_new(mem, TODAY, 5)["cards"]}
    gold = ranked["Dining Gold"]
    assert (gold["more_rewards_a_year"], gold["credits_you_would_use"], gold["credits_counted"]) == (125.14, 120.0,
                                                                                                  ["Dining credit"])
    assert gold["extra_a_year"] == 45.14 and gold["perks"] == ["Lounge access", "Trip delay cover"]   # +125.14 +120 -200
    plat = ranked["Dining Platinum"]                                                   # capped at a year's dining
    assert plat["credits_you_would_use"] == 6257.14 and plat["extra_a_year"] == 6205.94   # +43.80 rewards, -95 fee
    assert [c["card"] for c in cardbook.best_new(mem, TODAY, 5, max_fee=0)["cards"]] == ["Savor Rewards"]
    assert cardapi.matches(mem) == [] and cardapi.values(mem) == {} and cardapi.status(mem)["switched_on"] is False
    empty = Memory(":memory:")
    Money(empty)
    assert "Not enough of your spending" in cardbook.best_new(empty, TODAY)["note"]


def test_hotel_points_and_unknown_points_do_not_rank_a_new_card_up(mem):
    HIL, GAS, UR = "https://www.lakesidecu.org/hilton", "https://www.lakesidecu.org/gas", "https://www.lakesidecu.org/ur"
    mem.db.execute("INSERT INTO plaid_items (item_id, access_token, institution, added_at, env) VALUES "
                   "('i','t','Citi','2026-01-01','production')")
    mem.db.execute("INSERT INTO plaid_accounts (account_id, item_id, name, mask, type) VALUES "
                   "('i1','i','Double Cash','7001','credit')")
    for n in range(12):                                                                # $2,400 of everyday spending a year
        spend(mem, n, f"2026-{n + 1:02d}-12", 200, "7001", "shopping")
    pts = lambda r, reward, src: {"category": "all other purchases", "rate": r, "unit": "points",  # noqa: E731
                                  "reward": reward, "source": src}
    put(mem, "Lakeside Credit Union", "Hotel Card", HIL, {"card_name": "Hotel", "annual_fee": 0,
                                                         "earn_rates": [pts(3, "Hilton Honors points", HIL)]})
    put(mem, "Lakeside Credit Union", "Fuel Points Card", GAS, {"card_name": "Fuel", "annual_fee": 0,
                                                               "earn_rates": [pts(50, "Speedy Rewards points", GAS)]})
    put(mem, "Lakeside Credit Union", "Bank Points Card", UR, {"card_name": "Bank", "annual_fee": 0,
                                                              "earn_rates": [pts(2, "Ultimate Rewards points", UR)]})
    got = cardbook.best_new(mem, TODAY, 5)
    ranked = {c["card"]: c["earns_a_year"] for c in got["cards"]}
    year = got["spending_a_year"]["other"]
    assert ranked["Bank Points Card"] == round(year * 0.02, 2)                         # 2 points at a cent each
    assert ranked["Hotel Card"] == round(year * 0.015, 2)                              # 3 Hilton points at half a cent
    assert "Fuel Points Card" not in ranked                                            # 50 points a dollar can't be valued
    assert [c["card"] for c in got["cards"]][0] == "Bank Points Card" and "half a cent" in got["note"]
    assert all("_points" not in c for c in got["cards"])
    Rewards(mem).set_value("Hilton Honors", 1.2)                                       # the owner's own figure wins
    again = {c["card"]: c["earns_a_year"] for c in cardbook.best_new(mem, TODAY, 5)["cards"]}
    assert again["Hotel Card"] == round(year * 0.036, 2)


def test_new_cards_are_ranked_on_what_their_rewards_are_really_worth(mem):
    U = "https://www.lakesidecu.org/"
    mem.db.execute("INSERT INTO plaid_items (item_id, access_token, institution, added_at, env) VALUES "
                   "('i','t','Citi','2026-01-01','production')")
    mem.db.execute("INSERT INTO plaid_accounts (account_id, item_id, name, mask, type) VALUES "
                   "('i1','i','Double Cash','7001','credit')")
    for n in range(12):                                                    # a year: $12,000 groceries, $6,000 travel
        spend(mem, n, f"2026-{n + 1:02d}-10", 1000, "7001", "groceries")
        spend(mem, 100 + n, f"2026-{n + 1:02d}-12", 500, "7001", "travel")
    r = lambda cat, rate, unit, reward, note="": {"category": cat, "rate": rate, "unit": unit, "reward": reward,  # noqa: E731
                                                  "note": note, "source": U}
    put(mem, "Lakeside Credit Union", "Store Card", U + "store", {"card_name": "Store", "annual_fee": 0, "earn_rates": [
        r("Gadget Barn", 5, "percent", "Barn Bucks", "Only at Gadget Barn"), r("groceries", 4, "percent", "Barn Bucks")]})
    put(mem, "Lakeside Credit Union", "Boutique Card", U + "boutique", {"card_name": "Boutique", "annual_fee": 0, "earn_rates": [
        r("groceries", 4, "points", "Boutique Club points")]})
    put(mem, "Lakeside Credit Union", "Capped Card", U + "capped", {"card_name": "Capped", "annual_fee": 0, "earn_rates": [
        r("groceries", 6, "percent", "cash back", "U.S. supermarkets, up to $6,000 a year, then 1%"),
        r("all other purchases", 1, "percent", "cash back")]})
    put(mem, "Lakeside Credit Union", "Shared Cap Card", U + "shared", {"card_name": "Shared", "annual_fee": 0, "earn_rates": [
        r("groceries", 9, "percent", "cash back", "up to $6,000 a year combined with gas")]})
    put(mem, "Lakeside Credit Union", "Credits Card", U + "credits", {"card_name": "Credits", "annual_fee": 100, "earn_rates": [
        r("groceries", 2, "percent", "cash back")], "benefits": [
            {"name": "Travel credit", "amount": 300, "period": "annual", "kind": "travel", "merchant": "travel", "source": U},
            {"name": "Resort credit", "amount": 200, "period": "semiannual", "kind": "hotel", "merchant": "hilton resort",
             "source": U},
            {"name": "Flight credit", "amount": 200, "period": "annual", "kind": "travel", "merchant": "",
             "note": "Only after $10,000 in purchases", "source": U}]})
    for name in ("Flat Card", "Flat Card for Students", "Flat Card (targeted offering)"):   # one card, three versions
        put(mem, "Lakeside Credit Union", name, U + name.replace(" ", "-").lower(), {
            "card_name": name, "annual_fee": 0, "earn_rates": [r("all other purchases", 1.5, "percent", "cash back")]})
    got = cardbook.best_new(mem, TODAY, 10)
    ranked = {c["card"]: c for c in got["cards"]}
    assert "Store Card" not in ranked                                      # rewards only good at one store: not counted
    year = got["spending_a_year"]
    assert ranked["Boutique Card"]["earns_a_year"] == round(year["groceries"] * 0.02, 2)   # a named program: half a cent
    capped = ranked["Capped Card"]                                         # 6% up to $6,000, 1% after, 1% on travel
    assert capped["earns_a_year"] == round(6000 * 0.06 + (year["groceries"] - 6000) * 0.01 + year["travel"] * 0.01, 2)
    assert "Shared Cap Card" not in ranked                                 # a limit shared between kinds can't be split
    credits = ranked["Credits Card"]                                       # only the credit good anywhere counts
    assert (credits["credits_you_would_use"], credits["credits_counted"], credits["other_credits_a_year"]) == (
        300.0, ["Travel credit"], 600.0)
    assert [c for c in ranked if c.startswith("Flat Card")] == ["Flat Card"] and "one store or brand" in got["note"]
    from buddy.card_optimizer import spending_cap
    assert spending_cap("on the first $2,000 a quarter")[0] == 8000 and spending_cap("up to $500 per month")[0] == 6000
    assert spending_cap("booked through the portal") is None


def test_the_outside_catalog_is_only_used_when_the_owner_turns_it_on(mem, monkeypatch):
    env = {"BUDDY_CARDAPI_KEY": "ck_test"}
    assert not cardapi.configured(env) and cardapi.configured({**env, "BUDDY_CARDAPI": "on"})
    from buddy import debt
    debt._ready(mem)
    mem.db.execute("INSERT INTO fin_debt_offers (kind, issuer, product, intro_apr, intro_months, source, created_at) VALUES "
                   "('balance_transfer', 'Citi', 'Simplicity', 0, 21, 'cardapi', '2026-12-01'), "
                   "('balance_transfer', 'Discover Bank', 'it', 0, 18, 'cfpb', '2026-12-01')")
    mem.set(cardapi.VALUES_KEY, json.dumps({"by": {"UR": {"name": "Chase Ultimate Rewards", "cents": 1.25}}}))
    assert cardapi.retire(mem) == 1                                                    # its stale offers leave the debt engine
    assert [r["source"] for r in mem.db.execute("SELECT source FROM fin_debt_offers")] == ["cfpb"]
    assert cardapi.values(mem) == {}
    monkeypatch.setenv("BUDDY_CARDAPI", "on")
    assert cardapi.retire(mem) == 0 and cardapi.values(mem)["by"]["UR"]["cents"] == 1.25


def test_a_survey_link_that_is_only_a_general_page_is_searched_for_the_cards_own_page(mem, monkeypatch):
    rows = [
        '"JPMorgan Chase Bank, National Association",True,Sapphire Preferred,2026-06-30,National,No,0.1924,,0.2749,Annual,95,'
        'Travel-related rewards,,None,,,No,,https://www.chase.com',
        'Summit Bank,False,Summit Cash,2026-06-30,National,No,0.2,,0.2,,,None,,None,,,No,,https://www.summit.bank/cards',
        'Summit Bank,False,Summit Travel,2026-06-30,National,No,0.2,,0.2,,,None,,None,,,No,,https://www.summit.bank/cards',
        'Summit Bank,False,Summit Student,2026-06-30,National,No,0.2,,0.2,,,None,,None,,,No,,https://www.summit.bank/cards',
        'Summit Bank,False,Summit Rewards (targeted offering),2026-06-30,National,No,0.2,,0.2,,,None,,None,,,No,,'
        'https://www.summit.bank/cards/rewards',
    ]
    plans, _ = cardbook.parse_plans((HEAD + "\n" + "\n".join(rows) + "\n").encode())
    general = {p["name"]: p["general_page"] for p in plans}
    assert general == {"Sapphire Preferred": True, "Summit Cash": True, "Summit Travel": True, "Summit Student": True,
                       "Summit Rewards (targeted offering)": False}          # a home page; one page for three cards
    assert [cardbook._rank(p) for p in plans] == [1, 2, 3, 2, 2]              # a targeted variant waits till last
    cardbook.keep_list(mem, plans)
    r = row(mem, "jpmorgan-chase-bank-national-association-sapphire-preferred")
    OWN = "https://creditcards.chase.com/rewards-credit-cards/sapphire/preferred"
    found = {"card_name": "Sapphire Preferred", "annual_fee": 95, "benefits": [], "perks": [], "earn_rates": [
        {"category": "dining", "rate": 3, "unit": "points", "reward": "Ultimate Rewards points", "source": OWN}]}
    asked, fetched = [], []

    async def find(memory, r, domains, fetch, env):
        asked.append((r["name"], domains))
        return found
    open_site = site({}, None, fetched)                                        # no robots.txt; no page is asked of it
    got = asyncio.run(cardbook.read_page(mem, r, fetch=open_site, find=find))
    assert asked == [("Sapphire Preferred", ["chase.com"])] and fetched == ["https://www.chase.com/robots.txt"]
    assert got["by"] == "a free model, on pages found by search" and got["page"] == OWN      # the home page isn't read

    async def nothing(memory, r, domains, fetch, env):
        return None

    async def web(memory, card, url, domains):
        return found
    assert asyncio.run(cardbook.read_page(mem, r, fetch=open_site, find=nothing, web=web))["by"] == "Claude's web tools"
    with pytest.raises(Unreadable, match="only its issuer's general page"):
        asyncio.run(cardbook.read_page(mem, r, fetch=open_site, find=nothing, web=web, env={"BUDDY_CARDBOOK_CLAUDE": "off"}))
    with pytest.raises(Unreadable, match="robots rules don't allow"):          # a no for the whole site: no route
        mem.db.execute("DELETE FROM kv WHERE key LIKE 'cardbook:robots:%'")
        asyncio.run(cardbook.read_page(mem, r, fetch=site({}, "User-agent: *\nDisallow: /\n"), find=find, web=web))
    mem.db.execute("DELETE FROM kv WHERE key LIKE 'cardbook:robots:%'")

    searched = []                                                              # the real finder: a search on that site only

    async def free_search(memory, card, domains=None, site="", allow=None, purpose="", query="", reader=None, refused=None):
        searched.append((card, domains, site, purpose, query, allow("https://creditcards.chase.com/x")))
        return found
    monkeypatch.setattr(bmod, "_search_issuer_free", free_search)
    asyncio.run(cardbook.read_page(mem, r, fetch=site({}, "User-agent: *\nDisallow: /x\n")))
    assert searched == [("Sapphire Preferred (issuer: JPMorgan Chase Bank, National Association)", ["chase.com"],
                         "chase.com", "card_catalog", "Sapphire Preferred credit card", False)]   # robots said no to /x

    async def all_refused(memory, card, domains=None, site="", allow=None, purpose="", query="", reader=None, refused=None):
        refused.append(OWN)                                                    # the search found its page; the site said no
        return None
    monkeypatch.setattr(bmod, "_search_issuer_free", all_refused)
    webbed = []

    async def web2(memory, card, url, domains):
        webbed.append(url)
        return found
    assert asyncio.run(cardbook.read_page(mem, r, fetch=site({}, None), web=web2))["by"] == "Claude's web tools"
    assert webbed == ["https://www.chase.com"]                                 # the owner's choice: on to Claude's web search
    with pytest.raises(Unreadable, match="refused Buddy's reader"):            # the stricter rule stops there
        asyncio.run(cardbook.read_page(mem, r, fetch=site({}, None), web=web2, env={"BUDDY_CARDBOOK_REFUSED": "skip"}))
    asked_for = {**r, "rank": 0}                                               # but a card asked for by name goes on
    assert asyncio.run(cardbook.read_page(mem, asked_for, fetch=site({}, None), web=web2,
                                          env={"BUDDY_CARDBOOK_REFUSED": "skip"}))["by"] == "Claude's web tools"


def test_a_first_pass_file_is_imported_and_every_fact_is_checked_again(mem, tmp_path, monkeypatch):
    from buddy import library
    monkeypatch.setattr(library, "LIB_DIR", tmp_path / "library")
    cardbook.refresh_list(mem, survey([]), TODAY)
    chase = "jpmorgan-chase-bank-national-association-chase-sapphire-preferred"
    OWN = "https://creditcards.chase.com/rewards-credit-cards/sapphire/preferred"
    rate = lambda src: [{"category": "dining", "rate": 3, "unit": "points", "reward": "Ultimate Rewards points", "source": src}]  # noqa: E731
    seed = {"kind": "buddy-card-catalog", "version": 1, "made": "2026-12-25", "cards": [
        {"slug": chase, "issuer": "JPMorgan Chase Bank, National Association", "name": "Chase Sapphire Preferred",
         "page": OWN, "read_on": "2026-12-25", "details": {"card_name": "Sapphire Preferred", "annual_fee": 95,
                                                          "benefits": [], "perks": [], "earn_rates": rate(OWN),
                                                          "welcome_offer": {"reward": "75,000 points", "amount": 75000,
                                                                            "unit": "points", "spend": 5000, "months": 3,
                                                                            "source": OWN}}},
        {"slug": "discover-bank-discover-it-cash-back", "page": DISCOVER, "details": {     # its facts cite another site
            "card_name": "Discover it", "earn_rates": rate("https://www.some-blog.com/discover-it-review")}},
        {"slug": "summit-bank-summit-cash", "issuer": "Summit Bank", "name": "Summit Cash", "domain": "summit.bank",
         "page": "https://www.summit.bank/cards/cash", "details": {                         # not in the survey's list here
             "card_name": "Summit Cash", "annual_fee": 0, "earn_rates": rate("https://www.summit.bank/cards/cash")}},
        {"slug": "lakeside-credit-union-visa-platinum-rewards", "details": None},
    ]}
    got = cardbook.import_seed(mem, seed)
    assert {k: got[k] for k in ("cards_in_file", "imported", "kept_newer", "nothing_usable", "added_to_list")} == {
        "cards_in_file": 4, "imported": 2, "kept_newer": 0, "nothing_usable": 2, "added_to_list": 1}
    r = row(mem, chase)
    assert (r["status"], r["url"], r["read_at"][:10]) == ("read", OWN, "2026-12-25")
    v = cardbook.card(mem, "chase sapphire preferred")
    assert v["welcome_offer"]["text"] == "75,000 points after $5,000 in 3 months" and v["read_on"] == "2026-12-25"
    assert v["read_by"] == "Claude Code's first pass (a web search on the issuer's site)"
    assert row(mem, "discover-bank-discover-it-cash-back")["status"] == "listed"       # nothing its issuer backs: not imported
    assert row(mem, "summit-bank-summit-cash")["domain"] == "summit.bank" and got["catalog"]["read"] == 2
    again = cardbook.import_seed(mem, seed)                                             # the same file twice changes nothing
    assert (again["imported"], again["kept_newer"]) == (0, 2)
    seed["cards"][0]["read_on"] = "2027-01-10"
    assert cardbook.import_seed(mem, seed)["imported"] == 1                             # a newer read replaces an older one
    with pytest.raises(ToolError, match="isn't a Buddy card catalog file"):
        cardbook.import_seed(mem, {"kind": "something-else", "cards": []})

    with pytest.raises(ToolError, match="can't find a card catalog file"):               # shared to Buddy, then imported
        cardbook.import_file(mem)
    library.Library(mem).add("notes.json", b'{"a": 1}')
    library.Library(mem).add("buddy-card-catalog-2026-12-25.json", json.dumps(seed).encode())
    said = json.loads(asyncio.run(cardbook.run_tool(mem, {"action": "import"})))
    assert said["file"] == "buddy-card-catalog-2026-12-25.json" and said["cards_in_file"] == 4 and said["kept_newer"] == 2
    def never(*a, **k):                                                                # the file is data: no model reads it
        raise AssertionError("a card catalog file must not be sent to a model")
    lib2 = library.Library(Memory(":memory:"), understand=never)
    kept = lib2.add("buddy-card-catalog-2026-12-25.json", json.dumps(seed).encode())
    read = asyncio.run(lib2.ingest(kept["id"], json.dumps(seed).encode()))
    assert (read["status"], read["summary"], read["important"]) == ("ready", "A card catalog file with 4 cards, made 2026-12-25.", [])
    count = lambda table: lib2.memory.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: E731
    assert count("facts") == 0 and count("library_chunks") == 0                        # nothing remembered or indexed
    assert library.report(read).startswith("Saved Buddy card catalog. A card catalog file with 4 cards") and \
        library.report(read).endswith("card catalog.")
    shared = {"name": "buddy-card-catalog-2026-12-25.json", "status": "ready", "summary": "A list of cards.", "vault": 0}
    assert library.report(shared).endswith('say "import this card catalog" and I\'ll add its cards to your card catalog.')
    assert "card catalog" not in library.report({**shared, "name": "notes.json"})        # only for a catalog file
    library.Library(mem).add("buddy-card-catalog-broken.json", b"not json at all")
    with pytest.raises(ToolError, match="isn't a readable catalog file"):
        cardbook.import_file(mem, "broken")


def test_an_annual_fee_comes_from_the_catalog_only_when_it_is_clear_which_card_is_meant(mem):
    put(mem, "American Express National Bank", "The Platinum Card®", "https://www.americanexpress.com/p", {"annual_fee": 895})
    put(mem, "American Express National Bank", "Delta SkyMiles® Platinum American Express Card",
        "https://www.americanexpress.com/d", {"annual_fee": 350})
    put(mem, "Jonah Bank Of Wyoming", "Platinum", "https://jonah.example/p", {"annual_fee": 0})
    put(mem, "JPMorgan Chase Bank, N.A.", "Sapphire Preferred", "https://chase.example/sp", {"annual_fee": 95})
    put(mem, "Capital One, N.A.", "Venture X Rewards", "https://capitalone.example/vx", {}, listed={"annual_fee": 395})
    fee = lambda name: cardbook.fee_of(mem, name)  # noqa: E731
    assert fee("American Express Platinum Card") == 895          # not the Delta card, not another bank's Platinum
    assert fee("Delta SkyMiles Platinum American Express Card") == 350
    assert fee("Chase Sapphire Preferred") == 95
    assert fee("Capital One Venture X") == 395                   # the survey's figure when its page gave none
    assert fee("Platinum Card") is None                          # whose? two banks' cards fit and they differ
    assert fee("Chase Card") is None and fee("Visa") is None and fee("Chase Sapphire Reserve") is None
