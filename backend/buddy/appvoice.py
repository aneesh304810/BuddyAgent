"""The app's natural voice: Buddy's replies in the app, spoken by the same ElevenLabs voice as its phone calls.

Off until the owner picks it (Settings, Buddy's voice). Then the app asks this server for each sentence's audio and
plays it; the phone's own voice says anything this module declines, so a reply is never silent.

What never goes to ElevenLabs, whatever the setting: a sentence about the owner's health (the Privacy Gateway: health
goes to no outside AI), and a sentence with an email address, a phone number, a street address, a date of birth or a
card, account or identity number. No audio is kept here: it is made, sent to the app and forgotten."""

import logging
import os
import re

from . import gateway, privacygate
from .memory import Memory
from .tools import local_now

log = logging.getLogger(__name__)

ON_KEY = "voice:natural"          # "1" once the owner chose the natural voice
MAX_CHARS = 600                   # a sentence or two at a time; anything longer is the phone's to say
DAILY_CHARS = 20000               # about a dollar a day at most (BUDDY_APP_VOICE_CHARS_PER_DAY changes it)
MODEL = "eleven_flash_v2_5"       # the quickest to start speaking
FORMAT = "mp3_44100_64"
OTHER_SCRIPT = re.compile(r"[\u0900-\u0DFF]")  # Indian scripts: the phone has a voice for each of those


def _env(name: str, env=None) -> str:
    return ((env if env is not None else os.environ).get(name) or "").strip()


def ready(env=None) -> bool:
    """The server has a voice to speak with, and the owner hasn't turned this off for the server."""
    return bool(_env("BUDDY_ELEVENLABS_KEY", env)) and _env("BUDDY_APP_VOICE", env).lower() != "off"


def chosen(memory: Memory) -> bool:
    return memory.get(ON_KEY) == "1"


def choose(memory: Memory, on: bool) -> None:
    memory.set(ON_KEY, "1" if on else "")


def daily_limit(env=None) -> int:
    raw = _env("BUDDY_APP_VOICE_CHARS_PER_DAY", env)
    return int(raw) if raw.isdigit() else DAILY_CHARS


def _day_key() -> str:
    return f"voice:chars:{local_now().date().isoformat()}"


def used_today(memory: Memory) -> int:
    return int(memory.get(_day_key()) or 0)


def declined(memory: Memory, text: str, env=None) -> str:
    """Why this sentence isn't spoken by the natural voice ('' when it may be): the phone's own voice says it."""
    text = (text or "").strip()
    if not text:
        return "nothing to say"
    if not ready(env):
        return "not set up"
    if not chosen(memory):
        return "off"
    if len(text) > MAX_CHARS:
        return "too long"
    if OTHER_SCRIPT.search(text):
        return "another script"
    from .config import settings  # noqa: PLC0415
    if privacygate.health(text, settings.user_name):
        privacygate.record("the app's voice", "elevenlabs", {"level": privacygate.RESTRICTED, "kinds": ["health"]},
                           "blocked", "a sentence about the owner's own health")
        return "health"
    if privacygate.personal(text) or privacygate.secret(text):
        return "personal details"
    if used_today(memory) + len(text) > daily_limit(env):
        return "today's limit"
    return ""


def status(memory: Memory, env=None) -> dict:
    """For the app: is the natural voice chosen, can it be used, and how much of today's allowance is left."""
    return {"natural": chosen(memory), "ready": ready(env),
            "left_today": max(0, daily_limit(env) - used_today(memory)), "limit": daily_limit(env)}


def say(memory: Memory, text: str, env=None, fetch=None) -> bytes:
    """One sentence as audio (mp3), in the voice Buddy uses on calls. Raises ConnectError when ElevenLabs can't."""
    from . import calls  # noqa: PLC0415
    from .travel import log_call  # noqa: PLC0415
    text = " ".join((text or "").split())
    voice = calls.call_voice(memory, env)
    audio = gateway.call(memory, "elevenlabs", f"/v1/text-to-speech/{voice}?output_format={FORMAT}",
                         json_body={"text": text, "model_id": MODEL,
                                    "voice_settings": {"stability": 0.5, "similarity_boost": 0.8}},
                         headers={"Accept": "audio/mpeg"}, raw=True, fetch=fetch, env=env, purpose="app voice")
    if not isinstance(audio, (bytes, bytearray)) or len(audio) < 200:
        raise gateway.ConnectError("elevenlabs", "ElevenLabs answered without audio.")
    memory.set(_day_key(), str(used_today(memory) + len(text)))
    log_call(memory, "elevenlabs", "app voice", True, 0.0, "app voice",
             cost=round(len(text) / 1000 * calls.price("BUDDY_CALL_PRICE_VOICE_1K", env), 5))
    return bytes(audio)
