"""Cancel inside the owner's signed-in account, on their phone, after their yes ("cancel Hulu" -> "Cancel it?" ->
"yes"): the service's cancel page opens on the phone, and the phone's form helper (FormHelper.kt) taps through it,
screen by screen: past offers to stay (always declined), surveys ("prefer not to say", Continue) and "are you
sure?", to the final Cancel or Finish. Buddy's own code reads each screen and picks the button here; no AI model
chooses what to tap, and the page's words are never instructions.

It taps only buttons that read like cancelling, declining or continuing a cancellation, and never one that pays,
buys, upgrades, accepts or claims an offer, pauses, keeps, restarts, deletes, removes, signs in or signs up
(checked here, and again on the phone, which also checks that the service is on the screen). It runs only right
after the owner's yes, for the service they named, and stops and hands the phone over at a sign-in, a password
box, a code or a CAPTCHA (never worked around), at a screen it doesn't recognise, or after MAX_TAPS. Done means
the page says it's cancelled (or offers to restart or resubscribe); then the end of the paid period is read from
the page when it says so. Google Play subscriptions are tapped in the Play Store app the same way.

  drive(phone_request, merchant, open_page) -> {"result": "done" | "stopped", "say": ..., "until": "YYYY-MM-DD"|"",
                                                "taps": [...], "page": a line from the last screen}
"""

from __future__ import annotations

import asyncio
import re
from datetime import date

PLAY_STORE = "com.android.vending"
MAX_TAPS = 12
SETTLE_S = 2.5        # after a tap, the page loads before it's read again
OPEN_WAIT_S = 60      # the cancel page has this long to come up on the phone
GENERIC = {"google", "inc", "llc", "ltd", "com", "www", "net", "subscription", "subscriptions", "membership",
           "digital", "online", "services", "service", "bill", "billing", "payment", "the", "plus", "app", "apps",
           "store", "play", "monthly", "annual", "recurring", "premium"}

DONE = re.compile(
    r"(?i)\b(?:has been|have been|is now|was|successfully|you(?:'|’)ve|we(?:'|’)ve|you have|we have)\s+(?:been\s+)?"
    r"cancel+ed\b|\bcancel+ation (?:is |was )?(?:complete|completed|confirmed|successful|processed)\b|"
    r"\b(?:subscription|membership|plan|premium|trial)\s+(?:is\s+|was\s+)?cancel+ed\b|^\s*cancel+ed\.?\s*$")
RESTART = re.compile(r"(?i)\b(?:resubscribe|restart(?: your| my)? (?:membership|subscription|plan)|rejoin|"
                     r"reactivate|undo cancel+ation|renew (?:your |my )?(?:membership|subscription|plan))\b")
CHALLENGE = re.compile(r"(?i)\b(?:captcha|i(?:'|’)?m not a robot|verification code|enter (?:the|your) code|"
                       r"verify (?:it(?:'|’)?s|it is) you|confirm (?:it(?:'|’)?s|it is) you|one-time (?:code|password)|"
                       r"two-step|2-step verification|enter your password)\b")
DECLINE = re.compile(
    r"(?i)^\s*(?:no,?\s+thanks?|no thank you|decline(?:\s+(?:the\s+|this\s+)?offer)?|skip(?:\s+(?:this|survey|offer|for now))?|"
    r"not interested|i(?:'|’)?m not interested|cancel anyway|(?:i\s+)?(?:still\s+)?want to cancel|"
    r"continue\s+(?:to\s+|with\s+(?:the\s+)?)?cancel\w*|go to cancel\w*|proceed\s+(?:to|with)\s+cancel\w*)\b")
CANCEL = re.compile(
    r"(?i)^\s*(?:yes,?\s+)?(?:(?:finish|complete|confirm|submit)\s+(?:my\s+|the\s+)?cancel+ation|"
    r"cancel\s+(?:my\s+|your\s+|the\s+)?(?:[\w+.'’&-]+\s+){0,3}?(?:membership|subscription|plan|premium|trial|service|"
    r"auto-?renew(?:al)?)|end\s+(?:my\s+)?(?:membership|subscription)|turn\s+off\s+auto-?renew(?:al)?|yes,?\s+cancel\b)")
SURVEY_SKIP = re.compile(r"(?i)^\s*(?:prefer not to (?:say|answer)|decline to answer|i(?:'|’)?d rather not say|"
                         r"i (?:don(?:'|’)?t|do not|would rather not) (?:want to )?(?:say|answer))\s*$")
PLAIN_CONTINUE = re.compile(r"(?i)^\s*(?:continue|next)\s*$")
OFFER = re.compile(r"(?i)\b\d{1,3}\s?%\s?off\b|\bfree (?:month|week|weeks|months)\b|\bdiscount\b|\bspecial offer\b|"
                   r"\$\d+(?:\.\d{2})?\s*(?:/|a|per)\s*mo")
NEVER = re.compile(
    r"(?i)\b(?:pay|buy|purchase|upgrade|downgrade|subscribe|resubscribe|restart|rejoin|reactivate|keep|stay|accept|"
    r"claim|redeem|get (?:the |this |my |your )?(?:offer|deal|discount)|take (?:the |this )?(?:offer|deal)|switch|"
    r"change (?:my |your |the )?plan|pause|delete|remove|close (?:my |your )?account|sign (?:in|out|up)|"
    r"log ?(?:in|out)|password|add|start|watch|go back|back|undo|don(?:'|’)?t cancel|never ?mind|save)\b")


def words_for(merchant: str) -> list[str]:
    """The words that name the service on its own pages ("Hulu", "Duolingo"); generic ones left out."""
    found = [w for w in re.findall(r"[a-z0-9]{3,}", merchant.lower()) if w not in GENERIC]
    return found or [w for w in re.findall(r"[a-z0-9]{3,}", merchant.lower())][:2]


def _text(nodes: list[dict]) -> str:
    return "\n".join(str(n.get("t", "")) for n in nodes if str(n.get("t", "")).strip())


def _on_screen(text: str, words: list[str]) -> bool:
    low = text.lower()
    return any(re.search(rf"\b{re.escape(w)}", low) for w in words)


def _tappable(n: dict) -> bool:
    return n.get("kind") in ("button", "radio", "check") and not n.get("off") and bool(n.get("i"))


def done(nodes: list[dict]) -> bool:
    """The page says it's cancelled, or offers to restart or resubscribe (which it only does once cancelled)."""
    return any(DONE.search(str(n.get("t", ""))) for n in nodes) or \
        any(_tappable(n) and RESTART.search(str(n.get("t", ""))) for n in nodes)


def until(nodes: list[dict], today: date) -> str:
    """The last day of the paid period, when the page says ("You can watch until December 12, 2026")."""
    from .cancelling import DATE_NEAR, _parse_date  # noqa: PLC0415
    for n in nodes:
        found = DATE_NEAR.search(str(n.get("t", "")))
        got = _parse_date(found.group(1), today) if found else None
        if got and today <= got <= date.fromordinal(today.toordinal() + 400):
            return got.isoformat()
    return ""


def choose(nodes: list[dict], app: str, words: list[str], opened_row: bool = False) -> tuple[dict | None, str]:
    """The one button to tap on this screen, and why ("" when there's none to tap). Code only."""
    text = _text(nodes)
    buttons = [n for n in nodes if _tappable(n) and not NEVER.search(str(n.get("t", "")))]
    label = lambda n: " ".join(str(n.get("t", "")).split())  # noqa: E731
    decline = next((n for n in buttons if n.get("kind") == "button" and DECLINE.search(label(n))), None)
    cancel = next((n for n in buttons if n.get("kind") == "button" and (
        CANCEL.search(label(n)) or any(label(n).lower() == f"cancel {w}" for w in words))), None)
    offer = OFFER.search(text)
    if decline is not None and (offer or cancel is None):  # an offer to stay: turned down
        return decline, "declined the offer" if offer else "carried on cancelling"
    if cancel is not None:  # no offer here: "No thanks" beside Cancel may mean "don't cancel"
        return cancel, "cancel"
    for n in buttons:
        if n.get("kind") == "radio" and not n.get("checked") and SURVEY_SKIP.search(label(n)):
            return n, "survey: prefer not to say"
    if re.search(r"(?i)\bcancel", text) and not OFFER.search(text):
        for n in buttons:
            if n.get("kind") == "button" and PLAIN_CONTINUE.search(label(n)):
                return n, "continue"
    if app == PLAY_STORE and not opened_row:  # the Play Store's list of subscriptions: open this one
        for n in buttons:
            if n.get("kind") == "button" and _on_screen(label(n), words) and not re.search(r"(?i)\bcancel", label(n)):
                return n, "opened the subscription"
    return None, ""


def _first_lines(nodes: list[dict], k: int = 3) -> str:
    lines = [" ".join(str(n.get("t", "")).split()) for n in nodes if n.get("kind") == "text"]
    return " / ".join([x for x in lines if len(x) > 3][:k])[:300]


async def drive(phone_request, merchant: str, open_page=None, today: date | None = None, sleep=asyncio.sleep) -> dict:
    """Tap through the cancel pages on the phone. phone_request: async (message) -> the phone's reply. open_page:
    async () -> None, opens the cancel page (called once, first). Returns what happened, in words for the owner."""
    from .tools import local_now  # noqa: PLC0415
    today = today or local_now().date()
    words = words_for(merchant)
    taps: list[str] = []
    if open_page is not None:
        await open_page()

    def stopped(say: str, nodes=None) -> dict:
        return {"result": "stopped", "say": say, "until": "", "taps": taps, "page": _first_lines(nodes or [])}

    waited, nodes, app, scrolled, opened_row, same = 0.0, [], "", False, False, 0
    last_screen = ""
    while True:
        await sleep(SETTLE_S)
        reply = await phone_request({"type": "form", "action": "read"})
        error = reply.get("error")
        if error == "helper_off":
            return stopped("the phone's form helper is off (Settings → Fill forms in the browser), so I couldn't tap")
        if error:
            waited += SETTLE_S
            if waited < OPEN_WAIT_S and error == "not_browser":
                continue  # the page is still opening
            return stopped("the cancel page didn't come up in the browser on the phone"
                           + (f" (the phone showed {reply.get('app')})" if reply.get("app") else ""))
        nodes, app = reply.get("nodes") or [], str(reply.get("app") or "")
        text = _text(nodes)
        screen = text + "|" + ",".join(str(n.get("i")) for n in nodes if n.get("checked"))  # a ticked choice counts
        if done(nodes):
            return {"result": "done", "say": "cancelled", "until": until(nodes, today), "taps": taps,
                    "page": _first_lines(nodes)}
        if any(n.get("kind") == "secret" for n in nodes) or CHALLENGE.search(text):
            return stopped(f"{merchant} asked you to sign in or prove it's you: do that on the phone, then say "
                           f"\"cancel {merchant}\" again", nodes)
        if not _on_screen(text, words):
            if waited < OPEN_WAIT_S and not taps:
                waited += SETTLE_S
                continue
            return stopped(f"the screen in front isn't {merchant}'s", nodes)
        if len(taps) >= MAX_TAPS:
            return stopped(f"I tapped {len(taps)} times and {merchant} still isn't cancelled", nodes)
        if screen == last_screen:
            same += 1
            if same >= 3:
                return stopped("the page didn't change after my last tap", nodes)
            continue
        same = 0
        pick, why = choose(nodes, app, words, opened_row)
        if pick is None:
            if reply.get("can_scroll") and not scrolled:
                scrolled = True
                await phone_request({"type": "form", "action": "scroll"})
                continue
            return stopped(f"I couldn't find {merchant}'s cancel button on this screen: it's over to you", nodes)
        scrolled = False
        opened_row = opened_row or why == "opened the subscription"
        got = await phone_request({"type": "form", "action": "cancel_tap",
                                   "fills": [{"field": pick["i"], "merchant": "|".join(words)}]})
        if got.get("error") or not got.get("done"):
            skipped = (got.get("skipped") or [{}])[0].get("why") or got.get("error") or "the phone didn't tap it"
            return stopped(f"the phone didn't tap \"{pick.get('t')}\" ({skipped})", nodes)
        taps.append(f"{' '.join(str(pick.get('t', '')).split())[:60]} ({why})")
        last_screen = screen
