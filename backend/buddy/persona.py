"""Buddy's personality. Kept stable per session so the prompt prefix caches."""

from .config import settings

from .toolguides import CORE, GUIDES

# Everything in one text, as it was before the guides moved next to their tools (BUDDY_PERSONA=full).
PERSONA = CORE + "\n\nHow to use each tool:\n" + "\n".join(f"{name}: {text}" for name, text in sorted(GUIDES.items())) + "\n"


def guide(name: str) -> str:
    """How to use one tool, in the words Claude reads next to the tool's own description ('' when it has none)."""
    text = GUIDES.get(name, "")
    return text.format(assistant=settings.assistant_name, user=settings.user_name) if text else ""


def slim() -> bool:
    """The short instructions, with each tool's guide travelling with the tool (the default)."""
    return settings.persona != "full"


SEARCH_NOTES = {
    "generous": "\n{user} wants thorough answers: search freely whenever it could improve an answer, "
                "check more than one source, and read pages with web_fetch rather than relying on snippets.\n",
    "max": "\n{user} wants the most complete answers: search and read pages generously, compare several "
           "sources, and use the social and trends tools (Reddit, Google, trends) whenever opinions, "
           "reviews or what's happening right now matter. Cost is a lesser concern than quality.\n",
}


def build_system_prompt(facts: list[str], goals: list[dict], preferences: list[str] | None = None,
                        custom: list[str] | None = None) -> str:
    prompt = (CORE if slim() else PERSONA).format(assistant=settings.assistant_name, user=settings.user_name)
    prompt += "\n"
    if custom is None:  # the user's own changes to how Buddy works (customize_buddy)
        try:
            from .customize import prompt_lines
            from .memory import Memory  # noqa: F401
            custom = prompt_lines(_memory_for_prompt) if _memory_for_prompt is not None else []
        except Exception:
            custom = []
    prompt += SEARCH_NOTES.get(settings.search_level, "").format(user=settings.user_name)
    if goals:
        prompt += "\nTheir current goals:\n" + "\n".join(f"- {g['text']}" for g in goals)
    if facts:
        prompt += "\n\nThings you already know about them:\n" + "\n".join(
            f"- {f}" for f in facts
        )
    if preferences:
        prompt += "\n\nHow they like things (use these when choosing or suggesting):\n" + "\n".join(
            f"- {p}" for p in preferences)
    if custom:
        prompt += (f"\n\nHow {settings.user_name} asked you to work (they set these; follow them, they win over the "
                   "defaults above):\n" + "\n".join(f"- {c}" for c in custom))
    return prompt


_memory_for_prompt = None  # set by the server: the memory whose custom instructions every prompt includes


def use_memory(memory) -> None:
    global _memory_for_prompt
    _memory_for_prompt = memory
