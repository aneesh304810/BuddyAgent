# Every key and connection, step by step (all from your phone)

**One rule for every key:** paste it only into the hidden prompt on your server, never into
a chat, email or message. If a key ever leaks, delete it where you made it and make a new one.

**How you save any key** (in Termux):
```
ssh root@buddy.<your-tailnet>.ts.net
sudo bash /opt/buddy/deploy/set.sh NAME_OF_THE_SETTING
```
Paste the key at the hidden prompt and press Enter. Buddy restarts by itself.
See what's set (names only): `sudo bash /opt/buddy/deploy/set.sh`. Get updates first:
`sudo bash /opt/buddy/deploy/update.sh`.

**Which keys work, and which do not:**
```
sudo bash /opt/buddy/deploy/keys.sh
```
Buddy makes one small real request to every service that has a key, and signs in to each mailbox. It takes a
minute or two. Each line is one of:

| Mark | Meaning |
|---|---|
| `OK` | The service answered with this key |
| `FAIL` | It did not. The line shows the service's own answer, and the line under it says what to do |
| `--` | No key is set for it |
| `??` | A key is set, but there is no free test for it (FlightAware charges for every request, for example) |
| `HOLD` | Buddy's own budget stopped the request before it was sent. The key was not tried |

The last line is the count. Keys are never printed. A test is one request: it shows that the key is accepted
now, not that every feature built on it works. Serper's test spends one search credit; the others are free.

- **A `NOTE` at the end** means Buddy's own budget is stopping paid work: background work is paused waiting
  for your answer on this month's pace, or a monthly budget is reached. That is not a key problem. A key
  marked `OK` is accepted, but Buddy is not using it for background work until you answer: say "approve the
  pace" in chat or tap Approve in Insights ("stay in saver" keeps it paused).
- **The test is your own request**, so the pause on background work does not stop it. A budget that is
  reached does, and those lines say `HOLD`.
- **Free AI models** are tested with the model Buddy really uses there. One that fails also shows what
  Buddy's own log says: how many of its requests failed in 30 days, and the commonest reasons.
- **Groq** is kept for turning speech into text only, so its key is tested by reading its model list; no
  text is sent. **GitHub Models** is not used any more and is not tested.

- `sudo bash /opt/buddy/deploy/keys.sh list` shows every key the code reads, as set or missing, without
  calling anything.
- `sudo bash /opt/buddy/deploy/keys.sh gemini` (or `groq`, `mistral`, ...) shows every step of one request to
  one free model, to see why it fails.

| # | What | Unlocks | Cost | Time |
|---|---|---|---|---|
| 1 | Email app passwords | Email manager, Gmail agent, money from bank emails | Free | 3 min per account |
| 2 | Serper | Google results, News, Maps places, review checks | Free credits, then about $1 per 1,000 searches | 2 min |
| 3 | Reddit | Real people's opinions and review checks | Free | 3 min |
| 4 | Zapier | Notion, Todoist, Sheets, Slack and thousands more | Free plan: 100 tasks a month | 10 min |
| 5 | SimpleFIN | Every US bank and card transaction and balance | About $15 a year | 10 min |
| 6 | DigitalOcean token | Your real server bill in the cost report | Free | 2 min |
| 7 | Calendar link | Google or Outlook calendar | Free | 2 min |
| 8 | Whisper | Speech recognition on your own server | Free | 5 min |
| 9 | Search level | How freely Buddy searches | — | 1 min |

---

## 1. Email accounts (Gmail; Yahoo and iCloud read-only)
1. Chrome → **myaccount.google.com** → tap your photo → pick the account.
2. **Security** → make sure **2-Step Verification** is on.
3. Search **App passwords** at the top → name it `Buddy` → **Create** → copy the 16 letters.
4. On the server run `sudo bash /opt/buddy/deploy/email.sh`, then type the address and paste the
   password. Repeat for each account (press Enter on an empty address to finish). It checks the
   login before saving.

Check: *"Which email accounts do you have?"*

## 2. Serper (Google results, News, Maps places, reviews)
1. Chrome → **serper.dev** → **Sign up** (Google sign-in works).
2. Open the **Dashboard** or **API Key** page → copy the key.
3. `sudo bash /opt/buddy/deploy/set.sh BUDDY_SERPER_KEY` → paste.

Check: *"Google the best ceviche in Lima"*, *"Find a spa near me"*.
Top up on the same site when the free credits run out; Buddy falls back to web search meanwhile.

## 3. Reddit
Optional: with the Serper key, Buddy already searches Reddit through Google (titles and
snippets). A Reddit app adds full threads, top comments and scores.

1. Chrome → type **old.reddit.com/prefs/apps** in the address bar (not Settings → Privacy;
   the developer page isn't in the new settings menus). Tap ⋮ → **Desktop site** if needed.
   If Reddit asks you to accept its developer terms or request API access first, do that.
2. At the bottom tap **create another app** (or **are you a developer? create an app**).
3. Fill in: name `Buddy`, choose **script**, redirect URI `http://localhost:8080` → **create app**.
4. Copy two things:
   - the **client ID**: the short code just under "personal use script" and the app's name
   - the **secret**: the longer code next to "secret"
5. On the server:
   ```
   sudo bash /opt/buddy/deploy/set.sh BUDDY_REDDIT_CLIENT_ID
   sudo bash /opt/buddy/deploy/set.sh BUDDY_REDDIT_SECRET
   sudo bash /opt/buddy/deploy/set.sh BUDDY_REDDIT_USERNAME   # your Reddit username (Reddit asks apps to name their owner)
   ```

Check: *"What does Reddit say about Cusco in December?"*

## 4. Zapier
1. Chrome → **mcp.zapier.com** → sign in (or create a free Zapier account).
2. Create a new MCP server, name it `Buddy` (if it asks which client, pick "Other" or any).
3. **Add tools**: choose apps and actions you'll really use, for example *Todoist: Create Task*,
   *Google Sheets: Create Spreadsheet Row*, *Notion: Create Page*, *Slack: Send Message*.
   Connect each app's account when asked.
4. Open the server's **Connect** tab → copy the **server URL**. If an **API key** is shown, copy it too.
5. On the server:
   ```
   sudo bash /opt/buddy/deploy/set.sh ZAPIER_MCP_URL
   sudo bash /opt/buddy/deploy/set.sh ZAPIER_MCP_TOKEN      # only if Zapier showed an API key
   ```

Check: *"Which agents do you have?"* (lists zapier), then *"Add a Todoist task: call the dentist
Friday"*. Buddy reads it back and waits for your yes. Keep bank, Gmail and calendars off Zapier.
Details: `docs/ZAPIER.md`.

## 5. SimpleFIN (bank feed, US banks and cards)
1. Chrome → **bridge.simplefin.org** → create an account → subscribe.
2. **Connect a bank** → log in to each bank and card (on SimpleFIN's site; Buddy never sees it).
3. Create a new **app connection** named `Buddy` → copy the **setup token**.
4. `sudo bash /opt/buddy/deploy/bank.sh` → paste the token (it works once).

Check: *"What are my account balances?"* Details: `docs/MONEY.md`.

## 5b. Plaid (banks and cards: transactions, due dates, minimums, APRs, limits)

Read-only. Once Plaid approves your app (dashboard.plaid.com → Keys):

```
sudo bash /opt/buddy/deploy/set.sh BUDDY_PLAID_CLIENT_ID
sudo bash /opt/buddy/deploy/set.sh BUDDY_PLAID_SECRET      # the production secret (or sandbox, to try it)
sudo bash /opt/buddy/deploy/set.sh BUDDY_PLAID_ENV         # production (or sandbox)
sudo bash /opt/buddy/deploy/set.sh BUDDY_PLAID_REDIRECT_URI   # https://<your server>.ts.net/plaid/oauth
```

Add the same redirect address in the Plaid dashboard under API → Allowed redirect URIs; banks that sign
in on their own site (Chase, Capital One, Wells Fargo...) need it. Then in the app: Money → Connect a
bank or card, or say "connect my bank". You sign in inside Plaid's window; Buddy never sees the password.
Once a bank is linked through Plaid, the SimpleFIN feed stands down so nothing is counted twice. Plaid is then the record for every account it covers: earlier charges for those cards from emails or
SimpleFIN are replaced by the bank's own, so nothing is counted twice. Emails still bring bills from non-bank
billers (utilities, phone, insurance); cash and card benefits come from what you tell Buddy. Sandbox links are
test data and never replace anything real. Card and refund emails still help: each one makes Buddy sync with Plaid within
about half an hour, and a charge of $200 or more (`BUDDY_CARD_ALERT_AMOUNT`; 0 turns it off) gets an instant
heads-up before the bank posts it.
Unlink in Money (or "unlink my bank"): access is revoked at Plaid and that bank's data deleted.

Plaid's security attestations (access reviews, offboarding, central sign-in, policy, roles) are backed
by [ACCESS_CONTROL.md](ACCESS_CONTROL.md): do its one-time setup (section 10) before attesting.
Optional, so offboarding can remove tailnet devices by itself (Tailscale → Settings → Keys → API key):
`sudo bash /opt/buddy/deploy/set.sh BUDDY_TAILSCALE_API_KEY`

## 5d. Card catalog (no key needed; CardAPI is off)
Buddy keeps its **own** catalog of US credit cards, collected from the CFPB's public survey and each issuer's own
page ([MONEY.md](MONEY.md), "Card catalog"). It needs no key and no account. Two optional settings:
- `BUDDY_CARDBOOK_PER_DAY`: how many cards' pages are read a day (default 10; `0` stops the reading).
- `BUDDY_CARDBOOK_CLAUDE=off`: never let Claude read a card's page (free models only; pages they can't read stay
  unread).
- `BUDDY_CARDBOOK_REFUSED=skip`: when an issuer's site refuses Buddy's reader, set the card aside (by default it
  is read through Claude's web search on that issuer's site).
- `BUDDY_CARDBOOK_MAX_USD`: the most Claude's card-page reads may cost in a month (default 75; `0` for no limit).

CardAPI (cardapi.dev), which Buddy used before, is **off** and isn't called. Its key can stay where it is or be
removed. To use it again: `sudo bash /opt/buddy/deploy/set.sh BUDDY_CARDAPI` → `on` (with `BUDDY_CARDAPI_KEY` set);
`BUDDY_CARDAPI_COUNTRY=CA` then switches it to the Canadian catalog.

## 5g. Seats.aero (award flights, optional)
1. Chrome → **seats.aero** → sign in → subscribe to **Pro** (about $10 a month).
2. Settings → **API** → copy the key.
3. `sudo bash /opt/buddy/deploy/set.sh BUDDY_SEATSAERO_KEY` → paste.
4. `sudo bash /opt/buddy/deploy/keys.sh` → the Seats.aero line should say OK. It makes one real search, and also
   fails if Seats.aero's answer is no longer in the format Buddy reads.

The Pro key is for **personal, non-commercial use**. Buddy sends Seats.aero only the two airports and the dates of
a search you ask for, reuses each answer for 6 hours, and stops at 50 searches a day (`BUDDY_SEATSAERO_PER_DAY`;
the plan allows 1,000). Without the key, everything else in Rewards still works.

## 5e. Google Places and Routes (restaurant and sight ratings, opening hours, times to leave)
One Google key does both: Places (ratings, number of reviews, price level, opening hours, where a place is) and
Routes (how long it takes from where you stay to a sight, with traffic).
1. Chrome → **console.cloud.google.com** → sign in → the project menu at the top → **New project** (e.g. "Buddy")
   → **Create**, and make sure it's the selected project.
2. **Billing** (left menu) → link a billing account (a card). Google gives a free monthly allowance for each kind of
   request (see the Google Maps Platform pricing page); Buddy keeps under a small daily number (150 Places and 80
   Routes requests a day at most) and, as Google's terms ask, keeps only each place's ID (and where it is, 30 days).
3. **APIs & Services → Library** → search **Places API (New)** → **Enable**; then search **Routes API** →
   **Enable**.
4. **APIs & Services → Credentials → Create credentials → API key** → copy it.
5. On that key: **Edit API key** →
   - *Application restrictions:* **IP addresses** → add your server's public IPv4 (DigitalOcean → your Droplet →
     ipv4), so the key works only from your server;
   - *API restrictions:* **Restrict key** → tick **Places API (New)** and **Routes API** → **Save**.
6. `sudo bash /opt/buddy/deploy/set.sh BUDDY_GOOGLE_PLACES_KEY` → paste (hidden).
7. Optional but wise: **Billing → Budgets & alerts → Create budget** (e.g. $10 a month) so Google emails you before
   any real cost.
8. Test: `sudo bash /opt/buddy/deploy/keys.sh` (or the Test button for Google Places and Google Routes in the app's
   Security → Connections).

## 5f. Tripadvisor and Yelp (more ratings on trips; both optional)
- **Tripadvisor:** Chrome → **tripadvisor.com/developers** → **Get Started** → sign in or create a Tripadvisor
  account → pick the free tier (Tripadvisor is moving new sign-ups to its "Terra" platform; its free tier has been
  1,000 to 5,000 calls a month) → it may ask for a card and a daily budget: choose the lowest → it requires a
  restriction: **IP address** = your server's public IPv4 → the dashboard's **Overview → My API Key** → copy.
  `sudo bash /opt/buddy/deploy/set.sh BUDDY_TRIPADVISOR_KEY`, then `sudo bash /opt/buddy/deploy/keys.sh` (or Test
  in Security → Connections). Buddy makes at most 30 Tripadvisor calls a day, and, as its caching policy asks, keeps
  only each place's Tripadvisor ID.
- **Yelp:** Chrome → **yelp.com/developers** → **Create app** → copy the **API Key** (Yelp now charges for its API
  plans after a trial; strong in the US and Canada, few places elsewhere).
  `sudo bash /opt/buddy/deploy/set.sh BUDDY_YELP_KEY`. Buddy keeps Yelp's answers 24 hours at most (its terms).

With any of them set, a trip's plan picks the cheapest well-reviewed lunch near each day's sights and dinner near
your stay from their ratings, and works out the time to leave for each sight (its opening time or the best time to
be there, and the travel time). Each place has its sources' links, and **Ratings** reads today's ratings live. Without them, the advice uses Claude's
web search only and the travel time is estimated from the distance.

## 5c. Travel (flights and hotels)

```
sudo bash /opt/buddy/deploy/set.sh BUDDY_DUFFEL_TOKEN          # duffel.com → Developers → Access tokens (read-write)
sudo bash /opt/buddy/deploy/set.sh BUDDY_SERPAPI_KEY           # serpapi.com → dashboard (Google Flights and Hotels)
sudo bash /opt/buddy/deploy/set.sh BUDDY_TRAVELPAYOUTS_TOKEN   # travelpayouts.com → API token (cheapest dates)
```

Any of them works alone; together they're compared on the true total. A Duffel test token
(`duffel_test_...`) gives a pretend airline: Buddy says so. Costs shown in Insights → Travel and data
APIs: set what a search costs you if you're on a paid plan, e.g. `BUDDY_SERPAPI_COST_PER_SEARCH`
(0.025 on the $25 / 1,000 plan) and `BUDDY_DUFFEL_COST_PER_SEARCH` (0 within Duffel's allowance).

## 6. DigitalOcean token (cost report)
1. Chrome → **cloud.digitalocean.com** → **API** → **Tokens** → **Generate New Token**.
2. Name `Buddy costs`; choose **Custom scopes** → tick only **billing: read**
   (no custom scopes? choose **Read** only) → generate → copy (shown once).
3. `sudo bash /opt/buddy/deploy/set.sh BUDDY_DO_TOKEN`

Optional extras for the cost report:
```
sudo bash /opt/buddy/deploy/set.sh BUDDY_FIXED_COSTS        # e.g. SimpleFIN=1.25, Domain=1.25
sudo bash /opt/buddy/deploy/set.sh BUDDY_ZAPIER_PLAN_USD    # 0 on the free plan
sudo bash /opt/buddy/deploy/set.sh BUDDY_ALLIN_BUDGET_USD   # e.g. 60
```
Check: *"What do you cost to run?"* or tap **Costs** on the Buddy page.

## 7. Calendar link (optional; the app's Share calendar also works)
1. Chrome → **calendar.google.com** → ⋮ → **Desktop site** → ⚙ **Settings** → your calendar
   → **Integrate calendar** → copy **Secret address in iCal format**.
2. `sudo bash /opt/buddy/deploy/set.sh BUDDY_CALENDAR_ICS_URLS`

## 8. Whisper (speech recognition on your server)
1. `sudo bash /opt/buddy/deploy/whisper.sh`
2. App → **Settings → Speech recognition → Your server (Whisper)**.

## 9. Search level
`sudo bash /opt/buddy/deploy/set.sh BUDDY_SEARCH_LEVEL` → type `thrifty`, `generous` or `max`.

## The app's own switches (Buddy app → Settings)
- **Share my location**: for "near me".
- **This phone → Notification access**: Teams, WhatsApp, bank alerts, Outlook mail.
- **Share calendar**: phone and work calendars (busy times only for work).
- **When earbuds connect**: Listen-in starts by itself; say "Hey Buddy".

## After setting up
```
sudo bash /opt/buddy/deploy/audit.sh        # checks packages and that the settings file is 600 root:root
journalctl -u buddy -n 30 --no-pager        # if something doesn't answer
```
Then ask Buddy: *"Which apps are connected?"* and *"Which agents do you have?"*

## Removing access
Delete the key where you made it (Google app password, Reddit app, Serper key, Zapier MCP server,
SimpleFIN app connection, DigitalOcean token), or clear it on the server:
`sudo bash /opt/buddy/deploy/set.sh NAME` and press Enter on an empty value.
