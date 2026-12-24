"""Award flights: Seats.aero's cached seats beside the cash fare; Buddy never transfers or books."""

import asyncio
from datetime import date, datetime, timezone

import pytest

from buddy import awards, rewards
from buddy.awards import Awards, cabin_of, options, text_of, who_can_pay
from buddy.memory import Memory
from buddy.rewards import Rewards
from buddy.tools import ToolError

TODAY = date(2026, 12, 24)
ROWS = [
    {"Date": "2027-03-14", "Source": "flyingblue", "Route": {"OriginAirport": "JFK", "DestinationAirport": "CDG"},
     "YAvailable": True, "YMileageCost": "25000", "YTotalTaxes": 9870, "YRemainingSeats": 4, "YDirect": True,
     "JAvailable": True, "JMileageCost": "60000", "JTotalTaxes": 31200, "JRemainingSeats": 2, "JDirect": True,
     "TaxesCurrency": "USD"},
    {"Date": "2027-03-14", "Route": {"Source": "virginatlantic", "OriginAirport": "JFK", "DestinationAirport": "CDG"},
     "YAvailable": True, "YMileageCost": 18000, "YTotalTaxes": 15000, "YRemainingSeats": 0, "YDirect": False,
     "JAvailable": False, "JMileageCost": "0", "TaxesCurrency": "GBP"},
    {"Date": "2027-03-15", "Source": "flyingblue", "YAvailable": True, "YMileageCost": "22500", "YTotalTaxes": 9870,
     "TaxesCurrency": "USD", "YDirect": True},
    {"Date": "2027-03-15", "Source": "flyingblue", "YAvailable": True, "YMileageCost": "30000", "YTotalTaxes": 9870,
     "TaxesCurrency": "USD"},                                              # the same day and program, dearer
    {"Date": "not a date", "Source": "delta", "YAvailable": True, "YMileageCost": "9000"},
    {"Date": "2027-03-16", "YAvailable": True, "YMileageCost": "9000"},    # no program named
    "junk",
]


@pytest.fixture
def mem(monkeypatch):
    memory = Memory(":memory:")
    now = lambda: datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)  # noqa: E731
    monkeypatch.setattr(awards, "local_now", now)
    monkeypatch.setattr(rewards, "local_now", now)
    return memory


def seats(calls, rows=ROWS):
    def fetch(url, data, headers):
        calls.append((url, dict(headers)))
        return {"data": rows, "count": len(rows), "hasMore": False}
    return fetch


def fare(calls, price=640.0):
    async def cash(origin, destination, day, cabin):
        calls.append((origin, destination, day, cabin))
        return {"price": price, "currency": "USD"}
    return cash


def test_rows_become_options_cheapest_per_day_and_program_and_bad_rows_are_left_out():
    got = options(ROWS, "economy")
    assert [(o["date"], o["program"], o["miles"]) for o in got] == [
        ("2027-03-14", "virginatlantic", 18000), ("2027-03-15", "flyingblue", 22500), ("2027-03-14", "flyingblue", 25000)]
    assert got[0]["taxes"] == 150.0 and got[0]["taxes_currency"] == "GBP" and got[0]["direct"] is False
    assert got[0]["seats"] is None and got[2]["seats"] == 4 and got[2]["program_name"] == "Air France-KLM Flying Blue"
    business = options(ROWS, "business")
    assert [(o["program"], o["miles"], o["taxes"]) for o in business] == [("flyingblue", 60000, 312.0)]
    assert options(ROWS, "first") == [] and options(None, "economy") == []


def test_the_cabin_defaults_to_the_owners_usual_one():
    assert cabin_of("", "premium_economy") == "premium" and cabin_of("J") == "business"
    assert cabin_of("", "economy") == "economy"
    with pytest.raises(ToolError):
        cabin_of("sleeper")


def test_who_can_pay_names_miles_held_and_card_points_that_partner(mem):
    r = Rewards(mem)
    r.set_balance("Flying Blue", 30000, today=TODAY)
    r.set_balance("Amex points", 182000, today=TODAY)
    r.set_balance("Delta", 90000, today=TODAY)              # another airline's miles can't pay
    r.set_balance("Marriott", 50000, today=TODAY)
    got = who_can_pay({"program": "flyingblue", "miles": 60000}, r.balances())
    assert [(p["how"], p["name"], p["enough"]) for p in got] == [
        ("direct", "Air France-KLM Flying Blue", False), ("transfer", "Amex Membership Rewards", True)]


def test_a_search_asks_seats_aero_for_the_route_and_dates_only_and_works_out_cents_a_mile(mem):
    calls, cash = [], []
    Rewards(mem).set_balance("Amex points", 182000, today=TODAY)
    a = Awards(mem, env={"BUDDY_SEATSAERO_KEY": "pro_test"}, fetch=seats(calls), cash=fare(cash))
    got = asyncio.run(a.search("jfk", "CDG", "2027-03-14", "2027-03-16", "economy", today=TODAY))
    url, headers = calls[0]
    assert url == ("https://seats.aero/partnerapi/search?origin_airport=JFK&destination_airport=CDG"
                   "&start_date=2027-03-14&end_date=2027-03-16")
    assert headers["Partner-Authorization"] == "pro_test" and "182" not in url
    assert cash == [("JFK", "CDG", "2027-03-14", "economy"), ("JFK", "CDG", "2027-03-15", "economy")]
    by = {(o["date"], o["program"]): o for o in got["options"]}
    fb = by[("2027-03-15", "flyingblue")]
    assert fb["cents"] == round(100 * (640 - 98.70) / 22500, 2) and fb["cents_note"] == ""
    va = by[("2027-03-14", "virginatlantic")]                # taxes in pounds: not taken off a dollar fare
    assert va["cents"] == round(100 * 640 / 18000, 2) and va["cents_note"] == "before the award's taxes"
    assert fb["pay"] == [{"how": "transfer", "program": "amex_mr", "name": "Amex Membership Rewards",
                          "have": 182000.0, "enough": True}]
    pick = got["verdict"]                                    # 3.56 cents with pound taxes left in loses to 2.41 exact
    assert pick["use"] == "miles" and (pick["option"]["program"], pick["option"]["miles"]) == ("flyingblue", 22500)
    assert text_of(got).startswith("My pick: use miles. Mon Mar 15 with Air France-KLM Flying Blue: 22,500 miles + "
                                   "98.70 USD taxes instead of a 640 USD fare, about 2.41 cents a mile. That beats")
    assert got["other_cabins"] == ["business"] and got["cached"] is False and got["searches_left_today"] == 49
    text = text_of(got)
    assert "22,500 Air France-KLM Flying Blue miles + 98.70 USD taxes (direct)" in text
    assert "about 2.41 cents a mile" in text and "can move to this program (enough at 1:1)" in text
    assert "Buddy values these" not in text                  # only a placeholder value is known: nothing to compare
    Rewards(mem).set_value("Flying Blue", 1.3)
    again = text_of(asyncio.run(a.search("JFK", "CDG", "2027-03-14", "2027-03-16", "economy", today=TODAY)))
    assert "(Buddy values these miles at 1.3 cents: your own figure)" in again
    assert "never transfers points and never books" in text and "can't be undone" in text


def test_the_same_search_is_kept_and_not_asked_again(mem):
    calls, cash = [], []
    a = Awards(mem, env={"BUDDY_SEATSAERO_KEY": "k"}, fetch=seats(calls), cash=fare(cash))
    asyncio.run(a.search("JFK", "CDG", "2027-03-14", cabin="economy", today=TODAY))
    again = asyncio.run(a.search("JFK", "CDG", "2027-03-14", cabin="business", today=TODAY))
    assert len(calls) == 1 and again["cached"] is True and a.used_today() == 1
    assert "kept from an earlier search" in text_of(again)


def test_the_daily_cap_stops_new_searches(mem):
    calls = []
    a = Awards(mem, env={"BUDDY_SEATSAERO_KEY": "k", "BUDDY_SEATSAERO_PER_DAY": "2"}, fetch=seats(calls), cash=fare([]))
    asyncio.run(a.search("JFK", "CDG", "2027-03-14", today=TODAY))
    asyncio.run(a.search("JFK", "LHR", "2027-03-14", today=TODAY))
    with pytest.raises(ToolError, match="today's 2 award searches"):
        asyncio.run(a.search("JFK", "FCO", "2027-03-14", today=TODAY))
    assert len(calls) == 2


def test_without_a_key_it_says_how_to_set_one_up_and_calls_nothing(mem):
    calls = []
    a = Awards(mem, env={}, fetch=seats(calls), cash=fare([]))
    with pytest.raises(ToolError, match="BUDDY_SEATSAERO_KEY"):
        asyncio.run(a.search("JFK", "CDG", "2027-03-14", today=TODAY))
    assert calls == []


def test_input_is_checked_and_a_long_window_is_shortened(mem):
    calls = []
    a = Awards(mem, env={"BUDDY_SEATSAERO_KEY": "k"}, fetch=seats(calls, []), cash=fare([]))
    with pytest.raises(ToolError, match="airport code"):
        asyncio.run(a.search("New York", "CDG", "2027-03-14", today=TODAY))
    with pytest.raises(ToolError, match="passed"):
        asyncio.run(a.search("JFK", "CDG", "2026-12-01", today=TODAY))
    got = asyncio.run(a.search("JFK", "CDG", "2027-03-01", "2027-06-30", today=TODAY))
    assert got["to"] == "2027-03-31" and "end_date=2027-03-31" in calls[0][0]
    assert "none seen on these days" in text_of(got)


def test_a_cash_fare_that_fails_leaves_the_award_answer_standing(mem):
    async def broken(origin, destination, day, cabin):
        raise RuntimeError("no fares today")
    a = Awards(mem, env={"BUDDY_SEATSAERO_KEY": "k"}, fetch=seats([]), cash=broken)
    got = asyncio.run(a.search("JFK", "CDG", "2027-03-14", cabin="economy", today=TODAY))
    assert got["options"] and all(o["cash"] is None and o["cents"] is None for o in got["options"])
    assert "Cash fare" not in text_of(got)


def test_an_answer_in_another_format_is_never_read_as_no_seats(mem):
    rows = [{"date": "2027-03-14", "program": "flyingblue", "economy": {"miles": 25000}}]
    a = Awards(mem, env={"BUDDY_SEATSAERO_KEY": "k"}, fetch=seats([], rows), cash=fare([]))
    with pytest.raises(ToolError, match="format I don't read"):
        asyncio.run(a.search("JFK", "CDG", "2027-03-14", today=TODAY))
    again = []                                                # and the unreadable answer isn't kept
    a = Awards(mem, env={"BUDDY_SEATSAERO_KEY": "k"}, fetch=seats(again), cash=fare([]))
    assert asyncio.run(a.search("JFK", "CDG", "2027-03-14", cabin="economy", today=TODAY))["options"] and len(again) == 1


def test_the_key_test_fails_on_a_refused_key_and_on_a_changed_format():
    from buddy import gateway
    env = {"BUDDY_SEATSAERO_KEY": "k"}
    calls = []
    assert gateway.health("seatsaero", None, env, seats(calls)) == (True, "ok")
    assert "origin_airport=JFK&destination_airport=LHR&start_date=" in calls[0][0]
    ok, said = gateway.health("seatsaero", None, env, seats([], [{"miles": 1}]))
    assert not ok and "format Buddy reads" in said
    ok, said = gateway.health("seatsaero", None, env, lambda url, data, headers: {"error": "nope"})
    assert not ok and "list of seats" in said
    assert gateway.health("seatsaero", None, {}, seats([])) == (False, "not set up")


def test_kept_answers_are_deleted_after_a_few_days(mem):
    a = Awards(mem, env={"BUDDY_SEATSAERO_KEY": "k"}, fetch=seats([]), cash=fare([]))
    asyncio.run(a.search("JFK", "CDG", "2027-03-14", cabin="economy", today=TODAY))
    mem.set("awards:calls:2026-01-01", "7")
    awards.prune(mem)
    assert mem.db.execute("SELECT COUNT(*) AS n FROM aw_cache").fetchone()["n"] == 3     # one answer, two fares
    mem.db.execute("UPDATE aw_cache SET at = '2026-01-01T00:00:00+00:00'")
    awards.prune(mem)
    assert mem.db.execute("SELECT COUNT(*) AS n FROM aw_cache").fetchone()["n"] == 0
    assert mem.get("awards:calls:2026-01-01") is None and a.used_today() == 1


def searched(mem, price=640.0, cabin="economy"):
    a = Awards(mem, env={"BUDDY_SEATSAERO_KEY": "k"}, fetch=seats([]), cash=fare([], price))
    return asyncio.run(a.search("JFK", "CDG", "2027-03-14", "2027-03-16", cabin, today=TODAY))


def test_the_pick_is_cash_when_the_miles_are_worth_more_than_this_flight_pays(mem):
    r = Rewards(mem)
    r.set_balance("Flying Blue", 90000, today=TODAY)
    r.set_value("Flying Blue", 3.0)                              # the owner values these above what this trip pays
    v = searched(mem)["verdict"]
    assert v["use"] == "cash" and v["text"].startswith("My pick: pay cash and keep the points.")
    assert "below the 3 cents Air France-KLM Flying Blue are valued at (your own figure)" in v["text"]


def test_the_pick_prefers_what_the_owner_can_pay_for_and_says_how(mem):
    r = Rewards(mem)
    r.set_balance("Flying Blue", 30000, today=TODAY)             # enough for economy on Flying Blue, not Virgin
    v = searched(mem)["verdict"]
    assert v["use"] == "miles" and v["option"]["program"] == "flyingblue" and v["option"]["miles"] == 22500
    assert "Pay with your Air France-KLM Flying Blue (30,000 held)" in v["text"]
    assert "1 cent a point, the placeholder" in v["text"]        # no published value known: said, not hidden
    r.forget("Flying Blue")
    r.set_balance("Chase points", 50000, today=TODAY)
    v = searched(mem)["verdict"]
    assert "moved to" in v["text"] and "check today's rate" in v["text"] and "can't be undone" in v["text"]


def test_without_enough_points_or_a_cash_fare_the_pick_says_so(mem):
    r = Rewards(mem)
    r.set_balance("Flying Blue", 5000, today=TODAY)
    v = searched(mem)["verdict"]
    assert v["use"] == "short" and "You don't hold enough" in v["text"] and "17,500 short" in v["text"]
    only = [{"Date": "2027-03-14", "Source": "virginatlantic", "YAvailable": True, "YMileageCost": 18000,
             "YTotalTaxes": 15000, "TaxesCurrency": "GBP"}]      # nothing with its taxes taken off: said plainly
    a = Awards(mem, env={"BUDDY_SEATSAERO_KEY": "k"}, fetch=seats([], only), cash=fare([]))
    v = asyncio.run(a.search("JFK", "LHR", "2027-03-14", cabin="economy", today=TODAY))["verdict"]
    assert "before the award's taxes (so the real figure is lower)" in v["text"]
    r.forget("Flying Blue")
    assert "no miles or card points that reach" in searched(mem)["verdict"]["text"]

    async def none(origin, destination, day, cabin):
        return None
    mem.db.execute("DELETE FROM aw_cache")
    a = Awards(mem, env={"BUDDY_SEATSAERO_KEY": "k"}, fetch=seats([]), cash=none)
    got = asyncio.run(a.search("JFK", "CDG", "2027-03-14", cabin="economy", today=TODAY))
    assert got["verdict"]["use"] == "unknown" and "couldn't get a cash fare" in text_of(got)
    assert awards.verdict([], r) == {"use": "none", "text": ""}


def test_the_cash_fare_is_asked_one_way_in_the_cabin_without_nearby_airports(mem, monkeypatch):
    from buddy import travel
    seen = []

    class Source:
        test_mode = False

        def __init__(self, offers, tupled=False):
            self.offers, self.tupled = offers, tupled

        def configured(self):
            return True

        def flights(self, q, profile):
            seen.append((dict(q), profile["cabin"], profile["nearby_airports"]))
            return (self.offers, {}) if self.tupled else self.offers

    class FakeTravel:
        def __init__(self, memory):
            self.duffel = Source([{"price": 900.0}, {"price": 1.0, "test": True}])
            self.google = Source([{"price": 815.5}, {"price": 0}], tupled=True)

        def profile(self):
            return {"cabin": "economy", "currency": "USD", "nearby_airports": True}
    monkeypatch.setattr(travel, "Travel", FakeTravel)
    got = asyncio.run(awards._travel_fare(mem, "JFK", "CDG", "2027-03-14", "business"))
    assert got == {"price": 815.5, "currency": "USD"}              # the test offer and the zero are left out
    assert all(s == ({"origin": "JFK", "destination": "CDG", "depart": "2027-03-14", "return": "", "adults": 1,
                      "currency": "USD"}, "business", False) for s in seen) and len(seen) == 2


def test_the_partner_list_only_names_programs_buddy_knows():
    for card, partners in awards.PARTNERS.items():
        assert card in rewards.BY_KEY and rewards.BY_KEY[card][1] == "card"
        assert all(p in rewards.BY_KEY and rewards.BY_KEY[p][1] == "airline" for p in partners)


def test_the_catalog_entry_sends_the_key_in_seats_aeros_own_header():
    from buddy import gateway
    entry = gateway.CATALOG["seatsaero"]
    assert entry["auth"] == {"type": "header", "header": "Partner-Authorization", "prefix": "",
                             "secret": "BUDDY_SEATSAERO_KEY"}
    assert entry["hosts"] == ["https://seats.aero"] and entry["privacy"] == "public"
