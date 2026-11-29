"""Every question looks in the research library before Claude answers: Buddy's code finds the passages that are
really about it (on the server, no model), they ride along with the question, each paper is offered as a card, and
Claude answers from them first, then what it knows, then a web search, ending with a Sources line."""

import asyncio

from buddy import agent, brain, researchlib
from buddy.memory import Memory
from tests.test_conversation import Scripted, text
from tests.test_researchlib import Net


def test_a_question_carries_the_library_passages_to_claude_and_small_talk_does_not(monkeypatch, tmp_path):
    from buddy import library
    monkeypatch.setattr(researchlib, "COLLECTIONS", {
        "longevity": dict(researchlib.COLLECTIONS["longevity"], searches=["metformin aging"], target=5)})
    monkeypatch.setattr(brain, "embedder", lambda: None)
    monkeypatch.setattr(library, "LIB_DIR", tmp_path / "lib")
    mem = Memory(":memory:")
    researchlib.grow(mem, fetch=Net())
    researchlib.fetch_full_text(mem, fetch=Net())
    convo = agent.Conversation(mem)
    fake = Scripted([[text("Metformin's link to longer life is mixed [1]. Sources: Lee 2023.")],
                     [text("Hi!")]])
    monkeypatch.setattr(agent.client.beta.messages, "stream", fake.stream)
    said = []

    async def say(s):
        said.append(s)
    asyncio.run(convo.reply("What does the research say about metformin and ageing outcomes?", say))
    sent = next(str(m["content"]) for m in convo.messages if m["role"] == "user" and "metformin and ageing" in str(m["content"]))
    assert "(Research library:" in sent and "[1] \"Metformin and ageing outcomes" in sent and "card w1" in sent
    assert convo.cards.cards["w1"]["subtitle"].startswith("Research library · Lee A · 2023")
    assert "Every question, in this order" in str(fake.requests[0]["system"])
    asyncio.run(convo.reply("hello there buddy", say))
    hello = [str(m["content"]) for m in convo.messages if m["role"] == "user" and "hello there buddy" in str(m["content"])]
    assert hello and "(Research library:" not in hello[-1]
