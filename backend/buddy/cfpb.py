"""The CFPB's Terms of Credit Card Plans (TCCP) survey: found, downloaded and read in one place.

Card issuers report their plans to the CFPB twice a year, and the CFPB publishes them as a file linked from its
survey page. Two parts of Buddy use it: the debt engine (the 0% balance transfer and purchase offers, debt.py) and
Buddy's own card catalog (the list of US card plans, cardbook.py).

The file as published (read against the survey for 31 December 2025: 663 plans from 195 issuers):
  - an .xlsx with one sheet: a few title rows, then a header row that begins "Institution Name", then a row a plan
  - yes/no cells say Yes/No or True/False; a cell with several values separates them with "; "
  - rates and percentage fees are mostly fractions (0.2749 is 27.49%), but some issuers enter percent (9.99)
  - a blank annual fee beside a blank "Periodic Fee Type" means the plan has no annual fee
  - "Balance Transfer Offered?" / "Introductory APR Offered?" say whether a promotional rate exists; its rate is
    the "Transfer APR" / "Intro APR" columns (min, median, max) and its length the "Median Length of ..." column
    (a length of 999 months is a standing rate, not a promotion, and isn't read as one)
  - "Website for Consumer" is the issuer's page for the plan; about four in ten give only the issuer's home page
    and one in eight give none

Columns are found by their names, never by position, so a reordered or extended file still reads (a .csv with the
same names reads too). When the columns needed can't be found, nothing is guessed: the caller is told why and
keeps what it had. Nothing about the owner is sent: the two requests are for the survey's page and its file.
"""

from __future__ import annotations

import csv
import io
import math
import re
import sys
import urllib.parse
from datetime import date, datetime, timedelta

PAGE = "https://www.consumerfinance.gov/data-research/credit-card-data/terms-credit-card-plans-survey/"
# The CFPB's site answers a program only when its User-Agent matches the software really making the request: from
# Python it refuses (HTTP 403) any name that doesn't begin with Python's own. So Buddy says exactly what it is: the
# Python library, then Buddy. (Found by trying it: "Buddy/1.0" alone is refused, this is served.)
HEADERS = {"User-Agent": f"Python-urllib/{sys.version_info.major}.{sys.version_info.minor} Buddy/1.0"}
PERIOD_DAYS = 150            # rows this close to the file's newest date are the current survey
MAX_PROMO_MONTHS = 60        # "999 months" in the file means a standing rate, not a promotion that ends
MAX_ROWS = 20_000
# Each column Buddy reads, by the words in its header: the published names first, then looser words.
COLUMNS: dict[str, list[tuple[str, ...]]] = {
    "issuer": [(r"^institution name$",), (r"institution|issuer|bank name", r"^(?!.*top 25).*")],
    "top25": [(r"top 25",)],
    "product": [(r"^product name$",), (r"product|card name|plan name",)],
    "period": [(r"^report date$",), (r"report|survey date|as of",)],
    "availability": [(r"^availability",), (r"availab",)],
    "secured": [(r"secured",)],
    "purchase_min": [(r"^purchase apr min",), (r"purchase", r"apr", r"\bmin", r"^(?!.*(intro|balance|cash|fee|tier)).*")],
    "purchase_median": [(r"^purchase apr median",), (r"purchase", r"apr", r"median", r"^(?!.*(intro|balance|cash|fee)).*")],
    "purchase_max": [(r"^purchase apr max",), (r"purchase", r"apr", r"\bmax", r"^(?!.*(intro|balance|cash|fee|tier)).*")],
    "intro_offered": [(r"^introductory apr offered",)],
    "intro_apr": [(r"^intro apr median",), (r"^intro apr min",),
                  (r"introductory|intro ", r"apr|rate", r"^(?!.*(month|length|duration|balance|offer|vary|tier)).*")],
    "intro_months": [(r"length of introductory apr",), (r"introductory|intro ", r"month|length|duration", r"^(?!.*balance).*")],
    "bt_offered": [(r"^balance transfer offered",)],
    "bt_apr": [(r"^transfer apr median",), (r"^transfer apr min",),
               (r"balance transfer", r"apr|rate", r"^(?!.*(month|length|duration|fee|tier|vary|offer|grace)).*")],
    "bt_months": [(r"length of balance transfer",), (r"balance transfer", r"month|length|duration")],
    "bt_fee_pct": [(r"^balance transfer fee \(%\)",), (r"balance transfer", r"fee", r"%|percent", r"^(?!.*minimum).*")],
    "bt_fee_min": [(r"^minimum balance transfer fee",), (r"balance transfer", r"fee", r"minimum")],
    "bt_fees_any": [(r"^balance transfer fees\?",)],
    "bt_fee_usd": [(r"^balance transfer fee \(\$\)",)],
    "bt_fee_text": [(r"^balance transfer fee calculation",)],
    "fee_type": [(r"^periodic fee type",)],
    "annual_fee": [(r"^annual fee",), (r"annual fee",)],
    "foreign_any": [(r"^foreign transaction fees\?",)],
    "foreign_fee": [(r"^foreign transaction fee \(%\)",), (r"foreign", r"%|percent")],
    "rewards": [(r"^rewards?$",), (r"^rewards?\b", r"^(?!.*other).*")],
    "other_rewards": [(r"^other rewards?",)],
    "services": [(r"^services?$",), (r"^services?\b", r"^(?!.*other).*")],
    "other_services": [(r"^other services?",)],
    "features": [(r"^card features?$",)],
    "url": [(r"^website",), (r"website|url|\blink\b",)],
}
NO_WORDS = {"", "none", "n/a", "na", "no", "not applicable", "null", "nan"}


# --- the cells ----------------------------------------------------------------------------------------
def num(v) -> float | None:
    try:
        f = float(str(v).replace(",", "").replace("%", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def pct(v) -> float | None:
    """A rate or a percentage fee, in percent. The file mostly holds fractions (0.2749), sometimes percent (9.99):
    a value of 1.5 or less is a fraction unless that would make it more than 60%."""
    f = num(v)
    if f is None or f < 0:
        return None
    return round(f * 100, 4) if 0 < f <= 1.5 and f * 100 <= 60 else round(f, 4)


def yes(v) -> bool:
    return bool(re.match(r"(?i)^(y|yes|true|1)$", str(v or "").strip()))


def many(*cells) -> list[str]:
    """The values in multi-value cells (separated by ; or |), without the survey's words for 'nothing'."""
    out: list[str] = []
    for cell in cells:
        for part in re.split(r"[;|\n]+", str(cell or "")):
            part = " ".join(part.split())
            if part.lower() not in NO_WORDS and part not in out:
                out.append(part[:80])
    return out[:12]


def day(text) -> str:
    """A date in the survey file as YYYY-MM-DD ('' when it isn't one Buddy knows)."""
    text = str(text or "").strip()
    for cut, fmt in ((10, "%Y-%m-%d"), (10, "%m/%d/%Y"), (8, "%m/%d/%y"), (40, "%B %d, %Y"), (40, "%b %d, %Y"),
                     (10, "%Y/%m/%d"), (11, "%d-%b-%Y")):
        try:
            return datetime.strptime(text[:cut].strip(), fmt).date().isoformat()
        except ValueError:
            continue
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2))).isoformat()
        except ValueError:
            return ""
    return ""


def website(text) -> str:
    """The survey's website cell as an https link, or '' when it isn't one ("N/A", a phone number). Issuers type
    these by hand: "https: www.bank.org", "http:www.bank.org", "www.bank.org", and the mistyped "htpps://bank.org" and
    "www://bank.org", all mean the same."""
    text = "".join(str(text or "").split())
    text = re.sub(r"(?i)^(?:https?:/*|[a-z]{3,6}:/+)", "", text)
    if not text:
        return ""
    host = urllib.parse.urlsplit("https://" + text).hostname or ""
    return ("https://" + text)[:300] if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host.lower()) else ""


def transfer_fee(pct_cell: float | None, min_cell: float | None, usd_cell: float | None, text: str,
                 any_fee: str | None) -> dict:
    """A plan's balance transfer fee as {fee_pct, fee_min, fee_stated}. Issuers fill the survey differently: a
    percent, a dollar amount, a minimum, or only words ("Up to 5% for each balance transfer, with a minimum of
    $5"). `fee_stated` is False when the plan charges a fee the file gives no figure for (or doesn't say whether
    it charges one): that is unknown, never free. A plan that says it charges no transfer fee is 0%."""
    fee_pct, fee_min = pct_cell, min_cell
    if fee_pct is None and text:
        said = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", text)]
        said = [x for x in said if 0 < x <= 10]
        fee_pct = max(said) if said else None                  # "up to 5%": the most it can be
    if fee_min is None:
        dollars = [float(x) for x in re.findall(r"\$\s?(\d+(?:\.\d+)?)", text or "")]
        fee_min = usd_cell if usd_cell else (min(dollars) if dollars else None)
    if any_fee is not None and any_fee.strip() and not yes(any_fee):
        return {"fee_pct": 0.0, "fee_min": None, "fee_stated": True}
    return {"fee_pct": fee_pct, "fee_min": fee_min, "fee_stated": fee_pct is not None or bool(fee_min)}


def home_page(url: str) -> bool:
    """The link is a site's front page, not a page about one card."""
    parts = urllib.parse.urlsplit(url or "")
    return bool(parts.hostname) and parts.path in ("", "/") and not parts.query


# --- the file -----------------------------------------------------------------------------------------
def link(page: str) -> str:
    """The survey page's link to its newest data file (an .xlsx, or a .csv), as a full address; '' when none.
    The page lists every past survey: the file whose name carries the latest date is the current one."""
    links = re.findall(r'href="([^"]+?\.(?:xlsx|csv)(?:\?[^"]*)?)"', page or "", re.I)
    named = [u for u in links if re.search(r"(?i)tccp[-_]?data|credit-card-plans|terms-of-credit", u)] or links
    if not named:
        return ""

    def newest(u: str) -> str:
        name = u.rsplit("/", 1)[-1]
        return max(("".join(d) for d in re.findall(r"(\d{4})[-_](\d{2})(?:[-_](\d{2}))?", name)), default="")
    pick = max(named, key=newest).replace("&amp;", "&")
    return pick if pick.startswith("https://") else urllib.parse.urljoin("https://www.consumerfinance.gov/", pick)


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (datetime, date)):
        return v.isoformat()[:10]
    if isinstance(v, float) and v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return str(v).strip()


def _grid(data: bytes) -> list[list[str]]:
    if data[:2] == b"PK":  # an .xlsx (a zip)
        from openpyxl import load_workbook  # noqa: PLC0415
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            sheets = [[[_text(c) for c in row] for i, row in enumerate(ws.iter_rows(values_only=True)) if i < MAX_ROWS]
                      for ws in book.worksheets]
        finally:
            book.close()
        return max(sheets, key=len, default=[])  # the sheet with the plans
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig", errors="replace")))
    return [[c.strip() for c in row] for i, row in enumerate(rows) if i < MAX_ROWS]


def table(data: bytes) -> tuple[list[str], list[dict]]:
    """(the header names, each row as {header: text}) of the survey file. The header row is the first one that
    names both the institution and the product; title rows above it are skipped."""
    grid = _grid(data)
    is_head = lambda row: (any(re.search(r"(?i)institution|issuer|bank name", c) for c in row)  # noqa: E731
                           and any(re.search(r"(?i)product|card name|plan name", c) for c in row))
    at = next((i for i, row in enumerate(grid[:60]) if is_head(row)), 0)
    if not grid:
        return [], []
    headers = grid[at]
    rows = [{h: (row[i] if i < len(row) else "") for i, h in enumerate(headers) if h}
            for row in grid[at + 1:] if any(row)]
    return [h for h in headers if h], rows


def columns(headers: list[str]) -> dict[str, str]:
    """Which header holds each thing Buddy reads (the first header that fits the first pattern that fits any)."""
    found = {}
    for name, ways in COLUMNS.items():
        for pats in ways:
            hit = next((h for h in headers if all(re.search(p, h.lower().strip()) for p in pats)), None)
            if hit:
                found[name] = hit
                break
    return found


def plans(data: bytes) -> tuple[list[dict], str]:
    """Every plan in the current survey, in one plain shape, or ([], why) when the layout isn't recognised.
    Rates are in percent; `transfer` and `intro` are the plan's promotional rates when it reports one."""
    try:
        headers, rows = table(data)
    except Exception as e:  # noqa: BLE001 - not a spreadsheet at all
        return [], f"the survey file couldn't be read ({type(e).__name__})"
    cols = columns(headers)
    if not {"issuer", "product"} <= set(cols):
        return [], "the survey file's columns weren't recognised (need the institution and the product name)"
    out = []
    for row in rows:
        get = lambda k: (row.get(cols[k]) or "").strip() if k in cols else ""  # noqa: E731
        issuer, name = " ".join(get("issuer").split())[:80], " ".join(get("product").split())[:100]
        if not issuer or not name:
            continue
        low, high, median = pct(get("purchase_min")), pct(get("purchase_max")), pct(get("purchase_median"))
        fee = num(get("annual_fee"))
        if fee is None and "fee_type" in cols and not get("fee_type"):
            fee = 0.0  # no periodic fee of any kind
        foreign = pct(get("foreign_fee"))
        if "foreign_any" in cols and get("foreign_any") and not yes(get("foreign_any")):
            foreign = 0.0

        def promo(offered: str, months: str, rate: str) -> dict | None:
            n, r = num(get(months)), pct(get(rate))
            if (offered in cols and not yes(get(offered))) or not n or not 0 < n <= MAX_PROMO_MONTHS or r is None:
                return None
            return {"months": int(n), "apr": r}
        transfer = promo("bt_offered", "bt_months", "bt_apr")
        if transfer:
            transfer.update(transfer_fee(pct(get("bt_fee_pct")), num(get("bt_fee_min")), num(get("bt_fee_usd")),
                                         get("bt_fee_text"), get("bt_fees_any") if "bt_fees_any" in cols else None))
        out.append({"issuer": issuer, "name": name, "period": day(get("period")), "url": website(get("url")),
                    "top25": yes(get("top25")), "secured": yes(get("secured")),
                    "offered": " ".join(get("availability").split())[:80],
                    "annual_fee": fee if fee is not None and fee >= 0 else None,
                    "apr_low": low if low is not None else median, "apr_high": high if high is not None else median,
                    "transfer": transfer, "intro": promo("intro_offered", "intro_months", "intro_apr"),
                    "foreign_fee_pct": foreign if foreign is not None and foreign <= 10 else None,
                    "rewards": many(get("rewards"), get("other_rewards")),
                    "services": many(get("services"), get("other_services")), "features": many(get("features"))})
    if not out:
        return [], "the survey file had no card plans in it"
    newest = max((r["period"] for r in out), default="")
    if newest:  # a file that keeps earlier surveys too: only the newest one counts
        floor = (date.fromisoformat(newest) - timedelta(days=PERIOD_DAYS)).isoformat()
        out = [r for r in out if not r["period"] or r["period"] >= floor]
    return out, ""
