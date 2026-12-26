# Money: where Buddy's numbers come from

| Source | What it gives | Cost | Where it works |
|---|---|---|---|
| **Bank feed (SimpleFIN Bridge)** — recommended | Every transaction and every balance, straight from the banks and card issuers, read-only | About $15 a year (or $1.50 a month) to SimpleFIN | Most US banks and cards (Chase, Amex, Citi, Capital One, Bank of America, credit unions...) |
| **Bank and card emails** | Purchases from alert emails, plus **bills and due dates** from statement emails | Nothing extra: read during email sorting | Anywhere, including banks in Peru, Brazil and India that email alerts |
| **By voice** | Cash and anything else | Nothing | Anywhere |

With the bank feed on, Buddy takes transactions only from the feed (exact, nothing missed)
and uses emails just for bills, so nothing is counted twice. Card payments and transfers
between your own accounts are skipped automatically.

## Connect the bank feed (about 10 minutes, all on your phone)

1. In Chrome, open **bridge.simplefin.org**, create an account and subscribe.
2. Tap **Connect a bank** (or **New connection**) and log in to each bank or card. This
   happens on SimpleFIN's site through MX; Buddy never sees your bank passwords.
3. Tap **New app connection** (or **Get setup token**), name it `Buddy`, and copy the
   **setup token** (a long string of letters).
4. On the server (`ssh root@buddy.<your-tailnet>.ts.net`):
   ```
   sudo bash /opt/buddy/deploy/bank.sh
   ```
   Paste the token when asked (it's hidden). It works once: it's exchanged for a read-only
   access link that stays on your server.
5. Ask Buddy: *"What are my account balances?"*, *"How much did I spend this month?"*

Buddy fetches the last 30 days straight away, then every 6 hours (SimpleFIN allows up to 24
updates a day). Each new shop name is sorted into a category once by the cheap model and
remembered, a fraction of a cent. Add the subscription to your cost report:
`sudo bash /opt/buddy/deploy/set.sh BUDDY_FIXED_COSTS` → `SimpleFIN=1.25`.

To disconnect: delete the app connection on bridge.simplefin.org (that revokes the link),
or `sudo bash /opt/buddy/deploy/set.sh BUDDY_SIMPLEFIN_URL` and press Enter on an empty value.

## Other countries and other services

| Service | Why it isn't the default |
|---|---|
| **Plaid**, **Teller**, **Yodlee**, **MX** directly | Built for companies: developer accounts, approval and compliance reviews before real bank data. SimpleFIN resells MX to individuals. |
| **Belvo**, **Pluggy** (Brazil, Mexico, Colombia), **Prometeo** (Peru, LatAm) | Business-only contracts today. Bank emails and phone notifications cover these banks meanwhile. |
| **India's Account Aggregator** network (Setu, Finvu, OneMoney) | Licensed for regulated businesses; personal API access isn't offered. Use bank alert emails or SMS (via phone notifications). |
| **Monarch**, **Copilot**, **YNAB** | Apps with their own bank links; no official API for your own data. |

If one of these opens personal access, Buddy's agent builder can connect it.

## Debt & interest (`debt.py`)

One of Buddy Finance's core engines, beside card benefits, spending and goals. Every number is worked out by
Buddy's tested code from your own records; an AI model never does the arithmetic, and only Claude sees any of it
(to put the finished numbers into words). Buddy never applies for a card or a loan, moves a balance, pays, or calls
a bank: it calculates, recommends and asks; you act, and it then checks your bank feed.

- **Every rate on every card:** purchase, balance transfer, cash advance, penalty and promotional (with the day it
  ends), each with the balance it applies to and the interest it charged. They come from the weekly bank feed
  (Plaid Liabilities), a statement you share (Claude reads it once, card numbers masked) or what you say ("my
  Slate is 0% until June 1"). A rate Buddy hasn't seen is shown as **unknown**, never assumed: share a statement
  or say the APR. Rate changes are kept.
- **Interest:** charged daily (APR ÷ 365, compounded over an average month). The interest actually charged each
  month comes from the bank feed or the statement (else the interest charges in the card's transactions).
- **Payoff plans:** a monthly budget ("$600 a month for my debts"): every minimum first (the statement's, then the
  usual 1% plus interest, at least $25), then the rest to the highest rate (avalanche), the smallest balance
  (snowball) or your own order. Months, total interest, debt-free month and a schedule; the forecast also shows
  minimums only. "How do I pay this off" in the money advisor uses the same engine, so the numbers never conflict.
- **0% balance transfers:** old plan cost (the old card's interest) against transfer plan cost (the fee, interest
  during and after the promotion, the new card's annual fees, and interest left on the old card), with the same
  monthly payment; net savings is the difference. The new card's credit limit is never assumed: it's worked out at
  the full balance and at $2,500, $5,000 and $10,000, or exactly what a limit you were approved for allows (the fee
  goes on the new card too). Same-bank transfers, approval, the hard inquiry and the transfer deadline are flagged.
- **Consolidation loans:** the whole cost (origination fee plus interest, amortised over the term) against the
  cards paid with the same monthly payment, or, when the loan's payment is below the cards' minimums, paid off in
  the same number of months. Never judged by the monthly payment alone.
- **0% purchases:** the monthly payment that clears it in time, and what deferred interest (store cards) would
  cost if anything is left. A purchase promotion doesn't make an old balance interest-free.
- **Credit use:** per card and overall, now and after a transfer (a new card's limit unknown: the least that
  allows it). No score change is promised.
- **Offers:** 0% transfer and purchase offers from the CFPB's public Terms of Credit Card Plans survey (twice a
  year; checked monthly), the issuers' own pages (with their address and date) and offers you received (an email,
  a screenshot, or say it). The survey is read by `cfpb.py` (a spreadsheet, columns found by their names, rates
  stored as fractions made percent): a plan becomes an offer only when it reports a promotional rate with its
  rate and length, and a rate the file doesn't state is never taken as 0%. The survey for 31 December 2025 gives
  331 offers, 144 of them 0% balance transfers (up to 24 months). If the layout isn't recognised, nothing is
  guessed and that source is skipped until Buddy is updated. National average rates for cards and
  24-month personal loans come from FRED (the Federal Reserve) when its key is set.
- **Asking for a lower rate:** which cards are worth asking about (a rate of 20% or more, or above the national
  average) and what 3, 5 or 10 points lower would save in a year; a call script with your own numbers. You call the
  number on the back of your card; tell Buddy what they said ("Chase lowered my Freedom to 19.99%") and it records it.
- **Interest avoided:** from a lower rate or a transfer you made, month by month, against the old rate, with a
  transfer fee counted once. **Verified** once the bank feed or a statement shows the new rate or the balance on
  the new card; **reported** until then; offers on file are only **possible**, never counted as saved.
- **Promotions ending:** a message in the app 60, 30 and 7 days before a promotional rate ends, with what's left,
  the monthly payment that clears it, and what it costs after.
- **Where to save first:** one ranked list across debt, subscriptions, fees, price rises and rewards (net yearly
  impact × confidence). Each says the situation, the action, the impact, how it was worked out, the assumptions,
  the sources, the risks, eligibility, confidence, what it needs from you and how Buddy checks it happened. Interest
  on a card carrying a balance comes before that card's rewards. "I'll do it", "Not now" and "No" are kept as your
  record of decisions.
- **Where:** the Money page's **Debt & interest** and **Where to save first** cards; in conversation, "how much
  interest am I paying", "compare a balance transfer", "should I take this loan", "help me ask for a lower rate".
  API: `GET /api/debt?view=overview|plan|offers|transfers|negotiate|savings|opportunities|decisions|payoff` and
  `POST /api/debt` (set_budget, set_apr, add_loan, add_offer, transfer, loan, purchase, record_negotiation,
  record_transfer, decide).

### The payoff plan (`payoff.py`)

When a card charges you interest, the plan is the first thing on **Money → Cards** ("You're paying interest: this
comes first", the three steps that save the most, and a **Payoff plan** tab with all of it), and the **Debt &
interest** card on Money → Overview opens with it too. "How do I pay my cards off" or "should I do a balance
transfer" gets the same plan in conversation (`debt payoff_plan`). Buddy's code works all of it out from your own
balances, rates, transactions and linked accounts; no model does the arithmetic. One file draws it on both pages
(`web/payoff.js`).

- **How Buddy knows a card charges interest**, in this order:
  1. an interest charge in the last two months: on a statement you shared, stated by the bank feed on the card's
     rate, or a line in the card's transactions. The bank feed often names the bank as the merchant ("Chase"), so
     Buddy reads the bank's own text for the line ("INTEREST CHARGE ON PURCHASES") and the feed's label
     ("Interest charge") as well as the cleaned name. Interest the bank paid you is never counted;
  2. you said so: "my Freedom carries a balance" in chat (`debt carries`), or one tap on the card where the plan
     would be ("It charges me interest"). "I pay it in full" and Undo are one tap too. There is no form;
  3. its last payment was under a quarter of its last statement (of $500 or more) and at least half is still owed.
     The plan then says it took the card as carrying a balance and why, with "I pay it in full" beside it.
  What you say always wins over 1 and 3. A card's rate is never assumed: with no rate, the plan asks for it
  ("my Freedom's rate is 27.49%", or share a statement) and says so where the plan would be.
- **When there is no plan it says why**, and lists each card that owes money with its balance and rate so you can
  tap the one that charges interest.

- **Steps, biggest saving first**, each with its dollars and whether that is a year or over the payoff. They
  overlap (doing one changes what the others save), so they are never added up.
- **0% cards to move a balance to:** only cards anyone in the US can apply for: a national plan from a large
  issuer, not a members-only card (a credit union, a military bank), an association's or a union's card, a
  mail-only or targeted version, a one-state card, a card you already hold, or one from the same bank as the card
  that owes. One per bank, the most saved first, plus the longest 0% when that lets a lower payment clear it in
  time. Each shows the months at 0%, the fee, the monthly payment that clears it before the 0% ends, what it saves
  after the fee and the interest after the 0%, the federal survey's date, and, when Buddy's catalog has read the
  card's page, what that page said about its introductory rate and when.
- **Transfer fees are never assumed free.** The survey states some fees only in words ("up to 5%, minimum $5"):
  those are read. A plan that says it charges no transfer fee is 0%. A plan that charges one without giving a
  figure counts at 5%, and says so.
- **Everyday changes, in dollars:** keep new purchases off the card that charges interest (it has no interest-free
  days: every purchase is charged from the day it posts) and which of your cards to use instead; pay about 15 days
  before the due date; ask for a lower rate (with the script); the highest rate first; late fees paid in the last
  year. Each says how it was worked out and what it assumes.
- **A loan, and your cash, against the card's rate:** a loan offer you have, else the Federal Reserve's national
  average for a 24-month personal loan (your own rate depends on your credit); and the cash in your linked checking
  and savings accounts above a cushion of three months of your spending, with what paying it onto the highest rate
  would save. What that cash earns isn't in the bank feed, so it isn't subtracted; how much to keep aside is your call.
- **Month by month:** what to pay on which debt each month, the debt-free month and the interest, as things are,
  with the best transfer made, and on minimums only. With no monthly amount from you it uses what clears each card
  in about two years, and says so.
- **On track:** once you set a monthly amount, the path it gives is kept, and once a month Buddy says in the app
  what you owe against what the plan said by now (ahead, on track, or behind and by how much). No push notification.
- **Offers load the moment you ask.** When the federal survey's offers aren't on file (a server just updated, a
  check that failed), opening the plan or asking about a transfer loads them then, at most one try an hour
  (`BUDDY_DEBT_OFFERS_NOW=0` leaves it to the daily round). A failed monthly check used to count as done for the
  month, leaving no 0% offers; now only a check that worked counts, and a failed one is tried again the next day.
- **When there is no plan, it says why:** a card's rate isn't known (share a statement or say the APR), or no
  interest charge was seen on a statement or in the bank feed in the last two months.
- **The app's pages always check for a newer copy,** so an update shows the next time a page is opened; a file that
  hasn't changed isn't downloaded again.

## Card catalog: Buddy's own (`cardbook.py`)

Buddy keeps its own catalog of US credit cards, collected on your server from public sources. No outside catalog
service is used.

- **The list:** every plan in the CFPB's public **Terms of Credit Card Plans** survey, which card issuers report
  to the regulator twice a year: issuer, product, annual fee, purchase APR range, secured or not, where it is
  offered, the rewards, services and features it reports, and the issuer's page for it. Buddy fetches the survey's
  data file once a month (the same file the debt engine reads for 0% offers). A plan the survey drops is marked
  gone. The survey for 31 December 2025 has **663 plans from 195 issuers** (656 after the same plan listed twice is
  merged), 410 of them from the 25 largest issuers: Chase, American Express, Capital One (with Discover), Citi,
  Bank of America, Wells Fargo, Barclays and others. It covers the plans issuers report, not every card ever sold.
  How the file is read is in `cfpb.py`: it is a spreadsheet with title rows above its header, rates as fractions,
  and columns found by their names; when the layout isn't recognised nothing is guessed and the status says so.
- **The details:** each card's own page on its issuer's site is read once, slowly: `BUDDY_CARDBOOK_PER_DAY` cards a
  day (10 by default, two each hour between 7am and 10pm; `0` stops it). Buddy downloads the page itself and a free
  model pulls out the facts: credits, every perk, earn rates, the annual fee, the welcome offer and the foreign
  transaction fee. Without a free model, Claude's small model reads the same text. Only a page Buddy can't get
  text from (drawn in the browser, a PDF, moved) goes to Claude's web tools, limited to that issuer's site.
  `BUDDY_CARDBOOK_CLAUDE=off` keeps Claude out of it. Each fact is kept with the page that states it and the day it
  was read; a fact whose source isn't on the issuer's own site is dropped. A card is read again a year later.
- **Finding a card's own page:** in the survey, about a third of the links are the card's own page; over half are
  the issuer's home page or one page shared by many of its cards, and one in eight plans has no link. For those
  Buddy first looks for the card's own page on that issuer's site with a web search (the card's public name and
  the site, through the search service Buddy already uses), then reads it the same way.
- **Order:** cards you asked for, then the 25 largest issuers' cards, then the rest; secured cards and variants of
  one card (targeted or mail offers) last; issuers taken in turn so no site is read twice in a row. At 10 a day
  the whole list takes about 66 days.
- **Manners:** Buddy's reader says what it is (the software library and "Buddy", never a browser's name). One page
  per card, only on the issuer's own site. Robots rules that say no are obeyed by every route: that card isn't
  read. A site that is down is tried again another day.
- **When a site refuses Buddy's reader** (large issuers often do, to any program): by your decision that card is
  read through **Claude's web search and fetch**, limited to that issuer's site. `BUDDY_CARDBOOK_REFUSED=skip` puts
  the stricter rule back (the card is marked "couldn't be read" and tried again after 90 days; a card you ask for
  by name is still read). If Claude's search finds nothing either, the card says so and is tried again in 90 days.
- **Cost:** a free model's reads cost nothing. Claude's reads are logged under `card_catalog` on the usage page,
  and stop for the month at `BUDDY_CARDBOOK_MAX_USD` (75 by default; `0` for no limit): the remaining cards wait
  for the next month, they aren't marked unreadable. A card you ask for by name is read regardless. The Card
  catalog status shows what has been spent this month.
- **A first pass, handed over as a file:** the whole list can be read once, in one go, outside your server: a
  Claude Code session does one web search a card, limited to that card's issuer's own site, and writes the facts
  to one file (`buddy-card-catalog-<date>.json`). It is not kept in the code repository, which is public. Share
  the file to Buddy from your phone and say **"import this card catalog"**. The shared file is treated as data:
  no model reads it, it isn't made searchable and nothing in it is remembered. Buddy checks every fact again as it
  comes in (its source must be a page on that card's issuer's site, or it is dropped), keeps anything it has
  already read on the same day or later, and says how many cards came in. After that your server only reads new
  cards and the yearly refresh.
- **What it gives you:** "what are the Venture X's benefits", "compare the Venture X and the Sapphire Preferred",
  "add the Bilt card to my catalog" (it goes to the front of the queue), "read it now". **Best new card for your
  spending:** cards read so far, ranked by what they'd add a year on your last 12 months of spending by kind over
  the best of your own cards, minus the annual fee. Never a card you have, never a secured card; rates limited to
  a portal, one merchant or rotating categories aren't counted; a rate with its own spending limit ("6% up to
  $6,000 a year, then 1%") counts up to that limit and the plain rate after it. So that rewards can't rank a card
  up on paper: cash back counts in full; points and miles count at 1 cent each unless you've given your own value,
  Hilton and IHG points at half a cent, Marriott at 0.7, and a named program Buddy doesn't know at half a cent;
  rewards that can only be spent with one store or brand (GM points, Verizon Dollars) and programs handing out
  more than 5 points a dollar aren't counted. A statement credit counts only when it is good anywhere of its kind
  (a general travel or dining credit) and you already spend on that; credits tied to one place, program or booking
  site, or that need a spending target, are added up apart as "other credits". A card the survey lists in several
  versions ("for Students", "targeted offering") is shown once. The welcome offer is shown apart. While a card
  carries interest, that comes first.
- **What it is not:** a copy of the issuers' terms, or advice. It keeps short facts in Buddy's own words with a link
  to the page; the issuer's page always wins, and approval is the issuer's decision. It is for your own use:
  offering this data to other people would need each issuer's permission.
- On the Money page: the **Card catalog** card is a summary (how many cards are listed and read, and the best new
  cards for your spending). While a card charges you interest it leads with the 0% cards from your payoff plan, and
  the rewards cards fold away under them. A new card anyone can apply for comes before a members-only one, which is
  tagged. There is no form: to look at a card or add one, ask Buddy.
- On Money → Cards: the **New cards** tab has "New cards worth a look" (while a card charges interest, the payoff
  plan's own 0% picks first, so never a union, mail-only or one-state card) and the same **Best cards for…** chips.
  A linked card whose saved facts have no annual fee takes it from the catalog, only when the name says clearly
  which card it is (the bank's name plus exactly that card's words); two cards that fit with different fees give
  no figure.
  API: `GET /api/cardbook?view=status|best|card|search|lists|best_for&what=`, `POST /api/cardbook` (add, read,
  refresh, import).

### Best cards for… (`cardbest.py`)

Nineteen short lists from the catalog, as chips on the **Card catalog** card (tap one to open it, again to close)
and in conversation ("best card for lounge access", "longest 0% balance transfer", "a card with cell phone
protection"). Each list is ranked by code on one rule, which it states:

- **Money savers:** the longest 0% on a balance transfer and on purchases (from the federal survey's promotional
  rates, with what the card's page said when Buddy has read it), flat cash back with no annual fee, and no foreign
  fee with no annual fee.
- **Rewards by spending:** eating out, groceries, gas, travel, streaming (worked out on your own year of that
  spending when Buddy knows it, a capped rate counting up to its cap), and online shopping.
- **Travel perks:** airport lounges, a Global Entry or TSA PreCheck credit, a free checked bag, hotel status and
  free nights, trip insurance. Cards that have the benefit in full come first, the lowest annual fee first; then
  ones that have it in part (a few passes, a discount, only after a spending target).
- **Protections and bonuses:** cell phone protection, purchase protection and extended warranty, rental car cover,
  and the biggest welcome offers in dollars (points at the same cautious values as the new-card ranking; an offer
  with no stated amount or spending target can't be valued and is left out).

Cards anyone can apply for come first; a members-only card is shown only when there is room, and is tagged. A
card you already have is tagged too. Each row links to the issuer's page and gives the day it was read. A list is
only as complete as the catalog: cards whose page hasn't been read aren't in it.

### CardAPI (off)

The outside catalog Buddy used before (`cardapi.py`) is **off**. Nothing is sent to it, and nothing it saved
earlier is used: its 0% offers are taken out of the debt comparisons, its point values and card matches are
ignored, and a card's earn rates come from its issuer's page. Point values are your own figure for a program
("value my Amex points at 1.6 cents") or 1 cent as a placeholder. To use it again: keep `BUDDY_CARDAPI_KEY` and set
`BUDDY_CARDAPI=on`.

## Card intelligence: one service for every card question (`cardintel.py`)

Buddy's agents (the chat brain, agents you build, the pages) ask **one read-only service** instead of five tools.
It makes no outside call and changes nothing: each answer is put together by code from what is already on your
server, in one shape: `{"request", "as_of", "data", "notes"}`, where the notes say what is an estimate and what
couldn't be known.

| Request | What it answers |
|---|---|
| `overview` | The first screen, across every linked card at once: totals, what runs out soon, ranked suggestions with what each is worth, which card to use, new cards worth a look |
| `spending_plan` | Which of your cards to use for each kind of spending, from where your money actually goes and the card you use there now, with what switching adds a year |
| `new_cards` | New cards worth a look, from what you pay in fees and owe today (below) |
| `cards` | Your cards: fee, credits (and how many are tracked), perks, offers, whether the issuer's page and the card's app have been read |
| `benefits` (card) | One card: credits with used, left and end date; perks; earn rates; offers; sources |
| `unused` | Tracked credits with money left this period, soonest end first |
| `expiring` (days) | What runs out within N days: credits, offers, points, welcome bonuses |
| `best_card` (spending) | The best of your cards for a kind of spending or a shop |
| `points` | Points and cash back per program (estimates) and their value |
| `portfolio` | Each card's yearly fee against the credits used and rewards earned |
| `compare` (cards) | Two to five cards side by side, from Buddy's own catalog or your own cards |
| `offers` | Offers added to your cards that are still running |
| `partners` (program) | Which card points move to which airline programs (no rates) |
| `catalog` (card or query) | A card in Buddy's own catalog, or a search of it |
| `advice` | What Buddy would do next, worked out from your own numbers |
| `status` | How complete and how fresh all of this is |

In chat it is the `card_intelligence` tool; to change something (track a credit, add a balance, read a card's
page) Buddy uses `card_benefits`, `rewards` or `card_catalog`. API: `GET /api/cardintel?request=...` with `card`,
`cards` (names separated by `|`), `spending`, `days`, `program`, `query`.

### Summary first, nothing typed in

Everything starts from the cards you have **linked**. Buddy matches each one to its benefits (its issuer's page),
its purchases (the bank feed) and what it owes, and shows one summary across all of them; one card's details open
only when you tap in. There are no forms: no card to add, no balance to enter. If a number is off, tell Buddy.

**What Buddy suggests** (the `overview`'s suggestions, on the Card benefits page's first screen and in chat). Each
is worked out by code, with what it is worth; what is urgent comes first, then the largest:

- credits with money left that end within a month, and their total;
- credits that pay only after a one-time enrollment and haven't paid this year;
- perks that have to be switched on once (enroll, activate, register);
- how much of this year's credits went unused, and the largest;
- where another of your cards would have earned more, per kind of spending, a year;
- a welcome bonus that is behind its pace; points that lapse within 90 days;
- a card whose annual fee is more than the credits you used and the rewards it earned;
- interest being paid (that comes before any rewards advice);
- the best new card, when one is worth it.

**Which card to use** (`spending_plan`): for each kind of spending you really do (groceries, gas, eating out,
travel, transit, streaming, drugstores, everything else), most money first: the best of your cards for it, the card
you mostly use there now, and what using the best one would add a year, from up to 12 months of purchases on your
linked cards. It also says which card is the best for nothing you spend on (keep it for credits and perks).

**New cards worth a look** (`new_cards`), from what you pay and owe today:

- When a card carries interest, the 0% transfer offers that save the most come first, with the savings over the
  payoff and the transfer fee (from the debt engine's offers).
- Otherwise, cards from Buddy's own catalog ranked by what they would add a year: more rewards on your real
  spending than the best of your cards, **plus** the card's credits that match what you already spend on (a dining
  credit counts up to what you spend on dining; store, membership and one-time credits aren't counted), **minus**
  the annual fee. The best no-annual-fee card is shown too. Perks with no dollar amount are named, not counted.
- A card that would add less than $20 a year isn't suggested: a new account and a hard inquiry aren't worth it.
- It can only suggest cards whose pages Buddy's catalog has read so far, and says how many that is.
- Approval, limits and rates are the issuer's decision. Buddy never applies.

## Rewards: welcome bonuses, points and miles, award flights (`rewards.py`, `awards.py`)

On the Card benefits page, the **Points & bonuses** tab; in conversation, the `rewards` tool. Every number is worked
out by code on your server. Buddy never transfers points, redeems or books. The tab is a summary: totals across
your cards (points held, rewards earned a year, cash back, welcome bonuses, missed rewards), what Buddy suggests
for your rewards, one line a program (tap it to see how the number was reached) and each welcome bonus's progress.
It has no form to add a balance or a bonus: Buddy works them out, and you tell it in chat when one is off.

- **Nothing to type in.** Buddy already has your cards (connected banks), each card's published earn rates and
  every purchase, so it works these out for itself:
  - *Points earned.* Each purchase x the plain earn rate of the card it was put on, per program (a card's points
    are named by the reward itself, else the co-brand in the card's name, else its bank), over the last 365 days.
    Once a balance is known (you said it once, a screenshot, a statement email), it is carried forward: balance
    + what your spending earned since. Cash-back cards show dollars. These are **estimates**: the bank feed carries
    no points balance; offers limited to a portal, one merchant, a cap or rotating categories aren't counted;
    points you redeemed, moved or got as a bonus aren't seen. A card with no earn rates known is named, not guessed.
  - *Which card to switch to.* By kind of spending over the last 90 days: where another of your own cards would
    have earned more, and what the switch is worth a year (only switches worth $25 a year or more; points at your
    own value for that program when you gave one).
  - *A welcome bonus for a new card.* When a card's first purchase is recent, the feed was already running at
    least 45 days before it, and its confirmed catalog match publishes a welcome offer, Buddy proposes tracking
    it ("Track it?") with the published target and months. It is tracked only after your yes, since your own
    offer can differ; "Not this card" stops the proposal.
- **Welcome bonus tracker.** Say "my new Sapphire: $4,000 in three months for 80,000 points, opened December 1".
  Buddy matches the card to a connected one and counts that card's purchases in the bank feed from the day it was
  opened: returns come off, fees and interest never count, and card payments aren't in the feed. It shows what is
  left, how much a day that is, and whether your spending so far would get there. Reminders 30, 14, 7 and 3 days
  before the deadline (the first two only when the pace falls short), one message when the target is reached and
  one if the deadline passes, each once, in the app. The bank feed is refreshed weekly, so each bonus says the
  date of the latest purchase it counted. A card Buddy can't see: tell it what you've spent. The issuer decides
  what counts and when the bonus posts.
- **Points and miles.** A balance per program, from what you tell Buddy ("I have 182,000 Amex points"), a
  screenshot you share, and the programs' own statement emails from the last 120 days: only an email that names a
  program and shows a number of points or miles next to balance-like words is read, once, by Claude (card and
  account numbers masked first), which answers whether it states a balance (an offer to earn points doesn't). No loyalty account is logged in to, and Plaid
  carries no points. Dollar value = points x cents each: your own figure if you gave one ("value my Amex points at
  1.6 cents"), else `BUDDY_POINT_CENTS` (1 cent) marked as a placeholder (CardAPI's published value only while
  that catalog is switched on).
  Every line says which. Points that lapse on a known date: a reminder 60, 30 and 7 days before.
- **Award flights** (optional, your own Seats.aero Pro key: [KEYS.md](KEYS.md) 5g). "Award seats JFK to Paris,
  March 14 to 21, business": seats bookable with miles per day and program (miles, taxes, seats left, direct or
  not), from Seats.aero's cached search. Beside the best one or two days, the cheapest one-way cash fare in that
  cabin from Buddy's own flight sources, and **cents a mile = (cash fare - award taxes) / miles**. When the taxes
  are in another currency they aren't taken off, and the line says "before the award's taxes". It also names
  which of your balances could pay: miles you hold in that program, or card points whose program partners with
  it. That partner list is built in (long-standing partnerships as of mid-2026) and carries **no rates**: partners
  and rates change, so check the issuer's app, and remember a transfer can't be undone.
  Limits: seats are ones Seats.aero saw recently, not live; it tracks mostly routes with direct flights; one
  search covers at most 30 days; the same search is reused for 6 hours; Buddy stops at 50 searches a day
  (`BUDDY_SEATSAERO_PER_DAY`) to stay well inside the key's personal-use terms. That key is for personal,
  non-commercial use only.
- **Recommendations, not just numbers.** You ask Buddy in chat and it does the research. Two things are worked
  out by code so the chat model words them and never invents them: **What I'd do** (for an open bonus, whether
  your usual spending across all your cards over the last 60 days would reach it if you put it on that card, and
  how short it falls if not, with the rule that a bill you'd pay anyway is fine and extra spending isn't; points
  lapsing within 90 days) and **My pick** for a trip (the award that gets the most for a mile among those you can
  pay for, judged against what the paying points are valued at: at or above it, use miles; below it, pay cash and
  keep them; it also says when you don't hold enough, or when no cash fare could be found). Buddy is then told to
  look up what changes (today's transfer partners, rates and bonuses for the pair it is about to recommend, a
  card's current welcome offer, a program's lapsing rule) with its search tools, using program and card names
  only, to name the source and date, and to say what it could not confirm.
- Kept: a bonus you stop tracking is deleted; an earned or missed one a year after it closed; balances until you
  say "forget my Delta miles"; each balance's history two years; award answers and cash fares three days.
- API: `GET /api/rewards`, `POST /api/rewards/action` (bonus_add, bonus_spent, bonus_done, bonus_drop, balance,
  forget, value, awards).

## What the research says, and ideas from research

- **Research** beside a recommendation: Ways to save, Waste and leaks, the credit card (limits used), each strategy
  in Intelligence → Strategies, and the flight and hotel book-or-wait calls on Deals → Predicted. It shows the two
  or three strongest papers in your research library on that recommendation's topic (debt repayment, minimum
  payments, credit use, overdraft fees, subscriptions, momentum, airfare pricing...), meta-analyses and trials
  first, never a retracted one. Buddy's code picks them by the topic's words on your server: your numbers never go
  into it. The recommendation itself is worked out by Buddy's code from your own figures.
- **Debt and card advice:** the payoff plan ("pay off my cards with $500 a month": highest APR first against
  smallest balance first, months and interest) carries what the research library says on paying down debt, and
  Buddy cites those papers when it explains the plan.
- **Ideas from research,** once a month (from the 2nd): Claude reads the strongest papers in the money,
  investing and travel collections against your own picture (last month's spending by category, income and
  savings rate, subscriptions, fees, the card balances you carry and their APR, account totals, flights you're
  tracking) and suggests up to three ideas, each with the papers it rests on and how strong that evidence is; debt
  and card ideas come first when you carry a balance. Never a particular stock or fund to buy, never a promised
  return, never anything about health. They show on the Money page's **Ideas from research** card (✕ dismisses
  one), and you're told once in the app. Ideas to weigh, not advice.

## Money in and out, by account

The Money page's **Money in and out, by account** card (or "how much went in and out of my Amex this month?"), this
month or last, for each card and bank account linked through Plaid (read-only, kept in Buddy's encrypted database):
- a card: what was charged, refunds and statement credits, and payments it received;
- a bank account: debit-card spending, transfers out (to people, savings, abroad) and card bills paid;
- deposits and pay as one total (the feed doesn't say which account they went to).
A card or account that isn't linked isn't in it; link it in Profile → Connections.

**How often Buddy asks Plaid:** once a week for each bank (your choice, to keep Plaid calls down). A bank you just
linked is fetched once straight away. Card emails don't bring the weekly fetch forward any more: a big charge or a
refund in an email is still told to you at once, and the bank's copy comes in with the next weekly fetch, so refunds,
"you got your benefit" notes and card due dates can be up to a week behind. "Fetch my bank now anyway" fetches early
when you want it; "when does my bank update next?" says when. Every Plaid call is listed in Insights → Costs.
Plaid bills Transactions and Liabilities by the month for each linked bank, not by the call, so ask Plaid what your
plan charges per call before counting on a lower bill.

## Money back: refunds and statement credits

- **What came back:** the Money page's **Money back** card (and "what refunds did I get?") lists every refund and
  statement credit on your cards, newest first, with where Buddy got it: your bank feed, an email, a statement you
  added, or you. Benefit credits (a Resy or Uber credit) show as statement credits, and the card-credit tracker
  below counts them as used.
- **Which cards it can't see:** a card linked in Profile → Connections (Plaid, read-only) shows every refund. For a card
  that isn't linked, Buddy sees a refund only if an email says so or a statement you add lists it, and it says so
  rather than guess. When you link a card, Plaid sends up to two years of history, so past refunds come in too.
- **Refunds you're owed:** "Marriott is refunding $100 to my Amex" (or **Watch for it** on the card). Buddy watches the
  cards and tells you in the app when it posts, or reminds you once if it hasn't by the day you said (two weeks unless
  you say). A merchant's "your refund has been processed" email adds one by itself. "It came" or ✕ stops watching.

## Where a card's benefits come from

Three sources, and each fills a different gap:

1. **The issuer's own website** (`benefits.py`): the card's published credits, every perk with a one-line
   description, the annual fee, earn rates, the welcome offer for new cardholders and the foreign transaction fee.
   Read once per card and refreshed yearly. A card that was matched in the outside catalog is **still** read here:
   that catalog's free plan sent earn rates but left credits and perks out, so a match alone used to leave a card
   showing no benefits at all. Cards saved before this are caught up in the
   background (three a day; a page that can't be read is tried again after 30 days, not daily). On the Cards page a
   card with nothing saved says why and has a **Look up its benefits now** button.
2. **The outside card catalog** (`cardapi.py`), only while you have it switched on (`BUDDY_CARDAPI=on`): earn rates
   with point values on its free plan; credits and perks too on its paid plans. Off by default: Buddy's own
   catalog (`cardbook.py`) is for cards you don't have, and your own cards come from sources 1 and 3.
3. **Your card's own app** (`cardapp.py`): what no public page or bank feed has. Share the app's benefit, benefit
   activity and offer screens with Buddy (or read them out) and it saves, in one go: each credit with what the app
   says you've used this period and this year, "Not unlocked" or "Enrollment required", and an end date; every perk
   with its description; and the offers added to the card (where, spend, what comes back, the end date worked out
   from "6 days left"). Credits from the app are tracked, so their reminders run. The app's count of use only tops
   up what the statement already shows, never the same dollar twice. Offers get a reminder 3 days and 1 day before
   they end, in the app, and are deleted 30 days after. Refreshing the public list keeps what the app showed.
   Buddy never enrolls, adds an offer or buys.

## Card credits: reminders and deals

- **You got it:** when a card credit you track ("track my Platinum's Resy and Uber credits") is credited on the
  card's statement, Buddy tells you in the app, once: "You got your Amex Platinum Resy credit: $50.00 credited on
  Nov 12. $50 left this period." It reads the statement from the bank feed, so the card must be linked; "how much is
  left on my card credits?" shows each credit's statement credits this period.

- Reminders before a credit with money left runs out: 60, 30, 14, 7 and 2 days ahead (monthly credits such as Uber
  Cash: 7 and 2 days, since they are always within a month of their end).
- About a month before a credit ends, Buddy searches in the background (a few cents each, up to 3 a day, once per
  credit period) for sales running now at that store and items that the credit covers, starting with your wish list.
  The 1-month reminder carries what it found, with links. Buddy never buys anything.
- Dining credits (Resy and similar): named restaurants near you that take the credit, matched to your food tastes,
  with a typical price and a booking link (needs Share my location, or Buddy says so in the reminder). Hotel credits
  (Fine Hotels + Resorts, The Hotel Collection): named hotels at your watched trip destinations first, else an easy
  drive away. Ride, airline, streaming and similar credits get reminders only.
- "Find deals for my Saks credit" runs the search right away. Turn the background search off with `BUDDY_CREDIT_DEALS=0`.

## Market school: learn investing from real data

Every weekday from 8 AM New York time Buddy sends a short lesson: what moved (the big indexes, sectors,
commodities and bonds) and the likely reason, one idea explained simply (picked for that day's news, or the next
one you haven't had), and a theme worth learning about. The full lesson, with tables, is in Reports. Ask any time:
"teach me today's market", "how are the themes doing?", "what are rates and inflation now?", "show me Apple's
numbers from its filings", "explain expense ratios". Turn it off with "turn off market school".

It's education, not advice: Buddy never trades and never tells you what to buy.

Free data to connect (about 5 minutes, each optional; only series names and tickers go out):

1. **FRED** (rates, Treasury yields, inflation, jobs): make a free account at fred.stlouisfed.org, open
   *My Account → API Keys*, request a key, then `sudo bash /opt/buddy/deploy/set.sh BUDDY_FRED_KEY`.
2. **EIA** (oil and natural gas prices): register at eia.gov/opendata (the key arrives by email), then
   `sudo bash /opt/buddy/deploy/set.sh BUDDY_EIA_KEY`.
3. **SEC EDGAR** (company filings): no account, but SEC asks every app to name a contact email in its requests.
   Pick one (it goes only to SEC): `sudo bash /opt/buddy/deploy/set.sh BUDDY_SEC_CONTACT`.

Without them the lesson still works from prices alone. Commodities (gold, silver, oil, gas, copper, farm goods,
through their US funds) are also in the daily trade-idea scan now, and the scan covers US stocks and crypto;
say "scan Indian stocks too" to add India back.

## Shopping: your way of buying

Buddy learns how you research and decide, separately for electronics, home, travel and clothing (most people
decide each differently), and uses it whenever you ask about a purchase.

- **The interview:** say "let's do my shopping interview". Buddy asks a couple of questions at a time by voice
  (what you check first, whose reviews you trust, brands you like and avoid, how long you'll wait for a deal and
  what makes you buy now, must-haves, budgets, regrets) and you can stop any time and carry on later. Say "show my
  shopping profile" to hear it, or just mention a preference in passing ("I never buy Samsung appliances").
- **Your purchases:** order and return emails are read every hour by text rules (no AI) into a lasting purchase
  history (email itself is only kept 30 days): shop, item, price, whether it was on sale. With the bank feed's
  shopping and travel charges, Buddy learns your usual shops, typical spend, how often you buy on sale and what
  you return. Tell Buddy "I'm thinking of buying a new vacuum" and it notes the day, so when the order arrives it
  learns how long you take to decide.

- **Research your way:** say "I'm thinking of buying new headphones" or "which vacuum should I get?". Buddy hands
  it to the research agent with your profile: your trusted sources first, your must-haves as filters, brands you
  avoid left out, your budget and stores, your past regrets and returns. In a few minutes you get "my pick for
  you" with the reasons in your own terms, the best 3 in a table, why not the others, and buy now or wait with a
  target price (the same cost as a research job: you're asked first if it's over your approval amount). Your
  profile is never put into web searches.

- **Buy now or wait:** ask "should I buy this now?" (or it comes after a "thinking of buying" report). Worked out
  in code from the prices Buddy has seen, the US sales calendar for that kind of thing (Black Friday and Cyber
  Monday, Prime Day and Prime Big Deal Days, holiday weekends for appliances and mattresses, back to school for
  laptops, end-of-season clearance for clothes, the Super Bowl for TVs), a newer model coming, and your own
  patience and target discount. You get the call, the chance of a better price, the price worth waiting for and
  until when. The sale discounts are rough rules of thumb, so every call is kept and checked later against the
  prices Buddy saw (a price watch) or what you paid (the order email): ask "how good are your buy-or-wait calls?"
  for the track record. Flights and hotels stay with the travel tools.

- **After you buy:** two to six weeks after an order (a week for clothes; not for small things under $40,
  trips, or anything you returned), Buddy asks once, in the daytime and at most one a day: "how's the new vacuum
  working out?" Say happy, okay or regret it and why. A regret goes into your profile so the next research
  watches for the same problem, and if the order is recent Buddy reminds you to check the return window.
- **Price history:** every Amazon price Buddy looks up is kept, so its history for the item grows. With a Keepa
  key (`sudo bash /opt/buddy/deploy/set.sh BUDDY_KEEPA_KEY`, a paid plan at keepa.com) buy-or-wait also uses
  Amazon's 90-day, 180-day and yearly averages. ShopSavvy (other stores) isn't connected yet: its documentation
  wasn't reachable when this was built, so it waits until it can be built against the real API.

- **Daily deals collector:** every morning from 9 Buddy reads deal sites' public feeds (Slickdeals front page and
  popular, DealNews, r/buildapcsales, r/deals, r/frugalmalefashion; add any other: "add the deal feed
  https://..."), checking each site's robots rules first and skipping what they disallow. The feeds are then read
  again every 3 hours from 7 AM to 11 PM: a feed holds only its newest items, and in a sale week those turn over
  many times a day, so one read a day sees a small part of them. The later reads only keep the deals and their
  prices; nothing is told, and the price checks below stay once a day.
  `sudo bash /opt/buddy/deploy/set.sh BUDDY_DEAL_FEEDS_EVERY_HOURS` changes the hours (24 means mornings only).
  In the morning run it also checks today's
  price for everything you want (things you're thinking of buying, price watches, your wish list) at Google
  Shopping, Best Buy and eBay, and keeps every price, so real history builds up for buy-or-wait. A deal that
  names something you want, a new low (5% under the best seen) or a real sale is told that morning (up to three);
  the rest that fit your kinds and brands (never brands you avoid) are in Reports as "Deals for you". Ask "any
  deals today?", "find deals on 1440p monitors", or "how did the deal feeds do?". Store pages are never scraped.
  Free keys that add sources (about 10 minutes):
  - **Best Buy:** developer.bestbuy.com → get a key → `sudo bash /opt/buddy/deploy/set.sh BUDDY_BESTBUY_KEY`
  - **eBay:** developer.ebay.com → create a production keyset → `sudo bash /opt/buddy/deploy/set.sh
    BUDDY_EBAY_CLIENT_ID` and `... BUDDY_EBAY_CLIENT_SECRET`
  Google Shopping uses the Serper key Buddy already has (about $0.001 a check).

- **The price book and learned patterns:** every price Buddy sees (products, flights, hotels) and every deal goes
  into a separate database file next to Buddy's, `pricebook.duckdb` (DuckDB, built for history queries; not
  encrypted, as it holds market data only, though the routes, dates and items show what was searched). Each
  night at 02:30 Buddy hands it to the sandbox, which learns, offline: real sale discounts per kind of product
  and per sale and year, the odds of a 10% drop within 14, 30 and 60 days, price against months since launch
  (new launches hold their price; replaced models drop), flight fares against days before departure per route
  (the cheapest booking window), hotel weekend and month patterns, and how Buddy's own calls did. The patterns are
  kept for good and merged month by month; raw prices and deals are deleted after a year, but only once they've
  been learned from. Buy-or-wait prefers what was learned (and says from how many items) over its rules of
  thumb. Ask "what patterns have you learned?", "learn the price patterns now", "show the price history of X",
  or "export the price book" (CSV or Parquet, for your own analysis). Needs the sandbox (deploy/sandbox.sh);
  without it raw prices are simply kept until it's set up.

- **The deals inbox and the Deals page:** make a separate free email account just for deals (Gmail is fine: turn
  on 2-step verification and create an app password), subscribe it to deal alerts and newsletters (Slickdeals deal
  alerts for your keywords, Best Buy, Target, Walmart, Costco and Amazon newsletters, DealNews, Brad's Deals,
  airline fare sales, hotel and booking-site sales), then
  `sudo bash /opt/buddy/deploy/set.sh BUDDY_DEALS_EMAIL_ADDRESS` and `... BUDDY_DEALS_EMAIL_APP_PASSWORD`. Every
  night at 1 AM Buddy reads the new emails there (code only: no AI cost; once read, newsletters older than two
  days are moved to Trash so the inbox stays clean: bulk mail only, never a personal email, and Trash keeps them
  about 30 days; `BUDDY_DEALS_EMAIL_CLEAN_DAYS` changes the days, 0 keeps everything), pulls out each deal (product,
  flight or hotel; price, regular price, store, link, end date) and keeps it in the price book, where the nightly
  pattern learning uses it. See them all on the **Deals page** (☰ → Deals): products, flights and hotels, search,
  "lowest Buddy has seen" marks, % off, and each item's price history chart; tap "Open deal" to open it in your
  browser. Buddy never opens store pages itself. "Read the deals inbox now" runs it on demand.
  - **Groceries have their own page.** Grocery deals and store coupons (food, drinks, household and personal care,
    and anything from a grocery store) show on the Groceries page with advice per item on your shopping list (see
    HEALTH.md); the Deals page lists everything else. One price book holds both: nothing is stored twice.
  - **Wishlist.** Things you want that aren't groceries (a vacuum, headphones), with the price you'd pay if you
    like. Buddy checks the prices it has seen in 90 days (deal feeds, the deals inbox, what you told it) and says
    **Buy now** (at or under your price, or the lowest in 90 days), **Wait** (a usual sale is coming, with when and
    why) or **Watching**. Worked out by code; Buddy never buys.
  - **Groups.** Products can be listed **by category, by brand or by product**; flights **by route or by
    airline**; hotels **by place or by chain**. Tap a group for its deals, and sort them newest first, biggest
    saving first or lowest price first. Buddy files each deal by the words in its headline, so a group can hold
    a deal that does not belong there; a fare from a deal service is filed under the airline its headline names,
    or under none.
  - **Crazy deals.** Each of the three has a "Crazy deals" view. A deal is in it for one of three reasons, shown
    on the deal: half price or better against the regular price the seller states; 30% or more under the usual
    price Buddy has seen for the same product, the same route in the same cabin or the same hotel (once it has
    been seen on three days with five prices); or its source calls it a price mistake ("error fare").
  - **A "regular" price is checked.** Once Buddy has its own history of a thing (three days, five prices), a
    regular price the seller states is compared with it. When Buddy has usually seen the thing at 25% or more
    under that "regular" price, the deal says so ("Regular $499, but Buddy has usually seen it at $232") and is
    not called a crazy deal on the seller's word. Buddy's history comes mostly from deal posts and price checks,
    so "usually seen at" means what it has sold for when Buddy looked, not a list price. With no history of the
    thing, the stated regular price is all there is, and it is shown as stated.
  - **Sources.** The Sources tab lists every feed with what it said the last morning, and lets you remove one or
    add one. A new feed is read once before it is added, and one that does not answer with a feed is not added.
    A feed can be a **sale news feed** (which stores' ads are out, when a sale starts): its headlines show as
    Sale news at the top of the Predicted tab, and no price is taken from them ("the best TVs under $500" is not
    a price), so nothing from it reaches the price book.
    **Costco, Sam's Club and stores like them** publish no feed and forbid reading their pages by program, so
    Buddy never reads their sites and never signs in for you. Their prices reach Buddy three ways: their own
    emails to your deals inbox (a price written "$1,299.99 After $300 OFF" keeps its regular price); the deal
    feeds, which carry many of their deals (search "Costco" on the Deals page); and what you saw yourself: say
    "Costco has the Dyson V8 for 249, normally 349, until the 30th" and it goes on the Deals page as a sale at
    Costco and into the price history. A fan site's feed (Frugal Hotspot) is offered as sale news.
    A feed can be a **travel feed**: only its fares and hotel rates priced in dollars are kept, filed as flights
    and hotels. Buddy offers more feeds there (flight-deal sites, the Slickdeals Hot Deals forum, DealNews'
    Black Friday, electronics and computer sections); their addresses were not confirmed when this was
    written, which is what the test on adding is for. For Black Friday and the
    holidays the surest source is still the stores', airlines' and hotel chains' own newsletters, sent to the
    deals inbox.

- **Why deals happen, and an alert when the next one comes:** every deal Buddy reads gets a reason (a holiday
  sale, clearance or end of season, a new model, a flash deal, a coupon, a member sale, the store's weekly sale,
  or just a price drop). The nightly learning finds the rhythms: each product's deal dates and prices (kept for
  good, so "on deal about every 45 days, usually ~$299" survives the yearly deletion), and per store and kind how
  often deals come, on which weekday and how deep, and what usually causes them. Ask "when will the Sony XM6 go
  on sale again?" for the next likely deals (its own rhythm, the coming sales with the discounts really seen, its
  life cycle), each with a date window, expected price and why; "why do TVs go on sale?" for the pattern; "watch
  for it" (or "alert me under $280") and Buddy tells you in the morning when a matching deal or price shows up in
  the feeds, the deals inbox or the daily price checks. Every Monday: "deals to watch for this month".

- **Deal notifications from your phone's apps:** with Notification access on in the Buddy app, price-drop and
  deal notifications from shopping and travel apps (Amazon, Best Buy, Target, Walmart, Costco, eBay, Home Depot,
  Lowe's, Menards, Ace, Harbor Freight, Tractor Supply, Northern Tool, Google Shopping, Slickdeals, Hopper, Google
  Flights, Kayak, airlines, Booking, Expedia, hotel chains...) are read every hour by text rules into the price
  book, like the deals inbox. Order, delivery, payment and account notifications are skipped, and other apps'
  notifications are never read for this. Turn on price-drop and deal notifications in each app (and "track
  price" on the items you care about). Tools and building materials count as home: their sales (Spring Black
  Friday in April, Father's Day tool deals, Memorial Day, Labor Day, Black Friday) are on the calendar, and
  r/ToolDeals is among the feeds. To turn this source off: `BUDDY_DEAL_NOTIFICATIONS=0` (set.sh).

- **Deal playbooks and predictions up front:** the nightly learning also builds a playbook per company, each
  store and each brand: how often it runs deals, on which weekday, how deep, why (weekly sale, coupon, holiday,
  clearance...), its busiest months and what it discounts. Ask "how does Best Buy do deals?" or "when does Sony
  discount?". "What deals do you predict?" (or the Deals page's 🔮 Predicted tab) lists every predicted deal for
  the next 45 days, soonest first: products with a deal rhythm (seen on deal at least twice), companies' next
  deal days (seen on at least three days) and the coming sales, each with its reason and confidence. On the
  page they sit under headings: sales coming up, products (by category), brands, flights and hotels. The
  rhythms are worked out from the deals in the price book itself, so the tab does not wait for the nightly
  learning; a brand whose deals come most days is listed as such and not predicted. Travel Tuesday, Green Monday
  and Super Saturday are shown as dates only: Buddy has no discount numbers of its own for them and gives none.
  At the bottom, **What this list rests on** says how many deals of each kind the price book holds and over how
  many days, how many products, routes and hotel places were on deal on two or more days, whether the nightly
  learning has run, and the error when the price book could not be read. A short list is short for one of those
  reasons.

- **The catalog (followed without asking):** every product seen on deal on two or more days in the last 60 joins
  a catalog (up to 150, `BUDDY_CATALOG_SIZE`); about 40 of them a day (`BUDDY_CATALOG_DAILY`, roughly $1.20 a month
  of Google Shopping checks) get a price check in rotation, so each has a steady price history between deals.
  Flight routes that keep appearing in fare emails and notifications (up to 10) are followed daily for this month
  and the next two through Travelpayouts (free; needs `BUDDY_TRAVELPAYOUTS_TOKEN`); you may get "cheap fare"
  messages for them: say "stop watching JFK-LIM" to drop one. Hotels have no free daily source: their patterns
  come from hotel emails, app notifications and your own hotel searches.

- **Hotels: check direct.** Every hotel in a search gets a direct-or-booking-site call: Google Hotels lists each
  seller's nightly price, often including the hotel's own site, so Buddy compares that with the cheapest booking
  site. Direct at the same price, cheaper, or within 5% ("prefer direct within 8%" changes it) means book direct
  (points and nights, better change terms, the chain's best-rate guarantee); a bigger gap means the booking site,
  after checking the member rate through the link Buddy gives to the hotel's own site. Tell Buddy what you saw
  ("Marriott direct was $189") and it keeps it; "is direct usually cheaper?" gives your own record per chain.
  Buddy never opens hotel sites or books.

- **Seasonal prices from government data.** Once a month Buddy fetches about ten years of the US government's
  monthly price index (from FRED, and straight from the Bureau of Labor Statistics for the ones FRED lacks) for 14 categories: televisions, audio equipment, computers,
  major appliances, furniture and bedding, tools and outdoor equipment, household furnishings, clothing, footwear,
  toys, sporting goods, airline fares, hotels and car rental. For each it works out which months usually run
  cheapest and dearest against the year's trend, so inflation doesn't count as a season. Buy-or-wait advice and
  deal forecasts use it ("TVs usually run about 3% lower in December than now"). Ask "when are TVs cheapest?" or
  "refresh the seasonal prices". It is a national average for a whole category, so it shows the season, not one
  product's or one route's price; Buddy's own price book covers the item. No key needed (the FRED key is used
  when set); no AI cost.

- **What people are saying (Reddit).** Each night Buddy reads the communities you follow for deals, travel,
  reviews and investing (25 to start; "follow r/Bogleheads", "stop following r/wallstreetbets", "turn travel
  communities off"). Each post is tagged in code with its ticker or product, its category and a rough tone; deal
  posts with a price also go into the price book. A free AI model then reads the investing and review titles for
  a better tone and a theme: public titles only, never your watch list, holdings or purchases, and never Claude's
  paid API. Buddy counts mentions per day, so it can say "NVDA got 8 times its usual attention today, tone
  positive". Ask "what's trending in stocks?" or "what are people saying about the Sony XM5?". It is opinion,
  often late or wrong: a signal of attention, never a reason to buy or sell by itself. With your own Reddit app
  set up it uses Reddit's official API; without one it reads the public feeds, which Reddit may block and which
  you can turn off with `BUDDY_REDDIT_FEEDS=0`. "Test Reddit" says which route works.
- **A year of history.** Raw prices, deals and posts are kept 365 days (`BUDDY_KEEP_RAW_DAYS`); the learned
  patterns and the daily counts are kept for good.

- **Buy and sell signals, by category.** One switch per category, on the Deals page's Signals tab or by voice
  ("turn off options signals", "turn on all investing signals"): electronics, home, tools, clothing, games,
  flights, hotels (the deal alerts Buddy already sends), and ETFs, stocks, commodities, options. All are on to
  start. Investing signals are made each weekday morning, in code, when a symbol got unusual attention on Reddit
  the night before (three or more posts and three times its own usual) AND the rest agrees: the tone, the price
  against its 50-day average, and, with a Finnhub key, insiders buying or selling and analysts' ratings. The
  result is buy, sell or avoid, or "caution: crowded" when a crowd piles into something already stretched.
  Attention alone never makes a signal. Each one is written down with that day's price and scored a week later
  (right if it moved 2% or more the signal's way). Until a category has 20 scored signals every alert says
  UNPROVEN with the count so far. At most three a morning. Ask "show my signals" or "how have your stock signals
  done?". Signals, not advice: you decide and trade yourself.
- **Finnhub** (your free key: `sudo bash /opt/buddy/deploy/set.sh BUDDY_FINNHUB_KEY`): market headlines counted
  next to Reddit each night, and earnings dates, insider buying and selling and analyst ratings for each signal.
  Only ticker symbols go to it.

- **Live triggers (stocks and funds).** In US market hours Buddy checks the price of up to 20 followed symbols
  once a minute: your watch list, this week's signals and the trade ideas being watched, in categories that are
  on. It messages when one breaks its 20-day high or low, is up or down 3% on the day (then 6%; funds at 1.5%
  and 3%), or moves 1.5% in five minutes; each is said once a day per symbol, eight alerts a day at most, and
  every trigger is kept for a year for the pattern learner. Prices come from Finnhub (or Alpaca); the free feeds
  cover part of the market, so they can lag slightly. Option prices on free data are 15 minutes late, so the
  trigger is on the stock and the message says to check the live chain. Code only, no AI cost. Ask "are live
  triggers on?"; turn off with `BUDDY_LIVE_SIGNALS=0`. Triggers, not advice.

- **Investor checklists.** "Run the investor checks on MSFT": from the company's own SEC filings (up to ten
  years of 10-K figures) and today's price, Buddy runs five checklists in code. Graham: the defensive investor's
  tests (price under 15 times three-year earnings, price-to-book, twice the current assets, debt under working
  capital, profits every year, a dividend, growth). Quality, in the Buffett and Munger tradition: return on
  equity over 15%, steady margins, free cash flow every year, debt a few years of profit could repay. Lynch:
  the P/E against the growth rate. Greenblatt: earnings yield and return on capital. Marks: how much optimism
  is already in the price. Each test shows pass, fail or "not reported" (banks don't report some figures) with
  the number. They are in the spirit of each investor's published method, not what that person would say today.
  The buy and sell signals use them: a buy on a company the checklists call expensive, or with no profits,
  becomes a caution, and a strong, cheap business being sold off is not called a sell. Funds have no filings to
  check. Needs `BUDDY_SEC_CONTACT`; no AI cost.

- **Fund holdings (13F).** Weekly, Buddy reads the SEC for new quarterly filings from the funds it follows
  (Berkshire Hathaway, Bridgewater, Pershing Square, Scion, Renaissance, Appaloosa, Greenlight; "follow Oakmark
  872323" adds one by its SEC number). "What does Berkshire own?" gives the largest holdings, each one's share
  of the fund, and what was new, sold out, added to or trimmed since the quarter before; "who holds Coca-Cola?"
  searches them by company name. A 13F is long US positions at a quarter's end, filed up to 45 days later:
  every answer carries both dates and is never "what they own now". "Fund status" shows the name the SEC
  returned for each number, so a wrong number is visible.
- **The investment committee and journal.** Bring an idea ("should I buy MSFT?") and Buddy first gathers what
  it has (the checklists, the price trend, Reddit, Finnhub's facts, which funds reported holding it, your
  journal) and argues the strongest case for, the strongest case against, a neutral reading, and what would
  prove each wrong; it is told not to agree with you to be agreeable. "Write my thesis on MSFT" saves why, what
  you expect and what would prove you wrong (required), with that day's price and checklist read. "Review my
  MSFT thesis" sets it against today. Entries are only ever added, never changed or deleted, so old reasoning
  can be judged honestly. The journal is yours: it stays in Buddy's encrypted store and only Claude reads it.
- **The investor library, used in decisions.** About twenty principles from the classic investors and books
  (Graham, Buffett, Munger, Fisher, Lynch, Klarman, Marks, Greenblatt, Dalio, Soros, Taleb, Malkiel, Lefèvre,
  Thorp, Schwager), each tagged in code with the situation it speaks to (expensive, cheap, no profits, a crowd,
  stretched, falling, heavy debt, an unproven record). Each signal carries the one that fits ("a question from
  Howard Marks: what does the price already assume?"), and the committee puts the five that fit to the company.
  They are ideas summarised in Buddy's words, never quotations, and have not yet been checked line by line
  against the originals; historical case studies are not included until they can be sourced.
- **A paper portfolio.** "Paper buy 10 MSFT": pretend money ($100,000), real prices. It shows each position's
  gain, the cash, the total return, and the same money in the S&P 500 fund since your first trade, which is the
  honest comparison. No costs or taxes are taken off. Nothing is a real order.

- **Alerts that learn what matters.** Every message Buddy sends on its own has a kind (live triggers, buy and
  sell signals, fund filings, deals you watch for, daily deal picks, reminders...) and a level: **alert** (pops
  up and is spoken), **notify** (a silent notification), **quiet** (in the chat only) or **muted** (kept on the
  Alerts page only). Tap 👍 or 👎 under any of them. After three ratings on a kind, mostly thumbs-down makes
  that kind one level quieter (two when nearly all are down), mostly thumbs-up one level louder; one tap never
  silences anything, and thumbs older than 90 days stop counting. Reminders, approvals, rides, urgent email,
  bills, security and calls never go below a silent notification. Live triggers and watched deals start as
  alerts, signals and daily picks as silent notifications, fund filings as quiet. The **Alerts** page (☰ menu)
  groups everything by category (Investing, Deals, Travel, Email, Reminders...), with copy and thumbs on each
  and, under "What matters", a level per kind you can set yourself ("make fund filings quiet" works by voice
  too). Long messages are now a short spoken line plus a formatted version on screen, and every message has a
  Copy button. A fund's old filing (over 60 days) is read for the record but not announced.

- **Buddy's practice book (it paper-trades its own signals).** Every buy signal automatically opens a pretend
  position at that day's close, sized by the money rules below, with a stop, a target twice as far away, and a
  28-day limit; a later sell signal closes it. Sell and caution signals are scored as "avoids": right if the price then falls 7%,
  wrong if it rises 7%. Each close keeps the result, the S&P 500 fund's move over the same days, and the reasons
  the signal was made on. From those, Buddy re-weighs each reason (tone, trend, insiders, analysts): once a
  reason has 15 closed trades behind it, its weight in the signal score moves between 0.5 and 1.5, so a reason
  that keeps being right counts for more and one that keeps being wrong counts for less. The Signals tab shows
  the practice book and the weights; "how is your practice book doing?" and "show the scorecard" (investing
  signals, paper trades, and the shopping and travel buy-or-wait calls together) work by voice. This is
  separate from your own paper portfolio. Stops and targets are judged on daily highs and lows and no costs are
  taken off, so real results would be worse; a few dozen trades prove little, and it says so.

- **Shopping and travel calls that learn.** Every buy-or-wait call now keeps the reasons it was made on (a
  sale ahead, a new model due, the product's life cycle, at its lowest, was lower before, under or above its
  usual price, the season). So that each call gets an outcome, the products with an open call get a daily price
  check (up to 15 a day, about $0.001 each) and flight routes are followed free through Travelpayouts. When a
  call is judged, each reason is re-weighed: a reason that pushed towards waiting was right if the price then
  fell 8% or more, one that pushed towards buying was right if it didn't. With 15 judged calls behind it, a
  reason's weight moves between 0.5 and 1.5 and the next call uses it. **Flights and hotels** have their own
  call now: "should I book EWR to LIM for $620 on September 10?" gives book now or wait, the chance of a lower
  price, a date to re-check by, and the reasons (how far ahead the trip is, what Buddy has learned for the
  route, today's price against the usual and the lowest seen). It is saved, judged against later prices for the
  same trip date, and learned from in the same way. For hotels it also says what usually beats waiting: a
  free-cancellation rate booked now and re-checked. "Show the scorecard" lists what each reason has earned in
  shopping, flights, hotels and investing. It takes months of calls before the weights mean much.

- **Money management in the practice book.** The book starts at $100,000 of pretend money. The stop is set
  from how much the stock usually moves in a day: twice its average daily range below the entry, never under 4%
  or over 12% (7% when the range isn't known). Each trade risks 1% of the book, so the position is sized to
  lose that much if stopped out: a jumpy stock with a wide stop gets a smaller position. No position is over
  20% of the book or more than the cash left, and all open positions together may not risk more than 6% of the
  book; a signal that would break that is written down as skipped. The Signals tab shows the book's value, its
  worst fall from a peak, what is at risk now, and the average result per trade in units of the amount risked.
- **The subscription cancel service.** Once a month Buddy lists every subscription it found in your card and
  bank charges with the monthly and yearly cost and what changed (new, price went up, charged on two cards,
  marked to cancel but still charging, and **two that do the same job**: "same kind as Hulu (video streaming)",
  for streaming, music, cloud storage, AI assistants, VPNs, password managers, news, food delivery memberships,
  fitness apps, meditation and audiobooks); "what am I paying for?" shows it any time. Buddy can't see whether you
  use a service, so you choose. "Cancel Hulu" then cancels it after your yes, asked for each one on its own,
  by the route that service takes: an email sent from your own address (you see the exact words first), a
  phone call by Buddy's call agent (it says it is your assistant, turns down offers to stay unless you set one
  you'd take, asks for a confirmation number and the end date, shares only your name, callback number and the
  account's email, and never a card number or password), or, for services that cancel only inside your
  signed-in account (Netflix, Hulu, Spotify, Disney+, YouTube, Google Play and the like), **the phone does it**
  (`canceltap.py`, the form helper): after the same one yes ("Cancel Hulu ($17.99 monthly)? It renews 12 Dec...
  I'll open its cancel page on your phone and tap through it myself"), the cancel page opens in the browser
  (Google Play's in the Play Store app) and the phone taps through it: Cancel, past every offer to stay (always
  turned down), a survey ("Prefer not to say", Continue), to Finish. Buddy's own code reads each screen and
  picks the button; no AI model chooses what to tap. It only taps buttons that read like cancelling, declining
  or continuing, never Pay, Buy, Upgrade, Accept or Claim an offer, Keep, Pause, Switch plan, Delete, Remove or
  Sign in (checked on the server and again on the phone, which also checks the service's name is on the screen),
  and it stops and hands the phone to you at a sign-in, a password box, a code, a CAPTCHA, a screen it doesn't
  recognise, or after 12 taps: "Not cancelled yet: Hulu asked you to sign in... the cancel page is open". It
  needs the form helper on (Settings → Fill forms in the browser); without it Buddy walks you through as
  before. Buddy never signs in to your accounts. Many services' terms forbid automated use of their sites:
  this taps only in your own signed-in account, on your own phone, after you said yes.
  Afterwards it saves the confirmation email as proof, keeps the end of the paid period when the page or email
  says it ("cancelled, active until 12 Dec"), tells you when the next charge fails to come, and if a charge
  does come after the cancellation it says so and offers the dispute letter. The Money page's **Cancelling**
  card shows each one (asked, cancelled and active until, stopped, charged after cancelling) and the money:
  **saved so far** counts only charges that were due after a cancellation and didn't come; **waiting to be
  proven** is a year of the ones not yet past their next charge. Honest limits: many services only cancel for the account holder, so a call
  can end with "you need to call them yourself" (you get the number and hours); the email route needs your
  email account set up for sending, and many cloud servers (DigitalOcean included) block the mail-sending
  ports: then Buddy saves the email in your Drafts folder for you to tap Send, and says so; phone calls need the Calls setup (CALLS.md).
- **Where things are.** Buy and sell signals for stocks and funds, their switches and Buddy's record are on
  the Investments page under **Signals** (they used to sit on the Deals page). The Deals page keeps deal
  **Alert settings** (a switch per shopping and travel category). Its **Predicted** tab now includes flights
  and hotels: your open book-or-wait calls, routes and places whose deals keep coming back in your deal emails
  and feeds, the cheapest booking window Buddy has seen for a route, and the cheapest month for a place.
- **The Practice tab (Investments page).** Shows the practice book as it happens: the book's value now, each
  open paper position with its price now and the reasons it was bought, each closed trade with what it was
  bought and sold at, why it was sold, its result and what the S&P 500 did over the same days, the signals the
  risk rules skipped, a day-by-day log, and what the trades have taught (each reason's weight, the trained
  model's state). Below it: the day, week and month moves of stock indexes, sectors, commodity funds, bond
  funds and bitcoin, ether and solana, and how closely bitcoin and ether have moved with stocks, tech stocks,
  gold, oil and long bonds over 30 and 90 trading days, including whether one side's move tended to show up in
  the other the next day. That is correlation: what moved together, not what caused what. Paper trades are US
  stocks and funds only; crypto is in the market view, not in the trades.
- **Who holds the futures (Trading tab).** Each week the CFTC (the US futures regulator) publishes how many
  contracts large speculators (funds), hedgers (producers, users, dealers) and small traders held on the Tuesday
  before. Buddy reads it for 17 markets: the S&P 500, Nasdaq 100 and VIX futures, 2-year and 10-year Treasury
  notes and Treasury bonds, the euro and the yen, gold, silver, copper, crude oil, natural gas, bitcoin (CME),
  corn, soybeans and wheat. For each: the speculators' net position (long minus short), its share of all open
  contracts, the week's change, and a bar showing how it ranks against the last three years. Near a 3-year
  high or low (90 or more, 10 or less) is crowded; crowded positions have sometimes come before turns, not
  reliably. For stock index, Treasury and currency futures the hedgers include banks and asset managers, so the
  split says less there. You can ask in chat ("what are funds doing in gold?"). Only market codes and a date are
  sent; the report is public domain, credited to the CFTC. Read on Friday evenings, or press Read now.
- **Short selling in your watchlist (Watchlist tab).** From FINRA (the brokers' regulator), for the US stocks on
  your watchlist: each trading day, the share of off-exchange volume that was short sales, against the stock's
  own average over the 20 trading days before (about half is usually short, because market makers sell short to
  fill orders, so only a change against the stock's own level says something); and twice a month, short
  interest (shares held short, the change, days to cover). The daily file is downloaded whole with only the date
  in the request, and only your watchlist's rows are kept; short interest is asked for with your watchlist's
  ticker symbols. **FINRA's data is for personal, non-commercial use** under its terms, so Buddy shows it on this
  page by code and does not give it to an AI model or use it in its learning or paper trading. It can be
  switched off on the Security page. Read each evening, or press Read now.
- **Hotel calls are followed too.** An open hotel call has its rate looked up again every three days (Google
  Hotels through SerpApi, three searches a day at most): the named hotel's rate when the call names one, else
  the area's cheapest. So hotel calls get an outcome and can teach, like flight and shopping calls.

- **Trained models, when there is enough data.** Once a week Buddy counts its judged calls in four domains:
  investing (the practice book's closed paper trades), shopping, flights and hotels. When a domain reaches 200
  judged calls with at least 30 of each outcome, it trains a small model (a logistic regression on the reasons
  and figures kept with every call) in the sandbox, offline. The model learns from the oldest 70% and is tested
  on the newest 30%, which it never saw. It is used only if, on those unseen calls, its odds beat always saying
  the average AND the calls it liked were right at least 5 points more often than calls overall. You get a
  message after every training with what was tested and whether it passed. A passed investing model adds its
  odds to each signal and turns a buy it gives under 45% into a caution; a passed shopping or travel model is
  averaged with the rule-based chance. It retrains after 50 more judged calls, and a model that stops passing
  is retired, with the simple learned weights back in charge. Paper trades now also keep the figures behind
  each signal (RSI, tone, attention, daily range, insiders) so the model has them to learn from. The Signals
  tab shows how many judged calls each domain has against the 200 needed. Ask "how are the models doing?".
  Needs the sandbox (`sudo bash /opt/buddy/deploy/sandbox.sh`).

- **The morning investing lesson (about ten minutes).** Every morning at 8 (say "investing lesson at 7" to
  move it), in five parts: today's markets and the likely reason; one idea explained simply; what Buddy's signal
  engine and practice book did yesterday and how, walked through with the arithmetic (how the stop was set, how
  the position was sized, what the result means, what the results have taught it); a principle from the
  investor library with its question; and two check questions with answers. It arrives as a short spoken line
  with the full lesson on screen: tap **Listen** under it to hear it, and it is kept in Reports. It is written
  from Buddy's own numbers only, by a free model when one is set up, else Claude's quick model; with neither
  (or the budget paused) the lesson is assembled from the numbers, shorter but complete. It replaces the short
  Market school message while it is on. Education, never advice.

- **Deals and card offers from all your email.** Each night Buddy also looks through your regular email
  accounts for marketing email, and only that: it reads just the headers of each new message and opens one only
  if it is bulk mail (it has an unsubscribe header), so a personal email's body is never downloaded for this.
  From the bulk mail it takes the same deals into the price book. From your card issuers' emails (American
  Express, Chase, Citi, Capital One, Discover and others) it takes the card offers: "spend $250 or more, get
  $50 back at Best Buy, until December 31". When a deal you're watching turns up at a store where you have an
  offer, the alert says so, and "what card offers do I have at Home Depot?" lists them. Offers usually have to
  be added to the card in the issuer's app before you pay. Your regular accounts are only ever read: nothing is
  marked read, moved or deleted there. It is all code on your server; no AI reads these emails. Card offers are
  about your own cards, so they are kept in Buddy's encrypted database, not the price book. Turn it off with
  `BUDDY_DEALS_FROM_ALL_EMAIL=0`.

  The offers are listed on the Money page under **Offers on your cards**, soonest ending first. A store shown only
  as a logo is read from the picture's label. Offers worded "earn $10 back on a purchase of $50" and "+3 points
  per eligible dollar" are understood too. After an update that reads offers better, Buddy reads your card
  issuers' emails of the last 30 days once more (headers first, and only an issuer's bulk mail is opened).

- **Payments with people.** Venmo, PayPal and Cash App emails, and Zelle emails from your bank, are read in code
  (no AI) from the email Buddy already fetched: "You paid Peiji Shi $38.00" with Venmo's note ("Lokal"), "Neha paid
  you $20.00", "You sent $500.00 to NEHA S". They are listed on the Money page under **Payments with people**, last
  90 days, with what you paid and received. They are not added to what you spent: a payment made from a bank or
  card is already counted there, and adding it again would count it twice. It keeps working while background AI
  work is paused, and it can be switched off per sender on the Email page. Kept two years.

All of it stays on your server; only Claude sees it. Buddy still never buys or pays.
