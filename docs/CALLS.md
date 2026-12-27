# Buddy's phone agent: full setup

Buddy calls businesses for you (doctors' offices, shops, card companies), as your assistant, after your yes.
Plivo carries the call, Deepgram hears the other side, Claude decides what to say, ElevenLabs speaks it.
Nothing is recorded; only a short outcome summary is kept (180 days).

Never paste a key in chat. The setup scripts ask for each one with hidden typing.

## 1. Plivo: the phone line (about 10 minutes)

1. Sign up at **plivo.com**.
2. **Add credit**: about $20 is plenty. A trial account can only call numbers you've verified, so it can't call
   your doctor.
3. **Buy a number**: Phone Numbers → Buy Numbers → United States → Voice enabled → pick one (a local area code
   is best). It costs about $0.50 a month.
4. **Note** the **Auth ID** (starts with MA) and **Auth Token** from the console's Overview page.
5. *Optional: show your own mobile as caller ID.* Look for **Verified Caller IDs** (under Voice or Phone
   Numbers), add your mobile, and enter the code Plivo sends.

## 2. Deepgram: hears the other side (about 3 minutes)

1. Sign up at **console.deepgram.com**. New accounts get free credit.
2. **API Keys → Create a New API Key** → role **Member** → copy the key.

## 3. ElevenLabs: Buddy's voice (about 5 minutes)

1. Sign up at **elevenlabs.io**. The **Free** plan includes 20,000 v4 Turbo characters a month (about 8–12
   test calls); **Starter** (about $5 a month) gives 150,000.
2. Ignore the **Agents** settings (webhooks, secrets, auth connections): Buddy doesn't use them.
3. Left menu → **Developers → API Keys → Create API Key**, named `Buddy`. Permissions:
   - Text to Speech: **Access**
   - User: **Read**
   - Voices: **Read**
   - everything else (Speech to Text, Agents, Music, Dubbing, …): **No access**
   - credit limit, if offered: for example 20,000 a month
4. Copy the key (it's shown once).
5. *Optional, a different voice:* Voices → Voice Library → filter by gender (male or female), English, and
   "Conversational" → listen → **Add to my voices**. Then pick it in one of two ways:
   - **In the app, by listening** (easiest): ask Buddy *"show me soft male voices for calls"*. It lists the
     voices on your ElevenLabs account that fit, each with ElevenLabs' own description and a link to hear a
     sample. Say *"use Will"* and calls speak with it from the next call. *"Go back to the default voice"*
     undoes it. Then *"call me"* to hear it on a real call.
   - **On the server:** **Copy voice ID** in ElevenLabs, then `sudo bash /opt/buddy/deploy/set.sh
     BUDDY_CALL_VOICE` and paste it. A voice chosen in the app wins over this one.

   A voice has to be on your account (the ready-made ones, or ones you added) to be used. If the chosen voice
   is ever refused, the call carries on with a voice your account certainly has, looked up once a day, since
   ElevenLabs retires its ready-made voices from time to time.
   How Buddy *talks* is not the voice. On calls it is casual, upbeat and lightly funny with everyone who calls
   (see "Buddy answers the calls you miss" below), and with you. On calls it *places* for you (a restaurant, a
   doctor's office) it stays warm, polite and to the point.
   How the voice *delivers* the words is set apart: **lively** by default (natural pace, a voice that moves with
   the words). `BUDDY_CALL_ENERGY=steady` goes back to slower and flatter, for a line where words get lost.
   `BUDDY_CALL_VOICE_STYLE` (0 to 1, off unless set; try 0.3) adds ElevenLabs' own style exaggeration: more
   character, a little slower to start speaking. These settings have not been judged by ear on a real call yet.
6. The voice model is chosen automatically: at the first call each day, Buddy asks ElevenLabs which models your
   account has and uses the newest **Turbo** model, the cheapest one made for live conversation (v4 Turbo,
   $0.04 per 1,000 characters), falling back to Flash. If the key's permissions list **Models**, give it
   **Read**, so Buddy can ask.

## 4. Tailscale: let Plivo reach Buddy (about 2 minutes)

Tailscale admin console → **Access controls** → add this line to the policy and save (it's also in
`deploy/tailscale-policy.hujson`):

```
"nodeAttrs": [{"target": ["tag:buddy-server"], "attr": ["funnel"]}],
```

Only `/calls` on port 8443 becomes reachable from the internet. Every request there needs that call's random
code and Plivo's signature. Buddy's app stays private on 443.

## 5. On the server (about 5 minutes)

```
cd /opt/buddy && sudo git pull && sudo bash deploy/update.sh
sudo bash /opt/buddy/deploy/calls.sh
```

`calls.sh` installs the call engine (about 550 MB, a few minutes the first time), then asks, with hidden typing:

| It asks for | You enter |
|---|---|
| Plivo Auth ID, Auth Token | from step 1 |
| Plivo phone number | for example `+12015550100` |
| Deepgram API key | from step 2 |
| ElevenLabs API key | from step 3 |
| Your full name | as businesses should hear it |
| Your mobile number | the callback number, and where hold calls ring you |
| Date of birth | for example `January 2, 1990` (shared on appointment calls only) |
| Health insurance | for example `Aetna PPO, member ID W123456789` (appointment calls only) |
| Show your own number? | **y** only if you verified it in step 1.5; otherwise **N** |

Press Enter to keep any value that's already saved. At the end it prints the public address and restarts Buddy.

Optional settings (each asks for its value, hidden, and restarts Buddy):

```
sudo bash /opt/buddy/deploy/set.sh BUDDY_CALL_VOICE          # voice ID from step 3.5
sudo bash /opt/buddy/deploy/set.sh BUDDY_CALL_VOICE_MODEL    # only to force one model; Enter clears it
sudo bash /opt/buddy/deploy/set.sh BUDDY_CALL_STT            # nova-3 to go back to the older hearing model
sudo bash /opt/buddy/deploy/set.sh BUDDY_CALL_EAGER          # 1 to try quicker replies (section 12); Enter clears it
sudo bash /opt/buddy/deploy/set.sh BUDDY_CALL_WARM           # off to stop the warm-up during the greeting
sudo bash /opt/buddy/deploy/set.sh BUDDY_CALL_ENERGY         # steady for a slower, flatter voice; Enter = lively
sudo bash /opt/buddy/deploy/set.sh BUDDY_CALL_VOICE_STYLE    # 0 to 1 (try 0.3) for more character; Enter clears it
```

How Buddy keeps the conversation natural: Deepgram **Flux** hears the other side and decides when they've finished
speaking (from their words and tone, not just silence), so Buddy answers in about a second; the voice uses ElevenLabs'
**Flash** model, the quickest to start speaking; replies start with a short sentence. Section 12 covers what
happens when people talk over Buddy, go quiet or hang up early. If calls ever go silent on Buddy's side after it
greets (it can't hear), set `BUDDY_CALL_STT` to `nova-3` and tell Claude Code.

## 6. Check it

1. Buddy app → **Menu → Connections → Calls** → **Test** on Plivo, Deepgram and ElevenLabs. All three should say ok.
2. **Call yourself first:** "Call my mobile 201-… and ask what time it is." Approve it, answer, and talk to it.
   Listen to the voice and how quickly it replies.
3. Save the Plivo number in your contacts as **Buddy**. Hold-and-connect calls ring you from it.

## 7. Using it

Ask in plain words. Buddy always says what it will share and **waits for your yes**.

- **Appointment:** "Call Dr. Mehta's office at 201-555-0123 and book my annual checkup, weekday mornings next
  week." It checks your calendar, may share your name, callback number, date of birth and insurance, and
  confirms the date and time back to them.
- **Question:** "Call Trader Joe's in Hoboken and ask if they're open on Thanksgiving."
- **Sort it out (a customer-service call):** "My refund from Northwind never came, order 114-1234567-7654321.
  Call them and sort it out." Buddy asks one question that lists what it will ask for and every detail it may
  give (your name, callback number, the order number, the email on the account). After your yes it gets through
  the menu, waits on hold and speaks to the person itself. It accepts only what you asked for: another offer
  (store credit, part of the amount, a fee) is noted and waits for you. It comes back with what they agreed, the
  case or reference number and by when. Not for banks or card companies, which only verify you: use hold and
  connect. See [TASKS.md](TASKS.md).
- **Hold and connect:** "Call Chase card services and get me a person about a disputed charge." It goes through
  the menu and waits on hold. When a person answers, it says "one moment, connecting you," notifies the app
  and rings your mobile. You take over and do the account verification.
- **Call me:** "Call me", "call me with my briefing" or "call me so we can talk." Buddy rings your own mobile
  and on that call it is the **whole Buddy**, as in the app: your memory, mail, calendar, money and every tool.
  Ask "anything in my email?" or "move my 3 o'clock" while you walk. Anything that needs your yes waits for a
  spoken "yes" on the call. "Bye", "that's all" or "I'm good" ends it; a plain "okay" or "yes" never does.
  Up to 20 minutes. To turn this off and keep "call me" to the message only: `BUDDY_CALL_BRAIN=off`.
- **Results:** Buddy messages you when a call ends. Ask "how did my calls go?" for the last five.
- **Who's calling:** turn on **Settings → Share contacts** in the app (opt-in; names and phone numbers only,
  sent to your server every 6 hours). Calls Buddy answers for you then greet a contact by name and treat them as
  known, "what's Priya's number?" looks them up, and "reply to Priya" finds her chat even when it shows only a
  number. Contacts never go to free models or the logs. Turning the switch off deletes them from the server.

Built-in rules:
- at most 5 calls a day;
- 15 minutes a call (90 for hold calls, 45 for customer-service calls, 20 for calls to you);
- it says it's an AI assistant if asked;
- it never gives card or account numbers, SSN, passwords, security answers or one-time codes (for a
  customer-service call the details you list are checked in code before anyone is called);
- it never pays or agrees to fees, and it cancels nothing, except a subscription you asked it to cancel
  (the cancel service: one yes per cancellation, see MONEY.md);
- no recording.

What each call costs (estimated, part by part: line, listening, voice, Claude) is in the app's **Insights →
Phone calls**, and the monthly totals per service are under **Connections → Calls**. The prices are estimates set
from the providers' price pages; if yours differ, set `BUDDY_CALL_PRICE_LINE_MIN`, `BUDDY_CALL_PRICE_LISTEN_MIN`
or `BUDDY_CALL_PRICE_VOICE_1K` with `set.sh`.

Rough cost:
- a 5-minute appointment call: about $0.15–0.30, with the voice about $0.06–0.10 of that;
- a 45-minute hold: about $0.30–0.60, because nothing goes to Deepgram or Claude while nobody is talking.

### Languages
A call can be held in ten languages: English, Spanish, French, German, Hindi, Russian, Portuguese, Japanese,
Italian and Dutch. Buddy starts in English and changes when the person it reaches speaks another of them, and
changes back when they do.

- **Hearing.** One Deepgram model (Flux Multilingual) hears all ten and says which language each turn was in.
  It leans towards English until someone speaks another language, so English with a heavy accent is not taken
  for a different language. If it does name another language but the words came back as English, Buddy treats
  the turn as English.
- **Speaking.** Buddy decides which language to answer in from the person's last turn. The voice follows the
  language Buddy's words are written in, with the same voice in every language.
- **What stays the same.** It introduces itself the same way, shares only what it may, and says it is an AI
  assistant when asked, in whatever language. A recorded menu that offers another language ("Para español,
  oprima el dos") does not change the call's language. The summary you get is always in English.
- **Not covered:** Malayalam, Tamil, Telugu, Kannada and other languages outside the ten. The hearing model
  does not have them.
- **Settings** (`set.sh`): `BUDDY_CALL_LANGUAGES` narrows the list (`en` keeps every call in English, as before;
  `en,es` allows Spanish only). `BUDDY_CALL_LANGUAGE_HINTS` changes what the hearing leans towards at the start
  (`en` by default; `en,es`; or `none` to lean nowhere).
- Not yet tried on a real call in another language: the first few are worth listening in on.

The same engine now hears Talk mode in the app as you speak (docs/MODELS.md, "Live hearing"), so the Deepgram
key set here is used there too.

## 8. If something's wrong

| Problem | Fix |
|---|---|
| `calls.sh`: Tailscale refused Funnel | Add the policy line from step 4, then run `calls.sh` again |
| A Test says 401 or 403 | That key is wrong. Run `calls.sh` again, paste the right one, press Enter for the rest |
| Buddy says "Calls aren't set up yet" | Run `calls.sh` again; the message names what's missing |
| The call doesn't go through | Plivo console → Logs → Calls shows why (credit, number, or a blocked destination) |
| The phone rings but Buddy is silent | A wrong voice or model ID: clear `BUDDY_CALL_VOICE` / `BUDDY_CALL_VOICE_MODEL` (run `set.sh` and press Enter). Still silent: run `journalctl -u buddy -f` during a test call and send the lines that mention `call` |
| The other side sees "Spam Likely" with your own number | Run `calls.sh` again and answer **N** to use the Plivo number |
| A long pause before Buddy answers | `sudo bash /opt/buddy/deploy/calllog.sh` shows, for each turn, how long each step took and which was slowest (below) |

### Where a call's time goes
Every turn of a call writes one line to the server's log, counted from the moment the other person stopped
speaking. No words are logged. Read them with:

```
sudo bash /opt/buddy/deploy/calllog.sh          # calls in the last 2 hours
sudo bash /opt/buddy/deploy/calllog.sh 30       # the last 30 minutes
sudo bash /opt/buddy/deploy/calllog.sh live     # watch a call as it happens
```

A line looks like this:

```
call 12 timing turn 2 (tell_me): they spoke 2.0 s; +0.30 s pause noticed; +0.80 s words from Deepgram [en];
  +0.80 s Claude asked; +2.60 s first words written (Claude); +3.00 s voice started. Slowest step: Claude, 1.80 s
```

| Step | What it is | If it is the slow one |
|---|---|---|
| pause noticed | Buddy's speech detector heard them stop | Fixed at 0.3 s |
| words from Deepgram | The hearing gave the words and judged the turn finished; `[en]` is the language it heard | A short "Hello?" leaves it unsure for up to 0.9 s. Much more than that: Deepgram or the connection to it |
| Claude asked | The question went to Claude | Later than the words only when Buddy was still busy with the turn before |
| first words written | Claude's first sentence was ready ("the ready greeting" and "a filler" need no Claude) | The model, or on a call to you with Buddy's whole brain, the first reply, which reads all of Buddy's instructions and tools |
| voice started | ElevenLabs' audio began on the line: the pause the caller hears ends here | ElevenLabs, or the server too busy to send audio on time |

The script ends with a count of which step was slowest and the five longest waits. The first line of each call
says which hearing and voice models it used.

## 9. Buddy answers the calls you miss

Once set up, a call you don't pick up goes to Buddy instead of your voicemail. Buddy answers like your fun, capable
personal manager and says up front that it's an AI ("Heyyy Sarah! What's happening? You've reached Buddy! I'm
Aneesh's personal AI sidekick and manager. Aneesh's tied up at the moment, but you've got me! What can I help you
with?"). Everyone who calls gets the same Buddy, your choice: casual, upbeat, real, with a light joke when it
fits, and no formal phrases. People you know are greeted by first name ("Hey hey, Olimpio! You've reached Buddy,
Aneesh's personal AI sidekick and manager. Aneesh is out at dinner with colleagues until about 9 PM. So you've got
me! What's going on?"). The humour is light and stops at once when a caller is upset or rushed, or the call is
about health, an emergency, money trouble or bad news. With someone you work with or see professionally (a
manager, colleague, client, doctor, teacher) the manner is the same but Buddy never teases them and never jokes
about your work or where you are. Who the caller is still decides **what they may hear**; being casual changes
none of that. Buddy knows who someone is from what you told
it ("Olimpio is my manager"); it needs **Share contacts** on in the app (Profile, then Connections) to recognise
anyone, and tells you once a week when it's off and a caller couldn't be recognised. Someone new gets the same warmth
without the familiarity and is asked their name. At the end: "don't worry, I promise I'll make sure Aneesh gets the message!". It never claims to be
you, and if asked it says honestly that it's an AI.

**Languages:** English is the main language; every call starts in it. Buddy offers another language only when it
would help, once: when the hearing has twice taken the caller's English for another language it knows (a sign of
an accent: Buddy can't hear an accent itself, only see the hearing's guess next to the words), or when Buddy has
twice not understood them. It says "I can speak other languages too. If you're more comfortable, just tell me which
language you prefer", then switches to the one they name and stays in it until they ask for English. It can hold a
call in English, Spanish, French, German, Hindi, Russian, Portuguese, Japanese, Italian and Dutch (Deepgram Flux's
ten); for any other (Chinese, Malayalam...) it says so kindly and carries on in simple English. Off when calls are
kept in English (`BUDDY_CALL_LANGUAGES=en`). It finds out who's calling and why:
- **a real caller:** takes the message (name, reason, dates, callback number) and tells you in the app (no
  notifications); family, doctors, real fraud alerts and "call back today" are marked **urgent**. A **follow-up
  task** goes in your tasks ("Call Priya back (201...): school pickup", due today when urgent, else tomorrow);
- **a scam or robocall:** ignored. Buddy says nothing, hangs up, doesn't tell you, and only counts it ("how did my
  calls go?" shows today's). That number isn't picked up again (it hears a busy line), unless it's in your contacts;
  "that wasn't a scam: 201..." takes it off. A call whose caller name the carrier marks as spam or a scam isn't picked
  up either. How Buddy tells: threats (IRS, police, Social Security, arrest), gift cards, crypto or wire payments,
  "your car's warranty", prizes, "your account is locked", asking for codes, passwords, card or account numbers,
  pressure to act now, a recording, or silence after the greeting;
- **sales:** a short note, low priority, no task.

**What a caller hears about your time** is decided by Buddy's code before the AI sees anything (`receptionist.py`):
| Caller | Hears |
|---|---|
| Family (a phone contact you've told Buddy is family: "Priya is my wife") | what's on your calendar and until when, by name |
| Other phone contacts | what kind of thing ("a meeting", "an appointment") and until when |
| Anyone else, or a caller ID the carrier marked not verified | only when you're busy and when you're free |

Never where you are, who you're with, or the name of a health, money or legal appointment. **Trips and travel**
show only as busy, and **your email is never read for a call**, until you tell Buddy what may be shared: "callers can
know I'm in India from Dec 3 to Dec 14" keeps a sharing note for everyone (or "only my contacts", "only family")
until that date. Being **out of state, abroad or travelling** is shared with everyone as soon as you mention it to
Buddy (where and when, until your last day away), without being asked: your standing permission; "what can callers know?" lists them; "stop sharing that" removes one. Callers can't change any of it.

**A message for one caller:** "If Kyle calls, tell him the work is pending, it'll be done by end of day and I'll send
an email." Buddy tidies your wording (grammar only: nothing added, changed or left out), reads it back with who it's
for, private or public and until when, and keeps it after your yes. When Kyle calls from his number, Buddy knows it's
him: it greets him by name and, right after his hello, tells him unasked: "Hey Kyle! Aneesh asked me to tell you:
...", in those words, then asks if he'd like to reply.
- **Private** (the default) is given only when Buddy's own code has confirmed the call comes from Kyle's number in
  your phone contacts **and** the carrier verified the caller ID (STIR/SHAKEN); the AI on any other call is never
  given the words, so it can't let them slip. If Kyle calls but the carrier can't confirm the number, the message
  waits and you're told. Kyle must be in your contacts (the app shares them); with two Kyles Buddy asks which.
- **Public** ("make it public") goes to whoever says they're Kyle, from any number, with no check; never to anyone
  else.
- Each message is given **once**, then deleted. You're told in the app when it was given and how Kyle was checked,
  and his reply becomes a task. It waits until the day you say ("today only", "until Friday"), else a week; one
  never given is removed and you're told. "What messages are waiting?" lists them; "cancel the message for Kyle"
  removes it.

**Buddy remembers callers** (from their calls, not your email): their earlier messages, follow-ups still open on
your list, and how they like to be reached ("texts over calls"), so a second call picks up where the first left off.
Who someone is to you comes only from you ("that number is my brother"), never from what a caller says.

**Putting a caller through:** an urgent call from someone in your contacts. Buddy says "let me try Aneesh for you",
rings your mobile from its number for under 15 seconds, tells you who and why, and joins you when you press 1 (so
your voicemail can't take it). No answer: the caller hears the message has been passed on as urgent. Never between
10 pm and 7 am unless it's family; unknown callers are never put through.

**Free times:** when a caller wants to talk or meet, Buddy offers two of your free times and pencils one in for you
to confirm; nothing goes into your calendar without your yes.

At most 30 answered calls a day, 5 minutes each. Calls aren't recorded and no transcript is kept: only the message.

**Turn it on:** `calls.sh` prints the codes with your Plivo number. On your phone, dial each and press Call:
- `**61*1PLIVONUMBER**15#`: when you don't answer within 15 seconds, about 3 rings (a US ring is about 6 seconds;
  the carrier takes 5 to 30 in steps of 5: `**10#` for about 2 rings, `**20#` for about 4). Dialling it again with
  another number of seconds replaces the old one.
- `**67*1PLIVONUMBER#`: when you're on another call
- `**62*1PLIVONUMBER#`: when your phone is off or has no signal

**Turn it off** (back to voicemail): `##004#`. Buddy links its Plivo number to itself when it starts; nothing else to
set up. On a Plivo trial account, only calls from numbers you've verified in Plivo get through.

## 10. When you phone Buddy yourself

Call Buddy's number from your own mobile and it knows it's you: "Hey Aneesh! It's Buddy. What's up?" (one of three
openers, so it isn't the same every time). It talks to you like a close friend who's glad you called: casual,
upbeat, a light joke when it fits, and no jokes when the subject is serious.
On that call you have your whole assistant, as in the app: calendar, messages, tasks, money, and a spoken yes for
anything that needs one.

A caller ID can be faked, so Buddy goes by more than the number:

- **The carrier confirms the call really comes from your number** (the STIR/SHAKEN check): Buddy talks to you
  straight away.
- **The carrier can't confirm it:** Buddy says "I can't confirm this call is coming from your phone, so I'm calling
  your phone right back", hangs up and rings your mobile. Only your real phone gets through. At most three
  call-backs an hour.

At most 20 such calls a day. Your mobile number is the one saved by `deploy/calls.sh` (`BUDDY_OWNER_PHONE`).

## 11. Telling callers what you're doing

Tell Buddy, in the app or on the phone: "I'm out for dinner with my colleagues until 9", "in meetings till three",
"at the gym for an hour". Buddy sets it as your status:

- **Your phone contacts who call hear it by name**, in the greeting and when they ask: "Aneesh is out at dinner with
  colleagues until about 9 PM". Unknown callers still hear only that you're busy and when you're free, unless you
  say everyone may know.
- It ends at the time you gave (two hours when you didn't say), and "I'm back" clears it. One at a time: a new one
  replaces the last.
- A health, money or legal matter is only ever given as "at an appointment".

This sits beside the sharing notes ("callers can know I'm in India from Dec 3 to Dec 14") and the messages for one
caller described above.

## 12. Talking like a person

**When someone talks over Buddy**
- "Wait", "no", "hold on", or a couple of real words: Buddy stops at once and answers what they said. Claude is told
  about how much of its last sentence they heard, so it doesn't start over.
- "Mm-hmm", "okay", "right", or a "Hello?" over the greeting: they're listening. Buddy carries on and doesn't answer
  it.
- A single word or a goodbye under Buddy's last words ("Thursday", "thanks, bye"): Buddy finishes its sentence, then
  answers.
- If they carry on speaking before Buddy has said a word, the half-written reply is dropped and everything they said
  is answered together. On your own calls with Buddy's whole brain the reply's remaining words are skipped, but the
  turn runs to its end, so something you approved is never cut off half-way.

**When the line goes quiet** (calls Buddy answers, and calls with you)
- After 8 seconds with nobody speaking Buddy asks once: "Hello? Are you still there?"
- 8 seconds later, still nothing: a short goodbye, and Buddy hangs up. What they had said so far is written up for
  you like any other message. An unknown number that never said a word isn't reported.
- Someone who says "hold on, let me find it" gets 45 seconds before Buddy asks.
- On calls Buddy places to a business, silence is left alone: they may be looking something up.

**When a caller hangs up early**
- Their message isn't lost. Claude writes it up from what they'd said by then, and you get it like any other missed
  call, marked as cut short.
- Someone who said nothing real is reported as before: only when Buddy knows the number.

**When Claude is slow or can't be reached**
- No word after 6 seconds: Buddy asks once more. If that fails too it says so and ends the call, with words that
  fit: "I'll let Aneesh know you called" on calls it answers, "I'll call back shortly" only on calls it placed.
- You're told the call broke off, and whether they'd started to leave a message.

**Quicker first reply**
- While the greeting plays, Claude reads the call's instructions once (no reply is written), so the first real
  answer starts sooner. It costs about what one ordinary turn's reading costs. `BUDDY_CALL_WARM=off` stops it.
- `BUDDY_CALL_EAGER=1` (off by default, and not yet tried on a real call): Buddy starts on an answer when Deepgram
  thinks they've finished, before it is sure. Nothing is said until Deepgram is sure; if they go on talking, that
  answer is thrown away. Replies should start a little sooner; some answers are written and never used, so it
  costs a little more. Try it on a test call first, and clear it if replies ever answer half a sentence.

## 13. The same voice in the app

Buddy's replies in the app can be spoken by the voice it uses on phone calls instead of the phone's own. Off until
you choose it: **Settings → Buddy's voice → Choose a voice → Natural voice** (needs the new app build).

- **How it works:** for each sentence the app asks your Buddy server, the server has ElevenLabs make the audio, and
  the phone plays it. The phone's own voice says anything that can't be had in time, so a reply is never silent.
- **What never goes to ElevenLabs:** a sentence about your health, and any sentence with an email address, a phone
  number, a street address, a date of birth, or a card, account or ID number. The phone's own voice says those.
  Malayalam, Hindi and other Indian scripts also stay with the phone's voices.
- **Cost:** about 4 cents per 1,000 characters at ElevenLabs' price for its Flash model, capped at 20,000
  characters a day (about 80 cents). Past the cap the phone's voice takes over until tomorrow. It shows in your
  costs under ElevenLabs, "app voice". To change the cap: `sudo bash /opt/buddy/deploy/set.sh
  BUDDY_APP_VOICE_CHARS_PER_DAY`. To switch it off for the whole server: `BUDDY_APP_VOICE` = `off`.
- **Nothing is kept:** the audio is made, played and discarded; only the day's character count is stored.
- Voice speed (Settings) applies to it too. Not yet tried on a real phone: if replies start late or sound cut
  off, pick a phone voice again and tell Claude Code.
