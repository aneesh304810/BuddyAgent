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
        daymeals_py["daymeals.py<br/>breakfast, lunch and dinner for the day and how much to drink, worked…"]
        daytalk_py["daytalk.py<br/>Talking to Buddy about the day's health: water, meals, weight and…"]
        msgplans_py["msgplans.py<br/>sessions, classes, appointments and meet-ups ('Neha or Aneesh meets…"]
        tripnear_py["tripnear.py<br/>when the owner's phone is close to one of the trip guide's places…"]
        placereviews_py["placereviews.py<br/>Reviews and timing for the places on a trip, from official APIs only…"]
    end
    you --> t_my_day
    t_my_day --> myday_py
    myday_py --> daymeals_py
    myday_py --> msgplans_py
    myday_py --> mydaylearn_py
    myday_py --> placereviews_py
    mydaylearn_py --> msgplans_py
    mydaylearn_py --> myday_py
    daymeals_py --> daytalk_py
    daymeals_py --> myday_py
    daytalk_py --> daymeals_py
    daytalk_py --> msgplans_py
    msgplans_py --> daytalk_py
    msgplans_py --> myday_py
    tripnear_py --> myday_py
    placereviews_py --> myday_py
    db[("Your database<br/>msg_plans, myday_done, myday_feedback, myday_marks, myday_rules, place_reviews, trip_advice, trip_items and more")]
    myday_py --> db
    mydaylearn_py --> db
    daymeals_py --> db
    msgplans_py --> db
    tripnear_py --> db
    placereviews_py --> db
    s_google_places["Google Places (restaurants)<br/>(public data only)"]
    placereviews_py --> s_google_places
    s_google_routes["Google Routes (travel times)<br/>(may see personal data)"]
    placereviews_py --> s_google_routes
    s_tripadvisor["Tripadvisor (reviews)<br/>(public data only)"]
    placereviews_py --> s_tripadvisor
    s_yelp["Yelp (reviews)<br/>(public data only)"]
    placereviews_py --> s_yelp
    o_0["Buddy Connect"]
    myday_py -. uses .-> o_0
    o_1["Claude"]
    myday_py -. uses .-> o_1
    o_2["Email, messages and apps"]
    myday_py -. uses .-> o_2
    o_3["Home and health"]
    myday_py -. uses .-> o_3
    o_4["Making and doing things"]
    myday_py -. uses .-> o_4
    o_5["Memory"]
    myday_py -. uses .-> o_5
```

The diagram reads left to right: what you ask, the tools Buddy uses, the modules that do the work, and what they keep or call. Dashed arrows are other features this one relies on.

## What Buddy can do here

| Tool | What it is for | Actions | Module |
|---|---|---|---|
| `my_day` | MyDay: the owner's personal assistant view of everything due and planned (reminders, calendar, appointments, bills and card payments, renewals, promotions endin | today, week, month, trips, trip, advise, plan, done, refresh, forwards, approve, reject, email, pin, unpin, home, feedback, asks, answer, learned, undo_rule, correct | myday.py |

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
- Uses: agent.py, benefits.py, cardapi.py, config.py, connect.py, daymeals.py, debt.py, dietplan.py, donefor.py, email_accounts.py, finance.py, lifemail.py, mailfiles.py, mailmap.py, maps.py, memory.py, money.py, msgplans.py, mydaylearn.py, placereviews.py, privacy.py, researchlib.py, tools.py, usage.py, weather.py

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
- Uses: agent.py, config.py, memory.py, msgplans.py, myday.py, tools.py, usage.py

### daymeals.py

```text
MyDay's meals and water: breakfast, lunch and dinner for the day and how much to drink, worked out by code on the
owner's server from their Oura Ring (last night's sleep and readiness, the day's activity, their usual wake and
bed times), the day's schedule (a meeting over lunch, a flight, an evening out, a trip), the weather, and what
Buddy knows about them (weight and sex, their labs, their diet plan's targets and cuisines). No AI model is given
any of it (the Privacy Gateway). Not medical advice.

Meals   the diet plan's menu for the day (dietplan.py: USDA numbers, the owner's cuisines), adjusted:
        - after poor sleep or low readiness (under 6 hours asleep, or a sleep score or readiness under 70): a
          protein-first breakfast (the option with the most protein), protein with every carbohydrate, the last
          coffee 8 hours before the usual bedtime, and dinner earlier (3.5 hours before bed) and lighter;
        - a very active day (active calories 30% over the 14-day average, or 45 minutes or more of medium or
          vigorous activity): 10% more food, and protein within 2 hours after the workout; a rest day (under 70%
          of the average by the evening): 5% less;
        - the schedule: a meeting over lunch -> eat before or after it, packed or quick; a flight -> eat before
          leaving for the airport, pack fruit and nuts; dinner out -> what to choose there; on a trip -> the trip
          guide's food picks for that city.
        Times: breakfast within an hour of waking (Oura's usual wake time), lunch at 12:30 (moved around
        meetings), dinner 3 hours before the usual bedtime.
Water   the day's target: the National Academies' adequate intake from drinks (about 3.0 L for men, 2.2 L for
        women, 2.5 L when Buddy doesn't know), plus the day's activity (about 1 ml per active calorie over 300, up
        to 1.5 L), heat (0.5 L on a day over 30 °C, 0.25 L over 25 °C) and a flight (0.5 L). A fluid limit the
        owner's doctor gave them, set here, wins. With an eGFR under 30 in their labs there's no target and no
        reminder until they set their doctor's limit. Logged with a tap (a glass, 250 ml; a bottle, 500 ml).
Reminders  only when the owner is 400 ml or more behind the day's pace, in their waking hours (the usual wake
        time to an hour before the usual bedtime), not during a calendar event or a flight, at least 90 minutes
        apart (3 hours after three in a row went unanswered), at most 6 a day, and not in an hour of the day when
        the last three there went unanswered: Buddy learns when they want them. A reminder is answered by a glass
        logged within 45 minutes. The owner's thumbs on these messages quiet them too (attention.py).
```

- Tables: `water_log`, `water_nudges`
- Uses: coach.py, daytalk.py, dietplan.py, memory.py, myday.py, oura.py, prevention.py, tools.py, weather.py

### daytalk.py

```text
Talking to Buddy about the day's health: water, meals, weight and blood pressure, read by Buddy's code before any
AI model sees the words (the Privacy Gateway: health goes to no model), and logged in the same places as the pages.

  "I drank water" / "had two glasses" / "a bottle of water" / "500 ml"      -> the water log (a glass is 250 ml)
  "how much water have I had?" / "undo the last water" / "stop the water reminders" / "start the water reminders"
  "I had the suggested lunch" / "yes, the suggested one"                    -> MyDay's meal, with its USDA numbers
  "I ate oatmeal and eggs for breakfast" / "had chicken biryani"            -> each food: its usual numbers (taught
                                                                                with Scan food), else the diet
                                                                                plan's USDA dishes, else the name
  "I had lunch" -> Buddy asks what; "skipped lunch" -> noted
  "what should I eat for dinner?"                                           -> MyDay's suggestion and why
  "stop asking about meals" / "ask me about meals again"
  "I weigh 82 kg" / "180 lb"; "my blood pressure is 128 over 82"             -> Health's body log

Buddy asks too: a water reminder ("Tell me when you've had it") or a meal question ("Did you have lunch?"); for the
next hour a plain "yes", "done" or "no" answers it. In the conversation that later turns send to Claude, these
exchanges are kept only as a placeholder.
```

- Uses: activity.py, bodylog.py, coach.py, daymeals.py, dietfoods.py, dietplan.py, memory.py, msgplans.py, platefoods.py, tools.py

### msgplans.py

```text
Plans in the owner's messages: sessions, classes, appointments and meet-ups ("Neha or Aneesh meets Yohan at 10 am
on Tuesday"), read from every chat message they get (WhatsApp, Messages, Signal, Telegram) and other notifications.

Claude reads the messages (personal details go to Claude only, as before; the Privacy Gateway cuts anything about
health first) with what Buddy already knows about the people in them, so "meets Yohan" is known as strength
training once Buddy knows Yohan is the trainer. Each plan says when, with whom, what kind (workout, medical, class,
social, errand, kids) and whose it is: the owner's, someone else's (Advaitha's slot), or unclear ("Neha or
Aneesh").

  Whose       unclear -> Buddy asks once ("Is Tuesday 10:00 with Yohan you or Neha?") and remembers the answer; the
              same person, weekday and time decided the same way twice is decided by itself after that. Someone
              else's plan is remembered, with no reminders.
  Reminders   the evening before (from 7 pm) and an hour before, for the owner's plans (and unclear ones).
  After       half an hour after it ends: "Did you go to strength training with Yohan?". A yes: done in MyDay;
              a strength workout counts in Health's week (with Oura's workout when the ring saw it); a doctor,
              dentist or lab visit is kept in Health as attended (private, never in Buddy's memory for Claude);
              other plans go into Buddy's memory ("went to ... with ...") so it learns the owner's routine. "Neha
              went" makes it Neha's. A no: noted as missed.
  By voice    "I went to strength training", "I didn't go to Yohan today", "it's me" / "Neha's going" are read by
              Buddy's code (daytalk.py).
Kept 400 days.
```

- Tables: `msg_plans`
- Uses: activity.py, brain.py, config.py, daytalk.py, memory.py, myday.py, oura.py, tools.py

### tripnear.py

```text
Near a good place on a trip: when the owner's phone is close to one of the trip guide's places (the cheapest
well-reviewed food, the sights and things to do Buddy picked for that city), Buddy says so.

  "You're 350 m from Koshary Abou Tarek (4.5 on reviews, about 80 EGP): Egypt's classic koshary."

Where the places are: the latitude and longitude the trip's advice gave, else looked up once by the place's name
and city on OpenStreetMap's Nominatim (its public search, at most one request a second, with Buddy's name; only the
public place name is sent, never where the owner is). Where the owner is stays on the server: the distance is
worked out here. Said only on a trip day, while awake (8 am to 10 pm), food around meal times (11:30 to 2:30, 6 to
9:30), within 600 m, each place once a trip, at most one an hour and 5 a day. The owner's thumbs on these messages
quiet them (attention.py).
```

- Tables: `trip_places`
- Uses: connect.py, location.py, memory.py, myday.py, tools.py

### placereviews.py

```text
Reviews and timing for the places on a trip, from official APIs only (Buddy never scrapes):

  Google Places   rating, number of reviews, price level, opening hours, where it is (BUDDY_GOOGLE_PLACES_KEY)
  Tripadvisor     rating, review count, its ranking ("#12 of 3,400 restaurants in Cairo") (BUDDY_TRIPADVISOR_KEY)
  Yelp            rating and review count; strong in the US and Canada, thin elsewhere (BUDDY_YELP_KEY)
  Google Routes   how long it takes from the stay to a sight, with traffic, for the time to leave (the Google key)
  Web search      the trip's advice already reads public review pages, forums and posts (Claude, no key)

When a trip's advice is made, the ratings and opening hours are read live and used to pick and time things:
- each day with sights gets a plan: the time to be at each one (its opening time, or the best time reviews and the
  advice give: before the crowds and the heat), how long it takes from the stay (Google Routes with traffic, else
  an estimate from the distance), and the time to leave; then the next sight after the visit;
- lunch near the day's first sight and dinner near the stay: the cheapest places that reviews rate well (4.2 or
  more on 100 or more reviews), every source merged.
What's kept follows each source's terms: Google, a place's ID (and where it is, 30 days); Tripadvisor, a place's ID;
Yelp, its answers for 24 hours. So the plan keeps Buddy's own picks and times with each place's IDs and links, and
the ratings are read again, live, when the owner taps a place ("today's ratings"), each with its source's name and
link. Only public names, cities and the places' own locations go to these services; the stay's location, rounded
to about 100 m, goes to Google Routes, and to about 1 km for "dinner near the stay"; never the phone's position.
Each source has a daily cap.
```

- Tables: `place_reviews`
- Outside services: Google Places (restaurants), Google Routes (travel times), Tripadvisor (reviews), Yelp (reviews)
- Settings: `BUDDY_GOOGLE_PLACES_KEY`, `BUDDY_TRIPADVISOR_KEY`, `BUDDY_YELP_KEY`
- Uses: gateway.py, memory.py, myday.py, tools.py

## How it connects

- Relies on: Buddy Connect; Claude: the brain; Email, messages and apps; Home and health; Making and doing things; Memory; Money; Security and privacy; Travel and getting around
- Relied on by: Claude: the brain; Home and health; Memory; Speaking up on its own: briefing, reminders and alerts; The server and the app

