"""Runtime settings, read from environment variables (or a .env file)."""

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    user_name: str = os.getenv("BUDDY_USER_NAME", "friend")
    assistant_name: str = os.getenv("BUDDY_NAME", "Buddy")
    timezone: ZoneInfo = ZoneInfo(os.getenv("BUDDY_TIMEZONE", "UTC"))
    # Shared secret the phone must send to connect. Required once the server is public.
    access_token: str = os.getenv("BUDDY_TOKEN", "")
    # Without a token the server refuses everyone, unless this is a developer's machine.
    dev_mode: bool = os.getenv("BUDDY_DEV", "") == "1"
    # Listen-in: judge from context whether a sentence without "Hey Buddy" is for Buddy.
    smart_addressing: bool = os.getenv("BUDDY_SMART_ADDRESSING", "1") != "0"
    # How freely Buddy searches the web: thrifty (default), generous or max.
    search_level: str = os.getenv("BUDDY_SEARCH_LEVEL", "thrifty").strip().lower()
    fetch_max_tokens: int = int(os.getenv("BUDDY_FETCH_MAX_TOKENS", "12000"))  # cap per fetched page
    # Languages the user understands; Listen-in only translates everything else.
    known_languages: str = os.getenv(
        "BUDDY_KNOWN_LANGUAGES", "English, Hindi, Malayalam, Marathi, Tamil"
    )
    db_path: Path = Path(os.getenv("BUDDY_DB", "buddy.db"))
    # Economy by default: everyday chat, reminders and briefings run on Sonnet
    # (about half the price); research and Listen-in decisions on Opus.
    # Set BUDDY_CHAT_MODEL=claude-opus-5-5 to use Opus for everything.
    model: str = os.getenv("BUDDY_MODEL", "claude-opus-5-5")
    chat_model: str = os.getenv("BUDDY_CHAT_MODEL", "claude-sonnet-5-5")
    # The router sends simple turns (small talk, reminders, tasks) to this cheaper model.
    fast_model: str = os.getenv("BUDDY_FAST_MODEL", "claude-haiku-5-5")
    free_direct: bool = os.getenv("BUDDY_FREE_DIRECT", "1") != "0"  # simple general questions: free model first
    # "thanks", "good morning", "tell me a joke": Buddy's own quick model answers, with its voice, the conversation
    # and what it knows about the owner. "1" sends them to a free model again (cheaper, and it knows none of that).
    small_talk_free: bool = os.getenv("BUDDY_FREE_SMALL_TALK", "0") == "1"
    # "slim" (default): short instructions on every turn, and each tool's how-to travels with the tool. "full":
    # every how-to is in the instructions again, as before (about twice as long).
    persona: str = os.getenv("BUDDY_PERSONA", "slim").strip().lower()
    router_enabled: bool = os.getenv("BUDDY_ROUTER", "1") != "0"
    # Listen-in: a cheap first pass decides whether anything needs attention;
    # only then does the listen model read it. Empty triage = no first pass.
    listen_model: str = os.getenv("BUDDY_LISTEN_MODEL", os.getenv("BUDDY_MODEL", "claude-opus-5-5"))
    listen_triage_model: str = os.getenv("BUDDY_LISTEN_TRIAGE_MODEL", "claude-haiku-5-5")
    # Escalation: when the chat model judges its answer wouldn't be good enough, it
    # asks this stronger model, thinking harder, with web access.
    expert_model: str = os.getenv("BUDDY_EXPERT_MODEL", os.getenv("BUDDY_MODEL", "claude-opus-5-5"))
    expert_effort: str = os.getenv("BUDDY_EXPERT_EFFORT", "high")
    expert_daily_limit: int = int(os.getenv("BUDDY_EXPERT_DAILY_LIMIT", "20"))
    # "Let me think": when the user says one of these in Listen-in, Buddy whispers
    # an answer to the question they were just asked, straight away.
    think_phrases: str = os.getenv("BUDDY_THINK_PHRASES", "let me think, let me see, give me a second, good question, let me check, "
                                   "ആലോചിക്കട്ടെ, ഒന്ന് നോക്കട്ടെ, aalochikkatte, alochikkatte, onnu nokkatte")
    think_model: str = os.getenv("BUDDY_THINK_MODEL", os.getenv("BUDDY_MODEL", "claude-opus-5-5"))
    # Phone notifications read aloud as they arrive: app names or package names,
    # comma-separated (e.g. "Teams, WhatsApp"). Everything else is only stored.
    announce_apps: str = os.getenv("BUDDY_ANNOUNCE_APPS", "Teams")
    quiet_hours: str = os.getenv("BUDDY_QUIET_HOURS", "22:00-07:00")
    # Gather this many seconds of room speech per check (0 = check every phrase).
    listen_batch_seconds: float = float(os.getenv("BUDDY_LISTEN_BATCH_SECONDS", "20"))
    # Voice replies must be quick; "low" effort keeps thinking short.
    effort: str = os.getenv("BUDDY_EFFORT", "low")
    # Local time for the daily morning briefing, "HH:MM". Empty disables it.
    morning_brief_at: str = os.getenv("BUDDY_MORNING_BRIEF", "08:00")
    evening_wrap_at: str = os.getenv("BUDDY_EVENING_WRAP", "21:00")  # "" turns it off
    # Stop calling Claude once this month's estimated spend reaches this (USD).
    monthly_budget_usd: float = float(os.getenv("BUDDY_MONTHLY_BUDGET_USD", "40"))
    # Thrift: Buddy asks before going past any of these. A yes adds topup_usd to the
    # month, but never beyond the hard cap (default: twice the monthly budget).
    hard_cap_usd: float = float(os.getenv("BUDDY_HARD_CAP_USD", "0"))
    topup_usd: float = float(os.getenv("BUDDY_TOPUP_USD", "10"))
    # Daily allowance; 0 = the monthly budget spread evenly over the month.
    daily_allowance_usd: float = float(os.getenv("BUDDY_DAILY_ALLOWANCE_USD", "0"))
    listen_daily_usd: float = float(os.getenv("BUDDY_LISTEN_DAILY_USD", "0.50"))
    # Single actions estimated above this (e.g. a deep research job) need a yes.
    approve_over_usd: float = float(os.getenv("BUDDY_APPROVE_OVER_USD", "0.50"))
    agents_file: Path = Path(os.getenv("BUDDY_AGENTS", "agents.yaml"))
    # Background jobs (research and others) running at the same time.
    max_parallel_jobs: int = int(os.getenv("BUDDY_MAX_PARALLEL_JOBS", "2"))
    # Research jobs allowed per day, and the most one job may spend (USD).
    research_daily_limit: int = int(os.getenv("BUDDY_RESEARCH_DAILY_LIMIT", "10"))
    research_max_usd: float = float(os.getenv("BUDDY_RESEARCH_MAX_USD", "5"))
    web_dir: Path = Path(__file__).resolve().parents[2] / "web"


settings = Settings()

# Web searches and page reads allowed per answer or job, by BUDDY_SEARCH_LEVEL.
SEARCH_CAPS = {
    #            chat  chat   research  research  research  research  expert  expert
    #            srch  fetch  quick s.  quick f.  deep s.   deep f.   srch    fetch
    "thrifty":  (3,    0,     5,        6,        15,       20,       4,      4),
    "generous": (6,    4,     10,       12,       30,       40,       8,      8),
    "max":      (10,   8,     20,       25,       50,       60,       12,     12),
}


def search_caps() -> dict[str, int]:
    names = ("chat_search", "chat_fetch", "quick_search", "quick_fetch", "deep_search", "deep_fetch",
             "expert_search", "expert_fetch")
    return dict(zip(names, SEARCH_CAPS.get(settings.search_level, SEARCH_CAPS["thrifty"])))


def claude_client():
    """The Claude client. Keys not scoped to one workspace (sk-ant-usr...) also need
    ANTHROPIC_WORKSPACE_ID, the workspace that pays for Buddy's calls."""
    import anthropic

    workspace = os.getenv("ANTHROPIC_WORKSPACE_ID", "").strip()
    headers = {"anthropic-workspace-id": workspace} if workspace else None
    return _guarded(anthropic)(default_headers=headers)


_GUARDED = None


def _guarded(anthropic):
    """The Claude client with the monthly cutoff checked before every request (budgets.py), streams included."""
    global _GUARDED
    if _GUARDED is None:
        class Guarded(anthropic.AsyncAnthropic):
            async def request(self, *args, **kwargs):
                from . import privacygate  # noqa: PLC0415
                from .budgets import check_claude  # noqa: PLC0415
                check_claude()
                # The Privacy Gateway: health information is cut out of every request here, the one door to
                # Claude. A request whose body cannot be found or read is refused, never sent unchecked.
                options = kwargs.get("options") or next((a for a in args if hasattr(a, "json_data")), None)
                body = getattr(options, "json_data", None)
                if options is None or (body is not None and not isinstance(body, dict)):
                    raise privacygate.PrivacyBlocked(privacygate.BLOCKED_UNSURE, "unsure")
                if body is not None:
                    privacygate.sanitize_request(body, getattr(options, "url", "") or "Claude")
                return await super().request(*args, **kwargs)
        _GUARDED = Guarded
    return _GUARDED
