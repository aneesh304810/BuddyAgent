"""Cancel it: after the owner's yes, the phone taps through the service's cancel pages (canceltap.py), declining
offers to stay, and stops at a sign-in, a code, a CAPTCHA or a screen it doesn't recognise. Then statuses (active
until), saved vs potential, and services that do the same job."""

import asyncio
import json
from datetime import date, timedelta

from datetime import datetime

from buddy import canceltap, finance, subcancel, tools
from buddy.memory import Memory
from buddy.money import Money

TODAY = date(2026, 11, 28)


def b(i, t, kind="button", **kw):
    return {"i": i, "kind": kind, "t": t, **kw}


def txt(t):
    return {"kind": "text", "t": t}


HULU = [
    [txt("Hulu"), txt("Your Account"), b("f1", "Manage Plan"), b("f2", "Cancel Your Subscription"), b("f3", "Log Out")],
    [txt("Hulu"), txt("Before you go: get 50% off for 3 months"), b("f1", "Get This Offer"), b("f2", "Continue to Cancel")],
    [txt("Hulu"), txt("Why are you canceling?"), b("f1", "Price", "radio"), b("f2", "Prefer not to say", "radio"),
     b("f3", "Continue")],
    [txt("Hulu"), txt("Why are you canceling?"), b("f1", "Price", "radio"),
     b("f2", "Prefer not to say", "radio", checked=True), b("f3", "Continue")],
    [txt("Hulu"), txt("Your subscription will be canceled on December 12, 2026."), b("f1", "Go Back"),
     b("f2", "No thanks"), b("f3", "Cancel Subscription")],
    [txt("Hulu"), txt("Your subscription has been canceled. You can keep watching until December 12, 2026."),
     b("f1", "Restart Subscription")],
]


class Phone:
    """The phone, scripted: each read shows the current screen; each allowed tap moves to the next one."""

    def __init__(self, screens, app="com.android.chrome", refuse=False, error=None):
        self.screens, self.app, self.refuse, self.error = screens, app, refuse, error
        self.at, self.taps, self.sent = 0, [], []

    async def __call__(self, msg):
        self.sent.append(msg)
        if msg["action"] == "read":
            if self.error:
                return {"error": self.error, "app": "com.netflix.mediaclient"}
            return {"app": self.app, "nodes": self.screens[self.at], "can_scroll": False}
        if msg["action"] == "cancel_tap":
            field = msg["fills"][0]["field"]
            label = next(n["t"] for n in self.screens[self.at] if n.get("i") == field)
            if self.refuse:
                return {"done": [], "skipped": [{"field": field, "why": "not a cancel button"}]}
            self.taps.append(label)
            self.at = min(self.at + 1, len(self.screens) - 1)
            return {"done": [field], "skipped": []}
        return {}


async def _nap(_s):
    return None


def drive(phone, merchant="Hulu"):
    opened = []

    async def open_page():
        opened.append(True)
    got = asyncio.run(canceltap.drive(phone, merchant, open_page, today=TODAY, sleep=_nap))
    return got, opened


def test_hulu_is_tapped_through_offers_declined_and_done_with_its_end_date():
    phone = Phone(HULU)
    got, opened = drive(phone)
    assert opened == [True] and got["result"] == "done" and got["until"] == "2026-12-12"
    assert phone.taps == ["Cancel Your Subscription", "Continue to Cancel", "Prefer not to say", "Continue",
                          "Cancel Subscription"]  # never Get This Offer, Go Back or No thanks (no offer there)
    assert "declined the offer" in got["taps"][1] and "has been canceled" in got["page"]
    assert all(m["fills"][0]["merchant"] == "hulu" for m in phone.sent if m["action"] == "cancel_tap")


def test_it_stops_at_a_sign_in_or_a_captcha_and_never_types():
    login = [[txt("Hulu"), txt("Log in to continue"), {"i": "f1", "kind": "edit", "t": "Email"},
              {"i": "f2", "kind": "secret", "t": ""}, b("f3", "Log In")]]
    got, _ = drive(Phone(login))
    assert got["result"] == "stopped" and "sign in" in got["say"] and got["taps"] == []
    robot = [[txt("Hulu"), txt("Please confirm: I'm not a robot"), b("f1", "Continue")]]
    assert drive(Phone(robot))[0]["result"] == "stopped"


def test_it_never_taps_pay_keep_or_accept_and_hands_over_when_nothing_fits():
    offer_only = [[txt("Hulu"), txt("Stay for $5.99/mo"), b("f1", "Accept Offer"), b("f2", "Keep My Plan"),
                   b("f3", "Switch to Basic")]]
    phone = Phone(offer_only)
    got, _ = drive(phone)
    assert got["result"] == "stopped" and "over to you" in got["say"] and phone.taps == []


def test_it_stops_when_the_phone_refuses_or_shows_another_app():
    got, _ = drive(Phone(HULU, refuse=True))
    assert got["result"] == "stopped" and "didn't tap" in got["say"]
    got, _ = drive(Phone(HULU, error="not_browser"))
    assert got["result"] == "stopped" and "didn't come up in the browser" in got["say"]
    other = [[txt("Netflix"), b("f1", "Finish Cancellation")]]
    got, _ = drive(Phone(other))  # the page in front isn't Hulu's: not touched
    assert got["result"] == "stopped" and "isn't Hulu's" in got["say"]


def test_google_play_opens_the_subscription_then_cancels_it():
    play = [
        [txt("Subscriptions"), txt("Active"), b("f1", "YouTube Premium $13.99/month"), b("f2", "Duolingo Super $12.99/month")],
        [txt("Duolingo Super"), txt("Next payment Dec 20"), b("f1", "Change plan"), b("f2", "Cancel subscription")],
        [txt("Duolingo"), txt("Why are you cancelling?"), b("f1", "I don't use it enough", "radio"),
         b("f2", "Decline to answer", "radio"), b("f3", "Continue")],
        [txt("Duolingo"), txt("Why are you cancelling?"), b("f1", "I don't use it enough", "radio"),
         b("f2", "Decline to answer", "radio", checked=True), b("f3", "Continue")],
        [txt("Duolingo Super"), txt("You'll lose access on Dec 20"), b("f1", "Back"), b("f2", "Cancel subscription")],
        [txt("Duolingo Super"), txt("Canceled"), b("f1", "Resubscribe")],
    ]
    phone = Phone(play, app=canceltap.PLAY_STORE)
    got, _ = drive(phone, "Google *Duolingo")
    assert got["result"] == "done"
    assert phone.taps == ["Duolingo Super $12.99/month", "Cancel subscription", "Decline to answer", "Continue",
                          "Cancel subscription"]
    assert canceltap.words_for("Google *Duolingo") == ["duolingo"]


def _charges(mem, merchant, amount=17.99, days=("2026-09-12", "2026-10-12", "2026-11-12")):
    money = Money(mem)
    for i, d in enumerate(days):
        money.add_transaction(amount, "USD", merchant, "subscriptions", d, card="1004", source=f"t:{merchant}:{i}")


def _hulu(mem, next_charge="2026-12-12"):
    _charges(mem, "Hulu")
    finance.Finance(mem).find_subscriptions(TODAY)
    mem.db.execute("UPDATE fin_subscriptions SET next_charge = ?", (next_charge,))
    mem.db.commit()


class Thrift:
    def __init__(self):
        self.asked = None

    def ask_action(self, question, go, **kw):
        self.asked = (question, go)
        return "ASKED: " + question


def test_cancel_hulu_one_yes_then_done_active_until_and_saved_once_the_charge_doesnt_come(monkeypatch):
    mem = Memory(":memory:")
    finance.Finance(mem)
    _hulu(mem)
    links, phone, thrift = [], Phone(HULU), Thrift()

    async def open_links(x):
        links.extend(x)
    fixed = lambda: datetime(2026, 11, 28, 12, 0)  # noqa: E731
    monkeypatch.setattr(subcancel, "local_now", fixed)
    monkeypatch.setattr(tools, "local_now", fixed)
    out = asyncio.run(subcancel.start(mem, thrift, {"action": "start", "what": "hulu", "route": "guided"}, open_links,
                                      phone_request=phone, sleep=_nap))
    assert out.startswith("ASKED: Cancel Hulu") and "tap through it myself" in out and phone.sent == []  # nothing yet
    said = asyncio.run(thrift.asked[1]())
    assert said.startswith("Done: Hulu is cancelled, active until 2026-12-12")
    assert links[0]["app"] == "browser:https://secure.hulu.com/account"
    job = subcancel.status(mem, TODAY)["cancellations"][0]
    assert job["status"] == "confirmed" and job["active_until"] == "2026-12-12" and job["route"] == "guided"
    s = subcancel.savings(mem, TODAY)["USD"]
    assert s["potential_yearly"] == round(17.99 * 12, 2) and s["saved"] == 0
    later = date(2026, 12, 20)
    assert any("cancelled for good" in u and "$17.99 not charged" in u for u in subcancel.check(mem, later))
    s = subcancel.savings(mem, date(2027, 1, 20))["USD"]
    assert s["missed_charges"] == 2 and s["saved"] == round(2 * 17.99, 2) and s["potential_yearly"] == 0


def test_without_the_phone_it_still_walks_you_through():
    mem = Memory(":memory:")
    finance.Finance(mem)
    _hulu(mem)
    opened = []

    async def open_links(x):
        opened.extend(x)
    out = json.loads(asyncio.run(subcancel.run_tool(mem, {"action": "start", "what": "hulu"}, None, open_links)))
    assert "next" in out and opened[0]["url"].startswith("https://secure.hulu.com")


def test_two_services_that_do_the_same_job_are_flagged():
    mem = Memory(":memory:")
    fin = finance.Finance(mem)
    for name in ("Netflix", "Hulu", "Spotify"):
        _charges(mem, name, 15.49, ("2026-09-05", "2026-10-05", "2026-11-05"))
    fin.find_subscriptions(TODAY)
    flags = {s["merchant"]: s["flags"] for s in fin.subscriptions()["subscriptions"]}
    netflix = next(k for k in flags if "netflix" in k.lower())
    hulu = next(k for k in flags if "hulu" in k.lower())
    spotify = next(k for k in flags if "spotify" in k.lower())
    assert any(f.startswith("same kind as") and "video streaming" in f and hulu in f for f in flags[netflix])
    assert not any(f.startswith("same kind") for f in flags[spotify])
    fin.decide(hulu, "cancel")  # once one is being cancelled, the other isn't flagged any more
    flags = {s["merchant"]: s["flags"] for s in fin.subscriptions()["subscriptions"]}
    assert not any(f.startswith("same kind") for f in flags[netflix])
    assert not any("same kind" in x for r in subcancel.review(mem)["subscriptions"] for x in r["look_at"])


def test_old_databases_get_the_new_columns():
    mem = Memory(":memory:")
    mem.db.execute("CREATE TABLE fin_cancel_jobs (id INTEGER PRIMARY KEY, subscription_id INTEGER NOT NULL, merchant TEXT "
                   "NOT NULL, route TEXT NOT NULL, target TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'waiting', "
                   "started TEXT NOT NULL, call_id INTEGER, note TEXT NOT NULL DEFAULT '', told TEXT NOT NULL DEFAULT '', "
                   "updated_at TEXT NOT NULL)")
    assert subcancel.status(mem, TODAY + timedelta(days=1))["cancellations"] == []
