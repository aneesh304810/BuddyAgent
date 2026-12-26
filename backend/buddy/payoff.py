"""The payoff plan: when a card charges the owner interest, one plan worked out by code from their own numbers.

Everything here is arithmetic on what Buddy already keeps (balances, rates, transactions, the offers on file, the
card catalog). No model works any of it out, and nothing is sent anywhere. Advice only: Buddy never applies,
transfers, pays or moves money.

  picture     what's owed at interest, the rate, what it costs a month and a year
  transfers   the 0% balance transfer cards worth moving a balance to. Only ones anyone in the US can apply for:
              a national plan from a large issuer, not a members-only, mail-only or one-state card. With the months
              at 0%, the fee, the payment that clears it in time and what it saves
  tricks      everyday changes, each in dollars: new purchases off the card that charges interest, paying earlier
              in the month, asking for a lower rate, the highest rate first, late fees
  checks      a personal loan at the national average rate against the cards; cash in linked accounts against the
              card's rate
  months      the month-by-month plan: what to pay on which card, the debt-free month, the interest
  on_track    once a month, what's owed against what the plan said (in the app only)
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from . import debt
from .debt import Debt, _as_debt, _money, add_months, carried, monthly_rate
from .memory import Memory
from .tools import ToolError, local_now

PLAN_KEY = "debt:payoff_plan"            # the plan the owner's monthly amount gives, kept so it can be checked
TOLD_KEY = "debt:payoff_told"            # the month the on-track line was last said
MEMBERS_ONLY = re.compile(r"(?i)credit union|\busaa\b|navy federal|pentagon federal|\bpenfed\b")
NATIONAL = "Available: National"
# a card for the members of an association, a union or an employer, whatever bank issues it
AFFINITY = re.compile(r"(?i)\b(nea|cta|mta|rate ?smart|teamsters|union plus|aaa|aarp|alumni|association|educators?|"
                      r"military|employees?|members?)\b")
INTRO_WORDS = re.compile(r"(?i)intro|0\s?%|balance transfer")
EARLIER_DAYS = 15                         # "pay when you're paid": this many days before the due date
CUSHION_MONTHS = 3                        # months of spending left untouched in the cash check
MIN_PURCHASES = 50.0                      # a month, on a card charging interest, before it's worth a line
PAYMENT_WORDS = re.compile(r"(?i)payment thank you|autopay|interest|finance charge|late fee|transfer|annual fee")
# A bank's everyday name, for the legal one the survey gives ("JPMorgan Chase Bank, National Association").
BRANDS = [(r"jpmorgan|\bchase\b", "Chase"), (r"capital one", "Capital One"), (r"citibank|\bciti\b", "Citi"),
          (r"american express", "American Express"), (r"bank of america", "Bank of America"),
          (r"wells fargo", "Wells Fargo"), (r"u\.?s\.? ?banc|u\.?s\.? bank", "U.S. Bank"), (r"barclays", "Barclays"),
          (r"synchrony", "Synchrony"), (r"goldman sachs", "Goldman Sachs"), (r"td bank", "TD Bank"), (r"\bpnc\b", "PNC"),
          (r"comenity|bread financial", "Bread Financial"), (r"credit one", "Credit One"), (r"truist", "Truist"),
          (r"fifth third", "Fifth Third"), (r"keybank", "KeyBank"), (r"citizens bank", "Citizens"),
          (r"regions", "Regions"), (r"huntington", "Huntington"), (r"first national bank of omaha", "FNBO"),
          (r"discover", "Discover")]


def brand(issuer: str) -> str:
    low = str(issuer or "").lower()
    found = next((name for rx, name in BRANDS if re.search(rx, low)), "")
    return found or re.sub(r"(?i),? (national association|n\.?a\.?|fsb)\.?$", "", str(issuer or "")).strip()


def card_label(issuer: str, product: str) -> str:
    """"Capital One, National Association" + "Venture X Rewards" -> "Capital One Venture X Rewards"; a product that
    already carries a bank's name keeps it ("Wells Fargo Reflect Card"), with the issuer after it when that is
    another bank ("Discover it Cash Back (Capital One)")."""
    name, bank = re.sub(r"[®™℠]", "", str(product or "")).strip(), brand(issuer)
    low = name.lower()
    if bank and bank.lower() in low:
        return name
    other = next((b for rx, b in BRANDS if re.search(rx, low)), "")
    if other and other != bank:
        return f"{name} ({bank})" if bank else name
    return f"{bank} {name}".strip()


# --- which offers anyone can apply for -----------------------------------------------------------------
def open_to_all(memory: Memory, offer: dict) -> bool:
    """An offer the owner can simply apply for. One they were sent, or added from an issuer's page, always is. One
    from the federal survey is when its plan is offered nationally by a large issuer and isn't a members-only card
    (a credit union, a military bank), a mail-only or targeted version, or a card for one group."""
    if offer.get("yours") or offer.get("source") != "cfpb":
        return True
    from . import cardbook  # noqa: PLC0415
    issuer, product = str(offer.get("issuer") or ""), str(offer.get("product") or "")
    if NATIONAL not in str(offer.get("conditions") or "") or MEMBERS_ONLY.search(issuer):
        return False
    if cardbook.VARIANT.search(product) or cardbook.SEGMENT.search(product) or AFFINITY.search(product):
        return False
    if cardbook.LARGE.search(issuer):
        return True
    listed = _catalog_row(memory, issuer, product)
    return bool(listed and json.loads(listed["listed"] or "{}").get("top25"))


def _catalog_row(memory: Memory, issuer: str, product: str):
    from . import cardbook  # noqa: PLC0415
    try:
        cardbook._ready(memory)
        return memory.db.execute("SELECT * FROM cb_cards WHERE slug = ?", (cardbook._slug(issuer, product),)).fetchone()
    except Exception:  # noqa: BLE001 - no catalog yet
        return None


def _in_catalog(memory: Memory, offer: dict) -> dict:
    """What Buddy's own catalog has on the offer's card: whether its issuer's page has been read (a card with a
    public page of its own, newer than the survey), that page, and what it said about an introductory rate."""
    row = _catalog_row(memory, str(offer.get("issuer") or ""), str(offer.get("product") or ""))
    if not row or row["status"] != "read" or not row["details"]:
        return {"read": False}
    details = json.loads(row["details"])
    out = {"read": True, "read_on": (row["read_at"] or "")[:10], "name": details.get("card_name") or "",
           "page": next((x.get("source") for k in ("earn_rates", "perks", "benefits") for x in details.get(k, [])
                         if x.get("source")), row["url"])}
    for p in details.get("perks", []):
        words = f"{p.get('name', '')}: {p.get('what', '')}".strip(": ")
        if INTRO_WORDS.search(words):
            out.update(said=words[:260], page=p.get("source") or out["page"])
            break
    return out


def _name(listed: str, issuers: str | None) -> str:
    from .cardbest import best_name  # noqa: PLC0415
    return best_name(listed, issuers)


def _held(memory: Memory) -> list[str]:
    from .benefits import _key  # noqa: PLC0415
    from .finance import Finance  # noqa: PLC0415
    return [_key(c["name"]) for c in Finance(memory).cards() if c["name"]]


def transfers(memory: Memory, today: date | None = None, k: int = 3) -> list[dict]:
    """For each card charging interest: the offers anyone can apply for that save the most, one per bank, each with
    what it takes to clear the balance before the 0% ends."""
    today = today or local_now().date()
    known, _ = carried(memory, today)
    from .benefits import _key  # noqa: PLC0415
    held = _held(memory)
    pool = []
    for o in debt.offers(memory, "balance_transfer", 400, today):
        name = _key(str(o.get("product") or ""))
        if open_to_all(memory, o) and not any(h and (h in name or name in h) for h in held):  # not a card they hold
            pool.append({**o, "_catalog": _in_catalog(memory, o)})
    out = []
    for a in [x for x in known if x["kind"] == "card" and not x.get("promo") and (x["apr"] or 0) >= 10]:
        rows = []
        for o in pool:
            if debt.same_bank(o["issuer"], a["issuer"]) or (o.get("intro_apr") or 0) > max(0.0, a["apr"] - 8):
                continue  # the same bank (usually not allowed), or a "promotional" rate that is barely lower
            try:
                got = debt.compare_transfer_tiers(_as_debt(a, today), o, None, None, today)
            except ToolError:
                continue
            full = got["by_amount"][-1]
            if not full["net_savings"] or full["net_savings"] <= 0:
                continue
            seen = o["_catalog"]
            rows.append({
                "offer_id": o["id"], "card": card_label(o["issuer"], _name(o["product"], seen.get("name"))),
                "issuer": o["issuer"],
                "has_its_own_page": bool(seen["read"] or o["yours"] or o["source"] != "cfpb"),
                "months_at": int(o["intro_months"]), "rate_during": o.get("intro_apr") or 0, "rate_after": o.get("apr_high"),
                "fee": full["fee"], "fee_pct": o.get("fee_pct"), "saves": full["net_savings"],
                "pay_a_month_to_clear_in_time": full["needed_to_clear_in_time"], "compared_at": full["monthly"],
                "left_when_it_ends_at_that_payment": full["transfer_plan"]["left_when_promo_ends"],
                "if_only_part_moves": [{"moved": r["moved"], "saves": r["net_savings"]} for r in got["by_amount"][:-1]],
                "yours": bool(o["yours"]), "source": "your offer" if o["yours"] else
                ("the federal survey of card plans" if o["source"] == "cfpb" else o["source"]),
                "as_of": o["as_of"], "terms": o["url"], "conditions": o.get("conditions") or "",
                "issuer_page": {k: seen[k] for k in ("page", "read_on", "said") if seen.get(k)} if seen["read"] else None})
        # a card whose own page Buddy has read comes first: the survey also lists cards with no public page (an
        # association's or a mailing's), which can't simply be applied for
        rows.sort(key=lambda r: (not r["has_its_own_page"], -r["saves"], -r["months_at"]))
        picked: list[dict] = []
        for r in rows:  # the best from each bank, not three cards of one bank
            if len(picked) < k and not any(debt.same_bank(r["issuer"], p["issuer"]) for p in picked):
                picked.append({**r, "why": "saves the most" if not picked else "next best, another bank"})
        if picked:  # and the longest 0%, for the lowest payment that still clears it in time
            longest = max(rows, key=lambda r: (r["has_its_own_page"], r["months_at"], r["saves"]))
            if longest["months_at"] >= max(p["months_at"] for p in picked) + 3 and longest["has_its_own_page"]:
                picked.append({**longest, "why": "the longest 0%: the lowest payment that still clears it in time"})
        if picked:
            out.append({"from_card": a["name"], "balance": a["balance"], "apr": a["apr"], "key": a["key"], "best": picked})
    return out


# --- everyday changes, in dollars --------------------------------------------------------------------------
def _history_days(memory: Memory, today: date) -> int:
    """How many of the last 90 days the owner's transactions cover (at least 30): a month's average is taken over
    that, so a short history isn't read as a quiet one."""
    try:
        first = memory.db.execute("SELECT MIN(day) FROM transactions").fetchone()[0]
    except Exception:  # noqa: BLE001
        first = None
    if not first:
        return 90
    return min(90, max(30, (today - date.fromisoformat(first[:10])).days + 1))


def _monthly_purchases(memory: Memory, a: dict, today: date) -> float:
    """What goes on a card in new purchases in an average month (the last 90 days; not payments, interest or fees)."""
    since = (today - timedelta(days=90)).isoformat()
    try:
        rows = memory.db.execute(
            "SELECT day, amount, merchant, merchant_raw, category FROM transactions WHERE day >= ? AND card IN (?, ?) "
            "AND amount > 0 AND currency = 'USD'", (since, a.get("last4") or "-", a["name"])).fetchall()
    except Exception:  # noqa: BLE001
        return 0.0
    from .cardapi import NOT_SPENDING  # noqa: PLC0415
    rows = [r for r in rows if (r["category"] or "") not in NOT_SPENDING and
            not PAYMENT_WORDS.search(f"{r['merchant'] or ''} {r['merchant_raw'] or ''}")]
    if not rows:
        return 0.0
    return round(sum(r["amount"] for r in rows) / _history_days(memory, today) * 30, 2)


def _other_cards(memory: Memory, carrying: list[dict]) -> list[str]:
    """The owner's cards that aren't carrying a balance: purchases there cost no interest when paid in full."""
    from .finance import Finance  # noqa: PLC0415
    names = {a["name"] for a in carrying}
    owing = {a["name"] for a in debt.accounts(memory) if a["kind"] == "card" and (a["carrying_balance"] or a.get("promo"))}
    return [c["name"] for c in Finance(memory).cards() if c["name"] not in names | owing][:2]


def _late_fees(memory: Memory, today: date) -> tuple[int, float]:
    try:
        row = memory.db.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(amount), 0) AS total FROM transactions WHERE day >= ? AND amount > 0 "
            "AND (lower(merchant) LIKE '%late fee%' OR lower(COALESCE(merchant_raw, '')) LIKE '%late fee%')",
            (add_months(today, -12).isoformat(),)).fetchone()
        return int(row["n"]), round(float(row["total"]), 2)
    except Exception:  # noqa: BLE001
        return 0, 0.0


def default_monthly(debts: list[Debt]) -> float:
    """With no monthly amount from the owner: what clears each card in about two years, plus the loans' payments."""
    return float(sum(d.minimum if d.fixed else debt.reference_payment(d) for d in debts))


def tricks(memory: Memory, today: date | None = None, monthly: float | None = None) -> list[dict]:
    """Changes that cost nothing to make, each with what it saves in a year and how that was worked out."""
    today = today or local_now().date()
    known, _ = carried(memory, today)
    cards = [a for a in known if a["kind"] == "card"]
    out = []
    others = _other_cards(memory, cards)
    for a in [x for x in cards if not x.get("promo")]:
        spent = _monthly_purchases(memory, a, today)
        if spent < MIN_PURCHASES:
            continue
        saves = round(spent * monthly_rate(a["apr"]) * 12, 2)
        where = " or ".join(others) if others else "a debit card"
        out.append({"key": f"purchases:{a['key']}", "what": f"Keep new purchases off {a['name']}",
                    "do": f"Until {a['name']} is paid off, put new purchases on {where} and pay those in full.",
                    "saves_a_year": saves,
                    "how": f"A card carrying a balance has no interest-free days: every new purchase is charged "
                           f"{a['apr']:g}% from the day it posts. About {_money(spent)} a month of purchases went on "
                           f"{a['name']} in the last 3 months.",
                    "assumes": "about a month from each purchase to its payment; purchases on the other card are "
                               "paid in full each month"})
    debts = [_as_debt(a, today) for a in known]
    monthly = monthly or debt.budget(memory) or (default_monthly(debts) if debts else 0)
    owed = sum(a["balance"] for a in cards if not a.get("promo"))
    if monthly and owed:
        rate = sum(a["balance"] * a["apr"] for a in cards if not a.get("promo")) / owed
        saves = round(12 * monthly * rate / 100 * EARLIER_DAYS / 365, 2)
        if saves >= 5:
            out.append({"key": "pay_earlier", "what": "Pay as soon as you're paid, not on the due date",
                        "do": f"Send the month's {_money(monthly)} about {EARLIER_DAYS} days before it is due "
                              "(or half now and half then).",
                        "saves_a_year": saves,
                        "how": f"Interest is charged every day on what's owed that day, so the same payment made "
                               f"{EARLIER_DAYS} days earlier costs {EARLIER_DAYS} days less interest, every month.",
                        "assumes": f"{_money(monthly)} a month at about {rate:.2f}%"})
    for c in debt.negotiation_candidates(memory, today)[:2]:
        out.append({"key": f"ask:{c['card']}", "what": f"Ask {c['issuer'] or c['card']} for a lower rate",
                    "do": f"Call the number on the back of {c['card']} and ask. Say \"give me the script for "
                          f"{c['card']}\" and I'll write what to say with your numbers.",
                    "saves_a_year": c["a_year_saved_if"]["5_points_lower"],
                    "how": f"{c['card']} charges {c['apr']:g}%" + (f" (the national average is {c['national_average']:g}%)"
                                                                 if c["national_average"] else "") +
                           f". 5 points lower saves this much in a year; 3 points lower, "
                           f"{_money(c['a_year_saved_if']['3_points_lower'])}.",
                    "assumes": "they agree (they may say no); today's balance; minimum payments"})
    if len(debts) > 1 and monthly:
        first, small = (debt.simulate(debts, monthly, how, today=today) for how in ("avalanche", "snowball"))
        if first["ok"] and small["ok"] and small["total_interest"] - first["total_interest"] >= 5:
            top = max(known, key=lambda a: a["apr"] or 0)
            out.append({"key": "highest_first", "what": "Pay the highest rate first",
                        "do": f"Pay every minimum, then everything extra to {top['name']} ({top['apr']:g}%).",
                        "saves_a_year": round((small["total_interest"] - first["total_interest"])
                                              / max(1, first["months"] / 12), 2),
                        "how": f"Paying {_money(monthly)} a month to the highest rate first costs "
                               f"{_money(first['total_interest'])} in interest; to the smallest balance first, "
                               f"{_money(small['total_interest'])}.",
                        "assumes": "the same amount every month; no new borrowing"})
    n, total = _late_fees(memory, today)
    if n:
        out.append({"key": "late_fees", "what": "Stop late fees with autopay",
                    "do": "Set each card to pay at least its minimum automatically.", "saves_a_year": total,
                    "how": f"{n} late fee{'s' if n != 1 else ''}, {_money(total)}, in the last 12 months. A late "
                           "payment can also end a 0% rate early.",
                    "assumes": "the same number of late payments would happen again"})
    return sorted(out, key=lambda t: -t["saves_a_year"])


# --- a loan, and cash, against the card's rate -------------------------------------------------------------------
def loan_check(memory: Memory, today: date | None = None) -> dict:
    """The cards charging interest against a personal loan: the owner's own loan offer when they have one, else the
    Federal Reserve's national average for a 24-month loan (their own rate depends on their credit)."""
    today = today or local_now().date()
    known, _ = carried(memory, today)
    debts = [_as_debt(a, today) for a in known if a["kind"] == "card" and not a.get("promo")]
    if not debts:
        return {}
    mine = debt.offers(memory, "loan", 1, today)
    avg = debt.fed_averages(memory).get("personal_24m") or {}
    if mine:
        offer, basis = mine[0], f"your offer from {mine[0]['issuer'] or 'a lender'}"
    elif avg.get("rate"):
        offer = {"kind": "loan", "issuer": "A personal loan", "product": "at the national average",
                 "apr_high": avg["rate"], "term_months": 24}
        basis = f"the national average for a 24-month personal loan ({avg['rate']:g}%, Federal Reserve, {avg.get('as_of', '')})"
    else:
        return {"note": "No loan rate to compare with yet: tell me a loan offer you have (rate and months), or add "
                        "the Federal Reserve data key so I can use the national average."}
    try:
        got = debt.compare_loan(debts, offer, today)
    except ToolError as e:
        return {"note": str(e)}
    return {"basis": basis, "rate": got["apr"], "months": got["term_months"], "borrow": got["borrow"],
            "payment_a_month": got["monthly_payment"], "loan_costs": got["loan_total_cost"],
            "cards_cost_the_same_way": got["cards"]["interest"], "compared_by": got["compared_by"],
            "saves": got["net_savings"], "worth_it": got["worth_it"],
            "caution": "Your own rate depends on your credit and may be higher; a lender's fee isn't included unless "
                       "the offer states it. The cards must not be run up again."}


def cash_check(memory: Memory, today: date | None = None) -> dict:
    """Cash in the owner's linked checking and savings accounts against what the cards charge. A cushion of three
    months of their spending is left out; what the cash earns isn't in the bank feed, so it isn't subtracted."""
    today = today or local_now().date()
    known, _ = carried(memory, today)
    cards = sorted([a for a in known if a["kind"] == "card" and not a.get("promo")], key=lambda a: -(a["apr"] or 0))
    if not cards:
        return {}
    try:
        rows = memory.db.execute(
            "SELECT b.balance, b.balance_date FROM plaid_accounts a JOIN plaid_items i ON i.item_id = a.item_id "
            "JOIN bank_accounts b ON b.id = 'plaid:' || a.account_id WHERE a.type = 'depository' AND "
            "COALESCE(i.env, 'production') != 'sandbox' AND COALESCE(b.currency, 'USD') = 'USD' AND b.balance IS NOT NULL"
        ).fetchall()
    except Exception:  # noqa: BLE001 - no bank feed
        rows = []
    if not rows:
        return {"note": "No checking or savings account is linked, so I can't compare your cash with the card's rate."}
    cash = round(sum(float(r["balance"]) for r in rows), 2)
    since = (today - timedelta(days=90)).isoformat()
    from .cardapi import NOT_SPENDING  # noqa: PLC0415
    spent = [r for r in memory.db.execute(
        "SELECT day, amount, merchant, merchant_raw, category FROM transactions WHERE day >= ? AND amount > 0 AND "
        "currency = 'USD'", (since,)).fetchall()
        if (r["category"] or "") not in NOT_SPENDING and
        not PAYMENT_WORDS.search(f"{r['merchant'] or ''} {r['merchant_raw'] or ''}")]
    a_month = round(sum(r["amount"] for r in spent) / _history_days(memory, today) * 30, 2)
    cushion = round(a_month * CUSHION_MONTHS, 2)
    spare = round(max(0.0, cash - cushion), 2)
    left, saves, onto = spare, 0.0, []
    for a in cards:  # the highest rate first
        use = min(left, a["balance"])
        if use >= 100:
            saves += use * a["apr"] / 100
            onto.append({"card": a["name"], "amount": round(use, 2), "rate": a["apr"]})
            left -= use
    top = cards[0]
    return {"cash_in_linked_accounts": cash, "as_of": max((r["balance_date"] or "")[:10] for r in rows),
            "your_spending_a_month": a_month, "cushion_left_alone": cushion, "cushion_months": CUSHION_MONTHS,
            "above_the_cushion": spare, "could_go_to": onto, "saves_a_year": round(saves, 2),
            "each_1000_saves_a_year": round(10 * top["apr"], 2),
            "caution": f"How much to keep aside is your call: this leaves {CUSHION_MONTHS} months of your spending "
                       "untouched. What the cash earns in its account isn't known to me, so it isn't subtracted."}


# --- month by month ------------------------------------------------------------------------------------------
def months(memory: Memory, today: date | None = None, monthly: float | None = None, best: list[dict] | None = None) -> dict:
    """What to pay on which debt each month (every minimum first, the rest to the highest rate), the debt-free month
    and the interest, as things are and with the best transfer made."""
    today = today or local_now().date()
    known, _ = carried(memory, today)
    if not known:
        return {}
    debts = [_as_debt(a, today) for a in known]
    own = monthly or debt.budget(memory)
    monthly = own or default_monthly(debts)
    got = debt.simulate(debts, monthly, "avalanche", today=today)
    if not got["ok"] and got.get("why") == "less than the minimums":
        return {"monthly": monthly, "note": f"{_money(monthly)} a month is less than the minimums "
                                            f"({_money(got['minimums'])}): the plan needs at least that."}
    low = debt.simulate(debts, None, today=today)
    out = {"monthly": monthly, "yours": bool(own),
           "said": (f"Your {_money(monthly)} a month" if own else
                    f"You haven't told me a monthly amount, so this uses {_money(monthly)} (what clears each card in "
                    "about two years). Tell me yours and I'll redo it"),
           "as_things_are": {"debt_free": got["debt_free"], "months": got["months"], "interest": got["total_interest"],
                             "never_at_this_payment": not got["ok"]},
           "minimums_only": {"debt_free": low["debt_free"], "interest": low["total_interest"],
                             "never": not low["ok"]},
           "first_months": [{"month": row["month"], "pay": [{"to": d["name"], "amount": d["paid"]} for d in row["debts"]
                                                           if d["paid"] > 0.005],
                             "left": round(sum(d["left"] for d in row["debts"]), 2), "interest": row["interest"]}
                            for row in got["schedule"][:12]]}
    best = transfers(memory, today, 1) if best is None else best
    if best:
        top = max(best, key=lambda b: b["best"][0]["saves"])
        a = next(x for x in known if x["key"] == top["key"])
        offer = debt._offer(memory, top["best"][0]["offer_id"])
        try:
            moved = debt.compare_transfer(_as_debt(a, today), offer, monthly, None, today,
                                          [_as_debt(x, today) for x in known if x["key"] != a["key"]])
        except ToolError:
            moved = None
        if moved and moved["worth_it"]:
            plan = moved["transfer_plan"]
            out["with_the_best_transfer"] = {
                "move": f"{a['name']}'s {_money(a['balance'])} to {top['best'][0]['card']}",
                "fee": moved["fee"], "debt_free": plan["debt_free"], "months": plan["months"],
                "interest_and_fees": plan["cost"], "saves": moved["net_savings"],
                "left_when_the_0_ends": plan["left_when_promo_ends"]}
    return out


# --- on track? -------------------------------------------------------------------------------------------
def remember(memory: Memory, today: date | None = None) -> None:
    """Keep the path the owner's own monthly amount gives, so each month's balance can be checked against it. Kept
    only for an amount they set; redone when the amount or the debts change."""
    today = today or local_now().date()
    monthly = debt.budget(memory)
    known, _ = carried(memory, today)
    if not monthly or not known:
        memory.set(PLAN_KEY, "")
        return
    old = json.loads(memory.get(PLAN_KEY) or "{}")
    names = sorted(a["name"] for a in known)
    if old.get("monthly") == monthly and old.get("debts") == names and old.get("expected"):
        return
    got = debt.simulate([_as_debt(a, today) for a in known], monthly, "avalanche", today=today)
    if not got["schedule"]:
        return
    memory.set(PLAN_KEY, json.dumps({
        "started": today.isoformat(), "monthly": monthly, "debts": names,
        "owed_at_start": round(sum(a["balance"] for a in known), 2),
        "expected": {row["month"]: round(sum(d["left"] for d in row["debts"]), 2) for row in got["schedule"][:60]}}))


def on_track(memory: Memory, today: date | None = None) -> dict:
    """What's owed now on the plan's debts against what the plan said would be left by the end of last month."""
    today = today or local_now().date()
    state = json.loads(memory.get(PLAN_KEY) or "{}")
    if not state.get("expected"):
        return {}
    this_month, started = today.isoformat()[:7], state["started"][:7]
    if this_month <= started:
        return {"started": state["started"], "monthly": state["monthly"], "note": "The plan started this month: the "
                "first check comes next month."}
    # the schedule's first row is the month after the start: the row for this month is what should be left once
    # this month's payment is made, last month's row what should have been left going into it
    last = add_months(today.replace(day=1), -1).isoformat()[:7]
    said = state["expected"].get(last, state["owed_at_start"] if last <= started else None)
    if said is None:
        return {}
    owed = round(sum(a["balance"] for a in debt.accounts(memory, today) if a["name"] in state["debts"]), 2)
    gap = round(owed - said, 2)
    slack = max(25.0, said * 0.03)  # a month's interest and a statement's timing aren't "behind"
    return {"month": this_month, "owed_now": owed, "the_plan_said": said, "monthly": state["monthly"],
            "state": "ahead" if gap < -slack else ("on track" if gap <= slack else "behind"),
            "by": abs(gap) if abs(gap) > slack else 0.0}


def monthly_line(memory: Memory, today: date | None = None) -> str | None:
    """Once a month, in the app: how the payoff is going against the plan."""
    today = today or local_now().date()
    remember(memory, today)
    got = on_track(memory, today)
    if not got.get("state") or memory.get(TOLD_KEY) == today.isoformat()[:7]:
        return None
    memory.set(TOLD_KEY, today.isoformat()[:7])
    head = f"📉 Payoff check: you owe {_money(got['owed_now'])} on the debts in your plan; the plan said {_money(got['the_plan_said'])} by now."
    if got["state"] == "behind":
        return f"{head} That's {_money(got['by'])} behind: an extra {_money(got['by'])} this month puts it back on track."
    return f"{head} {'You are ' + _money(got['by']) + ' ahead.' if got['state'] == 'ahead' else 'On track.'}"


# --- the whole plan ----------------------------------------------------------------------------------------
def plan(memory: Memory, today: date | None = None, monthly: float | None = None) -> dict:
    """Everything above as one answer, with the steps that save the most first."""
    today = today or local_now().date()
    try:
        debt.ensure_offers(memory, today=today)                # the 0% offers, loaded now when they aren't on file
    except Exception:  # noqa: BLE001 - the plan is still worth having without them
        pass
    known, unknown = carried(memory, today)
    need = [f"{a['name']}: its interest rate isn't known yet. Share a statement or tell me the APR." for a in unknown]
    if not known:
        told = debt.said_carrying(memory)
        owing = [{"name": a["name"], "balance": a["balance"], "rate": a["apr"],
                  "you_said": {"yes": "it carries a balance", "no": "you pay it in full"}.get(told.get(a["key"]), "")}
                 for a in debt.accounts(memory, today) if a["kind"] == "card"]
        return {"paying_interest": False, "need": need, "owing": owing,
                "note": ("A debt may be charging interest, but I need its rate first." if need else
                         "No card is charging you interest that I can see: I look for an interest charge on a "
                         "statement or in the bank feed in the last two months, or a payment far below the "
                         "statement. If a card does carry a balance, say so (\"my Freedom carries a balance\") or "
                         "tap it here, and I'll work out the plan." if owing else
                         "No card or loan is charging you interest that I can see.")}
    ov = debt.overview(memory, today)
    best = transfers(memory, today)
    changes = tricks(memory, today, monthly)
    schedule = months(memory, today, monthly, best)
    steps = []
    for b in best:
        top = b["best"][0]
        years = max(1.0, (top["months_at"] + 6) / 12)
        steps.append({"what": f"Move {b['from_card']}'s {_money(b['balance'])} to a 0% card",
                      "do": f"{top['card']}: {top['rate_during']:g}% for {top['months_at']} months, "
                            f"{_money(top['fee'])} fee. Paying {_money(top['pay_a_month_to_clear_in_time'])} a month "
                            "clears it before the 0% ends.",
                      "saves": top["saves"], "per": "over the payoff", "a_year": round(top["saves"] / years, 2)})
    steps += [{"what": t["what"], "do": t["do"], "saves": t["saves_a_year"], "per": "a year", "a_year": t["saves_a_year"]}
              for t in changes]
    loan, cash = loan_check(memory, today), cash_check(memory, today)
    if loan.get("worth_it"):
        steps.append({"what": "A personal loan instead of the cards",
                      "do": f"At {loan['rate']:g}% over {loan['months']} months: {_money(loan['payment_a_month'])} a month.",
                      "saves": loan["saves"], "per": "over the payoff",
                      "a_year": round(loan["saves"] / max(1.0, loan["months"] / 12), 2)})
    if cash.get("saves_a_year", 0) >= 20:
        steps.append({"what": "Use cash above your cushion on the highest rate",
                      "do": f"{_money(cash['above_the_cushion'])} sits above {cash['cushion_months']} months of your "
                            "spending in your linked accounts.",
                      "saves": cash["saves_a_year"], "per": "a year", "a_year": cash["saves_a_year"]})
    steps.sort(key=lambda s: -s["a_year"])
    offers_state = json.loads(memory.get(debt.CFPB_KEY) or "{}")
    return {"paying_interest": True,
            "picture": {"owed_at_interest": round(sum(a["balance"] for a in known), 2),
                        "on": [{"name": a["name"], "balance": a["balance"], "rate": a["apr"],
                                "because": a.get("carrying_because", ""), "assumed": bool(a.get("carrying_assumed"))}
                               for a in known],
                        "average_rate": ov["weighted_apr"], "interest_this_month": ov["interest_this_month_estimate"],
                        "interest_a_year_at_this_rate": ov["interest_a_year_at_this_rate"],
                        "interest_paid_last_12_months": ov["interest_last_12_months_actual"]},
            "steps": [{k: v for k, v in s.items() if k != "a_year"} for s in steps[:6]],
            "transfers": best, "tricks": changes, "loan": loan, "cash": cash, "months": schedule,
            "on_track": on_track(memory, today), "need": need,
            "offers_on_file": {"status": offers_state.get("status", "not loaded yet"), "loaded": offers_state.get("loaded", "")},
            "note": debt.NOT_ADVICE + " Transfer offers come from the federal survey of card plans on the date shown: "
                    "check the issuer's own page before applying. A new card means a hard inquiry, and a late payment "
                    "can end a 0% rate."}
