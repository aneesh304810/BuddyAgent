"""MyDay (myday.py): Buddy as personal assistant. Booking emails (forwarded ones from people the owner trusts, with
their PDF tickets) become trips with a day-by-day itinerary, dated to-dos and the advice (agent, guide, safety and
security, money, packing); everything due from every part of Buddy by day, week and month; a plan for the day;
email that needs the owner, grouped; the travel-day messages; and health kept private from every AI model."""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from buddy import library, myday
from buddy.connectors import ConnectorHub
from buddy.memory import Memory
from buddy.tools import local_now


@pytest.fixture
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "LIB_DIR", tmp_path / "library")
    monkeypatch.setattr(myday, "_trusted", lambda memory: {"me@example.com"} | set(
        json.loads(memory.get(myday.APPROVED) or "[]")))
    m = Memory(tmp_path / "buddy.db")
    ConnectorHub(m)
    return m


def mail(memory, n, sender, subject, body="", days_ago=0, files=False):
    when = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
    data = {"from": sender, **({"attachments": ["ticket.pdf"]} if files else {})}
    cur = memory.db.execute(
        "INSERT INTO records (source, external_id, kind, title, body, start_at, data, synced_at) VALUES "
        "('email', ?, 'email', ?, ?, ?, ?, ?)", (f"m{n}", subject, body, when, json.dumps(data), when))
    memory.db.commit()
    return cur.lastrowid


def d(offset):
    return (local_now().date() + timedelta(days=offset)).isoformat()


FWD = "---------- Forwarded message ---------\nFrom: {orig}\nDate: Nov 20\n\n"
HILTON = FWD.format(orig="Hilton Hotels & Resorts <noreply@hilton.com>") + \
    "Your Dec-11-2026 Confirmation #3132364630. Hilton Cairo Heliopolis. Check-in Dec 11, check-out Dec 12."
GYG = FWD.format(orig="GetYourGuide <do-not-reply@getyourguide.com>") + \
    "Booking GYGN6BWHZ56W confirmed. Giza Pyramids tour. Ticket instructions attached."
EGYPTAIR = FWD.format(orig="INTERNET BOOKING EGYPTAIR <noreply@egyptair.com>") + \
    "Your electronic document(s). Booking reference: MSXK7Q. Please find your e-ticket attached."


def bookings():
    """Claude's reading of each email, as the fake: keyed by words in the email."""
    async def extract(memory, content):
        if "Hilton" in content:
            assert "account ****4630" in content  # numbers masked before Claude sees them
            return {"is_booking": True, "items": [{"kind": "hotel", "title": "Hilton Cairo Heliopolis",
                                                   "confirmation": "account ****4630", "start_date": d(12),
                                                   "end_date": d(13), "start_time": "15:00", "city": "Cairo",
                                                   "country": "Egypt", "pay_at_place": 120, "currency": "USD"}]}
        if "GYGN6BWHZ56W" in content:
            return {"is_booking": True, "items": [{"kind": "tour", "title": "Giza Pyramids and Sphinx tour",
                                                   "confirmation": "GYGN6BWHZ56W", "start_date": d(4), "start_time": "08:00",
                                                   "city": "Giza", "country": "Egypt", "meeting_point": "Hotel lobby",
                                                   "free_cancellation_until": d(3), "travellers": ["Neha Sareen"]}]}
        if "MSXK7Q" in content:
            assert "Ticket: MS988 EWR CAI" in content  # the PDF ticket's text was read
            return {"is_booking": True, "items": [
                {"kind": "flight", "title": "MS988 EWR → CAI", "flight": "MS 988", "start_date": d(3),
                 "start_time": "18:30", "end_time": "11:00", "from_place": "EWR", "to_place": "CAI",
                 "confirmation": "MSXK7Q", "city": "Cairo", "country": "Egypt"},
                {"kind": "flight", "title": "MS850 NBO → CAI", "flight": "MS850", "start_date": d(12),
                 "start_time": "10:00", "end_time": "13:00", "from_place": "NBO", "to_place": "CAI",
                 "country": "Egypt"},
                {"kind": "flight", "title": "MS987 CAI → EWR", "flight": "MS987", "start_date": d(13),
                 "start_time": "09:00", "from_place": "CAI", "to_place": "EWR"}]}
        return {"is_booking": False, "items": []}
    return extract


async def ticket(memory, record_id):
    return "Ticket: MS988 EWR CAI"


def load(mem, sender="Neha Sareen <neha@example.com>"):
    mail(mem, 1, sender, "Fwd: Your Dec-11-2026 Confirmation #3132364630", HILTON)
    mail(mem, 2, sender, "Fwd: Booking GYGN6BWHZ56W confirmed | Ticket instructions", GYG, files=True)
    mail(mem, 3, sender, "Fwd: Your electronic document(s)", EGYPTAIR, files=True)
    mail(mem, 4, "Club ITC <news@itc.example>", "Avail a complimentary night stay", "Unsubscribe. % off. Shop now")
    return asyncio.run(myday.scan(mem, extract=bookings(), files=ticket))


def test_a_forward_from_someone_not_trusted_waits_for_the_owners_yes_then_everything_is_read(mem):
    assert load(mem) == []  # Neha isn't trusted yet: held, nothing read
    held = myday.held(mem)
    assert held[0]["forwarder"] == "neha@example.com" and len(held[0]["emails"]) == 3
    said = myday.approve(mem, "neha@example.com")
    assert "Reading 3 now" in said
    told = asyncio.run(myday.scan(mem, extract=bookings(), files=ticket))
    assert told and "Hilton Cairo Heliopolis" in told[0] and "MyDay → Trips" in told[0]
    rows = {r["title"]: dict(r) for r in mem.db.execute("SELECT * FROM trip_items")}
    assert rows["Hilton Cairo Heliopolis"]["confirmation"] == "3132364630"  # put back by code from the masked one
    assert rows["Giza Pyramids and Sphinx tour"]["confirmation"] == "GYGN6BWHZ56W"
    assert rows["MS988 EWR → CAI"]["key"] == f"MS988|{d(3)}"
    assert myday.held(mem) == []
    with pytest.raises(Exception):
        myday.approve(mem, "nobody@example.com")


def test_direct_booking_emails_and_trusted_forwards_are_read_and_marketing_is_not(mem):
    told = load(mem, "Me <me@example.com>")  # the owner forwarding their own bookings
    assert told and myday.held(mem) == []
    assert mem.db.execute("SELECT status FROM trip_reads WHERE record_id = 4").fetchone() is None  # never a candidate
    assert myday.refs("Confirmation #3132364630 and Booking reference: MSXK7Q, booking confirmed") == ["3132364630", "MSXK7Q"]


def test_the_trip_day_by_day_with_nights_to_dos_and_flights_from_plans_once(mem):
    load(mem, "Me <me@example.com>")
    from buddy.connect import Connect
    c = Connect(mem)
    c.save_plan({"kind": "flight", "flight": "MS988", "date": d(3), "title": "MS988 EWR -> CAI", "from": "EWR",
                 "to": "CAI"}, "an email from Neha Sareen")  # the same flight Buddy found before: shown once
    c.save_plan({"kind": "flight", "flight": "MS851", "date": d(6), "title": "MS851 CAI -> NBO", "from": "CAI",
                 "to": "NBO"}, "an email from Neha Sareen")
    t = myday.trips(mem)
    assert len(t) == 1
    trip = t[0]
    assert trip["start"] == d(3) and trip["end"] == d(13) and trip["days"] == 11
    assert trip["places"][:3] == ["Cairo", "Giza", "Nairobi"] and trip["title"] == "Cairo · Giza · Nairobi"
    assert sum(1 for x in trip["items"] if x["kind"] == "flight" and x["details"].get("flight") == "MS988") == 1
    days = myday.itinerary(trip)
    first = days[0]
    assert first["entries"][0]["what"].startswith("MS988 EWR → CAI at 18:30") and not first["no_stay"]  # overnight flight
    assert days[1]["no_stay"] and days[9]["night"] == "Hilton Cairo Heliopolis"
    assert any(e["what"].startswith("Check out") for e in days[10]["entries"])
    assert days[0]["city"] == "Cairo" and days[10]["city"] == "Cairo"  # never home (EWR)
    todo = {c["text"]: c for c in myday.checklist(mem, trip)}
    assert any(k.startswith("Online check-in for MS988") and v["by"] == d(2) for k, v in todo.items())
    assert any(k.startswith("Leave for the airport for MS988 by about 14:30") for k in todo)
    assert any(k.startswith("Last day to cancel Giza Pyramids") and v["by"] == d(3) for k, v in todo.items())
    assert any(k.startswith("Pay 120 USD at Hilton") for k in todo)
    assert any(k.startswith("Arrange the ride from Cairo airport") for k in todo)
    assert any("No travel insurance found" in k for k in todo)
    assert any(k.startswith(f"No place to stay is booked for 8 nights, {d(4)} to {d(11)}") for k in todo)  # one to-do
    key = next(c["key"] for c in todo.values() if c["text"].startswith("Pay 120"))
    myday.mark(mem, key)
    assert next(c for c in myday.checklist(mem, trip) if c["key"] == key)["done"]


def advice():
    calls = []

    async def ask(memory, prompt):
        calls.append(prompt)
        assert "3132364630" not in prompt and "Neha" not in prompt  # never references or names
        return {"weather": "Warm days, cool nights", "agent": [{"title": "Book a hotel for the nights before Cairo",
                                                                "why": "4 nights have no stay", "by": d(1),
                                                                "link": "https://www.hilton.com"}],
                "guide": [{"day": d(5), "city": "Cairo", "title": "Egyptian Museum", "why": "Tutankhamun", "kind": "see",
                           "link": "https://egymonuments.gov.eg"}, {"day": "", "city": "Cairo", "title": "Koshary Abou Tarek",
                                                                   "why": "the classic", "kind": "eat",
                                                                   "link": "javascript:alert(1)"}],
                "safety": {"advisory": "Level 3: Reconsider travel", "source": "https://travel.state.gov/egypt",
                           "emergency": [{"what": "Tourist police", "number": "126"}],
                           "embassy": {"name": "US Embassy Cairo", "phone": "+20 2 2797 3300", "address": "Garden City",
                                       "link": "https://eg.usembassy.gov"},
                           "scams": ["Fake guides at the pyramids"], "avoid": ["North Sinai"], "tips": ["Use Uber at night"],
                           "health": ["Drink bottled water"]},
                "money": ["Egyptian pound; carry small notes for tips"],
                "packing": [{"item": "Scarf", "why": "mosques"}, {"item": "Sunscreen", "why": "desert sun"}],
                "sources": ["https://travel.state.gov/egypt", "http://insecure.example"]}
    return ask, calls


def test_the_advice_agent_guide_safety_money_packing_made_once_and_again_when_bookings_change(mem):
    load(mem, "Me <me@example.com>")
    key = myday.trips(mem)[0]["key"]
    ask, calls = advice()
    got = asyncio.run(myday.advise(mem, key, ask=ask))
    assert got["safety"]["emergency"][0]["number"] == "126" and got["safety"]["embassy"]["link"] == "https://eg.usembassy.gov"
    assert got["guide"][1]["link"] == "" and got["sources"] == ["https://travel.state.gov/egypt"]  # only https links
    asyncio.run(myday.advise(mem, key, ask=ask))
    assert len(calls) == 1  # unchanged: kept
    plan = myday.trip_plan(mem, key)
    assert plan["advice"]["packing"][0]["key"].startswith(key + ":pack:") and not plan["advice"]["packing"][0]["done"]
    assert plan["bookings"] and plan["itinerary"]
    mail(mem, 9, "Me <me@example.com>", "Fwd: Booking GYG123456 confirmed", FWD.format(orig="GetYourGuide <x@getyourguide.com>")
         + "Booking GYG1234567 confirmed. Nile dinner cruise.")

    async def more(memory, content):
        return {"is_booking": True, "items": [{"kind": "tour", "title": "Nile dinner cruise", "start_date": d(5),
                                               "start_time": "19:00", "city": "Cairo", "confirmation": "GYG1234567"}]}
    asyncio.run(myday.scan(mem, extract=more))
    asyncio.run(myday.advise(mem, key, ask=ask))
    assert len(calls) == 2  # the bookings changed: made again


def test_everything_due_by_day_week_and_month_with_advice(mem):
    from buddy import finance, lifemail
    from buddy.money import Money
    load(mem, "Me <me@example.com>")
    mem.add_reminder("Call the plumber", datetime.now(timezone.utc) + timedelta(minutes=5))
    Money(mem).add_bill("Verizon", 80.0, "USD", d(-3), "", "email:v1")
    fin = finance.Finance(mem)
    fin.card(name="Gold Card", issuer="American Express", last4="1004", statement_date=d(-20), due_date=d(2),
             due_day=int(d(2)[8:]), statement_balance=812.4, source="told")
    lifemail._ready(mem)
    now = datetime.now(timezone.utc).isoformat()
    mem.db.execute("INSERT INTO mail_life (category, kind, title, day, time, created_at, expires) VALUES "
                   "('health', 'appointment', 'Dentist cleaning', ?, '10:00', ?, '')", (d(1), now))
    mem.db.execute("INSERT INTO mail_life (category, kind, title, day, created_at, expires) VALUES "
                   "('insurance', 'document', 'Dental insurance benefits', ?, ?, ?)", (d(-200), now, d(20)))
    mem.db.commit()
    today = myday.agenda(mem, local_now().date(), local_now().date())
    items = today["days"][0]["items"]
    verizon = next(i for i in items if i["title"] == "Verizon bill")
    Money(mem).add_bill("American Express", 812.4, "USD", d(-2), "1004", "email:amex")
    fin.card(name="American Express", issuer="American Express", last4="", statement_date=d(-30), due_date=d(28),
             statement_balance=812.4, source="told")  # the card's next payment rolled on: the overdue bill still shows
    assert any(i["title"] == "American Express bill" and i["advice"].startswith("Overdue")
               for i in myday.agenda(mem, local_now().date(), local_now().date())["days"][0]["items"])
    assert "was due" in verizon["detail"] and verizon["advice"].startswith("Overdue")  # overdue shows on today
    tomorrow = myday.agenda(mem, local_now().date() + timedelta(days=1), local_now().date() + timedelta(days=1))
    dentist = next(i for i in tomorrow["days"][0]["items"] if i["title"] == "Dentist cleaning")
    assert dentist["time"] == "10:00" and "insurance card" in dentist["advice"] and dentist["area"] == "health"
    w = myday.week(mem)
    assert any(i["title"] == "Gold Card payment" for dd in w["days"] for i in dd["items"]) and w["load"]
    m = myday.month(mem, d(20)[:7])
    assert any(i["title"] == "Dental insurance benefits ends" for dd in m["days"] for i in dd["items"])
    trip_days = [i for dd in myday.agenda(mem, local_now().date(), local_now().date() + timedelta(days=14))["days"]
                 for i in dd["items"] if i["area"] == "travel"]
    assert any(i["kind"] == "trip" and "MS988" in i["title"] for i in trip_days)
    assert any(i["kind"] == "todo" for i in trip_days)
    prompt = myday.plan_prompt(mem, "tomorrow")
    assert "A private appointment" in prompt and "Dentist" not in prompt  # health stays private from every model


def test_the_assistant_hands_over_the_day(mem):
    from buddy.money import Money
    Money(mem).add_bill("Verizon", 80.0, "USD", d(-3), "", "email:v1")
    load(mem)  # Neha's forwards held: they need the owner
    v = myday.today_view(mem, local_now().replace(hour=8, minute=0))
    assert v["hello"] == "Good morning" and v["priorities"][0]["title"] == "Verizon bill"
    assert any("overdue" in n for n in v["nudges"])
    assert any("forwarded 3 bookings" in n for n in v["needs_you"])
    assert any(p["title"] if False else p["what"] == "Verizon bill" and not p["fixed"] for p in v["plan"])


def test_email_that_needs_the_owner_grouped_and_pinned_people(mem):
    from buddy import lifemail
    a = mail(mem, 20, "Suvro Das <suvro@gmail.com>", "Dinner on Saturday?", "Are you free?")
    b = mail(mem, 21, "Chase <alerts@chase.com>", "Payment overdue", "Your payment is overdue")
    c = mail(mem, 22, "Neha Sareen <neha@example.com>", "Kids' passports", "Did you renew them?")
    mail(mem, 23, "Shop <deals@shop.example>", "50% off", "Shop now")
    e = mail(mem, 24, "1800WHK Updates <updates@1800whk.example>", "Water shut off Tuesday", "Building notice")
    mem.db.executescript("CREATE TABLE IF NOT EXISTS mail_triage (record_id INTEGER PRIMARY KEY, account TEXT NOT NULL, "
                         "sender TEXT NOT NULL, subject TEXT NOT NULL, priority TEXT NOT NULL, reason TEXT NOT NULL, "
                         "done TEXT NOT NULL DEFAULT '', received_at TEXT, sorted_at TEXT NOT NULL)")
    now = datetime.now(timezone.utc).isoformat()
    mem.db.execute("INSERT INTO mail_triage VALUES (?, 'a', 'Chase', 'Payment overdue', 'urgent', 'a payment is overdue', "
                   "'', ?, ?)", (b, now, now))
    lifemail._ready(mem)
    mem.db.execute("INSERT INTO mail_life (category, kind, title, day, record_id, asks, created_at) VALUES "
                   "('family', 'update', 'Kids passports', ?, ?, 'renew the kids passports', ?)", (d(0), c, now))
    mem.db.execute("INSERT INTO mail_circle (key, name, kind, relation, status, senders, updated_at) VALUES "
                   "('neha sareen', 'Neha Sareen', 'person', 'wife', 'confirmed', '[\"neha@example.com\"]', ?)", (now,))
    mem.db.commit()
    assert "always show" in myday.set_people(mem, "Suvro")
    myday.set_people(mem, "1800WHK Updates")
    got = myday.attention(mem)
    groups = {g["group"]: g["emails"] for g in got["groups"]}
    assert groups["Family"][0]["from"] == "Neha Sareen" and groups["Family"][0]["reply"]  # asks: reply first
    assert any(m["from"] == "Suvro Das" for m in groups["Family"])
    assert groups["Finance"][0]["urgent"] and groups["Finance"][0]["record_id"] == b
    assert any(m["record_id"] == e for g in got["groups"] for m in g["emails"])
    assert not any(m["subject"] == "50% off" for g in got["groups"] for m in g["emails"])
    myday.mark(mem, f"mail:{a}")
    assert not any(m["record_id"] == a for g in myday.attention(mem)["groups"] for m in g["emails"])
    v = myday.today_view(mem)
    assert any(n.startswith("Family: Neha Sareen") and "reply" in n for n in v["needs_you"])


def test_travel_day_messages_the_evening_before_each_morning_and_before_each_booking(mem):
    load(mem, "Me <me@example.com>")
    key = myday.trips(mem)[0]["key"]
    ask, _ = advice()
    asyncio.run(myday.advise(mem, key, ask=ask))
    tz = local_now().tzinfo
    eve = datetime.combine(local_now().date() + timedelta(days=2), datetime.min.time()).replace(hour=19, tzinfo=tz)
    said = myday.trip_briefs(mem, eve)
    assert len(said) == 1 and said[0].startswith("✈️ Tomorrow your") and "packing list" in said[0] and "Level 3" in said[0]
    assert myday.trip_briefs(mem, eve) == []  # once
    morning = datetime.combine(local_now().date() + timedelta(days=5), datetime.min.time()).replace(hour=7, tzinfo=tz)
    said = myday.trip_briefs(mem, morning)
    assert said[0].startswith("🧭 Day 3 of 11") and "Egyptian Museum" in said[0] and "Tourist police 126" in said[0]
    tour_day = datetime.combine(local_now().date() + timedelta(days=4), datetime.min.time()).replace(hour=6, minute=30, tzinfo=tz)
    said = myday.trip_briefs(mem, tour_day)
    assert any(s.startswith("⏰ At 08:00: Giza Pyramids") and "Hotel lobby" in s for s in said)
    assert not any(s.startswith("⏰") for s in myday.trip_briefs(mem, tour_day))


def test_the_tool_keeps_health_private(mem):
    from buddy import lifemail
    lifemail._ready(mem)
    now = datetime.now(timezone.utc).isoformat()
    mem.db.execute("INSERT INTO mail_life (category, kind, title, day, time, created_at) VALUES "
                   "('health', 'appointment', 'Cardiology follow-up', ?, '09:30', ?)", (d(0), now))
    mem.db.commit()
    out = json.loads(asyncio.run(myday.run_tool(mem, {"action": "today"})))
    assert "Cardiology" not in json.dumps(out) and any(i["title"] == "A private appointment" for i in out["items"])
    assert out["priorities"][0]["title"] == "A private appointment"
    assert "Suvro" in asyncio.run(myday.run_tool(mem, {"action": "pin", "who": "Suvro"}))
    assert json.loads(asyncio.run(myday.run_tool(mem, {"action": "trips"})))["trips"] == []


def test_buddy_intelligence_research_refresh_and_card_interest(mem, monkeypatch):
    from buddy import debt, finance, researchlib
    from buddy.money import Money
    monkeypatch.setattr(researchlib, "evidence_for", lambda memory, topic, k=3, collections=(): [
        {"key": f"k-{topic}", "title": f"A meta-analysis on {topic}", "year": "2024", "kind": "meta-analysis",
         "url": "https://doi.org/10.1/x"}] if topic == "jet lag" else [])
    load(mem, "Me <me@example.com>")
    key = myday.trips(mem)[0]["key"]
    ask, calls = advice()
    got = asyncio.run(myday.advise(mem, key, ask=ask))
    assert got["research"][0]["title"] == "A meta-analysis on jet lag" and "research library" in calls[0]
    t = myday.trips(mem)[0]
    today = local_now().date()
    old = lambda n: (datetime.now(timezone.utc) - timedelta(days=n)).isoformat()  # noqa: E731
    assert not myday._stale(t, old(2), today) and myday._stale(t, old(4), today)  # 3 days out: every 3 days
    far = {**t, "start": d(30), "status": "coming"}
    assert not myday._stale(far, old(5), today) and myday._stale(far, old(8), today)  # weekly ahead of it
    fin = finance.Finance(mem)
    fin.card(name="Freedom", issuer="Chase", last4="4242", statement_date=d(-6), due_date=d(4), statement_balance=2000,
             credit_limit=8000, apr=27.99, source="told")
    Money(mem).add_transaction(45.0, "USD", "INTEREST CHARGE", "other", d(-5), "4242", "t:int")
    item = next(i for dd in myday.agenda(mem, local_now().date(), local_now().date() + timedelta(days=6))["days"]
                for i in dd["items"] if i["title"] == "Freedom payment")
    assert "27.99%" in item["advice"] and "saves about $" in item["advice"]


def test_the_owners_real_trips_home_closes_a_trip_and_payments_seen_are_not_things_to_do(mem):
    """The owner's screenshots: a flight home from Kochi via Abu Dhabi, then the Egypt trip, merged into one 36-day
    "Optum · Abu Dhabi · New York" trip because Kochi was taken for home; and payment confirmations shown as
    "needs you" while the card bill still showed overdue."""
    from buddy.connect import Connect
    from buddy.maps import Maps
    from buddy.money import Money
    c = Connect(mem)
    c.save_plan({"kind": "flight", "flight": "QP586", "date": d(-22), "time": "03:50", "title": "QP586",
                 "from": "Kochi (COK)", "to": "Abu Dhabi (AUH)", "confirmation": "8OEFY8"}, "an email")
    c.save_plan({"kind": "flight", "flight": "EY3", "date": d(-22), "time": "09:25", "title": "EY3",
                 "from": "Abu Dhabi (AUH)", "to": "New York (JFK)", "confirmation": "8OEFY8"}, "an email")
    c.save_plan({"kind": "reservation", "date": d(1), "time": "10:00", "title": "Optum", "place": "Optum"}, "an email")
    load(mem, "Me <me@example.com>")  # the Egypt trip: EWR -> CAI, Giza, Hilton Cairo, NBO -> CAI, CAI -> EWR
    assert myday.home_place(mem)["metro"] == "new york"
    assert [t["start"] for t in myday.trips(mem)] == [d(3)]  # today: the flight home is 3 weeks back
    got = myday.trips(mem, local_now().date() - timedelta(days=20))  # as MyDay saw it 2 days after it
    assert len(got) == 2
    home, egypt = got
    assert home["title"] == "Kochi → New York" and home["start"] == home["end"] == d(-22) and home["status"] == "past"
    assert egypt["start"] == d(3) and egypt["end"] == d(13) and egypt["title"].startswith("Cairo · Giza")
    assert not any(x["title"] == "Optum" for t in got for x in t["items"])  # not travel, and private
    todo = [c["text"] for c in myday.checklist(mem, home)]
    assert not any("Abu Dhabi airport" in x for x in todo)  # a change of planes
    assert myday.itinerary(home)[0]["city"] == "" and not myday.itinerary(home)[0]["no_stay"]
    optum = next(i for x in myday.agenda(mem, local_now().date(), local_now().date() + timedelta(days=1))["days"]
                 for i in x["items"] if i["title"] == "Optum")
    assert optum["kind"] == "appointment" and optum["area"] == "health"
    assert myday._private(optum)["title"] == "A private appointment"

    # payment confirmations aren't "needs you"; the bill they pay isn't overdue
    Money(mem).add_bill("American Express", 640.0, "USD", d(-2), "", "email:amex")
    Money(mem).add_bill("Verizon", 80.0, "USD", d(-3), "", "email:v1")
    a = mail(mem, 30, "American Express <AmericanExpress@welcome.americanexpress.com>", "We've received your payment",
             days_ago=1)
    b = mail(mem, 31, "Chase <no.reply.alerts@chase.com>", "Your bill payment of $1,000.00 was made to Con Edison")
    e = mail(mem, 32, "Chase <no.reply.alerts@chase.com>", "Your credit card payment is scheduled")
    f = mail(mem, 33, "Chase <no.reply.alerts@chase.com>", "Your payment was returned")
    mem.db.executescript("CREATE TABLE IF NOT EXISTS mail_triage (record_id INTEGER PRIMARY KEY, account TEXT NOT NULL, "
                         "sender TEXT NOT NULL, subject TEXT NOT NULL, priority TEXT NOT NULL, reason TEXT NOT NULL, "
                         "done TEXT NOT NULL DEFAULT '', received_at TEXT, sorted_at TEXT NOT NULL)")
    now = datetime.now(timezone.utc).isoformat()
    for r in (a, b, e, f):
        mem.db.execute("INSERT INTO mail_triage VALUES (?, 'a', 'x', 'x', 'urgent', 'a payment', '', ?, ?)", (r, now, now))
    mem.db.commit()
    shown = {m["record_id"] for g in myday.attention(mem)["groups"] for m in g["emails"]}
    assert shown == {f}  # a returned payment needs the owner; the confirmations don't
    v = myday.today_view(mem, local_now().replace(hour=8, minute=0))
    assert v["trip_today"] is None
    assert not any("received your payment" in n or "was made" in n or "is scheduled" in n for n in v["needs_you"])
    assert [p["title"] for p in v["priorities"]][0] == "Verizon bill"
    assert "American Express bill" not in [p["title"] for p in v["priorities"]]
    amex = next(i for i in v["items"] if i["title"] == "American Express bill")
    assert amex["done"] and amex["advice"].startswith("Paid: your payment was confirmed by email")

    # home from the map, or from what the owner said
    mem.db.execute("INSERT INTO map_places (name, lat, lng, radius_km, learned, updated_at) VALUES "
                   "('home', 40.73, -74.06, 0.3, 1, ?)", (now,))  # Jersey City
    mem.db.commit()
    assert myday.home_place(mem) == {"metro": "new york", "name": "New York", "how": "your home on the map"}
    assert "home is Kochi" in myday.set_home(mem, "COK")
    assert myday.home_place(mem)["metro"] == "kochi"
    assert myday.metro("Newark (EWR)") == myday.metro("JFK") == myday.metro("Newark") == "new york"
    assert myday.place_name("Abu Dhabi (AUH)") == "Abu Dhabi" and myday.place_name("CAI") == "Cairo"
