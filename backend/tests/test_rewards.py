"""Welcome bonuses and points balances: counted in code, said once, never acted on."""

import asyncio
import json
from datetime import date, datetime, timezone

import pytest

from buddy import rewards
from buddy.finance import Finance
from buddy.memory import Memory
from buddy.money import Money
from buddy.rewards import Rewards, add_months, program_of
from buddy.tools import ToolError

TODAY = date(2026, 12, 24)


@pytest.fixture
def mem(monkeypatch):
    memory = Memory(":memory:")
    Money(memory)
    Finance(memory)
    monkeypatch.setattr(rewards, "local_now", lambda: datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc))
    memory.db.execute("INSERT INTO fin_cards (key, name, issuer, last4, updated_at) VALUES "
                      "('chase|0457', 'Sapphire Preferred', 'Chase', '0457', '2026-12-01'), "
                      "('amex|9001', 'Platinum Card', 'American Express', '9001', '2026-12-01')")
    return memory


def spend(memory, n, day, amount, card="0457", category="shopping"):
    memory.db.execute(
        "INSERT INTO transactions (day, amount, currency, merchant, category, card, source, created_at) "
        "VALUES (?, ?, 'USD', 'Shop', ?, ?, ?, ?)", (day, amount, category, card, f"t:{n}", day))


def test_a_bonus_counts_that_cards_purchases_less_returns_and_never_fees(mem):
    r = Rewards(mem)
    said = r.bonus_add("my Chase Sapphire", 4000, months=3, starts="2026-12-01", reward="80,000 points", today=TODAY)
    assert "Sapphire Preferred" in said and "ending 0457" in said and "by Mar 1, 2027" in said
    spend(mem, 1, "2026-12-03", 900)
    spend(mem, 2, "2026-12-10", 300)
    spend(mem, 3, "2026-12-12", -200)                     # a return comes off
    spend(mem, 4, "2026-12-05", 95, category="fees")      # the annual fee doesn't count
    spend(mem, 5, "2026-12-06", 500, card="9001")         # another card
    spend(mem, 6, "2026-11-20", 700)                      # before the card was opened
    b = r.bonuses(TODAY)[0]
    assert b["spent"] == 1000 and b["left"] == 3000 and b["days_left"] == 67
    assert b["latest_purchase"] == "2026-12-12" and b["percent"] == 25
    assert round(b["per_day"], 2) == round(3000 / 67, 2)
    assert b["on_track"] is False and "behind" in b["say"]   # $1,000 in 23 days projects to about $3,900


def test_on_track_and_reached(mem):
    r = Rewards(mem)
    r.bonus_add("Sapphire", 4000, deadline="2027-03-01", starts="2026-12-01", today=TODAY)
    spend(mem, 1, "2026-12-10", 2000)
    b = r.bonuses(TODAY)[0]
    assert b["on_track"] and "on track" in b["say"]
    spend(mem, 2, "2026-12-20", 2100)
    b = r.bonuses(TODAY)[0]
    assert b["reached"] and b["left"] == 0 and "should post" in b["say"]


def test_a_card_buddy_cannot_see_uses_what_the_owner_says(mem):
    r = Rewards(mem)
    said = r.bonus_add("Venture X", 4000, months=3, starts="2026-12-01", today=TODAY)
    assert "can't see this card's purchases" in said
    assert r.bonuses(TODAY)[0]["spent"] == 0
    assert "$1,250 of $4,000" in r.bonus_spent("venture", 1250)
    assert r.bonuses(TODAY)[0]["spent"] == 1250


def test_reminders_are_said_once_and_the_early_ones_only_when_behind(mem):
    r = Rewards(mem)
    r.bonus_add("Sapphire", 4000, deadline="2027-01-20", starts="2026-10-20", today=TODAY)   # 27 days left
    spend(mem, 1, "2026-11-01", 3900)                                                          # on track
    assert r.bonus_alerts(TODAY) == []                       # the 30-day reminder is only for a pace that falls short
    spend(mem, 2, "2026-11-02", -3000)                                                         # now behind
    alerts = r.bonus_alerts(TODAY)
    assert [a["mark"] for a in alerts] == ["d30"] and "behind" in alerts[0]["text"]
    r.told_bonus(alerts[0])
    assert r.bonus_alerts(TODAY) == []
    a7 = r.bonus_alerts(date(2027, 1, 14))                   # 6 days left: said whatever the pace
    assert [a["mark"] for a in a7] == ["d7"]
    r.told_bonus(a7[0])
    spend(mem, 3, "2027-01-15", 3200)
    done = r.bonus_alerts(date(2027, 1, 16))
    assert [a["mark"] for a in done] == ["reached"] and "🎉" in done[0]["text"]
    r.told_bonus(done[0])
    assert r.bonus_alerts(date(2027, 1, 16)) == []


def test_a_missed_deadline_is_said_once_and_closes_the_bonus(mem):
    r = Rewards(mem)
    r.bonus_add("Sapphire", 4000, deadline="2026-12-30", starts="2026-10-01", today=TODAY)
    late = r.bonus_alerts(date(2026, 12, 31))
    assert [a["mark"] for a in late] == ["missed"]
    r.told_bonus(late[0])
    assert r.bonuses(date(2026, 12, 31)) == []
    assert r.view(date(2026, 12, 31))["closed"][0]["status"] == "missed"


def test_bonus_input_is_checked(mem):
    r = Rewards(mem)
    with pytest.raises(ToolError):
        r.bonus_add("", 4000, today=TODAY)
    with pytest.raises(ToolError):
        r.bonus_add("Sapphire", "lots", today=TODAY)
    with pytest.raises(ToolError):
        r.bonus_add("Sapphire", 4000, deadline="2026-11-01", starts="2026-12-01", today=TODAY)
    r.bonus_add("Sapphire", 4000, today=TODAY)
    r.bonus_add("Platinum", 8000, today=TODAY)
    with pytest.raises(ToolError, match="Which bonus"):
        r.bonus_close("", "earned")
    assert "earned" in r.bonus_close("platinum", "earned")
    assert [b["card"] for b in r.bonuses(TODAY)] == ["Sapphire Preferred"]


def test_a_dropped_bonus_is_deleted_and_closed_ones_go_after_a_year(mem):
    r = Rewards(mem)
    r.bonus_add("Sapphire", 4000, today=TODAY)
    r.bonus_add("Platinum", 8000, today=TODAY)
    assert "deleted" in r.bonus_close("sapphire", "dropped")
    r.bonus_close("platinum", "earned")
    assert [dict(x)["card"] for x in mem.db.execute("SELECT card FROM rw_bonuses")] == ["Platinum Card"]
    r.prune()
    assert mem.db.execute("SELECT COUNT(*) AS n FROM rw_bonuses").fetchone()["n"] == 1     # closed today: kept
    mem.db.execute("UPDATE rw_bonuses SET closed_at = '2025-01-01T00:00:00+00:00'")
    mem.db.execute("INSERT INTO rw_balance_log (program, day, balance, source) VALUES ('delta', '2020-01-01', 5, 'x')")
    r.prune()
    assert mem.db.execute("SELECT COUNT(*) AS n FROM rw_bonuses").fetchone()["n"] == 0
    assert mem.db.execute("SELECT COUNT(*) AS n FROM rw_balance_log").fetchone()["n"] == 0


def test_a_card_is_never_picked_by_its_issuer_alone_and_cash_advances_never_count(mem):
    r = Rewards(mem)
    said = r.bonus_add("Chase Freedom", 500, months=3, starts="2026-12-01", today=TODAY)   # only a Sapphire is connected
    assert "couldn't match it to a connected card" in said and r.bonuses(TODAY)[0]["last4"] == ""
    r.bonus_close("freedom", "dropped")
    r.bonus_add("the card ending 0457", 500, months=3, starts="2026-12-01", today=TODAY)
    spend(mem, 1, "2026-12-05", 300, category="cash")             # a cash advance
    spend(mem, 2, "2026-12-06", 120)
    assert r.bonuses(TODAY)[0]["spent"] == 120


def test_a_met_bonus_long_past_its_deadline_is_filed_as_earned(mem):
    r = Rewards(mem)
    r.bonus_add("Sapphire", 500, deadline="2026-12-30", starts="2026-12-01", today=TODAY)
    spend(mem, 1, "2026-12-05", 600)
    met = r.bonus_alerts(TODAY)
    r.told_bonus(met[0])
    assert r.bonus_alerts(date(2027, 1, 15)) == [] and len(r.bonuses(date(2027, 1, 15))) == 1   # still shown
    assert r.bonus_alerts(date(2027, 2, 5)) == [] and r.bonuses(date(2027, 2, 5)) == []
    assert r.view(date(2027, 2, 5))["closed"][0]["status"] == "earned"


def test_advice_says_whether_usual_spending_would_reach_the_bonus(mem):
    r = Rewards(mem)
    r.bonus_add("Sapphire", 4000, months=3, starts="2026-12-01", today=TODAY)
    assert r.usual_daily(TODAY) is None
    assert r.advice(TODAY)[0]["kind"] == "bonus_keep" and "$4,000 to go" in r.advice(TODAY)[0]["text"]
    spend(mem, 1, "2026-10-26", 6000, card="9001")                # their usual spending sits on another card
    spend(mem, 2, "2026-11-20", 300, card="9001", category="fees")
    assert r.usual_daily(TODAY) == 100.0                          # $6,000 over the 60 days the feed covers
    tip = r.advice(TODAY)[0]
    assert tip["kind"] == "bonus_shift" and "Put your everyday card spending on Sapphire Preferred" in tip["text"]
    assert "about $100 a day" in tip["text"] and "takes about 40 days; you have 67" in tip["text"]
    mem.db.execute("UPDATE transactions SET amount = 600 WHERE source = 't:1'")        # $10 a day: not enough
    tip = r.advice(TODAY)[0]
    assert tip["kind"] == "bonus_short" and "about $3,330 short by Mar 1, 2027" in tip["text"]
    assert "Don't spend extra just for the bonus" in tip["text"]


def test_advice_never_contradicts_on_track_and_a_young_feed_is_not_averaged_over_sixty_days(mem):
    r = Rewards(mem)
    r.bonus_add("Sapphire", 4000, months=3, starts="2026-12-01", today=TODAY)
    spend(mem, 1, "2026-12-10", 1500)                             # 23 days in: $65 a day on the new card
    b = r.bonuses(TODAY)[0]
    assert b["on_track"] and r.usual_daily(TODAY) == 100.0        # 15 days of feed, not 60
    tip = r.advice(TODAY)[0]
    assert tip["kind"] == "bonus_keep" and "you're on track" in tip["text"] and "short" not in tip["text"]
    assert "takes about 39 days, and you have 67" in tip["text"]


def test_advice_names_points_about_to_lapse_and_shows_in_the_overview(mem):
    r = Rewards(mem)
    assert r.advice(TODAY) == []
    r.set_balance("Flying Blue", 60000, expires="2027-02-10", expiring=20000, today=TODAY)
    r.set_balance("Delta", 9000, expires="2028-01-01", today=TODAY)                    # far off: not advice yet
    tips = r.advice(TODAY)
    assert [t["kind"] for t in tips] == ["expiring"] and "20,000 Air France-KLM Flying Blue" in tips[0]["text"]
    assert "What I'd do (worked out from your own numbers):" in r.overview_text(TODAY)
    assert r.view(TODAY)["advice"] == tips
    assert "20,000 Air France-KLM Flying Blue" in asyncio.run(rewards.run_tool(mem, {"action": "advice"}))


def test_a_lapse_date_already_past_is_not_kept(mem):
    r = Rewards(mem)
    r.set_balance("Hilton", 50000, expires="2026-11-01", today=TODAY)
    assert r.balances()[0]["expires"] == ""


def test_add_months_keeps_the_month_end():
    assert add_months(date(2026, 11, 30), 3) == date(2027, 2, 28)
    assert add_months(date(2026, 12, 1), 3) == date(2027, 3, 1)


def test_programs_are_recognised_by_how_people_name_them():
    assert program_of("Amex points")[0] == "amex_mr"
    assert program_of("Chase Ultimate Rewards")[0] == "chase_ur"
    assert program_of("delta skymiles")[:2] == ("delta", "Delta SkyMiles")
    assert program_of("Flying Blue")[0] == "flyingblue"
    assert program_of("flyingblue")[0] == "flyingblue"                      # the key itself
    assert program_of("Wyndham Rewards") == ("wyndham_rewards", "Wyndham Rewards", "other")
    with pytest.raises(ToolError):
        program_of("  ")


def test_a_balance_has_a_dollar_value_and_says_where_the_figure_comes_from(mem, monkeypatch):
    monkeypatch.delenv("BUDDY_POINT_CENTS", raising=False)
    r = Rewards(mem)
    said = r.set_balance("Amex points", "182,000", today=TODAY)
    assert "182,000 Amex Membership Rewards" in said and "$1,820" in said and "placeholder" in said
    assert "at 1 cent each (a placeholder" in said
    assert "1.6 cents a point (your own figure)" in r.set_value("Amex Membership Rewards", 1.6)
    b = r.balances()[0]
    assert b["value"] == 2912.0 and b["basis"] == "your own figure"
    r.set_value("Amex Membership Rewards", "default")
    assert r.balances()[0]["cents"] == 1.0
    with pytest.raises(ToolError):
        r.set_value("Amex points", 40)


def test_the_card_catalogs_published_value_is_used_only_while_that_catalog_is_on(mem, monkeypatch):
    from buddy import cardapi
    mem.set(cardapi.VALUES_KEY, json.dumps({"by": {"UR": {"name": "Chase Ultimate Rewards", "cents": 1.25}}}))
    r = Rewards(mem)
    r.set_balance("chase points", 80000, today=TODAY)
    b = r.balances()[0]
    assert b["cents"] == 1.0 and b["value"] == 800.0 and "catalog" not in b["basis"]   # off: nothing it saved is used
    monkeypatch.setenv("BUDDY_CARDAPI", "on")
    b = r.balances()[0]
    assert b["cents"] == 1.25 and b["value"] == 1000.0 and "catalog" in b["basis"]


def test_an_older_balance_never_replaces_a_newer_one_and_changes_are_kept(mem):
    r = Rewards(mem)
    r.set_balance("Delta", 40000, as_of="2026-12-01", today=TODAY)
    r.set_balance("Delta", 52000, as_of="2026-12-20", today=TODAY)
    assert "kept that one" in r.set_balance("Delta", 30000, as_of="2026-11-01", today=TODAY)
    b = r.balances()[0]
    assert b["balance"] == 52000 and b["change"] == 12000 and b["since"] == "2026-12-01"
    assert "Forgot" in r.forget("skymiles") and r.balances() == []


def test_points_about_to_lapse_are_said_once_per_step(mem):
    r = Rewards(mem)
    r.set_balance("Flying Blue", 60000, expires="2027-02-10", expiring=20000, today=TODAY)   # 48 days away
    alerts = r.expiry_alerts(TODAY)
    assert [a["mark"] for a in alerts] == ["d60"] and "20,000 Air France-KLM Flying Blue" in alerts[0]["text"]
    r.told_expiry(alerts[0])
    assert r.expiry_alerts(TODAY) == []
    assert [a["mark"] for a in r.expiry_alerts(date(2027, 1, 20))] == ["d30"]
    r.set_balance("Flying Blue", 61000, today=date(2027, 1, 5))            # a newer balance keeps the lapse date
    assert r.balances()[0]["expires"] == "2027-02-10"
    assert r.expiry_alerts(date(2027, 2, 11)) == []                         # past: nothing to say


def add_email(memory, title, body, sender="Delta Air Lines <no-reply@delta.com>", when=""):
    from buddy.connectors.hub import ConnectorHub
    ConnectorHub(memory, env={}, registry={})        # creates the records table
    now = datetime.now(timezone.utc).isoformat()
    memory.db.execute("INSERT INTO records (source, external_id, kind, title, body, start_at, data, synced_at) "
                      "VALUES ('email', ?, 'email', ?, ?, ?, ?, ?)",
                      (title + body, title, body, when or now, json.dumps({"from": sender}), now))


def test_only_emails_that_state_a_balance_are_read_and_each_once(mem):
    add_email(mem, "Your SkyMiles statement", "Your SkyMiles balance: 52,340 miles as of December 18. "
              "Paid with card 4111 1111 1111 1111.")
    add_email(mem, "Earn 5,000 bonus miles", "Book by Friday to earn 5,000 SkyMiles miles on your next trip.")
    add_email(mem, "Your order shipped", "Arriving Tuesday.", "Shop <a@shop.com>")
    asked = []

    async def ask(memory, prompt):
        asked.append(prompt)
        return {"rewards_email": True, "program": "Delta SkyMiles", "balance": 52340, "as_of": "2026-12-18",
                "expiring": []}
    r = Rewards(mem, ask=ask)
    assert asyncio.run(r.scan_emails()) == 1
    assert len(asked) == 1 and "statement" in asked[0]          # the offer to earn and the shop email aren't read
    assert "4111" not in asked[0] and "card ****1111" in asked[0]   # a card number in the email is masked first
    b = r.balances()[0]
    assert (b["program"], b["balance"], b["as_of"], b["source"]) == ("delta", 52340, "2026-12-18", "email")
    assert asyncio.run(r.scan_emails()) == 0 and len(asked) == 1


def test_an_old_statement_is_not_read(mem):
    add_email(mem, "Your SkyMiles statement", "Your SkyMiles balance: 41,000 miles.", when="2025-01-05T10:00:00+00:00")
    asked = []

    async def ask(memory, prompt):
        asked.append(prompt)
        return {"rewards_email": True, "program": "Delta SkyMiles", "balance": 41000}
    r = Rewards(mem, ask=ask)
    assert asyncio.run(r.scan_emails()) == 0 and asked == [] and r.balances() == []


def test_an_email_claude_says_is_not_a_balance_changes_nothing(mem):
    add_email(mem, "Your Bonvoy account summary", "Your points balance may qualify: 10,000 points offer inside.",
              "Marriott <x@marriott.com>")

    async def ask(memory, prompt):
        return {"rewards_email": False}
    r = Rewards(mem, ask=ask)
    assert asyncio.run(r.scan_emails()) == 0 and r.balances() == []


def test_the_overview_reads_plainly(mem):
    r = Rewards(mem)
    assert "Nothing tracked yet" in r.overview_text(TODAY)
    r.bonus_add("Sapphire", 4000, months=3, starts="2026-12-01", reward="80,000 points", today=TODAY)
    r.set_balance("United", 30000, today=TODAY)
    text = r.overview_text(TODAY)
    assert "Welcome bonus, Sapphire Preferred (80,000 points)" in text
    assert "United MileagePlus: 30,000 as of Dec 24 (you told me): about $300 at 1 cent each" in text
    v = r.view(TODAY)
    assert v["total_value"] == 300.0 and len(v["bonuses"]) == 1 and "never transfers" in v["note"]


def test_the_tool_runs_each_action(mem):
    run = lambda **a: asyncio.run(rewards.run_tool(mem, a))  # noqa: E731
    assert "Tracking it" in run(action="bonus_add", card="Sapphire", target=4000, months=3)
    assert "Saved" in run(action="balance", program="Hilton points", balance=120000)
    assert "Hilton Honors" in run(action="overview")
    assert "Stopped tracking" in run(action="bonus_drop", which="sapphire")
    assert Rewards(mem).bonuses() == []
    assert "Forgot" in run(action="forget", program="hilton honors")
    with pytest.raises(ToolError):
        run(action="nope")
