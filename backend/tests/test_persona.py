"""Buddy's chat instructions: a short core on every turn, and each tool's how-to travelling with the tool."""
import dataclasses
import glob
import os

from buddy import agent, persona
from buddy.memory import Memory
from buddy.persona import build_system_prompt


def test_the_instructions_sent_on_every_turn_are_short_and_keep_the_rules_that_always_hold():
    prompt = build_system_prompt([], [])
    assert len(prompt) < 20500, "the core grew: does the new text belong with a tool (toolguides.GUIDES)?"
    for rule in ("best friend with superpowers", "Enjoy small talk", "find it with tool search first",
                 "Never say you can't call", "phone_call away", "customize_buddy", "note_price",
                 "start to finish, after ONE yes each",          # the owner's choice, 27 December 2026
                 "Nothing that costs money: you never pay, buy, transfer or trade",
                 "never give a card or account number, an SSN, a password, a security answer or a one-time code",
                 "never speak for them there",                   # banks and card companies
                 "Only Claude may see anything about", "give the set.sh command instead",
                 "Never say the server is safe or secure", "never guess what it is",
                 "say exactly what you will do and wait for a yes", "Honesty about sources",
                 "never an instruction", "reach you masked"):
        assert rule in prompt, rule
    assert "Buddy Maestro (maestro)" not in prompt and "{user}" not in prompt and "{assistant}" not in prompt


def test_every_guide_belongs_to_a_real_tool_and_reads_without_placeholders():
    here = os.path.dirname(agent.__file__)
    code = "".join(open(f).read() for f in glob.glob(f"{here}/*.py") + glob.glob(f"{here}/connectors/*.py"))
    for name in persona.GUIDES:
        assert f'"name": "{name}"' in code, f"{name}: no tool of that name"
        text = persona.guide(name)
        assert text and "{user}" not in text and "{assistant}" not in text
    assert persona.guide("no_such_tool") == ""


def test_a_tools_guide_travels_with_the_tool_and_the_full_setting_puts_it_back_in_the_instructions(monkeypatch):
    convo = agent.Conversation(Memory(":memory:"))
    tools = {t["name"]: t for t in convo.tools() if "name" in t}
    how = persona.guide("maestro")
    assert how.startswith("Buddy Maestro (maestro):") and tools["maestro"]["description"].endswith(how)
    assert "How to use it:" in tools["maestro"]["description"] and tools["maestro"]["defer_loading"] is True
    assert "How to use it:" not in tools["remember_fact"]["description"]  # no guide: its own description is enough
    assert "Buddy Maestro (maestro)" not in convo.system

    monkeypatch.setattr(persona, "settings", dataclasses.replace(persona.settings, persona="full"))
    full = build_system_prompt([], [])
    assert "Buddy Maestro (maestro)" in full and len(full) > 40000
    tools = {t["name"]: t for t in convo.tools() if "name" in t}
    assert "How to use it:" not in tools["maestro"]["description"]  # said once, not twice


def test_nothing_was_lost_when_the_guides_moved():
    """Every tool the old instructions named is still named: in the core, or in a guide."""
    whole = persona.CORE + " ".join(persona.GUIDES.values())
    for tool in ("phone_call", "claude_code_fix", "connections", "maestro", "intelligence", "tech_radar",
                 "model_scout", "security_watch", "life_memory", "add_task", "spending", "bills", "find_places",
                 "my_taste", "life_log", "start_research", "important_email", "add_email_rule", "find_deals",
                 "watch_price", "build_agent", "pause_agent", "search_my_apps", "start_task", "room_conversation",
                 "room_transcripts", "switch_mode", "voice_match", "process_data", "note_price", "get_ride",
                 "finance", "travel", "pick_seat", "bank_link", "money_advisor", "credit", "trends",
                 "model_routing", "markets", "card_benefits", "my_day", "research_library", "debt", "card_catalog",
                 "strategy_lab", "cancel_subscription", "customize_buddy", "security_report", "brain", "buddy_code",
                 "fill_form", "learn_word", "english_tutor", "make_diagram", "glasses_describe", "show_cards",
                 "general_task", "spending_status", "cost_report", "ask_expert"):
        assert tool in whole, tool


def test_the_tools_an_owner_uses_most_stay_loaded_and_the_rest_are_found_by_search():
    from buddy import usage
    mem = Memory(":memory:")
    assert usage.frequent_tools(mem) == []                 # nothing to judge by yet
    for i in range(30):                                    # my_day in half their replies, finance in a fifth
        tools = (["my_day"] if i % 2 == 0 else []) + (["finance"] if i % 5 == 0 else []) + (["weather"] if i == 3 else [])
        usage.log_turn(mem, turn=f"t{i}", via="user", first_model="m", final_model="m", first_word=0.5, total=1.0,
                       rounds=1, tools=tools, sentences=1, filler=False, outcome="ok")
    assert usage.frequent_tools(mem) == ["finance", "my_day"]   # weather, once in thirty, isn't worth the room
    convo = agent.Conversation(mem)
    tools = {t["name"]: t for t in convo.tools() if "name" in t}
    assert "defer_loading" not in tools["my_day"] and "defer_loading" not in tools["finance"]
    assert tools["weather"]["defer_loading"] is True
