"""Gmail agent: search, read, draft, send and clean up, against a fake Gmail."""

import asyncio
import json

import pytest

from agents.gmail import mailbox as mb
from agents.gmail import server as gmail_server
from buddy.agents import AgentRegistry, AgentSpec, ApprovalNeeded
from buddy.memory import Memory


def raw_mail(gid, sender, subject, body="Hello", unsubscribe=""):
    extra = f"List-Unsubscribe: {unsubscribe}\r\n" if unsubscribe else ""
    return (f"Message-ID: <m{gid}@x.com>\r\nFrom: {sender}\r\nTo: me@gmail.com\r\nSubject: {subject}\r\n"
            f"Date: Fri, 16 Oct 2026 09:00:00 -0400\r\n{extra}Content-Type: text/plain\r\n\r\n{body}\r\n").encode()


class FakeGmail:
    """Just enough of Gmail's IMAP: labels, flags, X-GM-RAW search, MOVE, APPEND."""

    def __init__(self):
        self.mail = {}  # uid -> dict
        self.drafts = []
        self.selected = None
        self.literal = None
        add = self.add
        add(1, 1001, "Chase <alerts@chase.com>", "Payment due", "Pay $412 on card 4111 1111 1111 1111")
        add(2, 1002, "Shop <deals@shop.com>", "50% off", unsub="<https://shop.com/unsub>")
        add(3, 1003, "Shop <deals@shop.com>", "Last chance", unsub="<https://shop.com/unsub>")
        add(4, 1004, "Priya <priya@work.com>", "Lunch?", "Lunch Friday?", seen=True)

    def add(self, uid, gid, sender, subject, body="Hello", unsub="", seen=False):
        self.mail[uid] = {"gid": gid, "raw": raw_mail(gid, sender, subject, body, unsub),
                          "from": sender.lower(), "labels": {"\\Inbox"}, "seen": seen, "trash": False}

    # imaplib.IMAP4_SSL surface
    def __call__(self, host, timeout=None):
        return self

    def login(self, user, password):
        if password != "apppass":
            raise mb.imaplib.IMAP4.error("bad login")

    def list(self):
        return "OK", [b'(\\HasNoChildren \\All) "/" "[Gmail]/All Mail"',
                      b'(\\HasNoChildren \\Trash) "/" "[Gmail]/Trash"',
                      b'(\\HasNoChildren \\Drafts) "/" "[Gmail]/Drafts"']

    def select(self, folder, readonly=False):
        self.selected = (folder, readonly)

    def logout(self):
        pass

    def append(self, folder, flags, when, raw):
        self.drafts.append((folder, flags, raw))

    def _match(self, query):
        out = []
        for uid, m in sorted(self.mail.items()):
            if m["trash"]:
                continue
            ok = True
            for term in query.split():
                if term.startswith("from:"):
                    ok &= term[5:].lower() in m["from"]
                elif term == "in:inbox":
                    ok &= "\\Inbox" in m["labels"]
                elif term == "is:unread":
                    ok &= not m["seen"]
                elif term.startswith("rfc822msgid:"):
                    ok &= f"<{term[12:]}>".encode() in m["raw"]
            if ok:
                out.append(uid)
        return out

    def uid(self, command, *args):
        if command == "SEARCH":
            if args[0] == "X-GM-MSGID":
                found = [u for u, m in self.mail.items() if str(m["gid"]) == args[1]]
            elif args[0] == "CHARSET":
                found = self._match(self.literal.decode())
            else:
                found = self._match(args[1].strip('"'))
            return "OK", [" ".join(map(str, found)).encode()]
        uids = [int(u) for u in args[0].split(",")]
        if command == "FETCH":
            data = []
            for u in uids:
                m = self.mail[u]
                flags = "\\Seen" if m["seen"] else ""
                body = m["raw"] if "BODY.PEEK[]" in args[1] else m["raw"].split(b"\r\n\r\n")[0] + b"\r\n\r\n"
                data += [(f"{u} (UID {u} X-GM-MSGID {m['gid']} FLAGS ({flags}) BODY[] {{{len(body)}}}".encode(), body), b")"]
            return "OK", data
        if command == "STORE":
            for u in uids:
                if args[1] == "-X-GM-LABELS":
                    self.mail[u]["labels"].discard("\\Inbox")
                elif args[1] == "+X-GM-LABELS":
                    self.mail[u]["labels"].add(args[2].strip("()").strip('"'))
                elif args[1] == "+FLAGS":
                    self.mail[u]["seen"] = True
            return "OK", []
        if command == "MOVE":
            for u in uids:
                self.mail[u]["trash"] = True
            return "OK", []
        raise AssertionError(command)


class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, user, password):
        assert password == "apppass"

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


@pytest.fixture
def gmail():
    fake = FakeGmail()
    FakeSMTP.sent = []
    return fake, mb.Mailbox("me@gmail.com", "apppass", imap_factory=fake, smtp_factory=FakeSMTP)


def test_search_and_read_keep_mail_unread(gmail):
    fake, box = gmail
    found = box.search("from:shop in:inbox")
    assert found["total_matches"] == 2 and [m["subject"] for m in found["messages"]] == ["Last chance", "50% off"]
    assert fake.selected == ('"[Gmail]/All Mail"', True)  # read-only
    message = box.read("1001")
    assert "Pay $412" in message["text"] and not fake.mail[1]["seen"]


def test_inbox_summary_finds_the_noisy_senders(gmail):
    _, box = gmail
    summary = box.inbox_summary(30)
    top = summary["top_senders"][0]
    assert top == {"sender": "deals@shop.com", "messages": 2, "unread": 2, "newsletter": True}
    assert summary["inbox_messages"] == 4 and summary["unread"] == 3


def test_cleanup_archive_trash_mark_read_label(gmail):
    fake, box = gmail
    assert box.archive("from:shop")["matched"] == 2
    assert "\\Inbox" not in fake.mail[2]["labels"] and "\\Inbox" in fake.mail[1]["labels"]
    assert box.mark_read(ids=["1001"])["matched"] == 1 and fake.mail[1]["seen"]
    box.label("Bills", ids=["1001"])
    assert "Bills" in fake.mail[1]["labels"]
    assert box.trash("from:shop")["matched"] == 2 and fake.mail[3]["trash"]
    assert fake.selected[1] is False  # changes need a writable mailbox
    with pytest.raises(mb.MailError):
        box.archive()  # nothing said: nothing touched


def test_unsubscribe_links(gmail):
    _, box = gmail
    assert box.unsubscribe_links("deals@shop.com")["unsubscribe"] == ["<https://shop.com/unsub>"]


def test_draft_and_reply_threading(gmail):
    fake, box = gmail
    box.draft("priya@work.com", "", "Friday works!", reply_to_id="1004")
    folder, flags, raw = fake.drafts[0]
    assert folder == '"[Gmail]/Drafts"' and b"Subject: Re: Lunch?" in raw and b"In-Reply-To: <m1004@x.com>" in raw
    box.send("priya@work.com", "", "See you then", reply_to_id="1004")
    msg = FakeSMTP.sent[0]
    assert msg["Subject"] == "Re: Lunch?" and msg["References"] == "<m1004@x.com>"
    with pytest.raises(mb.MailError):
        box.send("not-an-address", "x", "y")


def test_bad_app_password_is_a_clear_error():
    with pytest.raises(mb.MailError, match="app password"):
        mb.Mailbox("me@gmail.com", "wrong", imap_factory=FakeGmail()).search("x")


def test_agent_reads_freely_but_asks_before_sending_or_cleaning(gmail, monkeypatch):
    fake, box = gmail
    monkeypatch.setattr(gmail_server, "_box", lambda account="": box)

    async def body():
        reg = AgentRegistry(Memory(":memory:"), [AgentSpec(
            name="gmail", server=gmail_server.server, approval_required=["*"],
            no_approval_for=["search_mail", "read_mail", "inbox_summary", "unsubscribe_links", "create_draft"],
        )])
        await reg.start()
        try:
            out = json.loads(await reg.call("gmail__read_mail", {"message_id": "1001"}, 1))
            assert "4111 1111" not in out["text"]  # masked before Claude sees it
            await reg.call("gmail__create_draft", {"to": "a@b.com", "subject": "Hi", "body": "Hey"}, 1)
            for tool, args in [("gmail__send_mail", {"to": "a@b.com", "subject": "Hi", "body": "Hey"}),
                               ("gmail__trash_mail", {"query": "from:shop"}),
                               ("gmail__archive_mail", {"query": "from:shop"})]:
                with pytest.raises(ApprovalNeeded):
                    await reg.call(tool, args, 1)
            assert not FakeSMTP.sent and not fake.mail[2]["trash"]  # nothing happened without a yes
            action_id = next(iter(reg.pending))
            await reg.confirm(action_id, 2)  # the user said yes in a later message
        finally:
            await reg.close()

    asyncio.run(body())
    assert len(fake.drafts) == 1
    assert FakeSMTP.sent or fake.mail[2]["trash"] or "\\Inbox" not in fake.mail[2]["labels"]


def test_every_email_found_says_how_to_open_it_in_gmail(gmail):
    _, box = gmail
    link = "https://mail.google.com/mail/u/?authuser=me@gmail.com#search/rfc822msgid%3Am1001%40x.com"
    assert box.search("from:chase")["messages"][0]["open"] == link
    assert box.read("1001")["open"] == link


def test_an_email_becomes_a_card_to_open_and_its_link_is_not_given_to_claude(gmail, monkeypatch):
    """'Give me a link to that email': the email is a card in the chat. The link is built before the masking of
    long numbers (a Message-ID can look like a card number) and Claude gets the card's id, never the link."""
    from buddy import cards

    fake, box = gmail
    fake.mail[1]["raw"] = fake.mail[1]["raw"].replace(b"<m1001@x.com>", b"<4111111111111111.77@mail.chase.com>")
    monkeypatch.setattr(gmail_server, "_box", lambda account="": box)

    async def body():
        reg = AgentRegistry(Memory(":memory:"), [AgentSpec(name="gmail", server=gmail_server.server)])
        await reg.start()
        try:
            outside = await reg.call("gmail__search_mail", {"query": "from:chase"}, 1)  # no chat to show it in
            shown = cards.CardBox()
            cards.current.set(shown)
            found = await reg.call("gmail__search_mail", {"query": "from:chase"}, 1)
            read = await reg.call("gmail__read_mail", {"message_id": "1001"}, 1)
            return outside, found, read, shown
        finally:
            await reg.close()

    outside, found, read, shown = asyncio.run(body())
    assert "card" not in json.loads(outside)["messages"][0] and "mail.google.com" not in outside
    assert json.loads(found)["messages"][0]["card"] == "e1" and json.loads(read)["card"] == "e1"  # one card, not two
    assert "mail.google.com" not in found + read and "open" not in json.loads(read)
    assert shown.pick([{"id": "e1"}]) == "Showing 1 cards."
    card = shown.picked[0]
    assert (card["kind"], card["title"], card["subtitle"]) == ("email", "Payment due", "Chase · Oct 16")
    assert card["url"].endswith("#search/rfc822msgid%3A4111111111111111.77%40mail.chase.com")
    assert cards.mail_cards("Error: couldn't reach Gmail (TimeoutError).").startswith("Error:")  # not a result


def test_agent_process_gets_only_the_settings_it_is_given(monkeypatch):
    import sys
    from pathlib import Path

    monkeypatch.setenv("BUDDY_EMAIL_ADDRESS", "")  # not configured: the agent says so clearly
    monkeypatch.setenv("SOME_OTHER_SECRET", "nope")

    async def body():
        reg = AgentRegistry(Memory(":memory:"), [AgentSpec(
            name="gmail", command=[sys.executable, "-m", "agents.gmail.server"],
            env_from=["BUDDY_EMAIL_ADDRESS", "BUDDY_EMAIL_APP_PASSWORD"],
            env={"PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        )])
        await reg.start()
        try:
            assert "gmail__search_mail" in reg.tools and "gmail__send_mail" in reg.tools
            return await reg.call("gmail__search_mail", {"query": "in:inbox"}, 1)
        finally:
            await reg.close()

    assert "Email isn't set up" in asyncio.run(body())


def test_accounts_from_settings():
    from buddy.email_accounts import email_accounts, pick_account

    env = {"BUDDY_EMAIL_ADDRESS": "me@gmail.com", "BUDDY_EMAIL_APP_PASSWORD": "abcd efgh",
           "BUDDY_EMAIL_2_ADDRESS": "me@work.com", "BUDDY_EMAIL_2_APP_PASSWORD": "x",
           "BUDDY_EMAIL_3_ADDRESS": "me@icloud.com", "BUDDY_EMAIL_3_APP_PASSWORD": "y",
           "BUDDY_EMAIL_4_ADDRESS": "no-password@gmail.com"}
    accounts = email_accounts(env)
    assert [a.address for a in accounts] == ["me@gmail.com", "me@work.com", "me@icloud.com"]
    assert accounts[0].password == "abcdefgh" and accounts[1].is_gmail  # Workspace on its own domain
    assert not accounts[2].is_gmail and accounts[2].smtp_port == 587
    assert pick_account(accounts, "").address == "me@gmail.com"
    assert pick_account(accounts, "work").address == "me@work.com"
    with pytest.raises(LookupError, match="Which account"):
        pick_account(accounts, "me@")


def test_agent_works_on_the_account_asked_for(monkeypatch):
    monkeypatch.setenv("BUDDY_EMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setenv("BUDDY_EMAIL_APP_PASSWORD", "apppass")
    monkeypatch.setenv("BUDDY_EMAIL_2_ADDRESS", "me@icloud.com")
    monkeypatch.setenv("BUDDY_EMAIL_2_APP_PASSWORD", "apppass")
    fake = FakeGmail()
    monkeypatch.setattr(mb.imaplib, "IMAP4_SSL", fake)
    monkeypatch.setattr(mb.Mailbox.__init__, "__defaults__", ("imap.gmail.com", "smtp.gmail.com", 465, fake, FakeSMTP))
    out = json.loads(gmail_server.search_mail("from:shop", account="gmail"))
    assert out["account"] == "me@gmail.com" and out["total_matches"] == 2
    assert "isn't a Gmail account" in gmail_server.search_mail("x", account="icloud")
    assert json.loads(gmail_server.list_accounts()) == [
        {"account": "me@gmail.com", "manageable": True}, {"account": "me@icloud.com", "manageable": False}]


def test_inbox_summary_carries_on_when_gmail_cuts_the_connection(gmail, monkeypatch):
    import imaplib
    _, box = gmail
    real = mb.Mailbox._headers
    calls = {"n": 0}

    def flaky(imap, uids):
        calls["n"] += 1
        if calls["n"] == 1:
            raise imaplib.IMAP4.abort("socket error: EOF")
        return real(imap, uids)
    monkeypatch.setattr(mb.Mailbox, "_headers", staticmethod(flaky))
    monkeypatch.setattr(mb.time, "sleep", lambda s: None)
    summary = box.inbox_summary(30)
    assert summary["inbox_messages"] == 4 and summary["top_senders"][0]["sender"] == "deals@shop.com"


def test_reading_tools_retry_before_giving_up(monkeypatch):
    import time as _time
    monkeypatch.setenv("BUDDY_EMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setenv("BUDDY_EMAIL_APP_PASSWORD", "apppass")
    monkeypatch.setattr(_time, "sleep", lambda s: None)
    tries = {"n": 0}

    def cut_off(self, days=30):
        tries["n"] += 1
        if tries["n"] <= 2:
            raise OSError("connection reset")
        return {"days": days, "inbox_messages": 7, "unread": 1, "top_senders": []}
    monkeypatch.setattr(mb.Mailbox, "inbox_summary", cut_off)
    out = json.loads(gmail_server.inbox_summary(30))
    assert out["inbox_messages"] == 7 and tries["n"] == 3
    tries["n"] = -10  # fails every time: a clear error after the retries, not a crash
    monkeypatch.setattr(mb.Mailbox, "inbox_summary", lambda self, days=30: (_ for _ in ()).throw(OSError("down")))
    assert gmail_server.inbox_summary(30).startswith("Error: couldn't reach Gmail")


def test_misheard_account_names_are_matched_or_asked():
    from buddy.email_accounts import email_accounts, pick_account, spoken_address

    env = {"BUDDY_EMAIL_ADDRESS": "aneesh.nair@gmail.com", "BUDDY_EMAIL_APP_PASSWORD": "a",
           "BUDDY_EMAIL_2_ADDRESS": "aneeshnair304810@gmail.com", "BUDDY_EMAIL_2_APP_PASSWORD": "b",
           "BUDDY_EMAIL_3_ADDRESS": "nairaneesh389@gmail.com", "BUDDY_EMAIL_3_APP_PASSWORD": "c"}
    accounts = email_accounts(env)
    assert spoken_address("Aneesh Nair 304810 at gmail dot com") == "aneeshnair304810@gmail.com"
    assert pick_account(accounts, "Aneesh Nair 304810 at gmail dot com").address == "aneeshnair304810@gmail.com"
    assert pick_account(accounts, "nair aneesh three eight nine").address == "nairaneesh389@gmail.com"
    with pytest.raises(LookupError, match="Did you mean"):  # close to two accounts: ask, don't guess
        pick_account(accounts, "aneesh near 3048")
    with pytest.raises(LookupError, match="No account matches"):
        pick_account(accounts, "my work outlook")


# --- an email opened inside the app (Gmail's Android app opens a link on the inbox, not on the email) --------------
def test_the_link_on_an_email_card_says_which_email_and_no_other_address_does():
    from buddy.email_accounts import gmail_link_parts, open_in_gmail
    link = open_in_gmail("me@gmail.com", "<4111111111111111.77+a/b@mail.chase.com>")
    assert gmail_link_parts(link) == ("me@gmail.com", "4111111111111111.77+a/b@mail.chase.com")
    for other in ("", "https://mail.google.com/mail/u/0/#inbox", "https://evil.example/mail/?authuser=me@gmail.com"
                  "#search/rfc822msgid%3Ax", "http://mail.google.com/mail/u/?authuser=me@gmail.com#search/rfc822msgid%3Ax",
                  "https://mail.google.com/mail/u/#search/rfc822msgid%3Ax", "not a link"):
        assert gmail_link_parts(other) == ("", ""), other


def test_an_email_is_read_by_its_own_id_with_its_paragraphs_and_stays_unread(gmail):
    fake, box = gmail
    fake.add(5, 1005, "School <office@school.org>", "Field trip",
             "Dear parents,\r\n\r\nThe trip is on Friday.\r\nPlease sign the form.\r\n\r\n\r\n\r\nThanks,\r\nThe office")
    got = box.open_one("<m1005@x.com>")
    assert got["subject"] == "Field trip" and got["from"] == "School <office@school.org>" and got["cut"] is False
    assert got["text"] == "Dear parents,\n\nThe trip is on Friday.\nPlease sign the form.\n\nThanks,\nThe office"
    assert got["open"].endswith("rfc822msgid%3Am1005%40x.com")
    assert fake.selected == ('"[Gmail]/All Mail"', True) and fake.mail[5]["seen"] is False  # wherever it is filed
    with pytest.raises(mb.MailError, match="wasn't found"):
        box.open_one("gone@x.com")
    with pytest.raises(mb.MailError, match="doesn't name an email"):
        box.open_one("  ")


def test_an_html_email_reads_as_lines_of_text_and_nothing_in_it_is_fetched():
    import email
    raw = (b"Message-ID: <h1@x.com>\r\nFrom: Shop <a@shop.com>\r\nSubject: Your order\r\n"
           b"Content-Type: text/html; charset=utf-8\r\n\r\n"
           b"<html><head><style>p{color:red}</style></head><body><h1>Thanks, Sam!</h1><p>Your order &amp; receipt"
           b"<br>arrive <b>Friday</b>.</p><img src='https://track.example/open.gif'><div>Total: $41.20</div>"
           b"<script>alert(1)</script></body></html>")
    text = mb.reading_text(email.message_from_bytes(raw, policy=email.policy.default))
    assert text == "Thanks, Sam!\nYour order & receipt\narrive Friday .\nTotal: $41.20"
    assert "track.example" not in text and "alert" not in text and "color" not in text


def test_the_app_asks_the_server_for_the_email_on_a_card(gmail, monkeypatch):
    from fastapi.testclient import TestClient

    from buddy import mailbrain, server
    _, box = gmail
    monkeypatch.setenv("BUDDY_EMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setenv("BUDDY_EMAIL_APP_PASSWORD", "apppass")
    monkeypatch.setattr(server, "authorized", lambda token: token == "t0ken")
    monkeypatch.setattr(mailbrain, "_gmail_mailbox", lambda account, env=None: box)
    auth = {"Authorization": "Bearer t0ken"}
    link = box.search("from:chase")["messages"][0]["open"]
    with TestClient(server.app) as client:
        assert client.post("/api/mail/read", json={"url": link}).status_code == 401
        got = client.post("/api/mail/read", json={"url": link}, headers=auth)
        assert got.status_code == 200 and got.json()["subject"] == "Payment due"
        assert "4111 1111 1111 1111" in got.json()["text"]  # their own email on their own screen, as Gmail shows it
        bad = client.post("/api/mail/read", json={"url": "https://mail.google.com/mail/u/0/#inbox"}, headers=auth)
        assert bad.status_code == 400 and "isn't a link to one of your emails" in bad.json()["detail"]
        other = link.replace("me@gmail.com", "someone@gmail.com")
        assert client.post("/api/mail/read", json={"url": other}, headers=auth).status_code == 404
        gone = link.replace("m1001", "m9999")
        missing = client.post("/api/mail/read", json={"url": gone}, headers=auth)
        assert missing.status_code == 404 and "wasn't found" in missing.json()["detail"]
