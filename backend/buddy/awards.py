"""Award flights: seats bookable with miles, beside the cash fare, so the owner sees what a mile is worth on a trip.

  where the seats come from   Seats.aero's cached search (GET /partnerapi/search), on the owner's own Pro key
                              (BUDDY_SEATSAERO_KEY). That key is for personal, non-commercial use: Buddy asks only
                              when the owner asks, reuses each answer CACHE_HOURS, and stops at PER_DAY calls a day
                              (the plan allows 1,000). Seats.aero is told the two airports and the dates, nothing
                              else. Cached means "seen recently", not "bookable right now": every answer says so.
                              Kept answers and fares (aw_cache) are deleted after KEEP_DAYS.
  what an answer holds        per day and program: miles, taxes, seats left, direct or not, for the cabin asked.
  beside the cash fare        the cheapest one-way cash fare for one adult in that cabin on the best one or two
                              days (travel.py's own sources, asked directly so the route's price history isn't
                              mixed with other cabins; kept CASH_HOURS).
                              cents a mile = (cash fare - award taxes) / miles, worked out here.
  the pick                    one recommendation per search, worked out here (verdict): the option that gets
                              the most for a mile among those the owner can pay for, judged against what the
                              paying points are valued at (rewards.py; 1 cent when only a placeholder is known):
                              at or above it, use miles; below it, pay cash and keep them.
  which of the owner's points could pay
                              miles they hold in that program (rewards.py), and card points whose program
                              partners with it. PARTNERS is a short built-in list of long-standing partnerships
                              as of mid-2026 with NO rates: partners and rates change, so every line says to
                              check the issuer's app, and that a transfer can't be undone.

Buddy never transfers points and never books: the owner does both, at the program's own site.
"""

import asyncio
import json
import logging
import os
import urllib.parse
from datetime import date, datetime, timedelta, timezone

from . import gateway
from .memory import Memory
from .rewards import BY_KEY, PLACEHOLDER, Rewards, said_cents
from .tools import ToolError, local_now

log = logging.getLogger(__name__)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS aw_cache (key TEXT PRIMARY KEY, at TEXT NOT NULL, data TEXT NOT NULL);
"""
SERVICE = "seatsaero"
KEEP_DAYS = 3            # kept answers and fares are deleted after this (prune, run by the background loop)
CACHE_HOURS = 6          # an award answer is reused this long
CASH_HOURS = 12          # a cash fare beside it
PER_DAY = 50             # Buddy's own cap on Seats.aero calls a day (BUDDY_SEATSAERO_PER_DAY)
WINDOW_DAYS = 30         # the widest stretch of days one search may cover
CASH_DAYS = 2            # how many of the best days get a cash fare looked up
SHOWN = 10
CABINS = {"economy": "Y", "premium": "W", "business": "J", "first": "F"}
CABIN_SAID = {"economy": "economy", "coach": "economy", "y": "economy", "premium": "premium",
              "premium economy": "premium", "premium_economy": "premium", "w": "premium", "business": "business",
              "j": "business", "first": "first", "f": "first"}
TRAVEL_CABIN = {"economy": "economy", "premium": "premium_economy", "business": "business", "first": "first"}
# Seats.aero's name for a program -> the name people know. Programs in rewards.py share their key with it.
SOURCE_NAMES = {"aeromexico": "Aeromexico Rewards", "velocity": "Virgin Australia Velocity", "smiles": "GOL Smiles",
                "azul": "Azul Fidelidade", "connectmiles": "Copa ConnectMiles", "eurobonus": "SAS EuroBonus",
                "lufthansa": "Lufthansa Miles & More", "finnair": "Finnair Plus", "ethiopian": "Ethiopian ShebaMiles",
                "saudia": "Saudia AlFursan"}
# Card points -> airline programs they have long partnered with (as of PARTNERS_AS_OF, no rates on purpose).
PARTNERS_AS_OF = "mid-2026"
PARTNERS = {
    "amex_mr": ("delta", "aeroplan", "flyingblue", "virginatlantic", "british", "emirates", "etihad", "singapore",
                "qantas", "jetblue", "qatar"),
    "chase_ur": ("united", "southwest", "jetblue", "aeroplan", "flyingblue", "british", "virginatlantic", "singapore"),
    "capital_one": ("aeroplan", "flyingblue", "british", "emirates", "etihad", "singapore", "turkish",
                    "virginatlantic", "qantas"),
    "citi_ty": ("flyingblue", "virginatlantic", "singapore", "emirates", "etihad", "qatar", "turkish", "jetblue"),
    "bilt": ("alaska", "united", "aeroplan", "flyingblue", "virginatlantic", "british", "emirates", "turkish"),
    "wells_fargo": ("flyingblue", "british"),
}
NOT_SET_UP = ("Award search isn't set up. It uses your own Seats.aero Pro subscription: subscribe at seats.aero, copy "
              "the API key from its settings page, then on the server run: sudo bash /opt/buddy/deploy/set.sh "
              "BUDDY_SEATSAERO_KEY")


def _num(value) -> float | None:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _iata(code: str) -> str:
    code = str(code or "").strip().upper()
    if len(code) != 3 or not code.isalpha():
        raise ToolError(f"'{code}' isn't an airport code: use three letters, like JFK or CDG.")
    return code


def cabin_of(said: str, usual: str = "economy") -> str:
    said = str(said or "").strip().lower()
    if not said:
        return {"premium_economy": "premium"}.get(usual, usual if usual in CABINS else "economy")
    if said not in CABIN_SAID:
        raise ToolError("Which cabin? economy, premium, business or first.")
    return CABIN_SAID[said]


def program_name(source: str) -> str:
    if source in BY_KEY:
        return BY_KEY[source][0]
    return SOURCE_NAMES.get(source) or source.replace("_", " ").title()


def options(rows, cabin: str) -> list[dict]:
    """Seats.aero's rows as award options for one cabin: the cheapest per day and program, fewest miles first.
    Read defensively: a row without miles for this cabin, or marked not available, is left out."""
    c = CABINS[cabin]
    best: dict[tuple, dict] = {}
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        miles = _num(r.get(f"{c}MileageCost"))
        if not miles or miles <= 0 or r.get(f"{c}Available") is False:
            continue
        route = r.get("Route") if isinstance(r.get("Route"), dict) else {}
        source = str(r.get("Source") or route.get("Source") or "").strip().lower()
        day = str(r.get("Date") or r.get("ParsedDate") or "")[:10]
        try:
            date.fromisoformat(day)
        except ValueError:
            continue
        if not source:
            continue
        taxes = _num(r.get(f"{c}TotalTaxes"))
        seats = _num(r.get(f"{c}RemainingSeats"))
        o = {"date": day, "program": source, "program_name": program_name(source), "miles": int(miles),
             "taxes": round(taxes / 100, 2) if taxes is not None else None,   # Seats.aero gives taxes in cents
             "taxes_currency": str(r.get("TaxesCurrency") or "").upper(),
             "seats": int(seats) if seats else None, "direct": bool(r.get(f"{c}Direct")),
             "airlines": str(r.get(f"{c}Airlines") or "")[:40],
             "from": str(route.get("OriginAirport") or "")[:3], "to": str(route.get("DestinationAirport") or "")[:3]}
        key = (day, source)
        if key not in best or (o["miles"], o["taxes"] or 0) < (best[key]["miles"], best[key]["taxes"] or 0):
            best[key] = o
    ranked = sorted(best.values(), key=lambda o: (o["miles"], o["taxes"] or 0, o["date"]))
    out, per = [], {}
    for o in ranked:                     # at most three days per program, so one program can't fill the list
        if per.get(o["program"], 0) < 3:
            per[o["program"]] = per.get(o["program"], 0) + 1
            out.append(o)
    return out[:SHOWN]


def prune(memory: Memory) -> None:
    """Kept award answers and cash fares past KEEP_DAYS, and the daily call counts of past weeks, are deleted."""
    memory.db.executescript(SCHEMA_SQL)
    now = datetime.now(timezone.utc)
    memory.db.execute("DELETE FROM aw_cache WHERE at < ?", ((now - timedelta(days=KEEP_DAYS)).isoformat(),))
    memory.db.execute("DELETE FROM kv WHERE key LIKE 'awards:calls:%' AND key < ?",
                      (f"awards:calls:{(now - timedelta(days=7)).date().isoformat()}",))
    memory.db.commit()


def readable(rows) -> bool:
    """Whether Seats.aero's rows carry the miles fields this module reads (an empty answer is readable)."""
    rows = [r for r in rows or [] if isinstance(r, dict)]
    return not rows or any(f"{c}MileageCost" in r for r in rows for c in CABINS.values())


def health(memory, env=None, fetch=None) -> None:
    """The key test (keys.sh): one real search, a month out on a busy route. It fails on a refused key, and also
    when the answer isn't in the shape Buddy reads, so a changed format is caught here and not as 'no seats'."""
    day = (date.today() + timedelta(days=30)).isoformat()
    path = "/partnerapi/search?" + urllib.parse.urlencode({
        "origin_airport": "JFK", "destination_airport": "LHR", "start_date": day, "end_date": day})
    got = gateway.call(memory, SERVICE, path, fetch=fetch, env=env, purpose="health")
    rows = got.get("data") if isinstance(got, dict) else got
    if not isinstance(rows, list):
        raise gateway.ConnectError(SERVICE, "Seats.aero took the key but didn't answer with a list of seats.", 200)
    if not readable(rows):
        raise gateway.ConnectError(SERVICE, "Seats.aero took the key, but its answer isn't in the format Buddy "
                                            "reads (it may have changed): award search needs an update.", 200)


def who_can_pay(option: dict, held: list[dict]) -> list[dict]:
    """Which of the owner's balances could pay for an award: miles in the program itself, then card points
    whose program partners with it (rate unknown here, so 'enough' is said for 1:1 only)."""
    out = []
    for b in held:
        if b["balance"] <= 0:
            continue
        if b["program"] == option["program"]:
            out.insert(0, {"how": "direct", "program": b["program"], "name": b["name"], "have": b["balance"],
                           "enough": b["balance"] >= option["miles"]})
        elif option["program"] in PARTNERS.get(b["program"], ()):
            out.append({"how": "transfer", "program": b["program"], "name": b["name"], "have": b["balance"],
                        "enough": b["balance"] >= option["miles"]})
    return out


def verdict(found: list[dict], rewards: Rewards) -> dict:
    """The one recommendation for a search: use (miles | cash | short | unknown | none), the option, and why."""
    if not found:
        return {"use": "none", "text": ""}
    priced = [o for o in found if o.get("cents") is not None]
    if not priced:
        return {"use": "unknown", "text": "I couldn't get a cash fare to compare, so I can't say whether miles are a "
                                          "good deal here. The fewest miles are listed first."}
    payable = [o for o in priced if any(p["enough"] for p in o["pay"])]
    # A figure with the award's taxes left in (another currency, or unknown) flatters the award, so one with the
    # taxes taken off is always preferred; then what the owner can pay for; then the most for a mile.
    best = max(priced, key=lambda o: (bool(o.get("cents_exact")), o in payable, o["cents"], -o["miles"]))
    payable = payable if best in payable else []
    what = (f"{_nice(best['date'])} with {best['program_name']}: {best['miles']:,} miles"
            + ("" if best["taxes"] is None else f" + {best['taxes']:,.2f} {best['taxes_currency'] or 'USD'} taxes")
            + f" instead of a {best['cash']:,.0f} {best['cash_currency']} fare, about {said_cents(best['cents'])} a mile"
            + (f" {best['cents_note']} (so the real figure is lower)" if best["cents_note"] else ""))
    if not payable:
        held = [p for o in priced for p in o["pay"]]
        need = min((o["miles"] - p["have"] for o in priced for p in o["pay"]), default=None)
        short = (f" The closest you are is {need:,.0f} short." if held and need and need > 0 else
                 " You hold no miles or card points that reach these programs.")
        return {"use": "short", "option": best, "text": f"Best value: {what}. You don't hold enough for it.{short} "
                                                        "Paying cash is the way for now."}
    payer = next(p for p in best["pay"] if p["enough"])
    floor, basis = rewards.cents(payer["program"], payer["name"])
    known = basis != PLACEHOLDER
    worth = (f"the {said_cents(floor)} {payer['name']} are valued at ({basis})" if known else
             "1 cent a point, the placeholder I use when no published value is known")
    paying = (f"your {payer['name']} ({payer['have']:,.0f} held)" if payer["how"] == "direct" else
              f"your {payer['name']} moved to {best['program_name']} ({payer['have']:,.0f} held; check today's rate "
              "in the issuer's app first, a transfer can't be undone)")
    if best["cents"] >= floor:
        return {"use": "miles", "option": best, "pay_with": payer,
                "text": f"My pick: use miles. {what}. That beats {worth}. Pay with {paying}."}
    return {"use": "cash", "option": best, "pay_with": payer,
            "text": f"My pick: pay cash and keep the points. The best award is {what}, which is below {worth}."}


class Awards:
    def __init__(self, memory: Memory, env=None, fetch=None, cash=None):
        self.memory, self.env, self.fetch = memory, os.environ if env is None else env, fetch
        self._cash = cash                # async (origin, destination, day, cabin) -> {"price", "currency"} | None
        memory.db.executescript(SCHEMA_SQL)

    def ready(self) -> bool:
        return gateway.configured(SERVICE, self.env)

    # --- small cache and the daily cap ----------------------------------------------------------------
    def _kept(self, key: str, hours: float):
        row = self.memory.db.execute("SELECT at, data FROM aw_cache WHERE key = ?", (key,)).fetchone()
        if not row or datetime.fromisoformat(row["at"]) < datetime.now(timezone.utc) - timedelta(hours=hours):
            return None
        try:
            return {"at": row["at"], "data": json.loads(row["data"])}
        except ValueError:
            return None

    def _keep(self, key: str, data) -> None:
        db = self.memory.db
        db.execute("INSERT OR REPLACE INTO aw_cache (key, at, data) VALUES (?, ?, ?)",
                   (key, datetime.now(timezone.utc).isoformat(), json.dumps(data)))
        db.commit()

    def per_day(self) -> int:
        try:
            return max(1, min(int(self.env.get("BUDDY_SEATSAERO_PER_DAY") or PER_DAY), 900))
        except ValueError:
            return PER_DAY

    def used_today(self) -> int:
        return int(self.memory.get(f"awards:calls:{local_now().date().isoformat()}") or 0)

    def _count(self) -> None:
        self.memory.set(f"awards:calls:{local_now().date().isoformat()}", str(self.used_today() + 1))

    # --- the two look-ups -------------------------------------------------------------------------------
    def availability(self, origin: str, destination: str, start: str, end: str) -> dict:
        key = f"seats:{origin}-{destination}:{start}:{end}"
        kept = self._kept(key, CACHE_HOURS)
        if kept:
            return {"rows": kept["data"], "checked_at": kept["at"], "cached": True}
        if not self.ready():
            raise ToolError(NOT_SET_UP)
        if self.used_today() >= self.per_day():
            raise ToolError(f"I've made today's {self.per_day()} award searches (a cap I keep so your Seats.aero key "
                            "stays within personal use). The same search works again tomorrow.")
        path = "/partnerapi/search?" + urllib.parse.urlencode({
            "origin_airport": origin, "destination_airport": destination, "start_date": start, "end_date": end})
        self._count()
        got = gateway.call(self.memory, SERVICE, path, fetch=self.fetch, env=self.env, purpose="award search")
        rows = got.get("data") if isinstance(got, dict) else got
        rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        if not readable(rows):  # never "no seats" when the truth is "I couldn't read the answer"
            raise ToolError("Seats.aero answered in a format I don't read (it may have changed), so I can't say "
                            "whether there are award seats. Run keys.sh on the server to confirm, and tell Claude.")
        self._keep(key, rows)
        return {"rows": rows, "checked_at": datetime.now(timezone.utc).isoformat(), "cached": False}

    async def cash_fare(self, origin: str, destination: str, day: str, cabin: str) -> dict | None:
        """The cheapest one-way cash fare for one adult in this cabin on this day, from travel.py's own sources."""
        key = f"cash:{origin}-{destination}:{day}:{cabin}"
        kept = self._kept(key, CASH_HOURS)
        if kept:
            return kept["data"] or None
        try:
            if self._cash:
                got = await self._cash(origin, destination, day, cabin)
            else:
                got = await _travel_fare(self.memory, origin, destination, day, cabin)
        except Exception:  # noqa: BLE001 - the award answer stands without the cash fare
            log.exception("cash fare for an award search failed")
            return None
        self._keep(key, got or {})
        return got or None

    # --- one search ---------------------------------------------------------------------------------------
    async def search(self, origin: str, destination: str, depart: str, depart_to: str = "", cabin: str = "",
                     today: date | None = None) -> dict:
        from .travel import Travel  # noqa: PLC0415
        today = today or local_now().date()
        origin, destination = _iata(origin), _iata(destination)
        try:
            start = date.fromisoformat(str(depart)[:10])
        except ValueError:
            raise ToolError("When? Give the first day as a date, e.g. 2027-03-14.") from None
        try:
            end = date.fromisoformat(str(depart_to)[:10]) if depart_to else start
        except ValueError:
            raise ToolError("I couldn't read the last day: give it as a date, e.g. 2027-03-21.") from None
        if start < today:
            raise ToolError("That day has passed.")
        if end < start:
            end = start
        if (end - start).days > WINDOW_DAYS:
            end = start + timedelta(days=WINDOW_DAYS)
        usual = Travel(self.memory).profile().get("cabin") or "economy"
        cabin = cabin_of(cabin, usual)
        got = await asyncio.to_thread(self.availability, origin, destination, start.isoformat(), end.isoformat())
        found = options(got["rows"], cabin)
        rewards = Rewards(self.memory)
        held = rewards.balances()
        days = []
        for o in found:
            if o["date"] not in days and len(days) < CASH_DAYS:
                days.append(o["date"])
        fares = {d: await self.cash_fare(origin, destination, d, cabin) for d in days}
        for o in found:
            fare = fares.get(o["date"])
            o["cash"] = fare["price"] if fare else None
            o["cash_currency"] = fare["currency"] if fare else ""
            o["cents"], o["cents_note"] = None, ""
            if fare and fare["price"] > 0:
                same = o["taxes"] is not None and o["taxes_currency"] in ("", fare["currency"])
                net = fare["price"] - (o["taxes"] if same else 0)
                if net > 0:
                    o["cents"] = round(100 * net / o["miles"], 2)
                    o["cents_note"] = "" if same else "before the award's taxes"
            o["cents_exact"] = o["cents"] is not None and not o["cents_note"]   # the taxes were taken off
            o["valued_at"], o["valued_by"] = rewards.cents(o["program"], o["program_name"])
            o["valued_known"] = o["valued_by"] != PLACEHOLDER      # a placeholder isn't worth comparing against
            o["pay"] = who_can_pay(o, held)
        other = sorted({c for c in CABINS if c != cabin and options(got["rows"], c)})
        return {"route": f"{origin}-{destination}", "from": start.isoformat(), "to": end.isoformat(), "cabin": cabin,
                "options": found, "verdict": verdict(found, rewards), "other_cabins": other, "checked_at": got["checked_at"], "cached": got["cached"],
                "searches_left_today": max(0, self.per_day() - self.used_today()),
                "notes": ["Seats.aero shows seats it saw recently, not live: confirm at the program's site before "
                          "moving any points.",
                          f"Which card points go to which program is Buddy's own list as of {PARTNERS_AS_OF}, with "
                          "no rates: check the issuer's app for today's partners and rate. A transfer can't be undone.",
                          "Buddy never transfers points and never books."]}


async def _travel_fare(memory: Memory, origin: str, destination: str, day: str, cabin: str) -> dict | None:
    from .travel import Travel  # noqa: PLC0415
    t = Travel(memory)
    profile = {**t.profile(), "cabin": TRAVEL_CABIN[cabin], "nearby_airports": False}
    q = {"origin": origin, "destination": destination, "depart": day, "return": "", "adults": 1,
         "currency": profile["currency"]}
    jobs = []
    if t.duffel.configured() and not getattr(t.duffel, "test_mode", False):
        jobs.append(asyncio.to_thread(t.duffel.flights, q, profile))
    if t.google.configured():
        jobs.append(asyncio.to_thread(t.google.flights, q, profile))
    prices = []
    for got in await asyncio.gather(*jobs, return_exceptions=True):
        if isinstance(got, Exception):
            continue
        offers = got[0] if isinstance(got, tuple) else got
        prices += [float(o["price"]) for o in offers or [] if o.get("price") and not o.get("test")]
    return {"price": round(min(prices), 2), "currency": q["currency"]} if prices else None


def _nice(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d:%a} {d:%b} {d.day}"


def text_of(result: dict) -> str:
    found = result["options"]
    span = _nice(result["from"]) + (f" to {_nice(result['to'])}" if result["to"] != result["from"] else "")
    head = f"Award seats {result['route']}, {span}, {result['cabin']}"
    if not found:
        more = (f" There are seats in {', '.join(result['other_cabins'])}." if result["other_cabins"] else "")
        return (f"{head}: none seen on these days.{more} Seats.aero tracks mostly routes with direct flights, so a "
                "nearby big airport or other days may show more.")
    lines = ([result["verdict"]["text"], ""] if result["verdict"]["text"] else []) + [head + ":"]
    for o in found:
        taxes = "" if o["taxes"] is None else f" + {o['taxes']:,.2f} {o['taxes_currency'] or 'USD'} taxes"
        seats = f", {o['seats']} seat{'s' if o['seats'] != 1 else ''} left" if o["seats"] else ""
        line = (f"- {_nice(o['date'])}: {o['miles']:,} {o['program_name']} miles{taxes}"
                f" ({'direct' if o['direct'] else 'with a stop'}{seats})")
        if o["cash"]:
            line += f". Cash fare {o['cash']:,.0f} {o['cash_currency']}"
            if o["cents"] is not None:
                line += f": about {said_cents(o['cents'])} a mile" + (f" {o['cents_note']}" if o["cents_note"] else "")
                if o["valued_known"]:
                    line += f" (Buddy values these miles at {said_cents(o['valued_at'])}: {o['valued_by']})"
        for p in o["pay"]:
            if p["how"] == "direct":
                line += f". You hold {p['have']:,.0f} {p['name']}: " + ("enough" if p["enough"] else "not enough")
            else:
                line += (f". Your {p['have']:,.0f} {p['name']} can move to this program"
                         + (" (enough at 1:1)" if p["enough"] else " (not enough at 1:1)"))
        lines.append(line)
    when = result["checked_at"][:16].replace("T", " ")
    lines += ["", f"Seen {when} UTC" + (" (kept from an earlier search)" if result["cached"] else "") + ". "
              + " ".join(result["notes"])]
    return "\n".join(lines)


async def search_text(memory: Memory, origin: str, destination: str, depart: str, depart_to: str = "",
                      cabin: str = "") -> str:
    return text_of(await Awards(memory).search(origin, destination, depart, depart_to, cabin))
