# MyDay: your personal assistant

Everything due by day, week and month from every part of Buddy, a plan for the day, email that needs you grouped (family, work, finance...), and each trip as a whole plan from your booking emails (forwards and PDF tickets too): itinerary, to-dos, travel agent, guide, safety and security, packing.

## Architecture

```mermaid
flowchart LR
    you(["You: voice, chat, the app"])
    subgraph Tools["What Buddy can do"]
        t_my_day["my_day"]
    end
    subgraph Modules["Modules"]
        myday_py["myday.py<br/>Buddy as the owner's personal manager and assistant"]
        mydaylearn_py["mydaylearn.py<br/>MyDay learns from the owner's feedback, and asks before each rule"]
    end
    you --> t_my_day
    t_my_day --> myday_py
    myday_py --> mydaylearn_py
    mydaylearn_py --> myday_py
    db[("Your database<br/>myday_done, myday_feedback, myday_marks, myday_rules, trip_advice, trip_items, trip_reads")]
    myday_py --> db
    mydaylearn_py --> db
    o_0["Claude"]
    myday_py -. uses .-> o_0
    o_1["Email, messages and apps"]
    myday_py -. uses .-> o_1
    o_2["Home and health"]
    myday_py -. uses .-> o_2
    o_3["Memory"]
    myday_py -. uses .-> o_3
    o_4["Money"]
    myday_py -. uses .-> o_4
    o_5["Security and privacy"]
    myday_py -. uses .-> o_5
```

The diagram reads left to right: what you ask, the tools Buddy uses, the modules that do the work, and what they keep or call. Dashed arrows are other features this one relies on.

## What Buddy can do here

| Tool | What it is for | Actions | Module |
|---|---|---|---|
| `my_day` | MyDay: the owner's personal assistant view of everything due and planned (reminders, calendar, appointments, bills and card payments, renewals, promotions endin | today, week, month, trips, trip, advise, plan, done, refresh, forwards, approve, reject, email, pin, unpin, home, feedback, asks, answer, learned, undo_rule | myday.py |

## Technical design, module by module

### myday.py

```text
MyDay: Buddy as the owner's personal manager and assistant. Everything due and planned, gathered from every
part of Buddy, organised by day, week and month; a plan for the day with suggested times; what Buddy is handling
and what needs the owner's decision; and for each trip a whole plan, with Buddy acting as travel agent, guide and
safety and security adviser for the places on it.

Where it comes from (all on the server, by code)
  bookings     booking emails, including ones forwarded by someone the owner trusts (their own addresses, people
               confirmed in their circle, or a forwarder they approved here): the forwarded part is read in full,
               with its PDF tickets and vouchers, by Claude only (structured: one item per flight leg, stay, tour,
               transfer...). Confirmation numbers are found by code; card and account numbers are masked first.
               A forward from someone not yet trusted waits for the owner's yes
  plans        flights, stays and reservations Buddy already found (connect.py), documents for trips (lifemail)
  the rest     reminders, calendar events, appointments and documents ending (life memory), bills and card
               payments due, subscription renewals, promotions ending (debt.py), promises, tasks
Trips          bookings near each other in time, anchored by a flight, stay, train or cruise; from a flight out of
               home to the flight back home (home: what the owner said, the airport nearest home on the map, their
               time zone's airport, else where trips start and end). Health-related reservations never join a
               trip. For each: the
               itinerary day by day (nights without a stay flagged), a dated to-do list (online check-in, leaving
               for the airport, passports and visas, free-cancellation deadlines, paying at the hotel, rides from
               the airport, travel insurance), and the advice: Claude with web search, official sources for safety
               (the government's travel advisory, the embassy, health notices): what to book or arrange (agent),
               what to see, eat and do in the free time, fitted to the owner's taste (guide), the advisory level,
               emergency numbers, the embassy, scams, areas and safety tips (security), money and customs,
               and a packing list for the forecast and the activities. Refreshed every 3 days during the trip.
               Buddy never books or pays.
The assistant  priorities for the day (overdue first, then what has a time, then money), a day plan with
               suggested slots in the free hours, nudges (leave for the airport by, pack tonight, pay today), what
               Buddy is handling (flights tracked, bills watched) and what needs the owner. "Plan my day/week" asks
               Claude to write it as a personal assistant would; health items go to it only as "a private
               appointment" with its time (the Privacy Gateway: no AI model is told about the owner's health).
```

- Tables: `myday_done`, `trip_advice`, `trip_items`, `trip_reads`
- Uses: agent.py, benefits.py, cardapi.py, config.py, connect.py, debt.py, email_accounts.py, finance.py, lifemail.py, mailfiles.py, mailmap.py, maps.py, memory.py, mydaylearn.py, privacy.py, researchlib.py, tools.py, usage.py, weather.py

### mydaylearn.py

```text
MyDay learns from the owner's feedback, and asks before each rule.

Feedback comes three ways: a button on each item in MyDay (Done, Hide, Not part of a trip, Not urgent, a different
group), a short review at the end of the day ("Anything wrong or missing today?"), and chat ("that Optum thing
isn't travel"). The item the owner touched changes at once. When the correction could apply to more than that one
item, Buddy words a rule and asks first: "Treat emails from americanexpress.com that say 'we've received your
payment' as not urgent?" Only a yes makes it a rule; a no is remembered, so the same rule isn't asked again.
Rules show in MyDay ("What Buddy learned"), each with how many days it was used, and Undo.

Rules
  mail_calm   sender + words: never urgent, never "needs you"
  mail_hide   sender + words: left out of MyDay
  mail_group  a sender: always in this group (Family, Work, Finance...)
  not_trip    a word: bookings with it are never part of a trip
  hide        kind + words: an item like this never shows in MyDay

The review and chat text is read by code first: the items it names (by their words) and what to do with them.
Each thing it finds is a suggestion that waits for the owner's yes too ("Take 'Optum' out of your trips?"). When
code can't place it and the text has nothing about health, Claude reads it with the day's items (health ones only
as "a private appointment") and suggests the corrections, each still waiting for a yes. Text about health is read
by code only (the Privacy Gateway). Everything stays on the owner's server; feedback is kept a year.
```

- Tables: `myday_feedback`, `myday_marks`, `myday_rules`
- Uses: agent.py, config.py, memory.py, myday.py, tools.py, usage.py

## How it connects

- Relies on: Claude: the brain; Email, messages and apps; Home and health; Memory; Money; Security and privacy; Travel and getting around
- Relied on by: Claude: the brain; Speaking up on its own: briefing, reminders and alerts; The server and the app

