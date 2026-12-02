"""Classic playbooks and copying the pros: the price figures the playbooks read, and the firms' 13F filings read from
SEC EDGAR, dated by the day they were filed, turned into pros_buying / pros_holding for the lab's rules."""

import json
from datetime import date, timedelta

import pytest

from buddy import pricebook, pros, stratlab, stratrules, strategy_seeds
from buddy.connectors.hub import ConnectorHub
from buddy.memory import Memory

DAY = date(2026, 11, 16)
ENV = {"BUDDY_SEC_CONTACT": "owner@example.com"}


@pytest.fixture
def memory(tmp_path):
    m = Memory(tmp_path / "buddy.db")
    ConnectorHub(m)
    yield m
    pricebook.close_all()


def series(closes, volume=1000, last_volume=None):
    start = DAY - timedelta(days=len(closes))
    out = [{"d": (start + timedelta(days=i + 1)).isoformat(), "o": c, "h": c * 1.005, "l": c * 0.995, "c": c,
            "v": volume} for i, c in enumerate(closes)]
    if last_volume:
        out[-1]["v"] = last_volume
    return out


def seed_rule(key):
    return stratrules.validate(next(s for s in strategy_seeds.SEEDS if s["id"] == key)["rule"])


def test_the_figures_the_playbooks_read():
    up = stratlab.figures(series([100 + 0.3 * i for i in range(300)]))
    assert up["high_55"] and not up["low_20"] and up["avg200_rising"] and up["avg150_above_200"]
    assert up["avg50_above_150"] and up["above_150"] > 0
    boxed = [100.0 + 0.3 * i for i in range(279)] + [183.0 + (i % 2) for i in range(20)] + [190.0]
    box = stratlab.figures(series(boxed, last_volume=2000))
    assert box["box_20"] < 0.01 and box["above_box"] == round(190 / 184 - 1, 4) and box["volume_times"] == 2.0
    figs = {"UP": dict(up), "BOX": dict(box), "XLK": dict(up), "SPY": dict(up)}
    stratlab._with_rank(figs)
    assert "rs_rank" not in figs["XLK"] and figs["UP"]["rs_rank"] in (25, 75) and figs["UP"]["market_up"]
    assert [s for s, _ in stratrules.picks(seed_rule("u_darvas_box"), figs)] == ["BOX"]
    assert "UP" in [s for s, _ in stratrules.picks(seed_rule("u_turtle_55"), figs)]
    turtle = {"custom": seed_rule("u_turtle_55"), "hold": 120}
    assert stratlab._target(100.0, 0.05, turtle) == 10_000.0  # lets winners run: no target it can reach
    assert stratlab._target(100.0, 0.05, {"custom": None}) == 110.0
    assert len(seed_rule("u_minervini_template")["buy"]) == 8


INFO_Q2_A = """<?xml version="1.0"?><informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">
<infoTable><nameOfIssuer>APPLE INC</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>037833100</cusip>
<value>20000</value><shrsOrPrnAmt><sshPrnamt>100</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt></infoTable>
</informationTable>"""
INFO_Q3_A = INFO_Q2_A.replace("</informationTable>", """<infoTable><nameOfIssuer>NVIDIA CORPORATION</nameOfIssuer>
<titleOfClass>COM</titleOfClass><cusip>67066G104</cusip><value>9000</value><shrsOrPrnAmt><sshPrnamt>50</sshPrnamt>
<sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt></infoTable>
<infoTable><nameOfIssuer>APPLE INC</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>037833100</cusip><value>500</value>
<shrsOrPrnAmt><sshPrnamt>10</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt><putCall>Put</putCall></infoTable>
</informationTable>""")
INFO_Q2_B = """<ns1:informationTable xmlns:ns1="x"><ns1:infoTable><ns1:nameOfIssuer>NVIDIA CORP</ns1:nameOfIssuer>
<ns1:value>1800</ns1:value><ns1:shrsOrPrnAmt><ns1:sshPrnamt>10</ns1:sshPrnamt><ns1:sshPrnamtType>SH</ns1:sshPrnamtType>
</ns1:shrsOrPrnAmt></ns1:infoTable><ns1:infoTable><ns1:nameOfIssuer>OBSCURE TRUST UNITS</ns1:nameOfIssuer>
<ns1:value>5</ns1:value><ns1:shrsOrPrnAmt><ns1:sshPrnamt>1</ns1:sshPrnamt><ns1:sshPrnamtType>SH</ns1:sshPrnamtType>
</ns1:shrsOrPrnAmt></ns1:infoTable></ns1:informationTable>"""
INFO_Q3_B = INFO_Q2_B.replace("<ns1:sshPrnamt>10<", "<ns1:sshPrnamt>20<").replace(
    "</ns1:informationTable>", """<ns1:infoTable><ns1:nameOfIssuer>MICROSOFT CORP</ns1:nameOfIssuer>
<ns1:value>4000</ns1:value><ns1:shrsOrPrnAmt><ns1:sshPrnamt>10</ns1:sshPrnamt><ns1:sshPrnamtType>SH</ns1:sshPrnamtType>
</ns1:shrsOrPrnAmt></ns1:infoTable></ns1:informationTable>""")


def sec(calls):
    subs = {
        "0001067983": {"name": "BERKSHIRE HATHAWAY INC", "filings": {"recent": {
            "form": ["13F-HR", "10-Q", "13F-HR"], "accessionNumber": ["0001-26-000003", "x", "0001-26-000002"],
            "filingDate": ["2026-11-14", "2026-11-01", "2026-08-14"], "reportDate": ["2026-09-30", "", "2026-06-30"]}}},
        "0001336528": {"name": "SOMEONE ELSE LLC", "filings": {"recent": {
            "form": ["13F-HR", "13F-HR"], "accessionNumber": ["0002-26-000003", "0002-26-000002"],
            "filingDate": ["2026-11-13", "2026-08-13"], "reportDate": ["2026-09-30", "2026-06-30"]}}},
    }
    tables = {"000126000003": INFO_Q3_A, "000126000002": INFO_Q2_A, "000226000003": INFO_Q3_B, "000226000002": INFO_Q2_B}

    def fetch(url, data=None, headers=None):
        calls.append(url)
        assert "owner@example.com" in headers["User-Agent"]
        if url.endswith("company_tickers.json"):
            return json.dumps({"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
                               "1": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA CORP"},
                               "2": {"cik_str": 789019, "ticker": "MSFT", "title": "MICROSOFT CORP"}}).encode()
        if "/submissions/" in url:
            return json.dumps(subs[url.split("CIK")[1][:10]]).encode()
        folder = url.split("/")[-2] if url.endswith("index.json") else url.split("/")[-2]
        if url.endswith("index.json"):
            return json.dumps({"directory": {"item": [{"name": "primary_doc.xml"}, {"name": "infotable.xml"}]}}).encode()
        return tables[folder].encode()
    return fetch


def test_the_pros_filings_dated_by_when_they_were_filed(memory, monkeypatch):
    monkeypatch.setattr(pros, "FUNDS", {"0001067983": ("Berkshire Hathaway", "Warren Buffett"),
                                        "0001336528": ("Pershing Square Capital Management", "Bill Ackman")})
    calls = []
    got = pros.refresh(memory, ENV, sec(calls))
    assert got["new_filings"] == 4 and not got["funds"]["0001067983"]["check"]
    assert got["funds"]["0001336528"]["check"]  # SEC's name doesn't match the firm: the number may be wrong
    assert pros.refresh(memory, ENV, sec(calls))["new_filings"] == 0  # read once
    line = pros.timeline(memory)
    assert line("2026-11-20")["NVDA"] == (2, 2)    # new for one firm, doubled by the other
    assert line("2026-11-20")["MSFT"] == (1, 1) and line("2026-11-20")["AAPL"] == (0, 1)  # the put is not a position
    assert line("2026-09-01")["NVDA"] == (0, 1)    # first filings on record: holding, not buying
    assert line("2026-11-13")["MSFT"] == (1, 1) and "MSFT" not in line("2026-11-12")  # known only once filed
    assert line("2027-06-01") == {}                # 135 days on, without a newer filing: stale
    view = pros.view(memory, date(2026, 11, 20))
    berkshire = next(f for f in view["firms"] if f["firm"] == "Berkshire Hathaway")
    assert berkshire["new"] == ["NVDA"] and berkshire["top"][0]["ticker"] == "AAPL" and berkshire["sec_name"]
    other = next(f for f in view["firms"] if f["firm"].startswith("Pershing"))
    assert other["added"] == ["NVDA"] and other["unmatched"] == 1 and other["check"]
    assert view["together"][0] == {"ticker": "NVDA", "buying": 2, "holding": 2}
    assert pros.symbols(memory) == ["NVDA"]
    figs = {"NVDA": {"above_50": 0.04}, "MSFT": {"above_50": 0.02}, "AAPL": {"above_50": -0.01}}
    stratlab._with_pros(figs, "2026-11-20", line)
    assert figs["NVDA"]["pros_buying"] == 2 and figs["AAPL"]["pros_holding"] == 1
    assert [s for s, _ in stratrules.picks(seed_rule("u_copy_the_pros"), figs)] == ["NVDA"]


def test_following_a_firm_by_its_sec_number(memory):
    assert "Following SEC number 1234" in pros.add_fund(memory, "1234", "My favourite fund")
    assert pros.funds(memory)["0000001234"][0] == "My favourite fund"
    pros.remove_fund(memory, "1067983")
    assert "0001067983" not in pros.funds(memory)
    with pytest.raises(Exception):
        pros.add_fund(memory, "no digits")


def test_the_model_and_its_rows_download_and_a_replay_marks_it_to_retrain(monkeypatch):
    import io
    import zipfile

    from fastapi.testclient import TestClient

    from buddy import modeltrain, server
    monkeypatch.setattr(server, "authorized", lambda t: t == "s3cret")
    memory = server.memory
    stratlab._ready(memory)
    for i in range(3):
        pricebook.run(memory, "INSERT INTO lab_trades (strategy, symbol, opened, entry, stop, target, shares, hold_days, "
                              "why, features, spy_entry, closed, exit, ret, spy_ret, why_closed, regime, status, "
                              "backfilled) VALUES ('trend', 'AAPL', '2024-01-02', 100, 95, 110, 10, 28, 'x', ?, 400, "
                              "'2024-01-20', 101, ?, 0.01, 'x', 'up', 'closed', TRUE)",
                      (json.dumps({"rsi": 40.0 + i, "spike_days": 5}), 0.01 * i))
    with TestClient(server.app) as client:
        assert client.get("/api/invest/model-export").status_code == 401
        res = client.get("/api/invest/model-export", headers={"Authorization": "Bearer s3cret"})
    z = zipfile.ZipFile(io.BytesIO(res.content))
    assert sorted(z.namelist()) == ["README.txt", "model.json", "rows.csv"]
    head = z.read("rows.csv").decode().splitlines()
    assert head[0].startswith("when,opened,made_money,regime,") and "rule_trend" in head[0] and "spike_days" in head[0]
    assert len(head) >= 4 and "not trained yet" in z.read("model.json").decode()
    # a replay with new figures: the next weekly training retrains even without 50 new trades
    monkeypatch.setattr(modeltrain, "rows", lambda m, d: [{"y": i % 2, "x": {}, "when": "2024"} for i in range(240)])
    monkeypatch.setattr(modeltrain, "latest", lambda m, d: {"trained_on": "2026-11-16", "n_rows": 240,
                                                            "status": "rejected", "result": {}})
    memory.set("modeltrain:fresh:lab", "2026-11-10")
    assert not modeltrain.readiness(memory, "lab")["train_now"]
    memory.set("modeltrain:fresh:lab", "2026-12-02")
    assert modeltrain.readiness(memory, "lab")["train_now"]


def test_a_busy_filer_s_older_13fs_come_from_its_older_pages(memory, monkeypatch):
    monkeypatch.setattr(pros, "FUNDS", {"0001067983": ("Berkshire Hathaway", "Warren Buffett")})
    asked = []
    inner = sec(asked)

    def fetch(url, data=None, headers=None):
        if "/submissions/CIK0001067983.json" in url:
            asked.append(url)
            return json.dumps({"name": "BERKSHIRE HATHAWAY INC", "filings": {
                "recent": {"form": ["4", "13F-HR"], "accessionNumber": ["y", "0001-26-000003"],
                           "filingDate": ["2026-11-20", "2026-11-14"], "reportDate": ["", "2026-09-30"]},
                "files": [{"name": "CIK0001067983-submissions-001.json"}]}}).encode()
        if url.endswith("submissions-001.json"):
            asked.append(url)
            return json.dumps({"form": ["13F-HR"], "accessionNumber": ["0001-26-000002"], "filingDate": ["2026-08-14"],
                               "reportDate": ["2026-06-30"]}).encode()
        return inner(url, data, headers)
    assert pros.refresh(memory, ENV, fetch, quarters=2)["new_filings"] == 2
    assert any(u.endswith("submissions-001.json") for u in asked)
    assert pros.timeline(memory)("2026-11-20")["NVDA"] == (1, 1)  # new against the older filing
