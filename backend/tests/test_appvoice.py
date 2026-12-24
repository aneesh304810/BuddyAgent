"""The app's natural voice: the calls' voice for replies in the app, with the phone's own voice as the fallback."""
import json

import pytest

from buddy import appvoice, gateway, privacygate
from buddy.memory import Memory

ENV = {"BUDDY_ELEVENLABS_KEY": "el-key"}
MP3 = b"ID3" + b"\x00" * 400


class Eleven:
    def __init__(self, reply=MP3):
        self.calls, self.reply = [], reply

    def __call__(self, url, data=None, headers=None, method=None):
        self.calls.append((url, json.loads(data) if data else None, headers or {}))
        return self.reply


@pytest.fixture
def m(tmp_path):
    mem = Memory(tmp_path / "b.db")
    privacygate.attach(mem)
    return mem


def test_it_is_off_until_the_owner_chooses_it_and_needs_the_voice_key(m):
    assert appvoice.status(m, ENV) == {"natural": False, "ready": True, "left_today": 20000, "limit": 20000}
    assert appvoice.declined(m, "Your flight leaves at nine.", ENV) == "off"
    appvoice.choose(m, True)
    assert appvoice.declined(m, "Your flight leaves at nine.", ENV) == ""
    assert appvoice.declined(m, "Your flight leaves at nine.", {}) == "not set up"
    assert appvoice.declined(m, "Your flight leaves at nine.", {**ENV, "BUDDY_APP_VOICE": "off"}) == "not set up"
    appvoice.choose(m, False)
    assert appvoice.status(m, ENV)["natural"] is False


def test_health_and_personal_details_are_never_sent_to_the_voice_service(m):
    appvoice.choose(m, True)
    assert appvoice.declined(m, "Your HRV was 42 last night, lower than usual.", ENV) == "health"
    for line in ("I sent it to ana.silva@example.com.", "Their number is (415) 555-0142.",
                 "It's at 221 Baker Street, Springfield.", "Your date of birth, 02/01/1990, is on the form.",
                 "The card ending in 4111 1111 1111 1111 was charged."):
        assert appvoice.declined(m, line, ENV) == "personal details", line
    assert appvoice.declined(m, "നമസ്കാരം, സുഖമാണോ?", ENV) == "another script"   # the phone has a voice for it
    assert appvoice.declined(m, "x" * 601, ENV) == "too long" and appvoice.declined(m, "  ", ENV) == "nothing to say"
    kept = privacygate.status(m)
    assert kept["blocked"] == 1 and kept["events"][0]["kinds"] == "health"   # the kind is noted, never the words
    assert "HRV" not in privacygate.dumps(kept) and "last night" not in privacygate.dumps(kept)


def test_a_sentence_is_spoken_in_the_calls_voice_and_counted(m):
    appvoice.choose(m, True)
    eleven = Eleven()
    audio = appvoice.say(m, "Your  flight leaves\nat nine.", ENV, fetch=eleven)
    url, body, headers = eleven.calls[0]
    assert audio == MP3 and url.startswith("https://api.elevenlabs.io/v1/text-to-speech/")
    assert "output_format=mp3_44100_64" in url and headers["xi-api-key"] == "el-key"
    assert body["text"] == "Your flight leaves at nine." and body["model_id"] == "eleven_flash_v2_5"
    assert appvoice.used_today(m) == len("Your flight leaves at nine.")
    cost = m.db.execute("SELECT SUM(cost_usd) AS c FROM api_calls WHERE provider = 'elevenlabs'").fetchone()["c"]
    assert round(cost, 5) == round(27 / 1000 * 0.04, 5)
    with pytest.raises(gateway.ConnectError):                 # an answer that isn't audio isn't played
        appvoice.say(m, "Hello.", ENV, fetch=Eleven(reply=b"{}"))


def test_the_days_allowance_ends_the_natural_voice_for_the_day_and_the_phone_takes_over(m):
    appvoice.choose(m, True)
    env = {**ENV, "BUDDY_APP_VOICE_CHARS_PER_DAY": "40"}
    assert appvoice.declined(m, "Your flight leaves at nine.", env) == ""
    appvoice.say(m, "Your flight leaves at nine.", env, fetch=Eleven())
    assert appvoice.declined(m, "The gate is B twelve.", env) == "today's limit"
    assert appvoice.status(m, env)["left_today"] == 13


def test_the_app_asks_the_server_for_each_sentence(monkeypatch):
    from fastapi.testclient import TestClient

    from buddy import server
    monkeypatch.setenv("BUDDY_ELEVENLABS_KEY", "el-key")
    monkeypatch.setenv("BUDDY_TOKEN", "t0ken")
    monkeypatch.setattr(server, "authorized", lambda token: token == "t0ken")
    monkeypatch.setattr(appvoice, "say", lambda memory, text, env=None, fetch=None: MP3)
    auth = {"Authorization": "Bearer t0ken"}
    with TestClient(server.app) as client:
        assert client.post("/api/voice/say", json={"text": "Hello."}).status_code == 401
        off = client.post("/api/voice/say", json={"text": "Hello."}, headers=auth)
        assert off.status_code == 204 and off.headers["X-Buddy-Voice"] == "off"
        assert client.post("/api/voice", json={"natural": True}, headers=auth).json()["natural"] is True
        said = client.post("/api/voice/say", json={"text": "Your flight leaves at nine."}, headers=auth)
        assert said.status_code == 200 and said.content == MP3 and said.headers["content-type"] == "audio/mpeg"
        health = client.post("/api/voice/say", json={"text": "Your HRV was 42 last night."}, headers=auth)
        assert health.status_code == 204 and health.headers["X-Buddy-Voice"] == "health" and health.content == b""
        client.post("/api/voice", json={"natural": False}, headers=auth)
        assert client.get("/api/voice", headers=auth).json()["natural"] is False
