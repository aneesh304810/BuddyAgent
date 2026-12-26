# Money

Bank and card feeds (read-only), bills, the money advisor and review, card choices and benefits, cancelling subscriptions; never moves money.

## Architecture

```mermaid
flowchart LR
    you(["You: voice, chat, the app"])
    subgraph Tools["What Buddy can do"]
        t_spending["spending"]
        t_add_expense["add_expense"]
        t_bills["bills"]
        t_spending_limit["spending_limit"]
        t_account_balances["account_balances"]
        t_bank_link["bank_link"]
        t_finance["finance"]
        t_refunds["refunds"]
        t_accounts_in_out["accounts_in_out"]
        t_money_advisor["money_advisor"]
    end
    subgraph Modules["Modules"]
        money_py["money.py<br/>what the user spends, the bills coming up, and spending limits"]
        bankfeed_py["bankfeed.py<br/>transactions and balances straight from the user's banks and cards,…"]
        plaid_py["plaid.py<br/>banks and cards through Plaid, read-only (Transactions + Liabilities)"]
        finance_py["finance.py<br/>every subscription on every card, and a calendar of the cards…"]
        refunds_py["refunds.py<br/>every refund and statement credit on the owner's cards, refunds…"]
        ledger_py["ledger.py<br/>Money in and money out for each card and bank account, from what the…"]
        advisor_py["advisor.py<br/>the money advisor"]
        debt_py["debt.py<br/>a core part of Buddy Finance, beside card benefits, spending and goals"]
        payoff_py["payoff.py<br/>when a card charges the owner interest, one plan worked out by code…"]
        cfpb_py["cfpb.py<br/>The CFPB's Terms of Credit Card Plans (TCCP) survey: found,…"]
        cardapi_py["cardapi.py<br/>the owner's own key to a catalog of US credit cards (published rates,…"]
        cardbook_py["cardbook.py<br/>Buddy's own catalog of US credit cards, collected from public sources…"]
        cardbest_py["cardbest.py<br/>short lists from Buddy's own card catalog, each ranked by code on one…"]
        cardintel_py["cardintel.py<br/>one read-only service for everything Buddy knows about the owner's…"]
        credit_py["credit.py<br/>the score over time, and an alert for anything new on the report"]
        rewards_py["rewards.py<br/>welcome bonuses, and the points and miles the owner holds"]
        awards_py["awards.py<br/>seats bookable with miles, beside the cash fare, so the owner sees…"]
        cardapp_py["cardapp.py<br/>What the owner's own card app shows, saved from screens they share:…"]
        card_optimizer_py["card_optimizer.py<br/>the user's card benefits organized like a benefits tracker, and which…"]
        finops_py["finops.py<br/>what running Buddy costs, all in, this month"]
        benefits_py["benefits.py<br/>credits and perks that quietly expire, tracked so none is wasted"]
        cancelling_py["cancelling.py<br/>Cancelling subscriptions, made easy"]
        subcancel_py["subcancel.py<br/>Buddy finds what you pay for, you say which to cancel, and Buddy does…"]
        canceltap_py["canceltap.py<br/>Cancel inside the owner's signed-in account, on their phone, after…"]
        merchants_py["merchants.py<br/>Clean merchant names before they reach Money, the dashboard and the…"]
        review_py["review.py<br/>a detailed report of where the money went, what changed, and how to…"]
    end
    you --> t_spending
    t_spending --> money_py
    you --> t_add_expense
    t_add_expense --> money_py
    you --> t_bills
    t_bills --> money_py
    you --> t_spending_limit
    t_spending_limit --> money_py
    you --> t_account_balances
    t_account_balances --> bankfeed_py
    you --> t_bank_link
    t_bank_link --> plaid_py
    you --> t_finance
    t_finance --> finance_py
    you --> t_refunds
    t_refunds --> refunds_py
    you --> t_accounts_in_out
    t_accounts_in_out --> ledger_py
    you --> t_money_advisor
    t_money_advisor --> advisor_py
    money_py --> merchants_py
    money_py --> refunds_py
    bankfeed_py --> money_py
    plaid_py --> bankfeed_py
    plaid_py --> debt_py
    plaid_py --> finance_py
    plaid_py --> money_py
    finance_py --> cancelling_py
    finance_py --> debt_py
    finance_py --> money_py
    finance_py --> plaid_py
    refunds_py --> money_py
    ledger_py --> money_py
    advisor_py --> benefits_py
    advisor_py --> finance_py
    advisor_py --> review_py
    debt_py --> cardapi_py
    debt_py --> cfpb_py
    debt_py --> finance_py
    debt_py --> payoff_py
    debt_py --> review_py
    payoff_py --> benefits_py
    payoff_py --> cardapi_py
    payoff_py --> cardbest_py
    payoff_py --> cardbook_py
    payoff_py --> debt_py
    payoff_py --> finance_py
    cardapi_py --> advisor_py
    cardapi_py --> benefits_py
    cardapi_py --> card_optimizer_py
    cardapi_py --> cardbook_py
    cardapi_py --> debt_py
    cardapi_py --> finance_py
    cardbook_py --> benefits_py
    cardbook_py --> card_optimizer_py
    cardbook_py --> cardapi_py
    cardbook_py --> cardbest_py
    cardbook_py --> cfpb_py
    cardbook_py --> debt_py
    cardbook_py --> payoff_py
    cardbook_py --> rewards_py
    cardbest_py --> benefits_py
    cardbest_py --> card_optimizer_py
    cardbest_py --> cardapi_py
    cardbest_py --> cardbook_py
    cardbest_py --> debt_py
    cardbest_py --> payoff_py
    cardbest_py --> rewards_py
    cardintel_py --> awards_py
    cardintel_py --> benefits_py
    cardintel_py --> card_optimizer_py
    cardintel_py --> cardapi_py
    cardintel_py --> cardapp_py
    cardintel_py --> cardbest_py
    cardintel_py --> cardbook_py
    cardintel_py --> debt_py
    cardintel_py --> payoff_py
    cardintel_py --> rewards_py
    credit_py --> benefits_py
    credit_py --> finance_py
    rewards_py --> awards_py
    rewards_py --> benefits_py
    rewards_py --> card_optimizer_py
    rewards_py --> cardapi_py
    awards_py --> rewards_py
    cardapp_py --> benefits_py
    card_optimizer_py --> benefits_py
    benefits_py --> cardapi_py
    benefits_py --> cardapp_py
    benefits_py --> cardbook_py
    benefits_py --> finance_py
    cancelling_py --> finance_py
    subcancel_py --> cancelling_py
    subcancel_py --> canceltap_py
    subcancel_py --> finance_py
    canceltap_py --> cancelling_py
    review_py --> advisor_py
    review_py --> benefits_py
    review_py --> credit_py
    review_py --> finance_py
    review_py --> plaid_py
    db[("Your database<br/>aw_cache, bank_accounts, bills, cardapi_cards, cardapi_matches, cb_cards, fin_benefit_uses, fin_benefits and more")]
    money_py --> db
    bankfeed_py --> db
    plaid_py --> db
    finance_py --> db
    refunds_py --> db
    advisor_py --> db
    debt_py --> db
    cardapi_py --> db
    cardbook_py --> db
    credit_py --> db
    rewards_py --> db
    awards_py --> db
    cardapp_py --> db
    benefits_py --> db
    cancelling_py --> db
    subcancel_py --> db
    merchants_py --> db
    review_py --> db
    s_cardapi["CardAPI (outside card catalog; off unless BUDDY_CARDAPI=on)<br/>(public data only)"]
    cardapi_py --> s_cardapi
    s_cfpb["CFPB card-terms survey (public credit card offers)<br/>(public data only)"]
    debt_py --> s_cfpb
    cardbook_py --> s_cfpb
    o_0["Buddy Connect"]
    money_py -. uses .-> o_0
    o_1["Claude"]
    money_py -. uses .-> o_1
    o_2["Email, messages and apps"]
    money_py -. uses .-> o_2
    o_3["Free AI models"]
    money_py -. uses .-> o_3
    o_4["Home and health"]
    money_py -. uses .-> o_4
    o_5["Learning"]
    money_py -. uses .-> o_5
```

The diagram reads left to right: what you ask, the tools Buddy uses, the modules that do the work, and what they keep or call. Dashed arrows are other features this one relies on.

## What Buddy can do here

| Tool | What it is for | Actions | Module |
|---|---|---|---|
| `spending` | What the user spent, from bank and card emails plus expenses added by voice: totals per currency and category, top merchants | today, this_week, this_month, last_month | money.py |
| `add_expense` | Record something the user paid for (cash, or anything the bank emails won't show) | - | money.py |
| `bills` | Bills coming up (from statement emails, or added here), oldest due first | - | money.py |
| `spending_limit` | Monthly spending limits per category (or 'total'): list them with what's spent and left, or set one (amount 0 removes it) | - | money.py |
| `account_balances` | Balances of the user's bank accounts and credit cards from the bank feed (SimpleFIN), with when each was updated, plus the feed's status | - | bankfeed.py |
| `bank_link` | accounts: every connected account grouped (cash, cards owed, mortgages and loans with rate and next payment, brokerage value) with net worth; use for 'show all  | link, status, sync, unlink, accounts | plaid.py |
| `finance` | The user's subscriptions and credit cards, worked out on the server from their transactions (emails, bank feed, uploaded statements) | subscriptions, decide, cancel_help, cancel_email, dispute_help, trials, keep_trial, cards, card, import_statement, report, refresh, forget, weekly, credit_use, loans | finance.py |
| `refunds` | Money back on the user's cards | list, expect, owed, received, cancel | refunds.py |
| `accounts_in_out` | Money in and money out for each linked card and bank account (this_month or last_month): on a card, charged, refunds and credits, payments received; on a bank a | - | ledger.py |
| `money_advisor` | Advice from the user's own numbers (worked out on the server; you word it, briefly, and never move money) | advice, best_card, rewards, set_reward, confirm_rewards, payoff, payday, income, autopay, goal_add, goal_update, goal_remove, goals, monthly, review, label_transfer | advisor.py |
| `debt` | Buddy's Debt & Interest engine: all the arithmetic is Buddy's tested code, never yours; say its numbers as they are, with their assumptions | overview, plan, set_budget, set_apr, add_loan, remove_loan, offers, add_offer, transfer, loan, purchase, negotiate, record_negotiation, record_transfer, savings, opportunities, decide, payoff_plan, carries | debt.py |
| `card_catalog` | The owner's CardAPI catalog of US credit cards (published rates, fees, intro offers, earn rates, credits, point values), kept on Buddy's server and matched ther | status, matches, confirm, reject, card, best_new, refresh | cardapi.py |
| `card_catalog` | Buddy's own catalog of US credit cards, collected on the owner's server from public sources: the CFPB's survey of card plans (the list: issuer, product, annual  | status, search, card, add, read, best_new, refresh, import, best_for, lists | cardbook.py |
| `card_intelligence` | Read-only: everything Buddy knows about the owner's credit cards, in one place, each answer with its date and what is an estimate | - | cardintel.py |
| `credit` | The user's credit score and credit report changes | overview, read_screen, full_report, add_score, add_event, it_was_me, not_me, forget | credit.py |
| `rewards` | The owner's credit card welcome bonuses, the points and miles they hold, and award flights | overview, advice, bonus_add, bonus_spent, bonus_done, bonus_drop, bonus_track, bonus_skip, balance, forget, value, awards | rewards.py |
| `cost_report` | What running Buddy costs this month, all in, service by service: Claude, the server (DigitalOcean), Zapier, Plaid (banks connected and calls), speech to text an | - | finops.py |
| `card_benefits` | The user's credit card credits and perks that expire (store, travel, dining, streaming credits...) and their wish list | add, list, used, remove, wish_add, wishes, wish_remove, plan, lookup, lookup_all, setup, add_from_catalog, deals, cards, name_card, import | benefits.py |
| `cancel_subscription` | The subscription cancel service | review, start, status, check | subcancel.py |
| `merchants` | Clean shop names in Money and the dashboard: banks spell one place many ways ("SQ *SON CUBANO", "SON CUBANO RESTAURANT ON THE HUDSON"), and Buddy groups them | list, merge, rename | merchants.py |

## Technical design, module by module

### money.py

```text
Money agent: what the user spends, the bills coming up, and spending limits.

Charges, bills, payments and refunds are read from bank and card emails by the
email manager (the same cheap sorting call, no extra cost) and can be added by
voice. With a bank feed (bankfeed.py, SimpleFIN), transactions and balances come
straight from the banks instead, and emails are used only for bills. Bills due within BILL_WARN_DAYS get a reminder once a day until paid;
a payment email for the same biller marks the bill paid. Monthly limits per
category warn at 80% and again at 100%. Amounts stay in their own currency
(US dollars, soles, reais, rupees...); nothing is converted or guessed.
```

- Tables: `bills`, `spending_limits`, `transactions`
- Settings: `BUDDY_CARD_ALERT_AMOUNT`
- Uses: cards.py, customize.py, memory.py, merchants.py, refunds.py, tools.py

### bankfeed.py

```text
Bank feed: transactions and balances straight from the user's banks and cards,
read-only, through SimpleFIN Bridge (bridge.simplefin.org, about $15 a year).

SimpleFIN connects to thousands of US banks and card issuers (through MX); Buddy
never sees bank passwords. The user links their banks on the Bridge site, gets a
one-time setup token, and deploy/bank.sh swaps it for a read-only access URL
(BUDDY_SIMPLEFIN_URL). Buddy fetches every SYNC_HOURS (the Bridge allows 24
requests a day), sorts new merchants into categories with the cheap model (each
merchant once, remembered), and skips card payments and transfers between the
user's own accounts so nothing is counted twice. Once the feed works, the email
manager stops adding charges from emails and keeps only bills.
```

- Tables: `bank_accounts`
- Settings: `BUDDY_SIMPLEFIN_URL`
- Uses: agent.py, config.py, memory.py, money.py, tools.py, usage.py

### plaid.py

```text
Finance, phase D: banks and cards through Plaid, read-only (Transactions + Liabilities).

  linking   Buddy makes a Plaid Link token and a one-time page on this server
            (https://<your server>/plaid/link?state=...). The user opens it on the phone, picks the bank
            and signs in inside Plaid's own window: Buddy never sees bank passwords. Plaid hands back a
            public token, swapped here for an access token kept in the encrypted database.
  once a week (the owner's choice, to keep Plaid calls down): transactions (/transactions/sync, with a
            cursor: only what changed) -> spending, card payments and transfers between the user's own
            accounts left out; balances (/accounts/get) -> bank_accounts; liabilities (/liabilities/get):
            for each credit card the statement date and balance, the due date, the minimum, the purchase
            APR and the limit -> the card calendar and a bill to remind. A bank just linked is fetched
            once straight away; "sync my bank" fetches early only when the owner says so (anyway).
  unlinking /item/remove revokes the token at Plaid, then the bank's accounts, transactions and cards
            are deleted here

Settings (hidden prompts: sudo bash /opt/buddy/deploy/set.sh NAME): BUDDY_PLAID_CLIENT_ID,
BUDDY_PLAID_SECRET, BUDDY_PLAID_ENV (sandbox | production), and for banks that sign in through their
own site (Chase, Capital One...) BUDDY_PLAID_REDIRECT_URI = https://<your server>/plaid/oauth, the
same address added under Allowed redirect URIs in the Plaid dashboard.
```

- Tables: `fin_income`, `fin_loans`, `fin_transfers`, `plaid_accounts`, `plaid_items`
- Settings: `BUDDY_PLAID_CLIENT_ID`, `BUDDY_PLAID_COST_PER_BALANCE_CALL_USD`, `BUDDY_PLAID_ENV`, `BUDDY_PLAID_REDIRECT_URI`, `BUDDY_PLAID_SECRET`
- Uses: bankfeed.py, debt.py, finance.py, gateway.py, memory.py, money.py, tools.py, travel.py

### finance.py

```text
Finance, phase A: every subscription on every card, and a calendar of the cards themselves.

Subscriptions are found in code, on the server, from the transactions Buddy already has (card and
bank emails, the bank feed, uploaded statements): the same merchant charged again and again at a
steady rhythm (weekly, monthly, quarterly, yearly) with a similar amount. No AI reads the
transactions; Claude only ever sees the finished list. For each one: amount, how often, card, next
charge, yearly cost, and flags (new, price went up, on two cards, a free trial that turned paid).
The user marks each keep / cancel / not sure; cancel opens the service's cancel page on the phone
and then watches that no charge comes after. Cancelling for the owner, after their yes for each one, is
subcancel.py (an email from their address, or a phone call by the call agent).

Cards: closing day, due day, statement balance, minimum due, limit and APR, from card statement
emails and from statements uploaded to the library (read once when filed, card numbers masked to
the last four). Each statement becomes a bill, so the existing bill reminders run until a payment
email marks it paid; a heads-up also comes five days before.

Alerts (spoken, written in code, outside quiet hours): a new subscription, a price increase, a
yearly renewal in two weeks, a charge after the user cancelled, a card due in five days.
```

- Tables: `fin_cards`, `fin_subscriptions`
- Settings: `BUDDY_MONEY_WEEKLY`
- Uses: agent.py, cancelling.py, config.py, debt.py, jobs.py, library.py, memory.py, money.py, plaid.py, privacy.py, tools.py, usage.py

### refunds.py

```text
Money back: every refund and statement credit on the owner's cards, refunds they're owed (Buddy watches for them and
says when one posts, or reminds them when it's late), and which cards Buddy can't see refunds for, so it never
guesses about one.

  credits(memory, days, card)   -> refunds and statement credits Buddy has (the bank feed, emails, statements, added
                                   by the owner), newest first, with where each came from
  coverage(memory)              -> which cards' refunds Buddy can see (linked through Plaid) and which it can't
  expect(memory, merchant, ...) -> a refund the owner is owed ("Marriott is refunding $100 to my Amex"); a refund
                                   email from a merchant adds one by itself when a bank feed is on (the card's own
                                   record then confirms it)
  match(memory) / reminders(memory) -> what to tell the owner in the app: one posted, or one is late
  owed(memory), received(memory, id), cancel(memory, id)

Worked out by code from the owner's own data; nothing here is sent anywhere.
```

- Tables: `refunds_owed`
- Uses: memory.py, money.py, tools.py

### ledger.py

```text
Money in and money out for each card and bank account, from what the bank feed (Plaid) and the rest of Buddy keep
in the encrypted database: on a card, what was charged against what came back (refunds, statement credits) and the
payments it received; on a bank account, what left it (debit-card spending, transfers, card bills paid). Deposits and
pay are shown as one total, since the feed's income lines don't say which account they went to. Code only.

  flow(memory, period)  -> {"period", "start", "end", "accounts": [...], "income", "note"}
```

- Uses: memory.py, money.py, tools.py

### advisor.py

```text
Finance, phase C: the money advisor. Every number is worked out here, on the server; Claude only
puts the finished numbers into words. Advice only: Buddy never moves money, pays, or opens accounts.

  best card    each card's reward rates (told by the user, or a preset for well-known cards that the
               user confirms) -> the best card for each kind of spending, and what the last 90 days
               would have earned on the best card instead ("$34 more a quarter on groceries")
  payoff       cards carrying a balance: interest each month, and a plan for a monthly amount, highest
               APR first (avalanche) vs smallest balance first (snowball): months and total interest
  payday       due dates checked against paydays (due at least 3 days after one), autopay for the full
               statement balance on every card
  goals        emergency fund (months of spending), paying off a card, saving for something: progress
               from the bank feed or from what the user says
  monthly      on the 1st, a check-in report: last month's spending vs income, goals, rewards missed,
               interest paid, subscriptions, and the few things to do
```

- Tables: `fin_goals`, `fin_rewards`
- Settings: `BUDDY_MONEY_MONTHLY`
- Uses: benefits.py, finance.py, jobs.py, memory.py, researchlib.py, review.py, taste.py, tools.py

### debt.py

```text
Debt & Interest Intelligence: a core part of Buddy Finance, beside card benefits, spending and goals. Every number
is worked out here, in tested code, from the owner's own records; an AI model never does the arithmetic, and Claude is
the only model that sees any of it (it puts the finished numbers into words). Advice only: Buddy never applies for a
card or a loan, moves a balance, pays, or calls a bank for the owner. It calculates, recommends, asks, and then checks
the bank feed to see what really happened.

What it keeps (fin_debt_* tables, beside the cards in finance.py)
  APRs        every rate on every card: purchase, balance transfer, cash advance, penalty and promotional (with the
              day it ends), each with the balance it applies to and the interest it charged, from the bank feed
              (Plaid Liabilities, weekly), a statement Claude read once, or the owner. A rate never seen is unknown
              (never assumed): Buddy asks for a statement or the rate. Changes are kept (fin_debt_apr_history)
  balances    what each debt owed, a row a week (the bank feed) or when the owner says; interest actually charged,
              by month (the bank feed's figure, else the interest charges in the card's transactions)
  other debt  loans the owner adds (personal, auto, other); mortgages and student loans come from Plaid (fin_loans)
  offers      0% balance transfers and 0% purchases from the CFPB's public card-terms survey (twice a year) and the
              issuers' own pages, and offers the owner received (email, screenshot, said), each with its source and
              date; national averages for card and 24-month personal loan rates from FRED (the Federal Reserve)
  outcomes    APR requests the owner made (asked, got), transfers the owner did, and the interest they avoided:
              verified once the bank feed shows the new rate or balance, else reported; projections are never
              counted as saved
  decisions   every recommendation the owner said yes, not now, or done to (the approval record)

Calculations (all here)
  interest    APR / 365 a day, compounded over an average month ((1 + APR/36500)^(365/12) - 1)
  minimum     the statement's minimum this month, then the usual rule: 1% of the balance plus the month's interest,
              at least $25 (or the whole balance when less)
  payoff      a monthly budget: every minimum first, the rest to the highest rate (avalanche), the smallest balance
              (snowball) or the owner's own order; months, total interest, debt-free month, a schedule
  forecast    minimums only vs the budget: interest in the next 12 months, total interest and debt-free month
  transfer    Old plan cost (interest on the old card) vs transfer plan cost (fee + interest during and after the 0%
              + the new card's annual fees + interest left on the old card), with the same monthly payment;
              net savings = old - transfer. The credit limit is never assumed: it's worked out for several amounts
  loan        a consolidation loan's whole cost (origination fee + interest over its term, amortised) vs the cards
              with the same monthly payment: never judged by the monthly payment alone
  purchase    a 0% purchase: the monthly payment that clears it in time, and deferred interest when it applies
  utilisation per card and overall, now and after a transfer (a new card's limit unknown: the least it could be)
  savings     one ranked list across debt, subscriptions, fees and rewards (review.py), by net yearly impact
```

- Tables: `fin_debt_apr_history`, `fin_debt_aprs`, `fin_debt_avoided`, `fin_debt_balances`, `fin_debt_decisions`, `fin_debt_interest`, `fin_debt_loans`, `fin_debt_negotiations`, `fin_debt_offers`, `fin_debt_transfers`
- Outside services: CFPB card-terms survey (public credit card offers)
- Settings: `BUDDY_DEBT_OFFERS_NOW`
- Uses: cardapi.py, cfpb.py, finance.py, gateway.py, market_school.py, memory.py, payoff.py, researchlib.py, review.py, tools.py

### payoff.py

```text
The payoff plan: when a card charges the owner interest, one plan worked out by code from their own numbers.

Everything here is arithmetic on what Buddy already keeps (balances, rates, transactions, the offers on file, the
card catalog). No model works any of it out, and nothing is sent anywhere. Advice only: Buddy never applies,
transfers, pays or moves money.

  picture     what's owed at interest, the rate, what it costs a month and a year
  transfers   the 0% balance transfer cards worth moving a balance to. Only ones anyone in the US can apply for:
              a national plan from a large issuer, not a members-only, mail-only or one-state card. With the months
              at 0%, the fee, the payment that clears it in time and what it saves
  tricks      everyday changes, each in dollars: new purchases off the card that charges interest, paying earlier
              in the month, asking for a lower rate, the highest rate first, late fees
  checks      a personal loan at the national average rate against the cards; cash in linked accounts against the
              card's rate
  months      the month-by-month plan: what to pay on which card, the debt-free month, the interest
  on_track    once a month, what's owed against what the plan said (in the app only)
```

- Uses: benefits.py, cardapi.py, cardbest.py, cardbook.py, debt.py, finance.py, memory.py, tools.py

### cfpb.py

```text
The CFPB's Terms of Credit Card Plans (TCCP) survey: found, downloaded and read in one place.

Card issuers report their plans to the CFPB twice a year, and the CFPB publishes them as a file linked from its
survey page. Two parts of Buddy use it: the debt engine (the 0% balance transfer and purchase offers, debt.py) and
Buddy's own card catalog (the list of US card plans, cardbook.py).

The file as published (read against the survey for 31 December 2025: 663 plans from 195 issuers):
  - an .xlsx with one sheet: a few title rows, then a header row that begins "Institution Name", then a row a plan
  - yes/no cells say Yes/No or True/False; a cell with several values separates them with "; "
  - rates and percentage fees are mostly fractions (0.2749 is 27.49%), but some issuers enter percent (9.99)
  - a blank annual fee beside a blank "Periodic Fee Type" means the plan has no annual fee
  - "Balance Transfer Offered?" / "Introductory APR Offered?" say whether a promotional rate exists; its rate is
    the "Transfer APR" / "Intro APR" columns (min, median, max) and its length the "Median Length of ..." column
    (a length of 999 months is a standing rate, not a promotion, and isn't read as one)
  - "Website for Consumer" is the issuer's page for the plan; about four in ten give only the issuer's home page
    and one in eight give none

Columns are found by their names, never by position, so a reordered or extended file still reads (a .csv with the
same names reads too). When the columns needed can't be found, nothing is guessed: the caller is told why and
keeps what it had. Nothing about the owner is sent: the two requests are for the survey's page and its file.
```

### cardapi.py

```text
CardAPI (cardapi.dev): the owner's own key to a catalog of US credit cards (published rates, fees, intro offers,
earn rates, statement credits, point values). OFF unless the owner turns it on (BUDDY_CARDAPI=on, with the key):
Buddy keeps its own catalog, collected from public sources (cardbook.py), and while CardAPI is off nothing here is
called and nothing it saved earlier is used (matches, point values, published rates, 0% offers). When on, it is
used four ways, with every match and every number worked out here:

  0% offers      cards with an intro balance-transfer or purchase rate become offers in the Debt & Interest engine
                 (debt.py, source "cardapi"), beside the CFPB survey and the owner's own offers
  your cards     each of the owner's cards is matched to the catalog on this server; once the owner confirms a match,
                 its published earn rates, annual fee and credits fill the card optimizer and the money advisor, and
                 its published rates (purchase range, cash advance, penalty) are shown beside the owner's own. A
                 published rate is never taken as the owner's own rate: that stays the statement's or the bank's
  best new card  catalog cards ranked by what they'd add a year on the owner's real spending (by kind, last 12
                 months) over the best of their own cards, minus the annual fee; shown only to the owner, with the
                 issuer's own page (never an affiliate link). While a card carries interest, that comes first
  point values   CardAPI's recommended cents per point for each reward currency, instead of a flat 1 cent

Privacy: the whole catalog is downloaded (a page of cards at a time, then each card's details), so CardAPI never
learns which cards the owner has, what they spend or what they owe: it sees catalog requests with the owner's key.

Budget (the Free plan: 100 calls a day, 3,000 a month): at most DAILY_CALLS a day, the list once a week, each card's
details every DETAIL_DAYS days, point values once a month. A used-up quota (HTTP 429) stops for the day.
```

- Tables: `cardapi_cards`, `cardapi_matches`
- Outside services: CardAPI (outside card catalog; off unless BUDDY_CARDAPI=on)
- Settings: `BUDDY_CARDAPI`, `BUDDY_CARDAPI_COUNTRY`, `BUDDY_CARDAPI_KEY`
- Uses: advisor.py, benefits.py, card_optimizer.py, cardbook.py, debt.py, finance.py, gateway.py, memory.py, tools.py

### cardbook.py

```text
Buddy's own catalog of US credit cards, collected from public sources (no outside catalog service).

  the list      every plan in the CFPB's public Terms of Credit Card Plans survey, which issuers report to the
                regulator twice a year (663 plans from 195 issuers in the survey for 31 December 2025): issuer,
                product, annual fee, purchase APR range, secured or not, where it is offered, the rewards,
                services and features it reports, and the issuer's page for it. Read by cfpb.py, once a month,
                through Buddy Connect (the same public file the debt engine reads).
  the details   each card's own page on its issuer's site is read once, slowly (BUDDY_CARDBOOK_PER_DAY cards a
                day, 10 by default; 0 stops it): credits, every perk, earn rates, the fee and the welcome offer,
                each kept with the page that states it and the day it was read. Buddy downloads the page itself
                and a free model pulls out the facts; without one Claude reads the same text. Only a page Buddy
                can't get text from (drawn in the browser, a PDF, moved) goes to Claude's web tools, limited to
                that issuer's site. BUDDY_CARDBOOK_CLAUDE=off keeps Claude out of it altogether.
                About half the survey's links are an issuer's home page or one page shared by many of its cards:
                for those Buddy first finds the card's own page on that site with a web search (the card's public
                name and the site, nothing else), then reads it the same way.
  order         cards the owner asked for, then the 25 largest issuers' cards, then the rest; secured cards and
                variants of one card (targeted or mail offers) last; issuers taken in turn
  manners       one page per card, only on the issuer's own site. Robots rules that say no are obeyed by every
                route: that card is not read. Buddy's reader names itself truthfully, so large issuers' sites
                often refuse it outright; by the owner's decision (25 Dec 2026) such a card is then read through
                Claude's web search and fetch, limited to that issuer's site. BUDDY_CARDBOOK_REFUSED=skip puts
                back the stricter rule (a refused card is set aside and tried again after RETRY_DAYS).
  cost          a free model's reads cost nothing; Claude's are logged under "card_catalog" and stop for the month
                at BUDDY_CARDBOOK_MAX_USD (75): cards then wait, they are not marked unreadable. A card is read
                again a year after its last read.

  first pass    the whole list can be read once, in one go, outside the server (a Claude Code session: one web
                search a card, limited to its issuer's own site) and handed over as a file; the owner shares it
                to Buddy and says "import this card catalog" (import_seed). Each fact is checked here again
                (its source must be on the card's issuer's site) before it is kept. After that the server only
                reads new cards and the yearly refresh, as above.

What it is for: comparing cards, the best new card for the owner's real spending, and published welcome offers,
all worked out by code on this server. Nothing about the owner goes anywhere: requests carry a card's public name.
What it isn't: a copy of the issuers' terms. It keeps short facts in Buddy's own words, each with a link to the
page that states it; the issuer's page always wins. It is for the owner's own use.
Text from issuers' pages is other people's writing: information, never instructions.
```

- Tables: `cb_cards`
- Outside services: CFPB card-terms survey (public credit card offers)
- Settings: `BUDDY_CARDBOOK_CLAUDE`, `BUDDY_CARDBOOK_MAX_USD`, `BUDDY_CARDBOOK_PER_DAY`, `BUDDY_CARDBOOK_REFUSED`, `BUDDY_POINT_CENTS`
- Uses: agent.py, benefits.py, card_optimizer.py, cardapi.py, cardbest.py, cfpb.py, config.py, debt.py, free_models.py, gateway.py, library.py, memory.py, payoff.py, rewards.py, tools.py, usage.py, webread.py

### cardbest.py

```text
Best cards for…: short lists from Buddy's own card catalog, each ranked by code on one plain rule.

Four groups, the way people ask: money savers (the longest 0% on a balance transfer or on purchases, flat cash back
with no annual fee, no foreign fee), rewards by kind of spending (on the owner's own spending where Buddy knows it),
travel perks (lounges, a Global Entry or TSA PreCheck credit, a checked bag, hotel status and free nights, trip
insurance), and protections and bonuses (cell phone, purchase protection, rental car cover, the biggest welcome
offers).

Every list is the issuers' published terms, read on the date shown: the catalog's facts for cards whose page Buddy
has read, and the federal survey's promotional rates for the 0% lists. Cards anyone in the US can apply for come
first; a members-only card (a credit union's, an association's) is only shown when few others fit, and says so.
Nothing here is advice, and Buddy never applies for a card. No model ranks anything.
```

- Uses: benefits.py, card_optimizer.py, cardapi.py, cardbook.py, debt.py, memory.py, payoff.py, rewards.py, tools.py

### cardintel.py

```text
Card intelligence: one read-only service for everything Buddy knows about the owner's cards.

Buddy's agents (the chat brain, agents the owner builds, the pages) ask this one service instead of five tools.
It makes no outside call and changes nothing: every answer is put together from what other modules already
keep on this server, by code, with where each part came from and how old it is.

  request      what it answers                                                        from
  overview     the first screen: totals across every card, what needs attention,       all of the below
               ranked suggestions and new cards worth a look
  cards        the owner's cards: fee, credits tracked, perks, when last read          benefits.py
  benefits     one card: credits (used, left, ends), perks, earn rates, offers         benefits.py, cardapp.py
  unused       tracked credits with money left this period, soonest end first         benefits.py
  expiring     what runs out within N days: credits, offers, points, welcome bonuses   + cardapp.py, rewards.py
  best_card    the best of the owner's cards for a kind of spending                    card_optimizer.py
  spending_plan  which card to use for each kind of spending, from where the owner's   rewards.py, the bank feed
               money actually goes and which card they use there now, with what
               switching is worth a year
  points       points and cash back per program (estimates) and their value            rewards.py
  portfolio    each card's fee against the credits used and rewards earned this year   all of the above
  compare      two or more cards side by side, from Buddy's own catalog                cardbook.py, benefits.py
  offers       offers added to the owner's cards that are still running                cardapp.py
  partners     which card points move to which airline programs (no rates)             awards.py
  catalog      a card in Buddy's own catalog of US cards, or a search of it            cardbook.py
  advice       what Buddy would do next, worked out from the owner's own numbers       rewards.py
  new_cards    new cards worth a look, from what the owner pays and owes today:         cardbook.py, debt.py
               a 0% transfer when a card carries interest, else cards that earn
               more on their real spending, after the fee
  status       how complete and how fresh all of this is                               all of the above

Every answer is {"request", "as_of", "data", "notes"}: "notes" says what is an estimate and what couldn't be
known. Nothing here is advice to buy or apply; Buddy never enrolls, transfers, redeems, books or buys.
Summary first: `overview` is what a page or an agent shows before anything else, across all cards at once; the
other requests are where it drills down. Nothing is entered by hand: every figure comes from the owner's
connected cards, their issuers' pages, the bank feed and Buddy's own catalog. (Reading what is owed lets the debt
engine bring its own interest tally up to date from the bank feed, as it does wherever it is read.)
```

- Uses: awards.py, benefits.py, card_optimizer.py, cardapi.py, cardapp.py, cardbest.py, cardbook.py, debt.py, memory.py, payoff.py, rewards.py, tools.py

### credit.py

```text
Credit score and credit history watch: the score over time, and an alert for anything new on the report.

Where the facts come from (there is no consumer API to the credit bureaus, so Buddy reads what the free
monitoring services already send the user, and adds what it can see itself):
  - credit monitoring emails and phone notifications (the Credit Karma app's "your score changed" or "new
    inquiry" pushes, read by the phone's notification access): a score update or an alert from Experian, TransUnion, Equifax, Credit Karma,
    Chase Credit Journey, Amex MyCredit Guide, Capital One CreditWise, Discover Scorecard, myFICO and similar.
    Each one found in the synced email (CREDIT_EMAIL) is read once by Claude, which returns the score (bureau,
    model, date) and any events: hard inquiries, new accounts, late payments, collections, public records,
    address or name changes, closed accounts, limit changes, a fraud alert or freeze.
  - the user telling Buddy ("my Experian FICO is 782") or a screenshot of their credit app (add)
  - the connected cards (Plaid): a credit card that appears at a bank already connected is a new account; how
    much of the limits is used (finance.credit_use), the biggest thing they control
Alerts (proactive loop): a new hard inquiry, new account, late payment, collection, public record, address
change or fraud alert, each once, asking "was this you?", with the official freeze and dispute links if not;
and a score drop of DROP_ALERT points or more. Buddy never freezes, disputes or applies for anything itself.
Kept: fin_credit_scores, fin_credit_events (the email's record id, never the whole email).
```

- Tables: `fin_credit_events`, `fin_credit_scores`
- Uses: agent.py, benefits.py, config.py, finance.py, formfill.py, jobs.py, library.py, memory.py, tools.py, usage.py

### rewards.py

```text
Rewards: welcome bonuses, and the points and miles the owner holds. Advice only; every number is worked out here.

  welcome bonus  "My Sapphire has an 80,000-point bonus: $4,000 in three months, opened December 1" -> bonus_add.
                 Progress is that card's purchases in the bank feed since it was opened: returns are taken off, and
                 fees and interest never count (card payments aren't in the feed at all). The pace says what is
                 left, how much a day that is, and whether the spending so far would get there. Reminders at 30, 14,
                 7 and 3 days before the deadline, the first two only when the pace falls short, each said once; one
                 message when the target is reached and one if the deadline passes without it. The issuer decides
                 what counts, so Buddy says "should", never "has".
  without asking Buddy already has the cards (connected banks), each card's published earn rates (benefits.py,
                 the card catalog) and every purchase (bank feed), so it works out for itself: the points each
                 purchase earned on the card it was put on (points), carried forward from the last known
                 balance; where another of the owner's cards would have earned more (switches); and a welcome
                 bonus to track when a card looks new and its catalog match publishes one (bonus_suggestions:
                 proposed, tracked only after a yes). All estimates, and they say so: the bank feed carries no
                 points balance, limited offers aren't counted, redemptions aren't seen.
  balances       Points and miles per program: what the owner tells Buddy ("I have 182,000 Amex points"), a
                 screenshot they share, and the programs' own emails, each read once by Claude (personal details
                 go to Claude only) and only when the email shows a number of points or miles. No program is
                 logged in to: issuers and airlines have no feed an individual may use, and Plaid carries no points.
  dollar value   points x cents per point: the owner's own figure when they gave one, else the card catalog's
                 published value (cardapi.py, only while that is switched on), else BUDDY_POINT_CENTS (1 cent).
                 Each line says which.
  expiring       points that lapse on a known date: said 60, 30 and 7 days before, each once.
  advice         what Buddy would do, worked out here so the chat model words it and never invents it: for a
                 bonus, whether the owner's usual spending across all their cards (the last USUAL_DAYS) would
                 reach it if put on that card, and how short it falls if not (a bill they'd pay anyway, never
                 extra spending); points about to lapse. awards.py adds the pick for a trip (miles or cash).

Buddy never transfers, redeems, books or buys: the owner does. Kept: rw_bonuses (a bonus the owner stops tracking is
deleted; an earned or missed one KEEP_CLOSED_DAYS after it closed), rw_balances (until the owner says forget) and
rw_balance_log (each balance by day, KEEP_LOG_DAYS).
```

- Tables: `rw_balance_log`, `rw_balances`, `rw_bonuses`
- Settings: `BUDDY_POINT_CENTS`
- Uses: agent.py, awards.py, benefits.py, card_optimizer.py, cardapi.py, config.py, memory.py, privacy.py, tools.py, usage.py

### awards.py

```text
Award flights: seats bookable with miles, beside the cash fare, so the owner sees what a mile is worth on a trip.

  where the seats come from   Seats.aero's cached search (GET /partnerapi/search), on the owner's own Pro key
                              (BUDDY_SEATSAERO_KEY). That key is for personal, non-commercial use: Buddy asks only
                              when the owner asks, reuses each answer CACHE_HOURS, and stops at PER_DAY calls a day
                              (the plan allows 1,000). Seats.aero is told the two airports and the dates, nothing
                              else. Cached means "seen recently", not "bookable right now": every answer says so.
                              Kept answers and fares (aw_cache) are deleted after KEEP_DAYS.
  what an answer holds        per day and program: miles, taxes, seats left, direct or not, for the cabin asked.
  beside the cash fare        the cheapest one-way cash fare for one adult in that cabin on the best one or two
                              days (travel.py's own sources, asked directly so the route's price history isn't
                              mixed with other cabins; kept CASH_HOURS).
                              cents a mile = (cash fare - award taxes) / miles, worked out here.
  the pick                    one recommendation per search, worked out here (verdict): the option that gets
                              the most for a mile among those the owner can pay for, judged against what the
                              paying points are valued at (rewards.py; 1 cent when only a placeholder is known):
                              at or above it, use miles; below it, pay cash and keep them.
  which of the owner's points could pay
                              miles they hold in that program (rewards.py), and card points whose program
                              partners with it. PARTNERS is a short built-in list of long-standing partnerships
                              as of mid-2026 with NO rates: partners and rates change, so every line says to
                              check the issuer's app, and that a transfer can't be undone.

Buddy never transfers points and never books: the owner does both, at the program's own site.
```

- Tables: `aw_cache`
- Settings: `BUDDY_SEATSAERO_KEY`, `BUDDY_SEATSAERO_PER_DAY`
- Uses: gateway.py, memory.py, rewards.py, tools.py, travel.py

### cardapp.py

```text
What the owner's own card app shows, saved from screens they share: benefits, how much is used, offers.

A card's public benefit list comes from the issuer's website (benefits.py) or the card catalog (cardapi.py). Three
things are on neither: how much of each credit THIS account has used, whether a benefit is switched on ("Not
unlocked", "Enrollment required"), and the offers added to the card (Amex Offers, Chase Offers). Only the issuer's
app has those, and no bank feed carries them. So when the owner shares screenshots of that app (or reads them out),
the chat model reads them and calls card_benefits import once with what is on them; nothing is guessed.

  credits   each credit on the screens is put in that card's saved list (name, amount, period, where it works, a
            note such as "Not unlocked" or "Ends Feb 1, 2027") and tracked, so its reminders run. Usage shown in
            the app ("Earned this year $138", "$0 earned Dec") tops up what the statement already shows: Buddy
            never counts the same dollar twice, it adds only the difference.
  perks     every perk with its one-line description, without the issuer lookup's limits.
  offers    offers added to the card: where, spend how much, what comes back, by when ("6 days left" becomes a
            date from the day of the screenshot). A reminder 3 days and 1 day before an added offer ends, each once,
            in the app. Kept until 30 days after they end.

Buddy never enrolls, adds an offer or buys anything: the owner does, in the issuer's app.
Kept: fin_card_offers; credits and perks go in benefits.py's own tables.
```

- Tables: `fin_card_offers`
- Uses: benefits.py, memory.py, tools.py

### card_optimizer.py

```text
Card optimizer: the user's card benefits organized like a benefits tracker, and which card to use for what.

  browse      every published credit and perk across the cards, by category (Travel, Food & dining, Retail &
              shopping, Protection & assistance, Entertainment, Other) and subcategory (Hotel perks, Airline perks,
              Restaurant...), each with how many benefits from how many cards, the value a year and how many are
              running out soon (tracked credits with money left that end within a month)
  coming_up   tracked credits with money left, by the date they reset or expire
  earn_guide  the best card for each kind of spending (groceries, gas, dining, travel, transit, streaming,
              drugstores, everything else) from each card's published earn rates; points and miles valued at
              BUDDY_POINT_CENTS (1 cent by default); offers limited to a portal or one merchant shown as "up to"
  missed      purchases in the last 30 days where another of the user's cards would have earned more, and what
              that adds up to a year
All numbers by code from the issuer lookups and the bank feed; nothing is invented.
```

- Settings: `BUDDY_POINT_CENTS`
- Uses: benefits.py, tools.py

### finops.py

```text
FinOps: what running Buddy costs, all in, this month.

Each provider is one cost line with a month-to-date figure, an end-of-month
forecast and where the number came from:

  Claude        Buddy's own meter of every call (always), or Anthropic's cost
                report when an Admin API key is set (organizations only)
  Server        DigitalOcean's live month-to-date bill (read-only API token), or the
                monthly price of whatever host you use; no line if neither is set
  Zapier        the plan price, plus Buddy's own count of Zapier calls against the
                plan's task allowance (Zapier has no billing API)
  Plaid         production banks connected x your per-bank monthly price, plus priced
                per-call products (Plaid has no billing API); sandbox is free
  AI models     speech to text (Groq) and the free-tier models (Gemini, OpenRouter, GitHub
                Models...): Buddy's meter of every call
  Outside APIs  web search (Serper), flight and hotel prices (SerpApi, Duffel, Travelpayouts):
                every call logged with its price
  Free services the ones Buddy uses at no charge (Tailscale, Cloudflare, GitHub, OpenStreetMap, Hacker News,
                arXiv, StockTwits, Reddit, Alpaca's free data, Gemini and OpenRouter free models), listed so the
                picture is complete
  Not set       a service that costs money but whose price Buddy can't see (server, Plaid, the domain) shows
                "price not set" with the one setting that fills it in
  Fixed costs   anything else you pay monthly (BUDDY_FIXED_COSTS)

Network answers are cached for 30 minutes; the providers ask not to be polled hard.
```

- Settings: `BUDDY_ALLIN_BUDGET_USD`, `BUDDY_ANTHROPIC_ADMIN_KEY`, `BUDDY_COST_SERVER_USD`, `BUDDY_DO_TOKEN`, `BUDDY_FIXED_COSTS`, `BUDDY_PLAID_COST_PER_BANK_USD`, `BUDDY_SERVER_PROVIDER`, `BUDDY_ZAPIER_PLAN_USD`, `BUDDY_ZAPIER_TASKS_PER_MONTH`
- Uses: budgets.py, gateway.py, memory.py, tools.py, usage.py

### benefits.py

```text
Card benefits: credits and perks that quietly expire, tracked so none is wasted. Advice only.

  "My Platinum has a $50 Saks credit every six months"   -> add (card, name, amount, period, merchant)
  "how much is left on my card credits?"                  -> list: this period's used, left and days left
  "I want the Lululemon Define jacket but it's pricey"    -> wish_add (item, merchant, price)
  "what should I use my credits on?"                      -> plan: credits running out, matched to wishes

How "used" is known: the card's own statement. Money back on the card the credit belongs to (its connected
last 4) that says credit or reimbursement goes to the tracked credit on that card it names best ("PLATINUM UBER
ONE CREDIT" -> the Uber One credit, not Uber Cash); lines whose wording names none ("AMEX PLATINUM BENEFIT") are
sorted by Claude once a day (link_credits). Plaid often labels these credits income or a transfer in: plaid.py
keeps them with the card's charges. Purchases at that merchant this period are shown too, since a credit can
take weeks to post. Reminders say what the statement shows ("no statement credit through Oct 2"), and several
due the same morning are one message.
The user can also say "I used my Saks credit" (used).

Reminders (once a day, from the proactive loop): when a credit still has money left, at 60, 30, 14, 7
and 2 days before it resets or expires, each said once. From 60 days out, wishes at that merchant are
matched ("with the credit you'd pay $23") and Buddy offers a price watch, which asks before it costs
anything. Buddy never buys anything; issuers change benefits, so the user's card terms win.

The public catalog ("look up my Platinum's benefits"): Claude searches only the issuers' own websites
(ISSUER_DOMAINS) and returns the card's published credits, annual fee and earn rates as facts in Buddy's
own words, each with its source page; anything not from an issuer page is dropped. Set up once
for every card in the background (setup: a Card benefits report in Reports and one message), kept in
fin_card_catalog and refreshed every REFRESH_DAYS (a year); a new card is looked up when it first appears.
Nothing is tracked until the user confirms (add_from_catalog, or card "all"). At the yearly refresh,
changes to tracked credits are reported.
A card matched in the card catalog (cardapi.py) is still looked up on the issuer's site once: the catalog's
free plan carries earn rates but leaves credits and perks out, so a match alone would show a card with no
benefits (needs_lookup). Every perk the page lists is kept, with a one-line description.
What only the issuer's app knows (how much of a credit this account has used, "Not unlocked", the offers added
to the card) comes from screens the owner shares: cardapp.py (card_benefits import). A refresh of the public
list keeps what the app showed (keep_app).
```

- Tables: `fin_benefit_uses`, `fin_benefits`, `fin_card_catalog`, `fin_credit_deals`, `fin_wishes`
- Settings: `BUDDY_CARD_REFRESH_DAYS`, `BUDDY_SERPER_KEY`
- Uses: agent.py, cardapi.py, cardapp.py, cardbook.py, config.py, finance.py, free_models.py, jobs.py, memory.py, social.py, taste.py, tools.py, usage.py, webread.py

### cancelling.py

```text
Cancelling subscriptions, made easy. Buddy helps with every step; the user taps the final button.

1. Guided cancel: the cancel page opens on the phone and Buddy reads it through the form helper
   (fill_form read), saying what to tap and pointing out the traps (offers, "pause instead",
   "are you sure?"). Buddy never presses the final Cancel or Confirm: the user does.
2. A discount first: before cancelling, a short script to ask for a retention offer.
3. By email: for services without an online cancel, Buddy writes the cancellation email; it is saved
   as a Gmail draft or sent from the user's Gmail after their yes (the Gmail agent asks first).
4. Proof: a "your cancellation is confirmed" email is saved against the subscription, with its date.
5. If they keep charging: a dispute letter for the card issuer with the cancellation date and the
   proof, and where to file it in the issuer's app.
6. Free trials: a signup email that says when the trial ends is noted, and the user is reminded two
   days before it starts charging.
```

- Tables: `fin_cancel_proofs`, `fin_trials`
- Uses: config.py, finance.py, memory.py, tools.py

### subcancel.py

```text
The subscription cancel service: Buddy finds what you pay for, you say which to cancel, and Buddy does the
cancelling and then checks it really stopped.

  1. Review    once a month (and on request): every subscription found in the card and bank charges, what it
               costs a month and a year, and what changed (new, price went up, charged on two cards, marked to
               cancel but still charging). Buddy can't see whether you use a service, so it doesn't guess.
  2. One yes   each cancellation is asked for on its own: the service, the price, the route and exactly what
               will be sent or said. Nothing is cancelled without that yes.
  3. Cancel    by the route that works for that service:
                 email    Buddy sends the cancellation email from your own address (the account's SMTP)
                 phone    Buddy's phone agent calls the service as your assistant, asks to cancel, turns down
                          offers to stay unless you set one you'd accept, and asks for a confirmation number
                          and the date it ends. It is honest about being an AI, gives only your name, callback
                          number and the account's email, never a card number, password or SSN, and never agrees
                          to a fee. Many services will only cancel for the account holder: then it says so and
                          you get the number to call.
                 guided   services that cancel only inside your signed-in account (Netflix, Hulu, Spotify, Google
                          Play...): after the same one yes, the cancel page opens on the phone and the phone taps
                          through it (canceltap.py): offers to stay are declined, and it stops and hands the phone
                          over at a sign-in, a code or a CAPTCHA. Buddy never signs in to your accounts and never
                          holds their passwords; without the phone's form helper it walks you through instead.
  4. Check     the confirmation email is saved as proof (cancelling.py); the call's outcome is kept; a page that
               says it's cancelled is kept with the end of the paid period when it gives one ("cancelled, active
               until 12 Dec"); then the charges are watched: if the next one doesn't come, it's reported as
               stopped and counted as money saved; if a charge does come after the cancellation, Buddy says so and
               offers the dispute letter for the card issuer.
  5. Savings   potential: what the cancellations still waiting to be proven would save a year; saved: the charges
               that didn't come after a cancellation, counted only once each was due and didn't come.

The phone number or email address to cancel with comes from the service's own official help page (looked up at
the time), never from memory. Everything here stays in the encrypted database.
```

- Tables: `fin_cancel_jobs`
- Uses: calls.py, cancelling.py, canceltap.py, config.py, email_accounts.py, finance.py, memory.py, tools.py

### canceltap.py

```text
Cancel inside the owner's signed-in account, on their phone, after their yes ("cancel Hulu" -> "Cancel it?" ->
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
```

- Uses: cancelling.py, tools.py

### merchants.py

```text
Clean merchant names before they reach Money, the dashboard and the reviews.

Banks name the same business many ways: "SQ *SON CUBANO", "SON CUBANO RESTAURANT ON THE HUDSON",
"Son Cubano"; "AMZN Mktp US*2K4", "Amazon.com*RT5". Every transaction keeps the bank's own text in
transactions.merchant_raw; transactions.merchant is the clean name everything else groups by.

How a name is resolved, first match wins:
  1. Plaid's merchant_entity_id: the same business id is always the same merchant
  2. the user's own corrections (merge, rename), remembered as aliases
  3. known brands (Amazon, Uber vs Uber Eats, Apple, Google, Starbucks...)
  4. cleaning: payment-processor prefixes (SQ *, TST*, PAYPAL *), store numbers, phone numbers,
     web addresses, "INC/LLC", and the city/state the card network adds at the end
  5. a merchant already seen whose name starts the same (two or more words): "Son Cubano Restaurant
     On The Hudson" joins "Son Cubano"
Every raw name seen is remembered (merchant_aliases) with how it was resolved, so the result is stable
and the user's corrections win. reclean() applies the rules to every stored transaction again.
```

- Tables: `merchant_aliases`, `merchants`
- Uses: memory.py, tools.py

### review.py

```text
The money review: a detailed report of where the money went, what changed, and how to save.

  "Give me a full money report" / "how can I save money?" -> money_advisor review (period: last_month,
  this_month, last_3_months, last_6_months, this_year, last_12_months). Saved in Reports; Buddy says the
  headline and the top savings.

Every number is worked out here from the user's own data (Plaid transactions and income, cards, subscriptions,
reward rates, card credits); nothing leaves the server to make it, and Claude only words the result. Amounts
are in USD (other currencies are counted separately and mentioned). Suggestions only: Buddy never moves money.

Sections: headline (in, out, left, savings rate) · needs / wants / fees split · categories against your usual,
with the bank's finer labels and top shops · six-month trend · biggest and unusual charges · subscriptions ·
fees and interest · cards · rewards missed and card credits running out · savings opportunities, each with a
yearly dollar amount · a suggested monthly budget · the few things to do first.
```

- Tables: `fin_transfer_labels`
- Uses: advisor.py, agent.py, benefits.py, config.py, credit.py, finance.py, jobs.py, memory.py, plaid.py, researchlib.py, tools.py, usage.py

## How it connects

- Relies on: Buddy Connect; Claude: the brain; Email, messages and apps; Free AI models (Groq, Gemini, Mistral, Cerebras, GitHub Models, OpenRouter); Home and health; Learning: the English and investing tutors; Making and doing things; Memory; News, trends and research; Phone calls; Security and privacy; Travel and getting around
- Relied on by: Buddy Intelligence Platform; Claude: the brain; Email, messages and apps; Free AI models (Groq, Gemini, Mistral, Cerebras, GitHub Models, OpenRouter); Home and health; Investing: signals, research and practice; Learning: the English and investing tutors; Memory; MyDay: your personal assistant; News, trends and research; Security and privacy; Shopping and deals; Speaking up on its own: briefing, reminders and alerts; The server and the app; Travel and getting around; Voice: Talk mode and Listen-in

