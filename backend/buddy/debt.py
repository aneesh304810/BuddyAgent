"""Debt & Interest Intelligence: a core part of Buddy Finance, beside card benefits, spending and goals. Every number
is worked out here, in tested code, from the owner's own records; an AI model never does the arithmetic, and Claude is
the only model that sees any of it (it puts the finished numbers into words). Advice only: Buddy never applies for a
card or a loan, moves a balance, pays, or calls a bank for the owner. It calculates, recommends, asks, and then checks
the bank feed to see what really happened.

What it keeps (fin_debt_* tables, beside the cards in finance.py)
  APRs        every rate on every card: purchase, balance transfer, cash advance, penalty and promotional (with the
              day it ends), each with the balance it applies to and the interest it charged, from the bank feed
              (Plaid Liabilities, weekly), a statement Claude read once, or the owner. A rate never seen is unknown
              (never assumed): Buddy asks for a statement or the rate. Changes are kept (fin_debt_apr_history)
  balances    what each debt owed, a row a week (the bank feed) or when the owner says; interest actually charged,
              by month (the bank feed's figure, else the interest charges in the card's transactions)
  other debt  loans the owner adds (personal, auto, other); mortgages and student loans come from Plaid (fin_loans)
  offers      0% balance transfers and 0% purchases from the CFPB's public card-terms survey (twice a year) and the
              issuers' own pages, and offers the owner received (email, screenshot, said), each with its source and
              date; national averages for card and 24-month personal loan rates from FRED (the Federal Reserve)
  outcomes    APR requests the owner made (asked, got), transfers the owner did, and the interest they avoided:
              verified once the bank feed shows the new rate or balance, else reported; projections are never
              counted as saved
  decisions   every recommendation the owner said yes, not now, or done to (the approval record)

Calculations (all here)
  interest    APR / 365 a day, compounded over an average month ((1 + APR/36500)^(365/12) - 1)
  minimum     the statement's minimum this month, then the usual rule: 1% of the balance plus the month's interest,
              at least $25 (or the whole balance when less)
  payoff      a monthly budget: every minimum first, the rest to the highest rate (avalanche), the smallest balance
              (snowball) or the owner's own order; months, total interest, debt-free month, a schedule
  forecast    minimums only vs the budget: interest in the next 12 months, total interest and debt-free month
  transfer    Old plan cost (interest on the old card) vs transfer plan cost (fee + interest during and after the 0%
              + the new card's annual fees + interest left on the old card), with the same monthly payment;
              net savings = old - transfer. The credit limit is never assumed: it's worked out for several amounts
  loan        a consolidation loan's whole cost (origination fee + interest over its term, amortised) vs the cards
              with the same monthly payment: never judged by the monthly payment alone
  purchase    a 0% purchase: the monthly payment that clears it in time, and deferred interest when it applies
  utilisation per card and overall, now and after a transfer (a new card's limit unknown: the least it could be)
  savings     one ranked list across debt, subscriptions, fees and rewards (review.py), by net yearly impact
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from .memory import Memory
from .tools import ToolError, local_now

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS fin_debt_aprs (
    card_id INTEGER NOT NULL,
    kind TEXT NOT NULL,                 -- purchase | balance_transfer | cash_advance | penalty | promo
    rate REAL,                          -- percent; NULL = shown as unknown
    balance REAL,                       -- the balance this rate applies to, when the bank or statement says
    interest REAL,                      -- interest this rate charged on the last statement
    promo_ends TEXT NOT NULL DEFAULT '',-- YYYY-MM-DD, for a promotional rate
    rate_after REAL,                    -- what a promotional balance goes to when it ends, when known
    source TEXT NOT NULL DEFAULT '',    -- plaid | statement | you | transfer
    seen TEXT NOT NULL,
    PRIMARY KEY (card_id, kind)
);
CREATE TABLE IF NOT EXISTS fin_debt_apr_history (
    id INTEGER PRIMARY KEY,
    card_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    rate REAL NOT NULL,
    day TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS fin_debt_balances (
    debt TEXT NOT NULL,                 -- card:<id> | loan:<id>
    day TEXT NOT NULL,
    balance REAL NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (debt, day)
);
CREATE TABLE IF NOT EXISTS fin_debt_interest (
    debt TEXT NOT NULL,
    month TEXT NOT NULL,                -- YYYY-MM
    amount REAL NOT NULL,
    source TEXT NOT NULL DEFAULT '',    -- plaid | statement | transactions
    PRIMARY KEY (debt, month)
);
CREATE TABLE IF NOT EXISTS fin_debt_loans (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'personal', -- personal | auto | other
    lender TEXT NOT NULL DEFAULT '',
    balance REAL NOT NULL,
    apr REAL,
    minimum REAL,
    due_day INTEGER,
    ends TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'you',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fin_debt_offers (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,                 -- balance_transfer | purchase | loan
    issuer TEXT NOT NULL DEFAULT '',
    product TEXT NOT NULL DEFAULT '',
    intro_apr REAL,                     -- percent during the promotion (0 for 0%)
    intro_months INTEGER,
    fee_pct REAL,                       -- balance transfer fee, percent of the amount
    fee_min REAL,                       -- and its least, in dollars
    apr_low REAL,                       -- the rate after the promotion (or a loan's rate): lowest and highest offered
    apr_high REAL,
    annual_fee REAL,
    origination_pct REAL,               -- a loan's origination fee, percent
    term_months INTEGER,                -- a loan's term
    deferred INTEGER NOT NULL DEFAULT 0,-- 1 = deferred interest (all of it back if not paid in time)
    secured INTEGER NOT NULL DEFAULT 0,
    conditions TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,               -- cfpb | issuer page | your offer
    url TEXT NOT NULL DEFAULT '',
    as_of TEXT NOT NULL DEFAULT '',
    expires TEXT NOT NULL DEFAULT '',
    yours INTEGER NOT NULL DEFAULT 0,   -- 1 = an offer made to the owner (pre-approved, prequalified)
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS fin_debt_offers_kind ON fin_debt_offers (kind, source);
CREATE TABLE IF NOT EXISTS fin_debt_negotiations (
    id INTEGER PRIMARY KEY,
    card_id INTEGER NOT NULL,
    card TEXT NOT NULL,
    old_rate REAL NOT NULL,
    asked_rate REAL,
    new_rate REAL,
    outcome TEXT NOT NULL DEFAULT 'asked', -- asked | lowered | refused | promo
    months INTEGER,                     -- a temporary lower rate: for how long
    day TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS fin_debt_transfers (
    id INTEGER PRIMARY KEY,
    from_card INTEGER,
    to_card INTEGER NOT NULL,
    amount REAL NOT NULL,
    fee REAL NOT NULL DEFAULT 0,
    old_rate REAL NOT NULL,
    promo_rate REAL NOT NULL DEFAULT 0,
    promo_ends TEXT NOT NULL DEFAULT '',
    day TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fin_debt_avoided (
    kind TEXT NOT NULL,                 -- negotiation | transfer
    ref INTEGER NOT NULL,               -- its row in fin_debt_negotiations / fin_debt_transfers
    month TEXT NOT NULL,
    avoided REAL NOT NULL,              -- interest not charged that month, against the old rate
    fees REAL NOT NULL DEFAULT 0,       -- paid to get it (a transfer fee, once)
    verified INTEGER NOT NULL DEFAULT 0,-- 1 = the bank feed shows the new rate or balance
    PRIMARY KEY (kind, ref, month)
);
CREATE TABLE IF NOT EXISTS fin_debt_decisions (
    id INTEGER PRIMARY KEY,
    what TEXT NOT NULL,                 -- the recommendation's key
    detail TEXT NOT NULL DEFAULT '',
    answer TEXT NOT NULL,               -- yes | not_now | done | no
    day TEXT NOT NULL
);
"""

KINDS = ("purchase", "balance_transfer", "cash_advance", "penalty", "promo")
KIND_NAMES = {"purchase": "purchases", "balance_transfer": "balance transfers", "cash_advance": "cash advances",
              "penalty": "penalty", "promo": "promotional"}
PLAID_KINDS = {"purchase_apr": "purchase", "balance_transfer_apr": "balance_transfer", "cash_apr": "cash_advance",
               "special": "promo"}
MIN_FLOOR = 25.0          # the usual least minimum payment
MIN_PCT = 0.01            # the usual minimum: 1% of the balance plus the month's interest
MAX_MONTHS = 600          # 50 years: "never, at this payment"
BUDGET_KEY = "debt:budget"
ORDER_KEY = "debt:order"
FED_KEY = "debt:fed_rates"
CFPB_KEY = "debt:cfpb"
CARRIES_KEY = "debt:carries"       # what the owner said: {debt key: "yes" | "no"}
PAYMENTS_KEY = "debt:payments"     # each card's last statement and last payment, from the bank feed
PAID_FAR_LESS = 0.25               # a last payment under a quarter of the statement: the card carries a balance
MIN_STATEMENT = 500.0              # ...on a statement of at least this much
# an interest charge in the transactions: the cleaned name, the bank's own text, or the feed's label
INTEREST_SQL = ("((lower(merchant) LIKE '%interest%' OR lower(merchant) LIKE '%finance charge%' OR "
                "lower(COALESCE(merchant_raw, '')) LIKE '%interest%' OR lower(COALESCE(merchant_raw, '')) LIKE '%finance charge%' "
                "OR lower(COALESCE(detail, '')) = 'interest charge') AND lower(merchant) NOT LIKE '%interest earned%' AND "
                "lower(merchant) NOT LIKE '%interest paid%' AND lower(COALESCE(merchant_raw, '')) NOT LIKE '%interest earned%' "
                "AND lower(COALESCE(merchant_raw, '')) NOT LIKE '%interest paid%')")
CFPB_READER = 2  # raised when the way the survey is read changes (2: transfer fees stated in words; none assumed free)
PROMO_ALERT_DAYS = (60, 30, 7)
NEGOTIATE_FROM = 20.0     # an APR at or above this (or above the national average) is worth asking about
FRED_SERIES = {"cards_all": "TERMCBCCALLNS", "cards_charged": "TERMCBCCINTNS", "personal_24m": "TERMCBPER24NS"}
CFPB_PAGE = "https://www.consumerfinance.gov/data-research/credit-card-data/terms-credit-card-plans-survey/"
TRANSFER_TIERS = (2500.0, 5000.0, 10000.0)  # amounts to work out when the new card's limit isn't known yet
NOT_ADVICE = ("Estimates from your records with the stated assumptions; an issuer decides approval, limits and rates. "
              "Buddy never applies, transfers or pays: you do, and Buddy checks the result in your bank feed.")


def _ready(memory: Memory) -> None:
    from .finance import Finance  # noqa: PLC0415
    Finance(memory)  # fin_cards and friends
    memory.db.executescript(SCHEMA)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _money(x: float | None) -> str:
    return "?" if x is None else f"${x:,.0f}" if abs(x) >= 100 else f"${x:,.2f}"


def _num(v) -> float | None:
    try:
        f = float(str(v).replace(",", "").replace("%", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    import calendar  # noqa: PLC0415
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def payments_until(today: date, day: str) -> int:
    """Monthly payments left before a promotion ends (at least 1): 50 days is two payments."""
    try:
        days = (date.fromisoformat(str(day)[:10]) - today).days
    except ValueError:
        return 1
    return max(1, round(days / 30.42))


def months_until(today: date, day: str) -> int:
    """Whole statement months from today until a promotion ends (0 when it's past)."""
    try:
        end = date.fromisoformat(str(day)[:10])
    except ValueError:
        return 0
    return max(0, (end.year - today.year) * 12 + end.month - today.month - (1 if end.day < today.day else 0))


# --- the calculation engine (pure, tested) --------------------------------------------------------------------------
def monthly_rate(apr: float) -> float:
    """An APR as the interest of an average month, charged daily: (1 + APR/36500)^(365/12) - 1."""
    return (1 + max(0.0, apr) / 36500) ** (365 / 12) - 1


def minimum_rule(balance: float, interest: float) -> float:
    """The usual minimum payment: 1% of the balance plus the month's interest, at least $25, at most what's owed."""
    return min(balance + interest, max(MIN_FLOOR, (balance) * MIN_PCT + interest))


@dataclass
class Debt:
    name: str
    balance: float
    apr: float                       # the rate (after any promotion)
    minimum: float = 0.0             # this month's minimum from the statement (0: the usual rule)
    promo_apr: float | None = None   # a promotional rate, for promo_months more months
    promo_months: int = 0
    key: str = ""
    fixed: bool = False              # an instalment loan: its payment (minimum) every month, not the card rule
    extra: dict = field(default_factory=dict)

    def rate(self, month: int) -> float:
        return self.promo_apr if self.promo_apr is not None and month <= self.promo_months else self.apr


def simulate(debts: list[Debt], monthly: float | None = None, order="avalanche", today: date | None = None,
             max_months: int = MAX_MONTHS) -> dict:
    """Pay the debts down month by month. monthly=None: minimums only. Otherwise every minimum first, then the rest
    to `order` (avalanche: highest rate this month first; snowball: smallest balance; or a list of names)."""
    today = today or local_now().date()
    debts = [d for d in debts if d.balance > 0.005]
    bal = [d.balance for d in debts]
    interest_by = [0.0] * len(debts)
    cleared: list[int | None] = [None] * len(debts)
    schedule, total, first12, months = [], 0.0, None, 0
    if not debts:
        return {"ok": True, "months": 0, "total_interest": 0.0, "interest_12_months": 0.0, "debt_free": today.isoformat()[:7],
                "by_debt": [], "schedule": []}
    while any(b > 0.005 for b in bal) and months < max_months:
        months += 1
        due, owed = [0.0] * len(debts), [0.0] * len(debts)
        for i, d in enumerate(debts):
            if bal[i] <= 0.005:
                continue
            it = bal[i] * (d.rate(months) / 1200 if d.fixed else monthly_rate(d.rate(months)))
            if d.fixed and d.minimum:
                due[i] = min(bal[i] + it, d.minimum)
            else:
                due[i] = max(minimum_rule(bal[i], it), min(bal[i] + it, d.minimum) if months == 1 else 0)
            interest_by[i] += it
            total += it
            bal[i] += it
            owed[i] = it
        pay = [min(bal[i], due[i]) for i in range(len(debts))]
        if monthly is not None:
            left = monthly - sum(pay)
            if left < -0.005:
                return {"ok": False, "why": "less than the minimums", "minimums": round(sum(pay), 2), "months": months}
            active = [i for i in range(len(debts)) if bal[i] - pay[i] > 0.005]
            if order == "snowball":
                active.sort(key=lambda i: (bal[i], -debts[i].rate(months)))
            elif isinstance(order, (list, tuple)):
                rank = {str(n).lower(): k for k, n in enumerate(order)}
                active.sort(key=lambda i: (rank.get(debts[i].name.lower(), len(rank)), -debts[i].rate(months)))
            else:
                active.sort(key=lambda i: (-debts[i].rate(months), bal[i]))
            for i in active:
                if left <= 0.005:
                    break
                more = min(bal[i] - pay[i], left)
                pay[i] += more
                left -= more
        for i in range(len(debts)):
            bal[i] -= pay[i]
            if bal[i] <= 0.005 and cleared[i] is None and pay[i] > 0:
                bal[i], cleared[i] = 0.0, months
        if months == 12:
            first12 = total
        if months <= 60:
            schedule.append({"month": add_months(today, months).isoformat()[:7], "paid": round(sum(pay), 2),
                             "interest": round(sum(owed), 2),
                             "debts": [{"name": d.name, "paid": round(pay[i], 2), "interest": round(owed[i], 2),
                                        "left": round(bal[i], 2)} for i, d in enumerate(debts)]})
    done = not any(b > 0.005 for b in bal)
    return {"ok": done, "why": "" if done else "never paid off at this payment (it barely covers the interest)",
            "months": months, "total_interest": round(total, 2),
            "interest_12_months": round(total if first12 is None else first12, 2),
            "debt_free": add_months(today, months).isoformat()[:7] if done else "",
            "by_debt": [{"name": d.name, "interest": round(interest_by[i], 2),
                         "paid_off": add_months(today, cleared[i]).isoformat()[:7] if cleared[i] else ""}
                        for i, d in enumerate(debts)],
            "schedule": schedule}


def amortized_payment(principal: float, apr: float, months: int) -> float:
    r = apr / 1200
    return principal / months if r == 0 else principal * r / (1 - (1 + r) ** -months)


def transfer_fee(amount: float, offer: dict) -> float:
    return round(max(float(offer.get("fee_min") or 0), amount * float(offer.get("fee_pct") or 0) / 100), 2)


REFERENCE_MONTHS = 24  # with no payment given, offers are compared at what clears the card in about two years
ASSUMED_TRANSFER_FEE = 5.0  # percent, when an offer charges a transfer fee but doesn't say how much: the usual top


def reference_payment(debt: Debt) -> float:
    """One monthly payment to compare every offer for a card at: what clears it in about two years at today's rate
    (at least its minimum), rounded up to $10."""
    need = amortized_payment(debt.balance, debt.apr, REFERENCE_MONTHS)
    return math.ceil(max(need, minimum_rule(debt.balance, debt.balance * monthly_rate(debt.apr)), debt.minimum) / 10) * 10


def compare_transfer(debt: Debt, offer: dict, monthly: float | None = None, amount: float | None = None,
                     today: date | None = None, also_on_old_card: list[Debt] | None = None) -> dict:
    """Old plan cost vs transfer plan cost, with the same monthly payment (monthly=None: reference_payment, so every
    offer and amount for a card is compared alike). amount: what's moved (at most the balance); the new card's
    credit limit decides it, and it's never assumed."""
    today = today or local_now().date()
    months = int(offer.get("intro_months") or 0)
    if months <= 0:
        raise ToolError("That offer has no promotional period to work out.")
    moved = round(min(debt.balance, amount if amount else debt.balance), 2)
    fee = transfer_fee(moved, offer)
    promo = float(offer.get("intro_apr") or 0)
    after_high = _num(offer.get("apr_high")) or _num(offer.get("apr_low"))
    after_low = _num(offer.get("apr_low")) or after_high
    if after_high is None:
        raise ToolError("I need the rate after the promotion (the offer's APR) to work it out.")
    assumed = []
    if monthly is None:
        monthly = reference_payment(debt)
        assumed.append(f"{_money(monthly)} a month on both plans (about {REFERENCE_MONTHS} months at today's rate; "
                       "say another amount to compare)")
    else:
        assumed.append(f"{_money(monthly)} a month on both plans")
    old = simulate([debt] + list(also_on_old_card or []), monthly, today=today)

    def plan(rate_after: float) -> dict:
        new = Debt(offer.get("product") or "the new card", moved + fee, rate_after, promo_apr=promo,
                   promo_months=months)
        rest = Debt(debt.name, round(debt.balance - moved, 2), debt.apr, minimum=0)
        got = simulate([rest, new] + list(also_on_old_card or []), monthly, today=today)
        years = math.ceil(got["months"] / 12) if got["ok"] else math.ceil(MAX_MONTHS / 12)
        annual = float(offer.get("annual_fee") or 0) * years
        left = next((d["left"] for row in got["schedule"] if row["month"] == add_months(today, months).isoformat()[:7]
                     for d in row["debts"] if d["name"] == new.name), None)
        return {"interest": got["total_interest"], "annual_fees": round(annual, 2), "months": got["months"],
                "debt_free": got["debt_free"], "ok": got["ok"], "cost": round(got["total_interest"] + fee + annual, 2),
                "left_when_promo_ends": left}
    worst, best = plan(after_high), plan(after_low)
    if not old["ok"] and not worst["ok"]:
        raise ToolError(f"{_money(monthly)} a month never pays this off on either plan: try a bigger payment.")
    old_cost = old["total_interest"] if old["ok"] else None
    net = None if old_cost is None else round(old_cost - worst["cost"], 2)
    assumed += [f"the rate after the promotion is {after_high:g}%" + (f" (it could be {after_low:g}%)" if after_low
                                                                         != after_high else ""),
                "every payment on time (a late payment can end a promotion)",
                "no new purchases on the new card (they'd be charged its purchase rate)"]
    return {"card": debt.name, "balance": debt.balance, "apr": debt.apr, "offer": _offer_label(offer),
            "moved": moved, "fee": fee, "monthly": monthly, "promo_months": months, "promo_apr": promo,
            "needed_to_clear_in_time": round((moved + fee) / months, 2),
            "old_plan": {"interest": old["total_interest"], "months": old["months"], "debt_free": old["debt_free"],
                         "ok": old["ok"], "cost": old_cost},
            "transfer_plan": worst, "transfer_plan_if_lower_rate": best if after_low != after_high else None,
            "net_savings": net, "net_savings_best": None if old_cost is None else round(old_cost - best["cost"], 2),
            "worth_it": net is not None and net > 0, "assumptions": assumed}


def compare_transfer_tiers(debt: Debt, offer: dict, monthly: float | None = None, limit: float | None = None,
                           today: date | None = None) -> dict:
    """The transfer at the amounts a new card's limit could allow (the limit isn't known until the issuer approves
    it): the full balance and the usual first limits below it, or exactly what a known limit allows."""
    if limit:
        room = limit / (1 + float(offer.get("fee_pct") or 0) / 100)  # the fee goes on the new card too
        amounts = [round(min(debt.balance, room), 2)]
    else:
        amounts = sorted({round(min(debt.balance, t), 2) for t in TRANSFER_TIERS} | {round(debt.balance, 2)})
    monthly = monthly or reference_payment(debt)  # one payment for every amount, so they compare
    rows = [compare_transfer(debt, offer, monthly, a, today) for a in amounts]
    return {"by_amount": rows, "limit_known": bool(limit),
            "note": "" if limit else "The new card's credit limit isn't known until the issuer approves it, so this "
            "is worked out for several amounts; it may be less than you hope, and only part of the balance moves."}


def compare_loan(debts: list[Debt], offer: dict, today: date | None = None) -> dict:
    """A consolidation loan's whole cost vs the cards paid with the same monthly payment."""
    today = today or local_now().date()
    term = int(offer.get("term_months") or 0)
    rate = _num(offer.get("apr_high")) or _num(offer.get("apr_low"))
    if term <= 0 or rate is None:
        raise ToolError("I need the loan's APR and term (months) to work it out.")
    owed = round(sum(d.balance for d in debts), 2)
    orig = float(offer.get("origination_pct") or 0) / 100
    principal = round(owed / (1 - orig), 2) if orig < 1 else owed  # the fee comes out of what's paid out
    payment = round(amortized_payment(principal, rate, term), 2)
    loan_cost = round(payment * term - owed, 2)
    cards = simulate(debts, payment, today=today)
    minimums = simulate(debts, None, today=today)
    compared = "the same monthly payment"
    if not cards["ok"]:  # the loan's payment is below the cards' minimums: compare paying both off in the same time
        compared = f"paying the cards off in the same {term} months"
        lo, hi = payment, max(payment, owed)
        for _ in range(40):
            mid = (lo + hi) / 2
            got = simulate(debts, mid, today=today)
            if got["ok"] and got["months"] <= term:
                hi = mid
            else:
                lo = mid
        hi = math.ceil(hi * 100) / 100  # rounded up: never below the minimums it found
        cards = simulate(debts, hi, today=today)
        cards["payment"] = hi
    net = round(cards["total_interest"] - loan_cost, 2) if cards["ok"] else None
    card_minimum = sum(min(d.balance, max(d.minimum, minimum_rule(d.balance, d.balance * monthly_rate(d.apr))))
                       for d in debts)
    low = _num(offer.get("apr_low"))
    best = None
    if low is not None and low != rate:
        p2 = amortized_payment(principal, low, term)
        best = round(p2 * term - owed, 2)
    return {"owed": owed, "offer": _offer_label(offer), "apr": rate, "term_months": term,
            "origination_fee": round(principal - owed, 2), "borrow": principal, "monthly_payment": payment,
            "loan_total_cost": loan_cost, "loan_total_cost_if_lowest_rate": best,
            "compared_by": compared,
            "cards": {"interest": cards["total_interest"], "months": cards["months"], "debt_free": cards["debt_free"],
                      "ok": cards["ok"], "monthly_payment": cards.get("payment", payment)},
            "cards_minimums_only": {"interest": minimums["total_interest"], "debt_free": minimums["debt_free"]},
            "net_savings": net, "worth_it": net is not None and net > 0,
            "warning": "" if net is None or net > 0 else
            "The loan costs more in total than paying the cards the same way" + (
                ", even though its monthly payment is lower" if payment < card_minimum else "") + ".",
            "assumptions": [f"compared by {compared}",
                            f"the {orig * 100:g}% origination fee comes out of the loan, so you borrow {_money(principal)}"
                            if orig else "no origination fee", "the cards aren't used for new spending meanwhile"]}


def purchase_plan(price: float, offer: dict) -> dict:
    """A 0% purchase: what to pay a month to clear it in time, and what deferred interest would cost."""
    months = int(offer.get("intro_months") or 0)
    if months <= 0 or price <= 0:
        raise ToolError("I need the price and the offer's 0% months.")
    after = _num(offer.get("apr_high")) or _num(offer.get("apr_low")) or 0
    deferred = bool(offer.get("deferred"))
    back = round(price * ((1 + monthly_rate(after)) ** months - 1), 2) if deferred else 0
    return {"price": price, "offer": _offer_label(offer), "months": months, "monthly_to_clear": round(price / months, 2),
            "rate_after": after, "deferred_interest": deferred, "interest_if_not_cleared": back,
            "note": ("Deferred interest: if any of it is left when the promotion ends, interest for the whole period "
                     f"comes back (about {_money(back)}). Pay {_money(price / months)} a month." if deferred else
                     f"Pay {_money(price / months)} a month to clear it before the 0% ends; anything left then is "
                     f"charged {after:g}%. A 0% on purchases doesn't make an old balance interest-free.")}


def utilisation(cards: list[dict], moved: float = 0, fee: float = 0, new_limit: float | None = None) -> dict:
    """Per card and overall, and after a transfer (a new card's limit unknown: the least that allows it)."""
    rows = [c for c in cards if c.get("limit")]
    owed = sum(c["balance"] for c in rows)
    limits = sum(c["limit"] for c in rows)
    out = {"cards": [{"card": c["card"], "used": round(100 * c["balance"] / c["limit"])} for c in rows],
           "overall": round(100 * owed / limits) if limits else None}
    if moved:
        lim = new_limit or (moved + fee)
        out["after_transfer"] = {"overall": round(100 * (owed + fee) / (limits + lim)) if limits + lim else None,
                                 "new_card": round(100 * (moved + fee) / lim),
                                 "limit_assumed": not new_limit,
                                 "note": "A new card adds a hard inquiry and a new account; the overall share of "
                                         "limits used usually falls, the new card's own share starts high. No score "
                                         "change is promised."}
    return out


def _offer_label(o: dict) -> str:
    name = " ".join(x for x in (o.get("issuer") or "", o.get("product") or "") if x).strip() or "the offer"
    if o.get("kind") == "loan":
        return f"{name}: {o.get('apr_high') or o.get('apr_low')}% for {o.get('term_months')} months"
    fee = f", {o['fee_pct']:g}% fee" if o.get("fee_pct") else (", no transfer fee" if o.get("fee_pct") == 0 else "")
    return f"{name}: {o.get('intro_apr') or 0:g}% for {o.get('intro_months')} months{fee}"


# --- the owner's debts ------------------------------------------------------------------------------------------------
def record_aprs(memory: Memory, card_id: int, aprs: list[dict], source: str, day: str = "") -> int:
    """Rates read from the bank feed or a statement: kind, rate, balance it applies to, interest it charged, promo end."""
    _ready(memory)
    day = day or local_now().date().isoformat()
    n = 0
    for a in aprs:
        kind = PLAID_KINDS.get(str(a.get("kind") or a.get("apr_type") or ""), str(a.get("kind") or ""))
        rate = _num(a.get("rate", a.get("apr_percentage")))
        if kind not in KINDS or rate is None:
            continue
        old = memory.db.execute("SELECT rate FROM fin_debt_aprs WHERE card_id = ? AND kind = ?", (card_id, kind)).fetchone()
        memory.db.execute(
            "INSERT INTO fin_debt_aprs (card_id, kind, rate, balance, interest, promo_ends, rate_after, source, seen) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(card_id, kind) DO UPDATE SET rate = excluded.rate, "
            "balance = COALESCE(excluded.balance, balance), interest = COALESCE(excluded.interest, interest), "
            "promo_ends = CASE WHEN excluded.promo_ends != '' THEN excluded.promo_ends ELSE promo_ends END, "
            "rate_after = COALESCE(excluded.rate_after, rate_after), source = excluded.source, seen = excluded.seen",
            (card_id, kind, rate, _num(a.get("balance", a.get("balance_subject_to_apr"))),
             _num(a.get("interest", a.get("interest_charge_amount"))), str(a.get("promo_ends") or "")[:10],
             _num(a.get("rate_after")), source, day))
        if old is None or old["rate"] is None or abs(old["rate"] - rate) > 0.004:
            memory.db.execute("INSERT INTO fin_debt_apr_history (card_id, kind, rate, day, source) VALUES (?, ?, ?, ?, ?)",
                              (card_id, kind, rate, day, source))
        n += 1
    memory.db.commit()
    return n


def record_interest(memory: Memory, debt: str, month: str, amount: float, source: str) -> None:
    """Interest actually charged in a month; the bank feed's or a statement's figure wins over transactions."""
    _ready(memory)
    rank = {"transactions": 0, "statement": 1, "plaid": 2}
    old = memory.db.execute("SELECT source FROM fin_debt_interest WHERE debt = ? AND month = ?", (debt, month)).fetchone()
    if old is not None and rank.get(old["source"], 0) > rank.get(source, 0):
        return
    memory.db.execute("INSERT OR REPLACE INTO fin_debt_interest (debt, month, amount, source) VALUES (?, ?, ?, ?)",
                      (debt, month[:7], round(float(amount), 2), source))
    memory.db.commit()


def record_balance(memory: Memory, debt: str, balance: float, source: str, day: str = "") -> None:
    _ready(memory)
    memory.db.execute("INSERT OR REPLACE INTO fin_debt_balances (debt, day, balance, source) VALUES (?, ?, ?, ?)",
                      (debt, (day or local_now().date().isoformat())[:10], round(abs(float(balance)), 2), source))
    memory.db.commit()


def from_plaid(memory: Memory, card_id: int, credit: dict, balance: float | None) -> None:
    """One card from Plaid Liabilities: every APR with its balance and interest, the balance, the statement's interest."""
    aprs = [{"apr_type": a.get("apr_type"), "apr_percentage": a.get("apr_percentage"),
             "balance_subject_to_apr": a.get("balance_subject_to_apr"),
             "interest_charge_amount": a.get("interest_charge_amount")} for a in credit.get("aprs") or []]
    record_aprs(memory, card_id, aprs, "plaid")
    if balance is not None:
        record_balance(memory, f"card:{card_id}", abs(balance), "plaid")
    charged = [_num(a.get("interest_charge_amount")) for a in credit.get("aprs") or []]
    stmt = str(credit.get("last_statement_issue_date") or "")
    if stmt and any(c is not None for c in charged):
        record_interest(memory, f"card:{card_id}", stmt[:7], sum(c or 0 for c in charged), "plaid")


def from_statement(memory: Memory, card_id: int, found: dict) -> None:
    """A statement Claude read once: its rates (with promotional end dates) and the interest it charged."""
    aprs = [a for a in found.get("aprs") or [] if _num(a.get("rate")) is not None and a.get("kind") in KINDS]
    if aprs:
        record_aprs(memory, card_id, aprs, "statement", str(found.get("statement_date") or "")[:10])
    stmt = str(found.get("statement_date") or "")
    if stmt and _num(found.get("interest_charged")) is not None:
        record_interest(memory, f"card:{card_id}", stmt[:7], _num(found["interest_charged"]), "statement")
    if stmt and _num(found.get("statement_balance")) is not None:
        record_balance(memory, f"card:{card_id}", _num(found["statement_balance"]), "statement", stmt)


def _interest_from_transactions(memory: Memory, card: dict, months: int = 13) -> None:
    since = add_months(local_now().date().replace(day=1), -months).isoformat()
    # The bank feed often names the bank as the merchant of an interest charge ("Chase"): the bank's own text
    # (merchant_raw: "INTEREST CHARGE ON PURCHASES") and the feed's label (detail: "Interest charge") say what it is.
    for r in memory.db.execute(
            "SELECT substr(day, 1, 7) AS month, SUM(amount) AS amount FROM transactions WHERE day >= ? AND card IN (?, ?) "
            f"AND amount > 0 AND {INTEREST_SQL} GROUP BY month",
            (since, card["last4"] or "-", card["name"])).fetchall():
        record_interest(memory, f"card:{card['id']}", r["month"], r["amount"], "transactions")


def said_carrying(memory: Memory) -> dict:
    """What the owner said about a debt carrying a balance: {key: "yes" | "no"}."""
    try:
        return json.loads(memory.get(CARRIES_KEY) or "{}")
    except ValueError:
        return {}


def set_carrying(memory: Memory, card, carrying: bool | None) -> str:
    """The owner says a card does (or doesn't) carry a balance that is charged interest; None forgets what they said.
    For a card whose interest the bank feed doesn't show."""
    c = _card_id(memory, card)
    said = said_carrying(memory)
    if carrying is None:
        said.pop(f"card:{c['id']}", None)
    else:
        said[f"card:{c['id']}"] = "yes" if carrying else "no"
    memory.set(CARRIES_KEY, json.dumps(said))
    return (f"Noted: {c['name']} carries a balance that is charged interest." if carrying else
            f"Noted: {c['name']} is paid in full, so it isn't charged interest." if carrying is False else
            f"Forgotten: I'll go by {c['name']}'s statements and bank feed again.")


def note_payment(memory: Memory, card_id: int, statement, paid, paid_on: str = "", statement_date: str = "") -> None:
    """The last statement's balance and the last payment, from the bank feed: a payment far below the statement
    means the card carries a balance, even when the feed shows no interest line."""
    statement, paid = _num(statement), _num(paid)
    seen = json.loads(memory.get(PAYMENTS_KEY) or "{}")
    if statement is None or paid is None:
        seen.pop(str(card_id), None)
    else:
        seen[str(card_id)] = {"statement": statement, "paid": paid, "paid_on": str(paid_on or "")[:10],
                              "statement_date": str(statement_date or "")[:10]}
    memory.set(PAYMENTS_KEY, json.dumps(seen))


def _paid_far_less(memory: Memory, card_id: int, balance: float) -> str:
    """Why this card is taken as carrying a balance from its payments, or ''."""
    p = json.loads(memory.get(PAYMENTS_KEY) or "{}").get(str(card_id))
    if not p or p["statement"] < MIN_STATEMENT or p["paid"] >= p["statement"] * PAID_FAR_LESS or \
            balance < p["statement"] * 0.5:
        return ""
    return (f"its last payment ({_money(p['paid'])}) was far less than its last statement ({_money(p['statement'])}), "
            "so it is taken as carrying a balance")


def _aprs(memory: Memory, card_id: int) -> dict:
    return {r["kind"]: dict(r) for r in memory.db.execute("SELECT * FROM fin_debt_aprs WHERE card_id = ?", (card_id,))}


def accounts(memory: Memory, today: date | None = None) -> list[dict]:
    """Every debt: cards owing money (with every rate), loans the owner added, and student loans from the bank feed.
    A rate Buddy hasn't seen is unknown, never assumed."""
    _ready(memory)
    from .finance import Finance  # noqa: PLC0415
    today = today or local_now().date()
    fin = Finance(memory)
    out = []
    told = said_carrying(memory)
    for c in fin.cards():
        balance = fin.balance_now(c)
        if not balance or balance <= 0.005:
            continue
        _interest_from_transactions(memory, c)
        aprs = _aprs(memory, c["id"])
        purchase = aprs.get("purchase", {}).get("rate")
        if purchase is None and c["apr"]:
            purchase = c["apr"]  # the card calendar's rate (statement, bank feed or the owner)
        promo = aprs.get("promo")
        promo_live = bool(promo and promo.get("promo_ends") and promo["promo_ends"] >= today.isoformat())
        last = memory.db.execute("SELECT month, amount FROM fin_debt_interest WHERE debt = ? ORDER BY month DESC LIMIT 1",
                                 (f"card:{c['id']}",)).fetchone()
        year = memory.db.execute("SELECT COALESCE(SUM(amount), 0) FROM fin_debt_interest WHERE debt = ? AND month >= ?",
                                 (f"card:{c['id']}", add_months(today, -12).isoformat()[:7])).fetchone()[0]
        recent = last is not None and last["month"] >= add_months(today, -2).isoformat()[:7] and last["amount"] > 0
        said = told.get(f"card:{c['id']}")
        charged = recent or bool(aprs.get("purchase", {}).get("interest"))
        assumed = "" if charged or said else _paid_far_less(memory, c["id"], balance)
        why = ("an interest charge in the last two months" if charged else "you said so" if said == "yes" else assumed)
        try:  # the card's published rates (CardAPI, a confirmed match, while it is on): shown beside, never the owner's
            from .cardapi import published  # noqa: PLC0415
            pub = published(memory, c["id"])
        except Exception:  # noqa: BLE001
            pub = None
        out.append({"key": f"card:{c['id']}", "id": c["id"], "kind": "card", "name": c["name"], "issuer": c["issuer"],
                    "last4": c["last4"], "currency": c["currency"], "balance": round(balance, 2),
                    "limit": c["credit_limit"], "minimum": c["minimum_due"] or 0, "due_date": c.get("next_due") or "",
                    "apr": purchase, "apr_known": purchase is not None,
                    "aprs": {k: {"rate": v["rate"], "balance": v["balance"], "interest": v["interest"],
                                 "promo_ends": v["promo_ends"], "source": v["source"]} for k, v in aprs.items()},
                    "promo": {"rate": promo["rate"], "ends": promo["promo_ends"], "balance": promo["balance"],
                              "rate_after": promo["rate_after"] or purchase} if promo_live else None,
                    "carrying_balance": said != "no" and (charged or said == "yes" or bool(assumed)),
                    "carrying_because": "" if said == "no" else why, "carrying_assumed": bool(assumed and said != "no"),
                    "interest_last_month": round(last["amount"], 2) if recent else 0.0,
                    "interest_12_months": round(year, 2), "published": pub})
    for r in memory.db.execute("SELECT * FROM fin_debt_loans ORDER BY name"):
        out.append({"key": f"loan:{r['id']}", "id": r["id"], "kind": r["kind"], "name": r["name"], "issuer": r["lender"],
                    "last4": "", "currency": "USD", "balance": r["balance"], "limit": None, "minimum": r["minimum"] or 0,
                    "due_date": "", "apr": r["apr"], "apr_known": r["apr"] is not None, "aprs": {}, "promo": None,
                    "carrying_balance": True, "interest_last_month": 0.0, "interest_12_months": 0.0,
                    "installment": True})
    try:
        for l in memory.db.execute("SELECT * FROM fin_loans WHERE kind = 'student' AND balance > 0").fetchall():
            out.append({"key": f"plaid:{l['account_id']}", "id": l["account_id"], "kind": "student", "name": l["name"],
                        "issuer": l["institution"], "last4": l["last4"], "currency": l["currency"],
                        "balance": l["balance"], "limit": None, "minimum": l["next_payment"] or 0, "due_date": l["next_due"],
                        "apr": l["rate"], "apr_known": l["rate"] is not None, "aprs": {}, "promo": None,
                        "carrying_balance": True, "interest_last_month": 0.0, "interest_12_months": l["ytd_interest"] or 0,
                        "installment": True})
    except Exception:  # noqa: BLE001 - no bank feed tables yet
        pass
    return out


def _as_debt(a: dict, today: date) -> Debt:
    promo = a.get("promo")
    if promo:
        return Debt(a["name"], a["balance"], float(promo.get("rate_after") or a["apr"] or 0), minimum=a["minimum"],
                    promo_apr=float(promo["rate"] or 0), promo_months=months_until(today, promo["ends"]), key=a["key"])
    return Debt(a["name"], a["balance"], float(a["apr"] or 0), minimum=a["minimum"], key=a["key"],
                fixed=bool(a.get("installment")))


BANK_WORDS = {"bank", "national", "association", "card", "cards", "services", "financial", "usa", "n.a.", "na", "inc",
              "the", "of", "credit", "corp", "corporation", "company", "co", "fsb", "trust"}


def same_bank(a: str, b: str) -> bool:
    """Two issuer names for the same bank ("JPMorgan Chase Bank, N.A." and "Chase")."""
    words = lambda x: {w for w in re.findall(r"[a-z]+", str(x or "").lower()) if w not in BANK_WORDS and len(w) > 2}  # noqa: E731
    x, y = words(a), words(b)
    return bool(x and y and x & y) or ("american" in x and "amex" in y) or ("amex" in x and "american" in y)


def carried(memory: Memory, today: date | None = None) -> tuple[list[dict], list[dict]]:
    """(debts costing interest with a known rate, debts whose rate is unknown)."""
    today = today or local_now().date()
    rows = [a for a in accounts(memory, today) if a["carrying_balance"] or a.get("promo")]
    return [a for a in rows if a["apr_known"]], [a for a in rows if not a["apr_known"]]


def budget(memory: Memory) -> float | None:
    v = _num(memory.get(BUDGET_KEY))
    return v if v and v > 0 else None


def overview(memory: Memory, today: date | None = None) -> dict:
    """The debt picture: what's owed, the rates, interest now and over the last year, the forecast, promotions ending,
    and what Buddy still needs to know."""
    today = today or local_now().date()
    rows = accounts(memory, today)
    known, unknown = carried(memory, today)
    debts = [_as_debt(a, today) for a in known]
    owed = round(sum(a["balance"] for a in rows), 2)
    paying = [a for a in known]
    weighted = round(sum(a["balance"] * (a["promo"]["rate"] if a.get("promo") else a["apr"]) for a in paying)
                     / sum(a["balance"] for a in paying), 2) if paying else None
    this_month = round(sum(d.balance * monthly_rate(d.rate(1)) for d in debts), 2)
    actual_12 = round(sum(a["interest_12_months"] for a in rows if a["kind"] == "card"), 2)
    monthly = budget(memory)
    forecast = {"minimums_only": _brief(simulate(debts, None, today=today))}
    if monthly:
        forecast["your_budget"] = _brief(simulate(debts, monthly, memory.get(ORDER_KEY) and
                                                  json.loads(memory.get(ORDER_KEY)) or "avalanche", today=today))
        forecast["budget"] = monthly
    promos = [{"card": a["name"], "rate": a["promo"]["rate"], "ends": a["promo"]["ends"],
               "balance": a["promo"]["balance"] if a["promo"]["balance"] is not None else a["balance"],
               "months_left": payments_until(today, a["promo"]["ends"]),
               "monthly_to_clear": round((a["promo"]["balance"] or a["balance"]) / payments_until(today, a["promo"]["ends"]), 2),
               "rate_after": a["promo"]["rate_after"]} for a in rows if a.get("promo")]
    return {"owed": owed, "debts": rows, "carrying_interest": [a["name"] for a in known],
            "weighted_apr": weighted, "interest_this_month_estimate": this_month,
            "interest_a_year_at_this_rate": round(this_month * 12, 2), "interest_last_12_months_actual": actual_12,
            "forecast": forecast, "promotions": sorted(promos, key=lambda p: p["ends"]),
            "need": [f"{a['name']}: its interest rate isn't known yet. Share a statement or tell me the APR."
                     + (f" (The card's published purchase rate is {a['published']['purchase_apr']:g}%; yours may "
                        "differ.)" if (a.get("published") or {}).get("purchase_apr") else "")
                     for a in unknown],
            "utilisation": utilisation([{"card": a["name"], "balance": a["balance"], "limit": a["limit"]}
                                        for a in rows if a["kind"] == "card"]),
            "fed_averages": fed_averages(memory), "note": NOT_ADVICE}


def _brief(s: dict) -> dict:
    return {k: s.get(k) for k in ("ok", "why", "months", "total_interest", "interest_12_months", "debt_free",
                                  "minimums")}


def plan(memory: Memory, monthly: float | None = None, method: str = "avalanche", order: list[str] | None = None,
         today: date | None = None) -> dict:
    """A payoff plan for a monthly amount: avalanche, snowball and (when given) the owner's order, side by side."""
    today = today or local_now().date()
    known, unknown = carried(memory, today)
    monthly = monthly or budget(memory)
    if not known:
        return {"debts": [], "note": "No debt is costing interest with a known rate." + (
            " " + " ".join(f"{a['name']}'s rate isn't known yet." for a in unknown) if unknown else "")}
    debts = [_as_debt(a, today) for a in known]
    if not monthly:
        lows = simulate(debts, None, today=today)
        return {"needs": "How much a month can go to these debts? (I protect every minimum first.)",
                "minimums_only": _brief(lows), "debts": known}
    out = {"monthly": monthly, "debts": [{"name": a["name"], "balance": a["balance"], "apr": a["apr"],
                                          "promo": a.get("promo")} for a in known]}
    for name, how in (("highest_rate_first", "avalanche"), ("smallest_balance_first", "snowball")):
        got = simulate(debts, monthly, how, today=today)
        if not got["ok"] and got.get("why") == "less than the minimums":
            return {"note": f"{_money(monthly)} a month is less than the minimums ({_money(got['minimums'])}).",
                    "debts": known}
        out[name] = {**_brief(got), "by_debt": got["by_debt"], "schedule": got["schedule"][:24]}
    if order or method == "custom":
        got = simulate(debts, monthly, order or [], today=today)
        out["your_order"] = {**_brief(got), "order": order, "by_debt": got["by_debt"], "schedule": got["schedule"][:24]}
    a, s = out["highest_rate_first"], out["smallest_balance_first"]
    out["saves_with_highest_rate_first"] = round(s["total_interest"] - a["total_interest"], 2)
    out["minimums_only"] = _brief(simulate(debts, None, today=today))
    out["extra_saves"] = round(out["minimums_only"]["total_interest"] - a["total_interest"], 2) \
        if out["minimums_only"]["ok"] else None
    out["unknown_rates"] = [a["name"] for a in unknown]
    try:  # what the research library holds on paying down debt (picked by topic, nothing personal in it)
        from .researchlib import AREAS, evidence_for  # noqa: PLC0415
        out["what_research_says"] = evidence_for(memory, "debt repayment snowball avalanche", 3, AREAS["money"])
    except Exception:  # noqa: BLE001
        out["what_research_says"] = []
    return out


def set_budget(memory: Memory, monthly: float | None, order: list[str] | None = None) -> str:
    if monthly is None or monthly <= 0:
        memory.set(BUDGET_KEY, "")
        return "Cleared your monthly debt budget."
    memory.set(BUDGET_KEY, str(round(float(monthly), 2)))
    memory.set(ORDER_KEY, json.dumps(order) if order else "")
    decide(memory, "budget", "yes", f"{_money(monthly)} a month" + (f", order {', '.join(order)}" if order else ""))
    try:  # the path this amount gives is kept, so each month can be checked against it
        from . import payoff  # noqa: PLC0415
        payoff.remember(memory)
    except Exception:  # noqa: BLE001
        log.debug("couldn't keep the payoff path", exc_info=True)
    return f"Your debt budget is {_money(monthly)} a month" + (f", in your order: {', '.join(order)}" if order else
                                                               ", highest rate first") + "."


def _card_id(memory: Memory, what) -> dict:
    from .finance import Finance  # noqa: PLC0415
    fin = Finance(memory)
    w = str(what or "").strip().lower()
    cards = fin.cards()
    hit = [c for c in cards if w and (w == c["name"].lower() or (c["last4"] and c["last4"] == re.sub(r"\D", "", w)[-4:])
                                       or w in f"{c['issuer']} {c['name']}".lower())]
    if len(hit) == 1:
        return hit[0]
    if not hit:
        raise ToolError(f"No card matches \"{what}\". Your cards: " + ", ".join(c["name"] for c in cards[:10]))
    raise ToolError("Which one? " + ", ".join(f"{c['name']} ••{c['last4']}" for c in hit[:6]))


def set_apr(memory: Memory, card, kind: str, rate: float, promo_ends: str = "", rate_after: float | None = None) -> str:
    """The owner's word for a rate (or one off a statement screenshot)."""
    if kind not in KINDS:
        raise ToolError("Which rate: purchase, balance_transfer, cash_advance, penalty or promo?")
    if not 0 <= rate <= 60:
        raise ToolError("That doesn't look like an APR (0 to 60%).")
    if kind == "promo" and not promo_ends:
        raise ToolError("When does the promotional rate end?")
    c = _card_id(memory, card)
    record_aprs(memory, c["id"], [{"kind": kind, "rate": rate, "promo_ends": promo_ends, "rate_after": rate_after}], "you")
    if kind == "purchase":
        from .finance import Finance  # noqa: PLC0415
        Finance(memory).card(name=c["name"], issuer=c["issuer"], last4=c["last4"], apr=rate, source="told")
    return f"Saved: {c['name']} {KIND_NAMES[kind]} APR {rate:g}%" + (f" until {promo_ends}" if promo_ends else "") + "."


def add_loan(memory: Memory, name: str, balance: float, apr: float | None, minimum: float | None = None,
             kind: str = "personal", lender: str = "") -> str:
    _ready(memory)
    if not name or balance is None or balance <= 0:
        raise ToolError("I need the loan's name and what's still owed.")
    row = memory.db.execute("SELECT id FROM fin_debt_loans WHERE lower(name) = lower(?)", (name,)).fetchone()
    if row:
        memory.db.execute("UPDATE fin_debt_loans SET balance = ?, apr = COALESCE(?, apr), minimum = COALESCE(?, minimum), "
                          "updated_at = ? WHERE id = ?", (balance, apr, minimum, _now(), row["id"]))
        loan_id = row["id"]
    else:
        loan_id = memory.db.execute(
            "INSERT INTO fin_debt_loans (name, kind, lender, balance, apr, minimum, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name[:60], kind if kind in ("personal", "auto", "other") else "other", lender[:40], balance, apr, minimum,
             _now())).lastrowid
    memory.db.commit()
    record_balance(memory, f"loan:{loan_id}", balance, "you")
    return f"Saved {name}: {_money(balance)} owed" + (f" at {apr:g}%" if apr is not None else " (rate unknown)") + "."


# --- offers -----------------------------------------------------------------------------------------------------------
def add_offer(memory: Memory, offer: dict) -> dict:
    """An offer the owner received, or one Claude found on an issuer's own page (with its address and date)."""
    _ready(memory)
    kind = offer.get("kind")
    if kind not in ("balance_transfer", "purchase", "loan"):
        raise ToolError("Which kind: balance_transfer, purchase or loan?")
    if kind == "loan" and (not offer.get("term_months") or _num(offer.get("apr_high") or offer.get("apr_low")) is None):
        raise ToolError("A loan offer needs its APR and term.")
    if kind != "loan" and not offer.get("intro_months"):
        raise ToolError("How many months is the promotional rate for?")
    yours = bool(offer.get("yours"))
    source = "your offer" if yours else "issuer page"
    if not yours and not str(offer.get("url") or "").startswith("https://"):
        raise ToolError("An offer from an issuer's page needs that page's https address.")
    cur = memory.db.execute(
        "INSERT INTO fin_debt_offers (kind, issuer, product, intro_apr, intro_months, fee_pct, fee_min, apr_low, apr_high, "
        "annual_fee, origination_pct, term_months, deferred, conditions, source, url, as_of, expires, yours, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (kind, str(offer.get("issuer") or "")[:60], str(offer.get("product") or "")[:80], _num(offer.get("intro_apr")) or 0,
         offer.get("intro_months"), _num(offer.get("fee_pct")), _num(offer.get("fee_min")), _num(offer.get("apr_low")),
         _num(offer.get("apr_high")), _num(offer.get("annual_fee")), _num(offer.get("origination_pct")),
         offer.get("term_months"), int(bool(offer.get("deferred"))), str(offer.get("conditions") or "")[:400], source,
         str(offer.get("url") or "")[:300], str(offer.get("as_of") or local_now().date().isoformat())[:10],
         str(offer.get("expires") or "")[:10], int(yours), _now()))
    memory.db.commit()
    return dict(memory.db.execute("SELECT * FROM fin_debt_offers WHERE id = ?", (cur.lastrowid,)).fetchone())


def offers(memory: Memory, kind: str = "balance_transfer", limit: int = 12, today: date | None = None) -> list[dict]:
    """The offers on file, longest promotion and lowest fee first (loans: lowest rate), yours first; expired ones out."""
    _ready(memory)
    today = (today or local_now().date()).isoformat()
    rows = [dict(r) for r in memory.db.execute(
        "SELECT * FROM fin_debt_offers WHERE kind = ? AND (expires = '' OR expires >= ?) AND secured = 0",
        (kind, today))]
    if kind == "loan":
        rows.sort(key=lambda o: (-o["yours"], o["apr_high"] or o["apr_low"] or 99))
    else:
        rows.sort(key=lambda o: (-o["yours"], -(o["intro_months"] or 0), o["fee_pct"] or 0, o["apr_high"] or 99))
    return rows[:limit]


def _offer(memory: Memory, offer_id) -> dict:
    row = memory.db.execute("SELECT * FROM fin_debt_offers WHERE id = ?", (offer_id,)).fetchone() if offer_id else None
    if row is None:
        raise ToolError("No such offer. Say 'debt offers' to see them, or give the terms.")
    return dict(row)


# The CFPB's public card-terms survey is found and read by cfpb.py (its columns by name; fractions made percent).
def parse_cfpb(data: bytes) -> tuple[list[dict], str]:
    """The survey's promotional rates as offers (a balance transfer rate, an introductory purchase rate), or
    ([], why) when the layout isn't recognised. Only a plan that reports a promotion, with its rate and length:
    a rate the file doesn't state is never taken as 0%. Secured cards are left out."""
    from . import cfpb  # noqa: PLC0415
    plans, why = cfpb.plans(data)
    if not plans:
        return [], why
    out = []
    for p in plans:
        if p["secured"]:
            continue
        base = {"issuer": p["issuer"][:60], "product": p["name"][:80], "apr_low": p["apr_low"], "apr_high": p["apr_high"],
                "annual_fee": p["annual_fee"] or 0, "url": p["url"], "as_of": p["period"],
                "conditions": ("Available: " + p["offered"][:120]) if p["offered"] else ""}
        if p["transfer"]:
            t, note = p["transfer"], ""
            fee_pct = t["fee_pct"]
            if not t.get("fee_stated", fee_pct is not None):   # a fee the survey gives no figure for: never free
                fee_pct, note = ASSUMED_TRANSFER_FEE, f"Transfer fee not stated in the survey: {ASSUMED_TRANSFER_FEE:g}% assumed."
            elif fee_pct == 0 and not t["fee_min"]:
                note = "No balance transfer fee, the survey says."
            out.append({**base, "kind": "balance_transfer", "intro_months": t["months"], "intro_apr": t["apr"],
                        "fee_pct": fee_pct, "fee_min": t["fee_min"],
                        "conditions": " ".join(x for x in (note, base["conditions"]) if x)})
        if p["intro"]:
            out.append({**base, "kind": "purchase", "intro_months": p["intro"]["months"], "intro_apr": p["intro"]["apr"]})
    if not out:
        return [], "the survey file had no promotional offers in it"
    return out, ""


def cfpb_refresh(memory: Memory, fetch=None, today: date | None = None) -> dict:
    """Once a month: the CFPB survey's current file (found on its page), parsed, replacing the last one. Only a
    check that worked counts for the month: a failed one (the site down, no file found) is tried again the next
    day, so a bad day never leaves a month with no offers."""
    from . import gateway  # noqa: PLC0415
    _ready(memory)
    today = today or local_now().date()
    state = json.loads(memory.get(CFPB_KEY) or "{}")
    current = state.get("reader") == CFPB_READER              # offers read by an older reader are read again
    worked = current and state.get("status") in ("loaded", "up to date") and bool(state.get("rows"))
    if (worked and state.get("checked", "")[:7] == today.isoformat()[:7]) or state.get("tried") == today.isoformat():
        return state
    state["tried"] = today.isoformat()
    try:
        from . import cfpb  # noqa: PLC0415
        page = gateway.call_url(memory, "cfpb", [CFPB_PAGE], headers=cfpb.HEADERS, raw=True, fetch=fetch,
                                purpose="debt offers")
        url = cfpb.link(page.decode("utf-8", "replace") if isinstance(page, bytes) else str(page))
        if not url:
            state["status"] = "the survey page had no data file link"
        else:
            if url == state.get("url") and state.get("rows") and current:
                state.update(status="up to date", checked=today.isoformat())
            else:
                rows, why = parse_cfpb(gateway.call_url(memory, "cfpb", [url], headers=cfpb.HEADERS, raw=True,
                                                        fetch=fetch, purpose="debt offers"))
                if rows:
                    memory.db.execute("DELETE FROM fin_debt_offers WHERE source = 'cfpb'")
                    for o in rows:
                        memory.db.execute(
                            "INSERT INTO fin_debt_offers (kind, issuer, product, intro_apr, intro_months, fee_pct, fee_min, "
                            "apr_low, apr_high, annual_fee, conditions, source, url, as_of, created_at) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'cfpb', ?, ?, ?)",
                            (o["kind"], o["issuer"], o["product"], o["intro_apr"], o["intro_months"], o.get("fee_pct"),
                             o.get("fee_min"), o["apr_low"], o["apr_high"], o["annual_fee"], o["conditions"],
                             o["url"] or url, o["as_of"] or today.isoformat(), _now()))
                    memory.db.commit()
                    state.update(url=url, rows=len(rows), status="loaded", loaded=today.isoformat(),
                                 checked=today.isoformat(), reader=CFPB_READER)
                else:
                    state["status"] = why
    except Exception as e:  # noqa: BLE001 - a public source being down never breaks Buddy
        state["status"] = f"couldn't reach the CFPB ({type(e).__name__})"
    memory.set(CFPB_KEY, json.dumps(state))
    return state


def offers_loaded(memory: Memory) -> bool:
    state = json.loads(memory.get(CFPB_KEY) or "{}")
    return state.get("reader") == CFPB_READER and state.get("status") in ("loaded", "up to date") and bool(state.get("rows"))


def ensure_offers(memory: Memory, fetch=None, today: date | None = None) -> dict:
    """The federal survey's offers, loaded now when they aren't on file (a server just updated, a check that failed
    this morning, offers an older reader loaded). Called when the owner asks about a transfer or opens the plan, so
    the answer doesn't wait for the next day's round. At most one try an hour; BUDDY_DEBT_OFFERS_NOW=0 switches it
    off (the daily round still loads them)."""
    state = json.loads(memory.get(CFPB_KEY) or "{}")
    if offers_loaded(memory) or os.getenv("BUDDY_DEBT_OFFERS_NOW", "1") == "0":
        return state
    now = datetime.now(timezone.utc)
    try:
        if state.get("asked_at") and (now - datetime.fromisoformat(state["asked_at"])).total_seconds() < 3600:
            return state
    except ValueError:
        pass
    state["asked_at"] = now.isoformat()
    state.pop("tried", None)                                   # asked for now: today's earlier try doesn't hold it back
    memory.set(CFPB_KEY, json.dumps(state))
    return cfpb_refresh(memory, fetch, today)


def fed_refresh(memory: Memory, env=None, fetch=None, today: date | None = None) -> dict:
    """Once a month: the Federal Reserve's average rates (FRED) for card plans and 24-month personal loans."""
    from .market_school import fred  # noqa: PLC0415
    today = today or local_now().date()
    state = json.loads(memory.get(FED_KEY) or "{}")
    if state.get("checked", "")[:7] == today.isoformat()[:7] or state.get("tried") == today.isoformat():
        return state
    state["tried"] = today.isoformat()                         # a failed try is made again the next day
    failed = ""
    for name, series in FRED_SERIES.items():
        try:
            got = fred(memory, series, limit=1, env=env, fetch=fetch)
        except Exception as e:  # noqa: BLE001 - no key, or FRED down: the averages just aren't shown
            failed = str(e)[:200]
            break
        if got:
            state[name] = {"rate": got[0][1], "as_of": got[0][0], "series": series}
    if failed:
        state["status"] = failed
    else:
        state.pop("status", None)
        state["checked"] = today.isoformat()
    memory.set(FED_KEY, json.dumps(state))
    return state


def fed_averages(memory: Memory) -> dict:
    state = json.loads(memory.get(FED_KEY) or "{}")
    return {k: v for k, v in state.items() if k in FRED_SERIES}


# --- transfers, loans and purchases for the owner's own debts --------------------------------------------------------
def _terms(args: dict) -> dict:
    keys = ("kind", "issuer", "product", "intro_apr", "intro_months", "fee_pct", "fee_min", "apr_low", "apr_high",
            "annual_fee", "origination_pct", "term_months", "deferred")
    return {k: args[k] for k in keys if args.get(k) not in (None, "")}


def transfer_for(memory: Memory, card, offer: dict, monthly: float | None = None, limit: float | None = None,
                 today: date | None = None) -> dict:
    today = today or local_now().date()
    a = _debt_named(memory, card, today)
    if not a["apr_known"]:
        raise ToolError(f"I don't know {a['name']}'s interest rate yet: share a statement or tell me the APR.")
    debt = _as_debt(a, today)
    got = compare_transfer_tiers(debt, offer, monthly, limit, today)
    same = same_bank(offer.get("issuer"), a["issuer"])
    got["eligibility"] = (["Most issuers don't allow a transfer between their own cards: this offer is from the same "
                           "bank as the card."] if same else []) + [
        "Approval, the credit limit and the rate are the issuer's decision; applying adds a hard inquiry.",
        "Transfers usually must be made within a set time of opening the card (often 60 to 120 days)."]
    full = got["by_amount"][-1]
    cards = [x for x in accounts(memory, today) if x["kind"] == "card"]
    got["utilisation"] = utilisation([{"card": x["name"], "balance": x["balance"], "limit": x["limit"]} for x in cards],
                                     full["moved"], full["fee"], limit)
    got["note"] = (got.get("note") or "") + " " + NOT_ADVICE
    return got


def _debt_named(memory: Memory, what, today: date) -> dict:
    rows = accounts(memory, today)
    w = str(what or "").strip().lower()
    hit = [a for a in rows if w and (w == a["name"].lower() or w == a["key"] or (a["last4"] and a["last4"] == w[-4:])
                                     or w in f"{a['issuer']} {a['name']}".lower())]
    if len(hit) == 1:
        return hit[0]
    if not hit:
        raise ToolError(f"No debt matches \"{what}\". Your debts: " + ", ".join(a["name"] for a in rows[:10]))
    raise ToolError("Which one? " + ", ".join(a["name"] for a in hit[:6]))


def loan_for(memory: Memory, offer: dict, which: list[str] | None = None, today: date | None = None) -> dict:
    today = today or local_now().date()
    known, unknown = carried(memory, today)
    rows = [a for a in known if a["kind"] == "card"]
    if which:
        rows = [_debt_named(memory, w, today) for w in which]
    if not rows:
        raise ToolError("No card debt with a known rate to consolidate.")
    got = compare_loan([_as_debt(a, today) for a in rows], offer, today)
    avg = fed_averages(memory).get("personal_24m")
    if avg:
        got["national_average_24_month_loan"] = avg
    got["unknown_rates"] = [a["name"] for a in unknown]
    got["note"] = NOT_ADVICE
    return got


def best_transfers(memory: Memory, today: date | None = None, k: int = 3) -> list[dict]:
    """For each card costing interest, the offers on file that save the most (worked out at the full balance and,
    since the limit isn't known, at the amounts a first limit often allows)."""
    today = today or local_now().date()
    known, _ = carried(memory, today)
    out = []
    pool = offers(memory, "balance_transfer", 40, today)
    for a in [x for x in known if x["kind"] == "card" and not x.get("promo") and (x["apr"] or 0) >= 10]:
        rows = []
        for o in pool:
            if same_bank(o["issuer"], a["issuer"]):
                continue  # same bank: usually not allowed
            try:
                got = compare_transfer_tiers(_as_debt(a, today), o, None, None, today)
            except ToolError:
                continue
            full = got["by_amount"][-1]
            if full["net_savings"] and full["net_savings"] > 0:
                rows.append({"offer_id": o["id"], "offer": full["offer"], "source": o["source"], "url": o["url"],
                             "as_of": o["as_of"], "yours": bool(o["yours"]), "net_savings_full_balance": full["net_savings"],
                             "by_amount": [{"moved": r["moved"], "net_savings": r["net_savings"]} for r in got["by_amount"]],
                             "monthly": full["monthly"], "fee": full["fee"], "months": full["transfer_plan"]["months"]})
        rows.sort(key=lambda r: -r["net_savings_full_balance"])
        if rows:
            out.append({"card": a["name"], "balance": a["balance"], "apr": a["apr"], "best": rows[:k]})
    return out


# --- asking for a lower rate (the owner calls; Buddy prepares and records) -----------------------------------------
def negotiation_candidates(memory: Memory, today: date | None = None) -> list[dict]:
    today = today or local_now().date()
    known, _ = carried(memory, today)
    avg = (fed_averages(memory).get("cards_charged") or {}).get("rate")
    out = []
    for a in [x for x in known if x["kind"] == "card" and not x.get("promo")]:
        if (a["apr"] or 0) < min(NEGOTIATE_FROM, avg or NEGOTIATE_FROM):
            continue
        late = memory.db.execute(
            "SELECT COUNT(*) FROM transactions WHERE card IN (?, ?) AND day >= ? AND (lower(merchant) LIKE '%late fee%' "
            "OR lower(COALESCE(merchant_raw, '')) LIKE '%late fee%')",
            (a["last4"] or "-", a["name"], add_months(today, -12).isoformat())).fetchone()[0]
        debt = _as_debt(a, today)
        base = simulate([debt], None, today=today)["interest_12_months"]
        save = {}
        for cut in (3, 5, 10):
            lower = Debt(debt.name, debt.balance, max(0.0, debt.apr - cut), debt.minimum)
            save[f"{cut}_points_lower"] = round(base - simulate([lower], None, today=today)["interest_12_months"], 2)
        out.append({"card": a["name"], "issuer": a["issuer"], "apr": a["apr"], "balance": a["balance"],
                    "late_fees_last_12_months": late, "national_average": avg,
                    "a_year_saved_if": save, "good_case": late == 0})
    return sorted(out, key=lambda c: -c["a_year_saved_if"]["5_points_lower"])


def script(memory: Memory, card, today: date | None = None) -> dict:
    """What to say when the owner calls their card company to ask for a lower rate, with their own numbers."""
    today = today or local_now().date()
    a = _debt_named(memory, card, today)
    if not a["apr_known"]:
        raise ToolError(f"I don't know {a['name']}'s rate yet: share a statement or tell me the APR first.")
    cand = next((c for c in negotiation_candidates(memory, today) if c["card"] == a["name"]), None)
    late = cand["late_fees_last_12_months"] if cand else 0
    offer = next(iter(offers(memory, "balance_transfer", 1, today)), None)
    avg = (fed_averages(memory).get("cards_charged") or {}).get("rate")
    lines = [f"Hi, I'm calling about my {a['name']} card. My APR is {a['apr']:g}%, and I'd like to ask for a lower rate."]
    if late == 0:
        lines.append("I've paid on time and I'd like to keep the card.")
    if avg:
        lines.append(f"The national average for cards charging interest is about {avg:g}%.")
    if offer:
        lines.append(f"I've seen offers like {_offer_label(offer)}, and I'm deciding whether to move my balance.")
    lines += ["What's the lowest rate you can offer me? If not a permanent cut, is there a temporary lower rate or a "
              "hardship program?", "Thank you. Could you confirm the new rate, when it starts, and whether it's "
              "permanent?"]
    return {"card": a["name"], "apr": a["apr"], "balance": a["balance"],
            "call": "the number on the back of your card or in the issuer's app (never one from an email or a search ad)",
            "say": lines, "a_year_saved_if": (cand or {}).get("a_year_saved_if"),
            "tips": ["Be polite and brief; ask for a supervisor or the retention team if the first answer is no.",
                     "Don't agree to anything that needs a new application or a balance transfer fee without checking "
                     "the numbers with me first.", "Tell me what they said, and I'll track it."],
            "after": "Say e.g. \"Chase lowered my Freedom to 19.99%\" or \"they said no\"; Buddy records it and checks "
                     "the next statement."}


def record_negotiation(memory: Memory, card, outcome: str, new_rate: float | None = None,
                       asked_rate: float | None = None, months: int | None = None, note: str = "",
                       today: date | None = None) -> str:
    today = today or local_now().date()
    a = _debt_named(memory, card, today)
    if a["kind"] != "card" or not a["apr_known"]:
        raise ToolError("I need the card's current rate first (a statement or tell me).")
    if outcome not in ("lowered", "refused", "promo", "asked"):
        raise ToolError("What happened: lowered, refused, promo (a temporary lower rate) or asked (waiting)?")
    if outcome in ("lowered", "promo") and new_rate is None:
        raise ToolError("What's the new rate?")
    memory.db.execute(
        "INSERT INTO fin_debt_negotiations (card_id, card, old_rate, asked_rate, new_rate, outcome, months, day, note) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (a["id"], a["name"], a["apr"], asked_rate, new_rate, outcome, months, today.isoformat(), note[:300]))
    memory.db.commit()
    decide(memory, f"negotiate:{a['key']}", "done", f"{outcome} {new_rate if new_rate is not None else ''}".strip())
    if outcome == "lowered":  # forecasts use the new rate now; the bank feed confirms it later
        record_aprs(memory, a["id"], [{"kind": "purchase", "rate": new_rate}], "you", today.isoformat())
    elif outcome == "promo":
        record_aprs(memory, a["id"], [{"kind": "promo", "rate": new_rate, "rate_after": a["apr"], "promo_ends":
                                       add_months(today, months or 12).isoformat(), "balance": a["balance"]}], "you",
                    today.isoformat())
    if outcome == "refused":
        return (f"Noted: {a['name']} stays at {a['apr']:g}%. A 0% balance transfer may be the next step: say "
                "\"compare a balance transfer\".")
    if outcome == "asked":
        return f"Noted: you asked {a['name']} for a lower rate. Tell me what they decide."
    save = round(a["balance"] * (monthly_rate(a["apr"]) - monthly_rate(new_rate)) * 12, 2)
    return (f"Recorded: {a['name']} from {a['apr']:g}% to {new_rate:g}%" + (f" for {months} months" if months else "")
            + f". On today's balance that's about {_money(save)} less interest a year. I'll count it as saved once your "
            "bank feed or next statement shows the new rate.")


def record_transfer(memory: Memory, to_card, amount: float, fee: float, promo_rate: float, promo_ends: str,
                    from_card=None, rate_after: float | None = None, today: date | None = None) -> str:
    """The owner moved a balance (Buddy never does): the new card's promotion, and the interest it avoids from now."""
    today = today or local_now().date()
    to = _card_id(memory, to_card)
    old_rate = 0.0
    src = None
    if from_card:
        f = _debt_named(memory, from_card, today)
        src, old_rate = f["id"], float(f["apr"] or 0)
    if not old_rate:
        raise ToolError("Which card did it come from (and its rate)? That's what the savings are measured against.")
    if amount <= 0 or not promo_ends:
        raise ToolError("I need the amount moved and when the promotional rate ends.")
    memory.db.execute("INSERT INTO fin_debt_transfers (from_card, to_card, amount, fee, old_rate, promo_rate, promo_ends, "
                      "day) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                      (src, to["id"], amount, fee, old_rate, promo_rate, promo_ends, today.isoformat()))
    memory.db.commit()
    record_aprs(memory, to["id"], [{"kind": "promo", "rate": promo_rate, "promo_ends": promo_ends, "balance": amount + fee,
                                    "rate_after": rate_after}], "transfer")
    decide(memory, f"transfer:card:{src}", "done", f"{_money(amount)} to {to['name']}")
    return (f"Recorded: {_money(amount)} moved to {to['name']} at {promo_rate:g}% until {promo_ends}, fee {_money(fee)}. "
            f"To clear it in time: {_money((amount + fee) / payments_until(today, promo_ends))} a month. I'll "
            "remind you before it ends and count the interest avoided once your bank feed shows the balance.")


def track(memory: Memory, today: date | None = None) -> int:
    """Interest avoided each month by a lower rate or a transfer the owner made: verified when the bank feed shows
    the new rate (a lowered rate) or the balance on the new card (a transfer); reported otherwise. Fees counted once."""
    _ready(memory)
    today = today or local_now().date()
    month = today.isoformat()[:7]
    n = 0
    for r in memory.db.execute("SELECT * FROM fin_debt_negotiations WHERE outcome IN ('lowered', 'promo')").fetchall():
        if r["day"][:7] >= month:
            continue  # from the month after the call
        if r["outcome"] == "promo" and r["months"] and add_months(date.fromisoformat(r["day"]), r["months"]).isoformat()[:7] < month:
            continue
        rates = _aprs(memory, r["card_id"]).get("purchase", {})
        verified = rates.get("source") in ("plaid", "statement") and rates.get("rate") is not None and \
            abs(rates["rate"] - r["new_rate"]) < 0.01 and rates.get("seen", "") >= r["day"]
        bal = _balance_in(memory, f"card:{r['card_id']}", month)
        if bal is None:
            continue
        avoided = bal * (monthly_rate(r["old_rate"]) - monthly_rate(r["new_rate"]))
        n += _avoided(memory, "negotiation", r["id"], month, avoided, 0, verified)
    for t in memory.db.execute("SELECT * FROM fin_debt_transfers").fetchall():
        if t["day"][:7] >= month or (t["promo_ends"] and t["promo_ends"][:7] < month):
            continue
        bal = _balance_in(memory, f"card:{t['to_card']}", month)
        verified = bal is not None and memory.db.execute(
            "SELECT 1 FROM fin_debt_balances WHERE debt = ? AND source IN ('plaid', 'statement') AND day >= ?",
            (f"card:{t['to_card']}", t["day"])).fetchone() is not None
        bal = min(bal if bal is not None else t["amount"] + t["fee"], t["amount"] + t["fee"])
        avoided = bal * (monthly_rate(t["old_rate"]) - monthly_rate(t["promo_rate"]))
        first = memory.db.execute("SELECT 1 FROM fin_debt_avoided WHERE kind = 'transfer' AND ref = ?",
                                  (t["id"],)).fetchone() is None
        n += _avoided(memory, "transfer", t["id"], month, avoided, t["fee"] if first else 0, verified)
    return n


def _balance_in(memory: Memory, debt: str, month: str) -> float | None:
    r = memory.db.execute("SELECT AVG(balance) FROM fin_debt_balances WHERE debt = ? AND substr(day, 1, 7) = ?",
                          (debt, month)).fetchone()[0]
    if r is None:
        r = memory.db.execute("SELECT balance FROM fin_debt_balances WHERE debt = ? AND day < ? ORDER BY day DESC LIMIT 1",
                              (debt, month + "-01")).fetchone()
        r = r[0] if r else None
    return r


def _avoided(memory: Memory, kind: str, ref: int, month: str, avoided: float, fees: float, verified: bool) -> int:
    old = memory.db.execute("SELECT fees FROM fin_debt_avoided WHERE kind = ? AND ref = ? AND month = ?",
                            (kind, ref, month)).fetchone()
    memory.db.execute("INSERT OR REPLACE INTO fin_debt_avoided (kind, ref, month, avoided, fees, verified) VALUES "
                      "(?, ?, ?, ?, ?, ?)", (kind, ref, month, round(max(0.0, avoided), 2),
                                             old["fees"] if old else fees, int(verified)))
    memory.db.commit()
    return 1


def savings(memory: Memory, today: date | None = None) -> dict:
    """Interest paid, interest avoided (verified by the bank feed, or reported), fees paid for it, and what's still
    possible: kept apart, and a projection is never counted as saved."""
    _ready(memory)
    today = today or local_now().date()
    track(memory, today)
    rows = memory.db.execute("SELECT kind, SUM(avoided) a, SUM(fees) f, verified FROM fin_debt_avoided "
                             "GROUP BY kind, verified").fetchall()
    ver = {"avoided": 0.0, "fees": 0.0}
    rep = {"avoided": 0.0, "fees": 0.0}
    for r in rows:
        box = ver if r["verified"] else rep
        box["avoided"] += r["a"] or 0
        box["fees"] += r["f"] or 0
    paid = memory.db.execute("SELECT COALESCE(SUM(amount), 0) FROM fin_debt_interest WHERE month >= ?",
                             (add_months(today, -12).isoformat()[:7],)).fetchone()[0]
    possible = sum(b["best"][0]["net_savings_full_balance"] for b in best_transfers(memory, today, 1))
    return {"interest_paid_last_12_months": round(paid, 2),
            "verified": {"interest_avoided": round(ver["avoided"], 2), "fees_paid": round(ver["fees"], 2),
                         "net": round(ver["avoided"] - ver["fees"], 2)},
            "reported_not_yet_verified": {"interest_avoided": round(rep["avoided"], 2), "fees_paid": round(rep["fees"], 2),
                                          "net": round(rep["avoided"] - rep["fees"], 2)},
            "possible_from_offers_on_file": round(possible, 2),
            "note": "Verified: your bank feed or a statement shows the new rate or balance. Reported: from what you told "
                    "me, not yet seen in the bank feed. Possible: a projection, never counted as saved."}


# --- promotions ending, and one ranked list of savings ---------------------------------------------------------------
def alerts(memory: Memory, today: date | None = None) -> list[str]:
    """A promotional rate ending in 60, 30 or 7 days, once each: what's left, what clears it, what it'll cost after."""
    today = today or local_now().date()
    out = []
    for p in overview(memory, today)["promotions"]:
        days = (date.fromisoformat(p["ends"][:10]) - today).days
        due = next((t for t in sorted(PROMO_ALERT_DAYS) if days <= t), None)  # the nearest one
        if due is None or days < 0:
            continue
        key = f"debt:promo_told:{p['card']}:{p['ends']}:{due}"
        if memory.get(key):
            continue
        memory.set(key, today.isoformat())
        left = p["balance"] or 0
        after = p.get("rate_after")
        cost = f" After that, {after:g}% on what's left: about {_money(left * monthly_rate(after))} a month." if after else ""
        out.append(f"💳 {p['card']}'s {p['rate']:g}% rate ends {p['ends']} ({days} days): about {_money(left)} left. "
                   f"Paying {_money(left / max(1, p['months_left']))} a month clears it in time.{cost}")
    return out


CONFIDENCE = {"high": 1.0, "medium": 0.7, "low": 0.4}


def opportunities(memory: Memory, today: date | None = None) -> dict:
    """Central savings: debt, subscriptions, fees and rewards in one list, ranked by net yearly impact times
    confidence; each says the situation, the action, the impact, how it was worked out, the assumptions, the source,
    the risks, eligibility, confidence, what approval it needs and how Buddy will check it happened."""
    today = today or local_now().date()
    out = []
    known, unknown = carried(memory, today)
    for b in best_transfers(memory, today, 1):
        best = b["best"][0]
        years = max(1.0, best["months"] / 12)
        out.append({"key": f"transfer:{next(a['key'] for a in known if a['name'] == b['card'])}", "area": "debt",
                    "what": f"Move {b['card']}'s balance to a 0% card",
                    "situation": f"{b['card']} owes {_money(b['balance'])} at {b['apr']:g}%.",
                    "action": f"Apply for {best['offer']} and transfer the balance; pay {_money(best['monthly'])} a month.",
                    "impact": best["net_savings_full_balance"], "impact_per": "over the payoff",
                    "yearly": round(best["net_savings_full_balance"] / years, 2),
                    "method": "Old plan interest minus (transfer fee + interest during and after the promotion + annual "
                              "fees), same monthly payment, in Buddy's tested calculator.",
                    "assumptions": ["the full balance moves (the limit decides: "
                                    + ", ".join(f"{_money(x['moved'])} → {_money(x['net_savings'])}" for x in best["by_amount"])
                                    + ")", "every payment on time", "no new purchases on the new card"],
                    "sources": [f"{best['source']}, {best['as_of']}" + (f": {best['url']}" if best["url"] else "")],
                    "risks": "A hard inquiry; a late payment can end the promotion; the fee is paid up front.",
                    "eligibility": "Approval and the limit are the issuer's decision; not from the same bank.",
                    "confidence": "medium" if best["yours"] else "low",
                    "approval": "You apply and transfer (Buddy never does); tell Buddy when it's done.",
                    "verify": "The new card's balance and rate in your bank feed; interest avoided counted monthly."})
    for c in negotiation_candidates(memory, today):
        save = c["a_year_saved_if"]["5_points_lower"]
        out.append({"key": f"negotiate:card:{_card_key(memory, c['card'])}", "area": "debt",
                    "what": f"Ask {c['issuer'] or c['card']} for a lower rate", "situation":
                    f"{c['card']} charges {c['apr']:g}%" + (f" (national average {c['national_average']:g}%)"
                                                           if c["national_average"] else "") + ".",
                    "action": "Call the number on the back of the card with Buddy's script.", "impact": save,
                    "impact_per": "a year, if 5 points lower", "yearly": save,
                    "method": "Next 12 months' interest at today's rate vs 5 points lower, minimum payments.",
                    "assumptions": ["the issuer agrees to 5 points lower (3 points: "
                                    f"{_money(c['a_year_saved_if']['3_points_lower'])})", "today's balance"],
                    "sources": ["your card's rate (bank feed or statement)"] + (["FRED: national average card rate"]
                                                                                if c["national_average"] else []),
                    "risks": "None to ask; they may say no.", "eligibility": "Works best with on-time payments" + (
                        "" if c["good_case"] else f" ({c['late_fees_last_12_months']} late fees in the last year)"),
                    "confidence": "low", "approval": "You make the call.",
                    "verify": "The new rate in your bank feed or next statement."})
    if budget(memory) and known:
        p = plan(memory, today=today)
        if p.get("saves_with_highest_rate_first", 0) > 0:
            out.append({"key": "payoff:avalanche", "area": "debt", "what": "Pay the highest rate first",
                        "situation": f"{_money(budget(memory))} a month goes to your debts.",
                        "action": "Pay every minimum, then the rest to the highest rate.",
                        "impact": p["saves_with_highest_rate_first"], "impact_per": "over the payoff",
                        "yearly": round(p["saves_with_highest_rate_first"] / max(1, p["highest_rate_first"]["months"] / 12), 2),
                        "method": "Month-by-month payoff, highest rate first vs smallest balance first.",
                        "assumptions": ["the budget every month", "no new borrowing"], "sources": ["your debts"],
                        "risks": "None.", "eligibility": "—", "confidence": "high",
                        "approval": "Your payments (Buddy never pays).",
                        "verify": "Balances in your bank feed each week."})
    for a in unknown:
        out.append({"key": f"need:{a['key']}", "area": "debt", "what": f"Tell Buddy {a['name']}'s interest rate",
                    "situation": f"{a['name']} owes {_money(a['balance'])} at a rate Buddy doesn't know.",
                    "action": "Share a statement or say the APR.", "impact": None, "impact_per": "unknown",
                    "yearly": 0, "method": "—", "assumptions": [], "sources": [], "risks": "None.",
                    "eligibility": "—", "confidence": "high", "approval": "None.", "verify": "—"})
    try:
        from .review import Review  # noqa: PLC0415
        r = Review(memory).compute("last_month", today)
        carrying = {a["name"] for a in known}
        for o in r.get("opportunities") or []:
            if o["what"].startswith("Interest on "):
                continue  # the debt lines above cover it
            note = ""
            if o["what"].startswith("Rewards on") and carrying:
                note = " Interest on a card carrying a balance costs more than its rewards: pay that first."
            out.append({"key": f"review:{o['what']}", "area": "spending", "what": o["what"], "situation": o["do"],
                        "action": o["do"] + note, "impact": o["yearly"], "impact_per": "a year", "yearly": o["yearly"],
                        "method": "Buddy's monthly money review (your transactions).", "assumptions": ["last month's pattern"],
                        "sources": ["your transactions"], "risks": "—", "eligibility": "—", "confidence": "medium",
                        "approval": "Your decision; cancelling a subscription asks for your yes.",
                        "verify": "The charge stops or the spending falls in your transactions."})
    except Exception:  # noqa: BLE001 - no review yet
        log.debug("money review unavailable for the savings ranking", exc_info=True)
    if not known:  # rewards come after interest: a new card only when nothing carries a balance
        try:
            from .cardapi import best_new  # noqa: PLC0415
            top = (best_new(memory, today, 1).get("cards") or [None])[0]
        except Exception:  # noqa: BLE001
            top = None
        if top:
            out.append({"key": f"newcard:{top['slug']}", "area": "rewards", "what": f"Add {top['card']}",
                        "situation": "Your spending earns less on some kinds than this card would.",
                        "action": f"Consider applying for {top['card']}; use it for "
                                  f"{', '.join(top['where_it_wins']) or 'what it earns most on'}.",
                        "impact": top["extra_a_year"], "impact_per": "a year, after its annual fee",
                        "yearly": top["extra_a_year"],
                        "method": "Its published earn rates on your last 12 months' spending by kind, minus the "
                                  "best of your own cards and its annual fee.",
                        "assumptions": ["you spend like the last 12 months", "you use it where it wins"],
                        "sources": [f"{top.get('catalog') or 'CardAPI catalog'}, read {top['verified']}" +
                                    (f": {top['page']}" if top["page"] else "")],
                        "risks": "A hard inquiry and a new account; rewards only pay if every statement is paid in full.",
                        "eligibility": f"Credit score from {top['credit_score_min']}" if top.get("credit_score_min")
                        else "The issuer decides approval.",
                        "confidence": "medium", "approval": "You apply (Buddy never does).",
                        "verify": "The card in your bank feed, and its rewards on statements."})
    told = {r["what"]: r["answer"] for r in memory.db.execute(
        "SELECT what, answer FROM fin_debt_decisions WHERE id IN (SELECT MAX(id) FROM fin_debt_decisions GROUP BY what)")}
    for o in out:
        o["decided"] = told.get(o["key"], "")
    out = [o for o in out if o["decided"] not in ("no", "done")]
    out.sort(key=lambda o: (-(o["yearly"] or 0) * CONFIDENCE.get(o["confidence"], 0.5), o["what"]))
    return {"opportunities": out, "note": NOT_ADVICE}


def _card_key(memory: Memory, name: str) -> int:
    r = memory.db.execute("SELECT id FROM fin_cards WHERE name = ?", (name,)).fetchone()
    return r["id"] if r else 0


def decide(memory: Memory, what: str, answer: str, detail: str = "") -> dict:
    """The owner's answer to a recommendation (yes, not now, no, done): kept as the approval record."""
    _ready(memory)
    if answer not in ("yes", "not_now", "no", "done"):
        raise ToolError("yes, not_now, no or done?")
    memory.db.execute("INSERT INTO fin_debt_decisions (what, detail, answer, day) VALUES (?, ?, ?, ?)",
                      (str(what)[:120], str(detail)[:300], answer, _now()))
    memory.db.commit()
    return {"what": what, "answer": answer}


def decisions(memory: Memory, limit: int = 50) -> list[dict]:
    _ready(memory)
    return [dict(r) for r in memory.db.execute("SELECT * FROM fin_debt_decisions ORDER BY id DESC LIMIT ?", (limit,))]


KEEP_MONTHS = 24  # weekly balances and monthly interest, then deleted


def purge(memory: Memory, today: date | None = None) -> int:
    """Old weekly balances and monthly interest (KEEP_MONTHS), and everything kept for a card or loan the owner
    removed."""
    _ready(memory)
    today = today or local_now().date()
    cut = add_months(today, -KEEP_MONTHS).isoformat()
    db = memory.db
    n = db.execute("DELETE FROM fin_debt_balances WHERE day < ?", (cut,)).rowcount
    n += db.execute("DELETE FROM fin_debt_interest WHERE month < ?", (cut[:7],)).rowcount
    cards = "(SELECT id FROM fin_cards)"
    for table, col in (("fin_debt_aprs", "card_id"), ("fin_debt_apr_history", "card_id"),
                       ("fin_debt_negotiations", "card_id"), ("fin_debt_transfers", "to_card")):
        n += db.execute(f"DELETE FROM {table} WHERE {col} NOT IN {cards}").rowcount  # nosec B608 - fixed names
    for table in ("fin_debt_balances", "fin_debt_interest"):
        n += db.execute(f"DELETE FROM {table} WHERE (debt LIKE 'card:%' AND CAST(substr(debt, 6) AS INTEGER) NOT IN "
                        f"{cards}) OR (debt LIKE 'loan:%' AND CAST(substr(debt, 6) AS INTEGER) NOT IN "
                        "(SELECT id FROM fin_debt_loans))").rowcount  # nosec B608 - fixed names
    if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'cardapi_matches'").fetchone():  # a removed card's match
        n += db.execute(f"DELETE FROM cardapi_matches WHERE card_id NOT IN {cards}").rowcount  # nosec B608 - fixed
    n += db.execute("DELETE FROM fin_debt_avoided WHERE (kind = 'negotiation' AND ref NOT IN (SELECT id FROM "
                    "fin_debt_negotiations)) OR (kind = 'transfer' AND ref NOT IN (SELECT id FROM fin_debt_transfers))"
                    ).rowcount
    db.commit()
    return n


def remove_loan(memory: Memory, what) -> str:
    _ready(memory)
    row = memory.db.execute("SELECT id, name FROM fin_debt_loans WHERE lower(name) = lower(?)", (str(what or ""),)).fetchone()
    if row is None:
        raise ToolError(f"No loan named \"{what}\".")
    memory.db.execute("DELETE FROM fin_debt_loans WHERE id = ?", (row["id"],))
    memory.db.commit()
    purge(memory)
    return f"Removed {row['name']} and what Buddy kept about it."


def nightly(memory: Memory, env=None, fetch=None, today: date | None = None) -> list[str]:
    """Code only: interest from transactions, avoided interest, the monthly public data, and promotion alerts."""
    today = today or local_now().date()
    purge(memory, today)
    with_debt = bool(accounts(memory, today))
    if with_debt:
        cfpb_refresh(memory, fetch, today)
        fed_refresh(memory, env, fetch, today)
        track(memory, today)
    said = alerts(memory, today) if with_debt else []
    try:  # once a month: what's owed against the plan the owner's monthly amount gives
        from . import payoff  # noqa: PLC0415
        line = payoff.monthly_line(memory, today)
        if line:
            said.append(line)
    except Exception:  # noqa: BLE001 - the check never stops the night's work
        log.debug("payoff check failed", exc_info=True)
    return said


# --- the conversation tool ---------------------------------------------------------------------------------------------
TOOL = {
    "name": "debt",
    "description": "Buddy's Debt & Interest engine: all the arithmetic is Buddy's tested code, never yours; say its "
    "numbers as they are, with their assumptions. Advice only: Buddy never applies, transfers, pays or calls a bank. "
    "overview: what's owed, every rate (purchase, balance transfer, cash advance, penalty, promotional with its end), "
    "interest this month and the last 12 months, weighted APR, forecast (minimums only vs the budget, debt-free month), "
    "promotions ending, credit use, rates Buddy doesn't know yet (ask for a statement or the APR, never guess). "
    "plan (monthly, method avalanche|snowball|custom, order): payoff side by side, minimums protected first. "
    "set_budget (monthly, order). set_apr (card, kind, rate, promo_ends, rate_after). add_loan (name, balance, apr, "
    "minimum, loan_kind, lender); remove_loan (name). offers (offer_kind): 0% transfer, 0% purchase or loan offers on file (CFPB's public "
    "survey, issuers' own pages, offers the owner got). add_offer (offer_kind + terms; yours=true for an offer made "
    "to the owner; else url = the issuer's own https page you read, never a comparison site). transfer (card, offer_id "
    "or terms, monthly, limit): old plan cost vs transfer plan cost, at several amounts since the limit is unknown. "
    "loan (offer_id or terms, cards): whole cost vs the cards at the same payment. purchase (price, offer_id or "
    "terms): 0% purchase payment and deferred interest. negotiate (card): the owner's call script with their numbers "
    "(they call; Buddy doesn't). record_negotiation (card, outcome lowered|refused|promo|asked, new_rate, asked_rate, "
    "months). record_transfer (to_card, from_card, amount, fee, promo_rate, promo_ends, rate_after): after the owner "
    "did it. savings: interest paid, avoided (verified vs reported), possible. opportunities: one ranked list of "
    "savings across debt, subscriptions, fees and rewards. decide (what = an opportunity's key, answer yes|not_now|no|"
    "done). carries (card, carrying yes|no|forget): the owner says a card does or doesn't carry a balance that is "
    "charged interest, when the bank feed doesn't show it; then payoff_plan works for that card. "
    "payoff_plan (monthly: optional): USE THIS when the owner asks how to pay their cards off, get out of debt, "
    "stop paying interest, or whether to do a balance transfer. One plan from their own numbers: the 0% transfer cards "
    "anyone can apply for (months, fee, the payment that clears it in time, what it saves, and what the issuer's "
    "own page said), everyday changes in dollars (new purchases off the card charging interest, paying earlier, a "
    "lower rate, the highest rate first, late fees), a personal loan at the national average and cash above a "
    "three-month cushion against the card's rate, the month-by-month schedule, and whether they're on track. Say "
    "its steps with their dollars and assumptions; the options overlap, so don't add them up. "
    "Interest on a card costs more than its rewards: debt first.",
    "input_schema": {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["overview", "plan", "set_budget", "set_apr", "add_loan", "remove_loan", "offers",
                                              "add_offer", "transfer", "loan", "purchase", "negotiate",
                                              "record_negotiation", "record_transfer", "savings", "opportunities",
                                              "decide", "payoff_plan", "carries"]},
        "carrying": {"type": "string", "enum": ["yes", "no", "forget"]},
        "card": {"type": "string"}, "cards": {"type": "array", "items": {"type": "string"}},
        "monthly": {"type": "number"}, "method": {"type": "string", "enum": ["avalanche", "snowball", "custom"]},
        "order": {"type": "array", "items": {"type": "string"}},
        "kind": {"type": "string", "enum": list(KINDS)}, "rate": {"type": "number"},
        "promo_ends": {"type": "string"}, "rate_after": {"type": "number"},
        "name": {"type": "string"}, "balance": {"type": "number"}, "apr": {"type": "number"},
        "minimum": {"type": "number"}, "loan_kind": {"type": "string", "enum": ["personal", "auto", "other"]},
        "lender": {"type": "string"},
        "offer_kind": {"type": "string", "enum": ["balance_transfer", "purchase", "loan"]},
        "offer_id": {"type": "integer"}, "issuer": {"type": "string"}, "product": {"type": "string"},
        "intro_apr": {"type": "number"}, "intro_months": {"type": "integer"}, "fee_pct": {"type": "number"},
        "fee_min": {"type": "number"}, "apr_low": {"type": "number"}, "apr_high": {"type": "number"},
        "annual_fee": {"type": "number"}, "origination_pct": {"type": "number"}, "term_months": {"type": "integer"},
        "deferred": {"type": "boolean"}, "url": {"type": "string"}, "as_of": {"type": "string"},
        "expires": {"type": "string"}, "yours": {"type": "boolean"}, "conditions": {"type": "string"},
        "limit": {"type": "number"}, "price": {"type": "number"},
        "outcome": {"type": "string", "enum": ["lowered", "refused", "promo", "asked"]},
        "new_rate": {"type": "number"}, "asked_rate": {"type": "number"}, "months": {"type": "integer"},
        "to_card": {"type": "string"}, "from_card": {"type": "string"}, "amount": {"type": "number"},
        "fee": {"type": "number"}, "promo_rate": {"type": "number"},
        "what": {"type": "string"}, "answer": {"type": "string", "enum": ["yes", "not_now", "no", "done"]}},
        "required": ["action"], "additionalProperties": False},
}


def _offer_from(memory: Memory, args: dict, kind: str) -> dict:
    if args.get("offer_id"):
        return _offer(memory, args["offer_id"])
    terms = _terms(args)
    terms["kind"] = kind
    return terms


def run_tool(memory: Memory, args: dict) -> str:
    """The debt tool (sync: run it in a thread)."""
    a = args.get("action")
    dump = lambda x: json.dumps(x, ensure_ascii=False, default=str)  # noqa: E731
    if a == "overview":
        return dump(overview(memory))
    if a == "plan":
        return dump(plan(memory, args.get("monthly"), args.get("method") or "avalanche", args.get("order")))
    if a == "set_budget":
        return set_budget(memory, args.get("monthly"), args.get("order"))
    if a == "set_apr":
        return set_apr(memory, args.get("card"), args.get("kind") or "purchase", float(args.get("rate") or 0),
                       args.get("promo_ends") or "", args.get("rate_after"))
    if a == "add_loan":
        return add_loan(memory, str(args.get("name") or ""), args.get("balance"), args.get("apr"), args.get("minimum"),
                        args.get("loan_kind") or "personal", str(args.get("lender") or ""))
    if a == "remove_loan":
        return remove_loan(memory, args.get("name"))
    if a == "offers":
        from . import payoff  # noqa: PLC0415
        kind = args.get("offer_kind") or "balance_transfer"
        state = ensure_offers(memory)                          # loaded now when they aren't on file yet
        rows = [{**o, "anyone_can_apply": payoff.open_to_all(memory, o)} for o in offers(memory, kind, 400)]
        rows.sort(key=lambda o: not o["anyone_can_apply"])     # stable: the longest promotion first within each
        status = state.get("status", "not loaded yet")
        if not rows:
            return dump({"offers": [], "cfpb": status,
                         "note": f"No offers on file: the federal survey's couldn't be loaded just now ({status}); it "
                                 "is tried again within the hour. Meanwhile look on the issuers' own pages (web search) "
                                 "and add them with add_offer, or tell me about an offer you received."})
        out = {"offers": rows[:12], "cfpb": status, "fed_averages": fed_averages(memory),
               "note": "Offers change: check the issuer's own page before applying. anyone_can_apply false: a "
                       "members-only, mail-only or one-state card."}
        if kind == "balance_transfer":
            mine = payoff.transfers(memory)
            if mine:
                out["for_your_cards"] = mine
                out["note"] += (" for_your_cards has the ones worked out for the owner's own balances (what each saves, "
                                "the payment that clears it in time): say those first. The whole plan: payoff_plan.")
        return dump(out)
    if a == "add_offer":
        terms = _terms(args)
        terms.update(kind=args.get("offer_kind"), url=args.get("url"), as_of=args.get("as_of"),
                     expires=args.get("expires"), yours=args.get("yours"), conditions=args.get("conditions"))
        got = add_offer(memory, terms)
        return f"Saved offer {got['id']}: {_offer_label(got)} ({got['source']}, {got['as_of']})."
    if a == "transfer":
        offer = _offer_from(memory, args, "balance_transfer")
        return dump(transfer_for(memory, args.get("card"), offer, args.get("monthly"), args.get("limit")))
    if a == "loan":
        return dump(loan_for(memory, _offer_from(memory, args, "loan"), args.get("cards")))
    if a == "purchase":
        return dump(purchase_plan(float(args.get("price") or 0), _offer_from(memory, args, "purchase")))
    if a == "negotiate":
        if not args.get("card"):
            return dump({"worth_asking": negotiation_candidates(memory)})
        return dump(script(memory, args.get("card")))
    if a == "record_negotiation":
        return record_negotiation(memory, args.get("card"), args.get("outcome") or "", args.get("new_rate"),
                                  args.get("asked_rate"), args.get("months"))
    if a == "record_transfer":
        return record_transfer(memory, args.get("to_card"), float(args.get("amount") or 0), float(args.get("fee") or 0),
                               float(args.get("promo_rate") or 0), str(args.get("promo_ends") or ""),
                               args.get("from_card"), args.get("rate_after"))
    if a == "savings":
        return dump(savings(memory))
    if a == "opportunities":
        ensure_offers(memory)
        return dump(opportunities(memory))
    if a == "decide":
        return dump(decide(memory, str(args.get("what") or ""), args.get("answer") or ""))
    if a == "payoff_plan":
        from . import payoff  # noqa: PLC0415
        return dump(payoff.plan(memory, monthly=args.get("monthly")))
    if a == "carries":
        said = str(args.get("carrying") or "yes").lower()
        return set_carrying(memory, args.get("card"), None if said == "forget" else said != "no")
    raise ToolError("Unknown action.")
