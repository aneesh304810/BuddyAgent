"""The CFPB's Terms of Credit Card Plans survey (cfpb.py): the file as the CFPB publishes it (an .xlsx with title
rows above the header, rates as fractions), found on its page and read by column names."""

import io

from openpyxl import Workbook

from buddy import cfpb

# The links on the survey page as it stood on 25 December 2026 (every past survey is listed).
PAGE = """
<a href="https://files.consumerfinance.gov/f/documents/cfpb_collect-registration.pdf">Register</a>
<a href="https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_2022-07-01_2022_12-31.xlsx">2022</a>
<a href="https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_2024-12-31_uYJ9Krf.xlsx">Dec 2024</a>
<a href="https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_2025-12-31.xlsx">Dec 2025</a>
<a href="https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_2025-06-30.xlsx">Jun 2025</a>
<a href="https://files.consumerfinance.gov/f/documents/cfpb_tccp-survey-user-guide_2026-11.pdf">Guide</a>
"""
HEAD = ["", "Institution Name", "Issued by Top 25 Institution", "Product Name", "Report Date",
        "Availability of Credit Card Plan", "State", "Secured Card", "Purchase APR Offered?", "Purchase APR Vary by Balance",
        "Purchase APR min", "Purchase APR median", "Purchase APR max", "Introductory APR Offered?",
        "Introductory APR Vary By Credit Tier", "Intro APR min", "Intro APR median", "Intro APR max",
        "Median Length of Introductory APR", "Balance Transfer Offered?", "Balance Transfer APR Vary by Credit Tier",
        "Transfer APR min", "Transfer APR median", "Transfer APR max", "Median Length of Balance Transfer APR",
        "Balance Transfer Grace Period", "Periodic Fee Type", "Annual Fee", "Monthly Fee", "Balance Transfer Fees?",
        "Balance Transfer Fee Types", "Balance Transfer Fee ($)", "Balance Transfer Fee (%)",
        "Minimum Balance Transfer Fee Amount", "Foreign Transaction Fees?", "Foreign Transaction Fees Types",
        "Foreign Transaction Fee (%)", "Services", "Other Services", "Rewards", "Other Rewards", "Card Features",
        "Other Card Features", "Website for Consumer", "Telephone Number for Consumers"]


def plan(**cells):
    return ["" if h == "" else cells.get(h) for h in HEAD]


def workbook(rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "TCCP Survey"
    for line in ([], [None, "Terms of Credit Card Plans survey result"], [None, "Collected by the CFPB"],
                 [None, "Data for reporting period June 30, 2025 to December 31, 2025"], [], [],
                 [None, "Survey questions are available at: https://www.consumerfinance.gov/"], [], []):
        ws.append(line)
    ws.append(HEAD)
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


ROWS = [
    plan(**{"Institution Name": "Jpmorgan Chase Bank, National Association", "Issued by Top 25 Institution": True,
            "Product Name": "Sapphire Preferred", "Report Date": "2025-12-31", "Availability of Credit Card Plan": "National",
            "Secured Card": "No", "Purchase APR Offered?": "Yes", "Purchase APR min": 0.1924, "Purchase APR median": 0.2749,
            "Purchase APR max": 0.2749, "Introductory APR Offered?": "No", "Introductory APR Vary By Credit Tier": "No",
            "Balance Transfer Offered?": "No", "Periodic Fee Type": "Annual", "Annual Fee": 95, "Balance Transfer Fees?": "Yes",
            "Balance Transfer Fee (%)": 0.05, "Minimum Balance Transfer Fee Amount": 5, "Foreign Transaction Fees?": "No",
            "Services": "Access to Free Credit Scores; Automobile rental insurance", "Rewards": "Cashback rewards; Travel-related rewards",
            "Card Features": "Contactless Payments; Chip card; Fee-free foreign transactions",
            "Website for Consumer": "https://www.chase.com", "Telephone Number for Consumers": "800-493-3319"}),
    plan(**{"Institution Name": "Wells Fargo Bank, National Association", "Issued by Top 25 Institution": True,
            "Product Name": "Wells Fargo Reflect Card", "Report Date": "2025-12-31", "Availability of Credit Card Plan": "National",
            "Secured Card": "No", "Purchase APR min": 0.1649, "Purchase APR max": 0.2824, "Introductory APR Offered?": "Yes",
            "Introductory APR Vary By Credit Tier": "No", "Intro APR min": 0, "Intro APR median": 0, "Intro APR max": 0,
            "Median Length of Introductory APR": 21, "Balance Transfer Offered?": "Yes",
            "Balance Transfer APR Vary by Credit Tier": "No", "Transfer APR min": 0, "Transfer APR median": 0, "Transfer APR max": 0,
            "Median Length of Balance Transfer APR": 22, "Balance Transfer Fee (%)": 0.05,
            "Minimum Balance Transfer Fee Amount": 5, "Foreign Transaction Fees?": "Yes", "Foreign Transaction Fee (%)": 0.03,
            "Rewards": None, "Website for Consumer": "https://www.wellsfargo.com/credit-cards/agreements"}),
    plan(**{"Institution Name": "1st Community Federal Credit Union", "Issued by Top 25 Institution": False,
            "Product Name": "Platinum Visa Card with and without Rewards.", "Report Date": "2025-12-31",
            "Availability of Credit Card Plan": "National", "Secured Card": "No", "Purchase APR Offered?": "No",
            "Balance Transfer Offered?": "Yes", "Transfer APR min": 0.10949999999999999, "Transfer APR median": 0.1495,
            "Transfer APR max": 0.1795, "Median Length of Balance Transfer APR": 12, "Balance Transfer Fees?": "No",
            "Foreign Transaction Fees?": "Yes", "Foreign Transaction Fee (%)": 0.01, "Rewards": "Cashback rewards",
            "Website for Consumer": "https://1cfcu.org/credit-cards/"}),
    plan(**{"Institution Name": "360 Federal Credit Union", "Issued by Top 25 Institution": False, "Product Name": "Secure Classic",
            "Report Date": "2025-12-31", "Availability of Credit Card Plan": "One State/Territory", "Secured Card": "Yes",
            "Purchase APR median": 9.99, "Introductory APR Offered?": "Yes", "Intro APR median": 0.0399,
            "Median Length of Introductory APR": 3, "Periodic Fee Type": "Monthly", "Monthly Fee": 3,
            "Rewards": "None", "Website for Consumer": "https: www.360fcu.org"}),
    plan(**{"Institution Name": "Blank Bank", "Product Name": "Promo With No Rate", "Report Date": "2025-12-31",
            "Balance Transfer Offered?": "Yes", "Median Length of Balance Transfer APR": 12, "Website for Consumer": "N/A"}),
    plan(**{"Institution Name": None, "Product Name": "A row with no issuer"}),
]
LIFE = plan(**{"Institution Name": "Union Bank", "Product Name": "Platinum Edition", "Report Date": "2025-12-31",
               "Balance Transfer Offered?": "Yes", "Transfer APR median": 0.0599, "Median Length of Balance Transfer APR": 999})


def test_the_newest_data_file_is_found_among_every_past_survey():
    assert cfpb.link(PAGE) == "https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_2025-12-31.xlsx"
    assert cfpb.link('<a href="/f/documents/cfpb_tccp-data_2026-06.csv?v=2&amp;x=1">Data</a>') == (
        "https://www.consumerfinance.gov/f/documents/cfpb_tccp-data_2026-06.csv?v=2&x=1")
    assert cfpb.link("<a href='https://files.consumerfinance.gov/guide.pdf'>Guide</a>") == ""


def test_the_spreadsheet_is_read_below_its_title_rows_by_column_names():
    headers, rows = cfpb.table(workbook(ROWS))
    assert headers[:4] == ["Institution Name", "Issued by Top 25 Institution", "Product Name", "Report Date"] and len(rows) == 6
    cols = cfpb.columns(headers)
    assert cols["intro_apr"] == "Intro APR median" and cols["bt_apr"] == "Transfer APR median"      # not "...Vary by..."
    assert cols["bt_fee_min"] == "Minimum Balance Transfer Fee Amount" and cols["bt_fee_pct"] == "Balance Transfer Fee (%)"
    assert cols["purchase_min"] == "Purchase APR min" and cols["issuer"] == "Institution Name"
    assert cols["foreign_fee"] == "Foreign Transaction Fee (%)" and cols["url"] == "Website for Consumer"
    plans, why = cfpb.plans(workbook(ROWS))
    assert why == "" and [p["name"] for p in plans] == ["Sapphire Preferred", "Wells Fargo Reflect Card",
                                                        "Platinum Visa Card with and without Rewards.", "Secure Classic",
                                                        "Promo With No Rate"]
    chase, reflect, community, secure, blank = plans
    assert (chase["apr_low"], chase["apr_high"], chase["annual_fee"], chase["period"]) == (19.24, 27.49, 95, "2025-12-31")
    assert chase["top25"] and not chase["secured"] and chase["transfer"] is None and chase["intro"] is None
    assert chase["foreign_fee_pct"] == 0 and chase["url"] == "https://www.chase.com" and cfpb.home_page(chase["url"])
    assert chase["rewards"] == ["Cashback rewards", "Travel-related rewards"]
    assert chase["features"] == ["Contactless Payments", "Chip card", "Fee-free foreign transactions"]
    assert reflect["transfer"] == {"months": 22, "apr": 0.0, "fee_pct": 5.0, "fee_min": 5.0, "fee_stated": True}
    assert reflect["intro"] == {"months": 21, "apr": 0.0} and reflect["annual_fee"] == 0     # no periodic fee at all
    assert reflect["foreign_fee_pct"] == 3 and not cfpb.home_page(reflect["url"]) and reflect["rewards"] == []
    assert community["transfer"] == {"months": 12, "apr": 14.95, "fee_pct": 0.0, "fee_min": None,     # not a 0% offer;
                                     "fee_stated": True}                                            # it says: no fee
    assert (community["apr_low"], community["apr_high"]) == (None, None) and community["foreign_fee_pct"] == 1
    assert secure["secured"] and (secure["apr_low"], secure["apr_high"]) == (9.99, 9.99)      # typed as a percent
    assert secure["intro"] == {"months": 3, "apr": 3.99} and secure["annual_fee"] is None     # a monthly fee, not annual
    assert secure["url"] == "https://www.360fcu.org" and secure["offered"] == "One State/Territory"
    assert blank["transfer"] is None and blank["url"] == ""                                   # a rate that isn't stated
    assert cfpb.plans(workbook([LIFE]))[0][0]["transfer"] is None                             # "999 months": no promotion


def test_cells_are_read_as_the_file_means_them():
    assert [cfpb.pct(v) for v in (0.2749, "0.05", 9.99, 0, 0.0099, 0.99, 1, "", None, -1)] == [
        27.49, 5.0, 9.99, 0.0, 0.99, 0.99, 1.0, None, None, None]
    assert [cfpb.website(v) for v in ("www.bank.com/cards", "http:www.360fcu.org", "https: 360fcu.org", "HTTPS://Bank.com/x",
                                      "N/A", "800-555-1212", "")] == [
        "https://www.bank.com/cards", "https://www.360fcu.org", "https://360fcu.org", "https://Bank.com/x", "", "", ""]
    assert cfpb.home_page("https://www.usaa.com/") and not cfpb.home_page("https://www.capitalone.com/credit-cards/")
    assert [cfpb.day(v) for v in ("2025-12-31", "12/31/2025", "June 30, 2025", "2025-12-31T00:00:00", "soon")] == [
        "2025-12-31", "2025-12-31", "2025-06-30", "2025-12-31", ""]
    assert cfpb.many("Cashback rewards; Travel-related rewards", "None", "Gift cards|Merchandise") == [
        "Cashback rewards", "Travel-related rewards", "Gift cards", "Merchandise"]


def test_an_unknown_layout_or_a_broken_file_is_said_not_guessed():
    assert cfpb.plans(b"a,b\n1,2\n") == ([], "the survey file's columns weren't recognised (need the institution and the "
                                         "product name)")
    assert cfpb.plans(b"PK\x03\x04 not really a spreadsheet")[1].startswith("the survey file couldn't be read (")
    assert cfpb.plans(b"Institution Name,Product Name\n")[1] == "the survey file had no card plans in it"
    old = plan(**{"Institution Name": "Old Town Bank", "Product Name": "Classic", "Report Date": "2025-06-30"})
    assert [p["name"] for p in cfpb.plans(workbook(ROWS[:2] + [old]))[0]] == ["Sapphire Preferred", "Wells Fargo Reflect Card"]


def test_a_mistyped_start_of_a_website_is_still_a_website():
    assert cfpb.website("htpps://statewidefcu.org") == "https://statewidefcu.org"
    assert cfpb.website("www://achievefinancialcu.com") == "https://achievefinancialcu.com"
    assert cfpb.website("https: www.bank.org/cards") == "https://www.bank.org/cards"
    assert cfpb.website("www.bank.org") == "https://www.bank.org"
    assert cfpb.website("N/A") == "" and cfpb.website("800-555-0100") == ""


def test_a_transfer_fee_stated_in_words_is_read_and_one_not_stated_is_never_free():
    fee = cfpb.transfer_fee
    assert fee(None, None, None, "Up to 5% for each balance transfer, with a minimum of $5.", "Yes") == {
        "fee_pct": 5.0, "fee_min": 5.0, "fee_stated": True}
    assert fee(None, None, None, "$10.00 or 2.00% of the amount of each balance transfer, whichever is greater", "Yes") == {
        "fee_pct": 2.0, "fee_min": 10.0, "fee_stated": True}
    assert fee(3.0, None, 5.0, "", "Yes") == {"fee_pct": 3.0, "fee_min": 5.0, "fee_stated": True}
    assert fee(None, None, None, "", "No") == {"fee_pct": 0.0, "fee_min": None, "fee_stated": True}   # says it charges none
    assert fee(None, None, None, "See agreement", "Yes")["fee_stated"] is False                        # charges one, no figure
    assert fee(None, None, None, "", None)["fee_stated"] is False                                      # doesn't say
