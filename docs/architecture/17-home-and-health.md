# Home and health

Your Nest thermostat, your phone's health data and Oura Ring, and your health plan with public medical sources.

## Architecture

```mermaid
flowchart LR
    you(["You: voice, chat, the app"])
    subgraph Tools["What Buddy can do"]
        t_thermostat["thermostat"]
        t_my_health["my_health"]
        t_health_info["health_info"]
        t_health_plan["health_plan"]
        t_research_library["research_library"]
        t_my_kitchen["my_kitchen"]
    end
    subgraph Modules["Modules"]
        nest_py["nest.py<br/>The owner's Nest thermostat, through Buddy Connect (Home group) and…"]
        health_data_py["health_data.py<br/>Buddy Connect's Health group"]
        oura_py["oura.py<br/>The owner's Oura Ring, through Buddy Connect (Health group) and…"]
        coach_py["coach.py<br/>goals, a few daily habits, food targets, tracking and timely nudges"]
        healthpage_py["healthpage.py<br/>the owner's own numbers, shown to the owner, worked out by rules"]
        healthrecords_py["healthrecords.py<br/>The owner's health values in one form, each with where it came from:…"]
        labs_py["labs.py<br/>reports the owner uploads (Quest, Labcorp, a hospital portal's PDF),…"]
        fhirlabs_py["fhirlabs.py<br/>Lab results from the owner's patient portals (MyChart and other Epic…"]
        whoop_py["whoop.py<br/>The owner's WHOOP band, through Buddy Connect (Health group) and…"]
        healthmodel_py["healthmodel.py<br/>what, in their own days, tends to come before a better or worse next…"]
        moodlog_py["moodlog.py<br/>how they feel, in their own words, kept on their server only"]
        checkin_py["checkin.py<br/>on the owner's first chat after 6 pm, Buddy asks how they are, and…"]
        prevention_py["prevention.py<br/>which screenings apply to the owner, what they usually cost, and…"]
        nhanesref_py["nhanesref.py<br/>weighted percentiles from NHANES, the CDC's national health survey"]
        foodfacts_py["foodfacts.py<br/>Food, supplement and medicine facts from US government sources,…"]
        evidence_py["evidence.py<br/>new studies on the health topics the owner chooses, strongest…"]
        dietplan_py["dietplan.py<br/>targets worked out by code, and a day's menu built from dishes they…"]
        dietfoods_py["dietfoods.py<br/>The dishes the day menus use, with USDA's own numbers per 100 g and…"]
        dietcheck_py["dietcheck.py<br/>Does this food fit? Before a looked-up, scanned or phone-named food…"]
        freshness_py["freshness.py<br/>whether the guidelines and tables Buddy's health rules rest on have a…"]
        paperlib_py["paperlib.py<br/>every research paper Buddy finds, from any source, kept with its…"]
        researchlib_py["researchlib.py<br/>ten collections of research papers, grown a little each night from…"]
        researchadd_py["researchadd.py<br/>The owner's own way into Buddy's research library (researchlib.py):"]
        bodylog_py["bodylog.py<br/>readings typed on the Health page or sent by a cuff or scale app…"]
        prevent_py["prevent.py<br/>The American Heart Association's PREVENT equations: the 10-year…"]
        activity_py["activity.py<br/>The week's activity targets, from the Oura Ring first (and the…"]
        healthnow_py["healthnow.py<br/>one view of where the owner stands, what to watch, what to do and…"]
        foodverdict_py["foodverdict.py<br/>Is this product good for me? A verdict on a food or a scanned pack,…"]
        scanmeal_py["scanmeal.py<br/>A scanned food into the day's meals, by time and place, and whether…"]
        groceries_py["groceries.py<br/>the shopping list, ticked off as you scan, and My kitchen, what you…"]
        grocerysavings_py["grocerysavings.py<br/>the grocery side of Buddy's deals, kept apart from the Deals page…"]
        platefoods_py["platefoods.py<br/>Foods on one plate, recognised on the phone from the foods the owner…"]
        platecheck_py["platecheck.py<br/>A plate read by the phone's own AI (Scan food → Dish → What's on my…"]
    end
    you --> t_thermostat
    t_thermostat --> nest_py
    you --> t_my_health
    t_my_health --> health_data_py
    you --> t_health_info
    t_health_info --> health_data_py
    you --> t_health_plan
    t_health_plan --> coach_py
    you --> t_research_library
    t_research_library --> researchlib_py
    you --> t_my_kitchen
    t_my_kitchen --> groceries_py
    health_data_py --> bodylog_py
    health_data_py --> healthrecords_py
    health_data_py --> oura_py
    oura_py --> healthrecords_py
    coach_py --> health_data_py
    coach_py --> healthrecords_py
    coach_py --> oura_py
    coach_py --> whoop_py
    healthpage_py --> coach_py
    healthpage_py --> dietplan_py
    healthpage_py --> health_data_py
    healthpage_py --> oura_py
    healthpage_py --> platecheck_py
    healthpage_py --> platefoods_py
    healthpage_py --> whoop_py
    healthrecords_py --> labs_py
    labs_py --> healthrecords_py
    labs_py --> oura_py
    fhirlabs_py --> healthrecords_py
    fhirlabs_py --> labs_py
    whoop_py --> healthrecords_py
    healthmodel_py --> activity_py
    healthmodel_py --> bodylog_py
    healthmodel_py --> coach_py
    healthmodel_py --> moodlog_py
    moodlog_py --> healthrecords_py
    checkin_py --> activity_py
    checkin_py --> coach_py
    checkin_py --> groceries_py
    checkin_py --> moodlog_py
    checkin_py --> scanmeal_py
    prevention_py --> freshness_py
    prevention_py --> healthrecords_py
    prevention_py --> labs_py
    prevention_py --> nhanesref_py
    prevention_py --> oura_py
    foodfacts_py --> foodverdict_py
    foodfacts_py --> health_data_py
    evidence_py --> paperlib_py
    dietplan_py --> coach_py
    dietplan_py --> dietfoods_py
    dietplan_py --> healthrecords_py
    dietplan_py --> prevention_py
    dietcheck_py --> coach_py
    dietcheck_py --> dietplan_py
    dietcheck_py --> healthrecords_py
    dietcheck_py --> prevention_py
    dietcheck_py --> researchlib_py
    freshness_py --> paperlib_py
    freshness_py --> prevention_py
    researchlib_py --> paperlib_py
    researchlib_py --> researchadd_py
    researchadd_py --> researchlib_py
    bodylog_py --> activity_py
    bodylog_py --> dietcheck_py
    bodylog_py --> dietplan_py
    bodylog_py --> healthrecords_py
    bodylog_py --> prevent_py
    bodylog_py --> prevention_py
    prevent_py --> bodylog_py
    prevent_py --> labs_py
    prevent_py --> prevention_py
    activity_py --> coach_py
    activity_py --> health_data_py
    activity_py --> oura_py
    healthnow_py --> activity_py
    healthnow_py --> bodylog_py
    healthnow_py --> prevent_py
    healthnow_py --> prevention_py
    foodverdict_py --> coach_py
    foodverdict_py --> dietcheck_py
    foodverdict_py --> dietplan_py
    foodverdict_py --> prevent_py
    foodverdict_py --> prevention_py
    scanmeal_py --> coach_py
    scanmeal_py --> dietplan_py
    scanmeal_py --> foodverdict_py
    scanmeal_py --> groceries_py
    groceries_py --> coach_py
    groceries_py --> foodfacts_py
    groceries_py --> foodverdict_py
    groceries_py --> scanmeal_py
    grocerysavings_py --> foodverdict_py
    grocerysavings_py --> groceries_py
    platefoods_py --> coach_py
    platecheck_py --> coach_py
    platecheck_py --> dietcheck_py
    platecheck_py --> dietplan_py
    platecheck_py --> foodfacts_py
    db[("Your database<br/>bp_readings, buy_for, coach_log, coach_meals, evidence_papers, food_places, food_scans, grocery_coupon_offers and more")]
    health_data_py --> db
    oura_py --> db
    coach_py --> db
    healthrecords_py --> db
    labs_py --> db
    whoop_py --> db
    healthmodel_py --> db
    moodlog_py --> db
    evidence_py --> db
    paperlib_py --> db
    researchlib_py --> db
    researchadd_py --> db
    bodylog_py --> db
    prevent_py --> db
    activity_py --> db
    foodverdict_py --> db
    scanmeal_py --> db
    groceries_py --> db
    grocerysavings_py --> db
    platefoods_py --> db
    platecheck_py --> db
    s_medlineplus["MedlinePlus (NIH health topics)<br/>(public data only)"]
    health_data_py --> s_medlineplus
    s_nest["Google Nest (thermostat)<br/>(may see personal data)"]
    nest_py --> s_nest
    s_nhanes["CDC NHANES data files<br/>(public data only)"]
    freshness_py --> s_nhanes
    s_openfda["openFDA (medicines)<br/>(public data only)"]
    health_data_py --> s_openfda
    s_openfoodfacts["Open Food Facts (nutrition)<br/>(public data only)"]
    health_data_py --> s_openfoodfacts
    foodfacts_py --> s_openfoodfacts
    s_oura["Oura Ring<br/>(may see personal data)"]
    oura_py --> s_oura
    s_pubmed["PubMed (research digest)<br/>(public data only)"]
    freshness_py --> s_pubmed
    s_usda_fdc["USDA FoodData Central (food facts)<br/>(public data only)"]
    freshness_py --> s_usda_fdc
    o_0["Buddy Connect"]
    nest_py -. uses .-> o_0
    o_1["Claude"]
    nest_py -. uses .-> o_1
    o_2["Investing"]
    nest_py -. uses .-> o_2
    o_3["Memory"]
    nest_py -. uses .-> o_3
    o_4["Money"]
    nest_py -. uses .-> o_4
    o_5["MyDay"]
    nest_py -. uses .-> o_5
```

The diagram reads left to right: what you ask, the tools Buddy uses, the modules that do the work, and what they keep or call. Dashed arrows are other features this one relies on.

## What Buddy can do here

| Tool | What it is for | Actions | Module |
|---|---|---|---|
| `thermostat` | The user's Nest thermostat (Buddy Connect, Home group) | status, set_temperature, set_mode | nest.py |
| `my_health` | The user's own health data from their phone (Google Health Connect, read by the Buddy app with their permission): daily steps, sleep, resting and average heart  | - | health_data.py |
| `health_info` | Public health information through Buddy Connect: drug (what a medicine is for, warnings, side effects, interactions, from the US FDA label), recalls (FDA drug r | drug, recalls, topic, food | health_data.py |
| `health_plan` | The owner's health plan: goals, daily habits, food targets, tracking, progress | show, set_plan, today, progress, log, meal, food, forget | coach.py |
| `research_library` | Buddy's research library: public research papers in ten collections (AI and agents, health, longevity, nutrition, finance, psychology, business, future technolo | ask, search, paper, summarise, status, pause, resume, ideas, add, find, from_link, topics, add_topic, remove_topic, digest, mine | researchlib.py |
| `my_kitchen` | Groceries the user bought, into My kitchen (Food -> Groceries) | add | groceries.py |

## Technical design, module by module

### nest.py

```text
The owner's Nest thermostat, through Buddy Connect (Home group) and Google's Smart Device Management API.

Read: room temperature and humidity, mode (heat, cool, both, off), eco, the target, and whether it's heating or
cooling now. Change (set the temperature, the mode, eco): only after the owner's yes (thrift.ask_action), never on
Buddy's own. Linked once with deploy/nest.sh (Google sign-in; the tokens stay in the server's settings).
Temperatures are shown in Fahrenheit; Google's API speaks Celsius.
```

- Outside services: Google Nest (thermostat)
- Settings: `BUDDY_NEST_PROJECT_ID`
- Uses: commute.py, gateway.py, tools.py

### health_data.py

```text
Buddy Connect's Health group.

Personal: daily totals the Buddy app reads from Google Health Connect on the phone (steps, sleep, resting and
average heart rate, active minutes, workouts), with the owner's permission, sent to this server only. Kept 90 days.
They are the owner's data: only Claude sees them (the tool isn't one of the public ones, so a turn that used it
can't go to a free model), and nothing here is sent anywhere.

Public: openFDA (drug labels and recalls), MedlinePlus (NIH health topics) and Open Food Facts (nutrition), through
Buddy Connect. Only the drug, topic or product goes out, never anything about the owner. General information, not
medical advice: the tool says so.
```

- Tables: `health_daily`
- Outside services: MedlinePlus (NIH health topics), openFDA (medicines), Open Food Facts (nutrition)
- Uses: bodylog.py, connecthub.py, gateway.py, healthrecords.py, memory.py, oura.py, tools.py

### oura.py

```text
The owner's Oura Ring, through Buddy Connect (Health group) and Oura's API v2.

Read only. Each day: the Readiness, Sleep and Activity scores, the night's sleep (total, deep, REM, efficiency, HRV,
lowest heart rate, bedtime and wake time), temperature deviation, steps and active calories, stress and recovery
time, resilience, blood oxygen and workouts. Kept 90 days in the encrypted database, like the phone's Health Connect
data. Personal: only Claude sees it (never the free models), and nothing about the owner is sent anywhere else.

Two steps, made for anyone using Buddy:
  once per server  whoever runs it registers an Oura app and runs deploy/oura.sh (client ID and secret, hidden).
  each user        Connections > Health > Oura Ring > Connect: Buddy makes a sign-in link (start_link, with a
                   one-time state valid 15 minutes), the browser goes to Oura, the user allows access, and Oura sends
                   it back to this server's own page (/connect/oura/linked, on the private tailnet only), which swaps
                   the code for the tokens (finish_link). Nothing to copy, and the code never passes through anyone
                   else's site.
The tokens live in the encrypted database. Oura's refresh tokens work once: every renewal returns a new one, which
is saved at once. Connecting again replaces them.
```

- Tables: `oura_daily`
- Outside services: Oura Ring
- Settings: `BUDDY_OURA_CLIENT_ID`, `BUDDY_OURA_CLIENT_SECRET`, `BUDDY_OURA_REDIRECT`
- Uses: connecthub.py, gateway.py, healthrecords.py, memory.py, tools.py

### coach.py

```text
The owner's health plan: goals, a few daily habits, food targets, tracking and timely nudges.

Set up in conversation: Buddy asks about the owner's goals, current habits, food (preferences, allergies, what they
avoid), schedule and anything a doctor should weigh in on, proposes a small plan, and saves it only once the owner
agrees (tool health_plan, set_plan). Then:
  tracking   habits are checked automatically from the Oura Ring (oura.py) and the phone's Health Connect data
             (health_data.py): steps, sleep, bedtime, workouts, active minutes. Others (water, no sugar, stretching)
             the owner ticks off by telling Buddy. Meals the owner mentions are noted with Claude's estimate of their
             calories and protein, so "what should I eat?" knows what's left for the day.
  nudges     a morning line (how recovered they are and what that means for today), an evening one when a habit
             is behind ("2,800 steps to go: a 25-minute walk"), a wind-down reminder before the bedtime target, and
             a Sunday review of the week. Plain sentences from the numbers: no model call, nothing sent anywhere.
  guidance   readiness, HRV, temperature and sleep shape the day's advice (a low readiness: an easy day). It is
             coaching, not medical advice: signs worth a doctor's look are said as such.
Personal: kept on this server (90 days of logs), seen only by Claude. "Forget my health plan" deletes it all.
```

- Tables: `coach_log`, `coach_meals`
- Uses: health_data.py, healthrecords.py, location.py, memory.py, oura.py, tools.py, whoop.py

### healthpage.py

```text
The Health page (web/health.html): the owner's own numbers, shown to the owner, worked out by rules.

Since the Privacy Gateway, no AI model is given health information, so Buddy no longer talks about it. This page
is where the owner sees it instead, and where the health plan is set up and changed (a form, in place of the
conversation that used to do it).

  view     today's readings with what they mean for the day (coach.body: fixed rules), each measure over the
           last weeks against the owner's own usual (the same bands healthranges uses), the plan's habits today,
           how each habit went over 7 and 30 days, and food against the plan's targets.
  act      tick a habit off, note a meal (the owner types the calories and protein if they want them counted:
           nothing estimates them), save or forget the plan, read the ring now.

Nothing here calls a model or leaves this server, apart from reading the ring from Oura when the owner presses
"Read the ring now". It is not medical advice.
```

- Uses: coach.py, dietplan.py, health_data.py, healthranges.py, memory.py, oura.py, platecheck.py, platefoods.py, tools.py, whoop.py

### healthrecords.py

```text
The owner's health values in one form, each with where it came from: the common record every health source
writes into (the Oura Ring and the phone's Health Connect now; lab results and other devices next).

Each record keeps:
  connector, measure, at     which source, which measure (MEASURES), which day (or time, for lab results)
  value, unit                the value in a standard unit (UCUM: /min, ms, min, kcal/d, %, Cel)
  original_value/unit        the value and unit as the source gave them
  quality                    how it was obtained: measured by a device, estimated by the maker's software (sleep
                             stages, calories, scores), entered by the owner, or a lab result. A ring is not a lab.
  loinc                      the LOINC code, only where one exactly matches what the source measures (checked
                             against LOINC and HL7's physical activity value set); blank otherwise. Oura's HRV is
                             RMSSD, so it does not take LOINC's SDNN code.
  source_ref                 the source's own row it came from (its table and day): kept beside it, unchanged
  imported_at, sync_id       when, and in which sync (connecthub's sync history)

Readers (the health plan, the Health page) still read the sources' own tables; lab results (labs.py) are read in
this form too, as measure "lab:<test>". How long readings are kept is one setting, BUDDY_HEALTH_KEEP_DAYS (two
years when unset; the owner chose longer than 90 days, 25 November 2026, so a personal model has history to
learn from); lab results are kept until the owner deletes the report. Everything stays on the owner's server and
no AI model is given it (the Privacy Gateway's health rule).
```

- Tables: `health_records`
- Settings: `BUDDY_HEALTH_KEEP_DAYS`
- Uses: connecthub.py, gateway.py, labs.py, memory.py, tools.py

### labs.py

```text
Lab results: reports the owner uploads (Quest, Labcorp, a hospital portal's PDF), read by code, never by an AI
model, and kept only after the owner has checked what was read.

How a report is read.
  1. The PDF's text is taken out in the sandbox (docread: a throwaway container with no network), not in Buddy.
  2. Code picks out the lines that name a test Buddy knows (TESTS: about 45 common blood tests, matched by the
     names Quest, Labcorp and hospital portals print), and on each line the result, the lab's flag (H, L), the
     reference range ("70-99", "<200", "> OR = 40") and the unit. Lines with other tests are not read.
  3. The owner sees what was read beside the report's own words and ticks, corrects or removes each result, and
     sets the date the sample was taken (read from the report when it says "Collected"). Only then is anything kept.

When a report prints no range for a test (and no flag), Buddy fills in a typical adult range (TYPICAL), only when
the report's unit is the table's unit, and for tests whose range differs for men and women only when the owner's
sex is known (from the Oura profile). It is always called "the typical range", never "the lab's range": labs set
their own ranges, and the lab's printed range wins whenever there is one.

What is kept: the report itself in the vault (library.py: encrypted on disk with a key derived from the database
key, covered by the backup; marked as a health document, so Buddy's library tool never lists, opens or unlocks it
for an AI model, and it has no searchable text) and each confirmed result: the test, the name printed on the
report, the value, the unit, the range (the lab's, or the typical one) and the lab's flag, whether it is below,
within or above that range, the date, and that the owner confirmed it. Each result is also a health record
(healthrecords: quality "lab"). Kept until the owner deletes the report. A test's LOINC code is not guessed from
a printed name (the same name can be different tests); results that arrive from a portal with their code keep it.

Lab ranges for Claude (a separate switch, off until the owner turns it on, on the server:
sudo bash /opt/buddy/deploy/set.sh BUDDY_LAB_RANGES). When on, and only for Claude, the health tool's result may
carry one line a test, of exactly this form and nothing else:

    [lab range] LDL cholesterol: above the lab's range; up since the last test

No value, unit, date, lab or identity is in it. The Privacy Gateway lets a line through only if it matches that
form exactly (allowed); everything else about lab results stays on the server, as all health information does.
It does reveal which tests the owner has had and whether each is in range: that is the trade-off of the switch.
```

- Tables: `lab_reports`, `lab_results`
- Settings: `BUDDY_LAB_RANGES`
- Uses: connecthub.py, docread.py, healthrecords.py, library.py, memory.py, oura.py, tools.py

### fhirlabs.py

```text
Lab results from the owner's patient portals (MyChart and other Epic sites) over SMART on FHIR: the owner signs
in at their health system, Buddy reads their lab results (read only), and they join the Labs tab beside uploaded
reports.

What has to be set up once (docs/HEALTH.md): a free patient app registered at fhir.epic.com ("Epic on FHIR"), with
this server's return address (https://<your tailnet name>/connect/mychart/linked) and read access to Patient,
Observation and DiagnosticReport; its client ID goes into Buddy with
sudo bash /opt/buddy/deploy/set.sh BUDDY_EPIC_CLIENT_ID. Epic decides when a new app's production client ID works
at each health system; until then a sign-in fails at the health system's page, and Buddy says so.

How it works (the SMART App Launch "standalone" flow):
  1. The owner picks their health system (Epic's public directory of patient endpoints, or its FHIR address).
  2. Buddy reads the system's /.well-known/smart-configuration, makes a one-time state and a PKCE secret, and gives
     the sign-in link (scopes: launch/patient, openid, fhirUser, offline_access, read of Patient, Observation and
     DiagnosticReport).
  3. The health system sends the browser back to /connect/mychart/linked; the code is swapped for tokens, kept in
     the encrypted database. With a refresh token Buddy reads new results once a day by itself; without one (the
     health system decides), each read after the first hour needs the owner to sign in again: shown as "Sign in
     again" (connecthub) until they do.
  4. Lab Observations (category laboratory) are read page by page: the test (with its LOINC code, given by the
     health system, not guessed), the value and unit (UCUM), the reference range, the flag (H, L, A), the date.
     Results with no number (a "negative", a comment) are not kept. Each is kept once (by the health system's own
     id) in labs.py's tables, as a health record (quality "lab"), and shown on the Labs tab.

Nothing here is given to an AI model; only the lab ranges switch (labs.py) lets Claude have a test's range word.
```

- Settings: `BUDDY_EPIC_CLIENT_ID`
- Uses: connecthub.py, gateway.py, healthrecords.py, labs.py, memory.py

### whoop.py

```text
The owner's WHOOP band, through Buddy Connect (Health group) and WHOOP's developer API (v2). Read only.

Each day: recovery (score, resting heart rate, HRV, blood oxygen, skin temperature), the day's strain, energy and
heart rate, the main sleep (total, deep "slow wave", REM, light, efficiency, performance, respiratory rate) and
workouts. Kept like the other health readings (healthrecords.keep_days), in the encrypted database, and also as
health records with their source. No AI model is given any of it (the Privacy Gateway's health rule).

Two steps, as for the Oura Ring:
  once per server  register an app at developer.whoop.com with this server's return address
                   (https://<tailnet name>/connect/whoop/linked) and run deploy/whoop.sh (client ID and secret).
  each user        Connections > Health > WHOOP > Connect: a sign-in link with a one-time state (15 minutes); WHOOP
                   sends the browser back to this server's own page, which swaps the code for tokens (with the
                   "offline" scope, a refresh token, so Buddy reads new days by itself every few hours).

Built from WHOOP's published v2 API (records under "records", pages by "next_token", up to 25 at a time) and tested
against a made-up WHOOP, not a real band: the first real sync is the true test, and a field WHOOP names differently
is simply left empty.
```

- Tables: `whoop_daily`
- Settings: `BUDDY_WHOOP_CLIENT_ID`, `BUDDY_WHOOP_CLIENT_SECRET`, `BUDDY_WHOOP_REDIRECT`
- Uses: connecthub.py, gateway.py, healthrecords.py, memory.py, tools.py

### healthmodel.py

```text
The owner's personal health model: what, in their own days, tends to come before a better or worse next day.

Learned on the owner's server by plain code (no AI model, nothing sent anywhere), once a week and when they ask,
from the readings Buddy keeps (until the owner deletes them, so this has history to learn from):

  what happened on a day   steps, active minutes, workouts, WHOOP strain, time under stress, and each habit of the
                           health plan the owner ticks off themselves (done or not)
  that night               bedtime (later or earlier)
  the next morning         readiness (Oura), recovery (WHOOP), sleep score, sleep time, HRV, resting heart rate,
                           lowest night heart rate

Two ways, both kept honest:
  Patterns   for each factor and next-morning measure: the days above the factor's middle value against the days
             below (or, for a habit, done against not ticked), the difference in the next morning's average, and how
             often that difference keeps its direction when the days are drawn again at random (200 times). A pattern
             is shown only with at least 10 days on each side, a difference of at least a quarter of the measure's
             usual spread, and the same direction in at least 90% of the redraws.
  A model    for each next-morning measure with at least 60 days: a small linear model (ridge regression) of the
             factors, learned on the oldest 70% of days and tested on the newest 30%, which it never saw. It counts
             only if its error on those days is at least 5% smaller than always guessing the average.

These are patterns in one person's days, not causes, and not medical advice: the page says so. Shown to the owner
only (Health → Trends → Patterns); no AI model is given them (the Privacy Gateway's health rule).
```

- Tables: `health_model_runs`
- Uses: activity.py, bodylog.py, coach.py, memory.py, moodlog.py, tools.py

### moodlog.py

```text
The owner's mood and stress journal: how they feel, in their own words, kept on their server only.

Each entry: mood, stress and energy from 1 to 5 (1 low, 5 high), what was going on (fixed tags: work, family, sleep,
exercise, illness, travel, money, alcohol, social, alone time), and a short note of their own. Several a day are
fine; a day is the average of its entries. The days feed the personal model (healthmodel.py) as factors: a stressful
day, then the next morning. No AI model is given any of it, the notes least of all (the Privacy Gateway's health
rule); kept as long as the other health readings (two years), and deleted entry by entry or all at once.
```

- Tables: `mood_log`
- Uses: healthrecords.py, memory.py, tools.py

### checkin.py

```text
The evening check-in: on the owner's first chat after 6 pm, Buddy asks how they are, and code reads the answers.

The owner chose this on 26 Nov 2026: a check-in run by code, with no AI model. On the first message they send Buddy
after 6 pm each day, Buddy answers that message as usual and then asks, in fixed words:

1. mood, stress and energy, each from 1 to 5 ("4, 2, 3", "mood 4 stress 2", or a word such as "good");
2. whether they have been in touch with friends or family (yes, a little, no);
3. how rested they feel, from 1 to 5;
4. anything on their mind, in a few words.

Each answer is read here, before the Privacy Gateway and before any model, and the whole check-in goes into the mood
journal (moodlog.py). Buddy then reads the day back in fixed sentences: what was noted, last night's sleep and
readiness, the week's average mood. Only a note that a check-in happened is kept in the conversation later turns send
to Claude. "Skip" ends it; a message that isn't an answer ends it too and is handled as a normal message (what was
already answered is kept). "Check in" starts it at any time. It never sends a notification: it asks only while the
owner is already talking to Buddy. Switched off or on from Health → Trends → Mood.

Spoken answers pass through a speech recognizer first, like every spoken word (the phone's, or Whisper); typed
answers go only to the owner's server.
```

- Uses: activity.py, coach.py, groceries.py, memory.py, moodlog.py, privacygate.py, scanmeal.py, tools.py

### prevention.py

```text
Checkups: which screenings apply to the owner, what they usually cost, and where their numbers sit.

From a few answers the owner gives on the Health page (birth year, sex, ancestry, where they were born or lived,
smoking, family history, known conditions, height and waist), their lab results and their devices' readings, plain
code works out:

- **Screenings for you:** the US Preventive Services Task Force's A and B adult recommendations (and its C for
  prostate, as a decision), each with why it applies, how often, when it was last done, and a coverage mark. Ancestry
  changes the rules where the guidelines say so: the task force screens Asian Americans for diabetes from a BMI of 23
  (not 25), the ADA lists Asian, Black, Hispanic, Native American and Pacific Islander ancestry as a risk factor, the
  2026 ACC/AHA dyslipidemia guideline counts higher-risk ancestry (South Asian, Filipino) as a risk enhancer, and the WHO's Asian BMI action points
  are 23 and 27.5. Being born in, or having lived in, a country where hepatitis B or TB is common (most of Asia,
  India and China included) brings those two screenings in.
- **Worth asking about:** lipoprotein(a) once, a glucose sensor (CGM) and genetic testing: whether either is worth
  raising with a doctor, by fixed rules on the owner's answers and results, and when it isn't needed.
- **Compared with others:** where the owner's BMI, waist, blood pressure, A1c, cholesterol and glucose sit among US
  adults of their sex and age, and among those of Asian ancestry (NHANES, nhanesref.py).

Coverage marks are general: under the ACA most non-grandfathered private plans cover A and B screenings in-network
with no cost sharing (upheld by the Supreme Court in Kennedy v. Braidwood, June 2025); Medicare and Medicaid have their
own lists, and the owner's plan type (which they pick; no insurer, member number or money) adjusts the wording.

Buddy never orders a test, books a visit or contacts a doctor. Not medical advice. No AI model is given any of it
(the Privacy Gateway's health rule): the answers are kept in the owner's database until they change or delete them.
```

- Uses: freshness.py, healthrecords.py, labs.py, memory.py, nhanesref.py, oura.py, tools.py

### nhanesref.py

```text
Where a value sits among US adults: weighted percentiles from NHANES, the CDC's national health survey.

Built once, offline, by docs/data/nhanes_ref_build.py from the public NHANES files of 2017-March 2020 (P_ files) and
August 2021-August 2023 (_L files): adults 20 and over, all of them ("all") and those NHANES records as non-Hispanic
Asian ("asian", RIDRETH3 = 6; NHANES does not split South Asian from East Asian), by sex and age band. Each cycle's
weight (exam, blood-draw or fasting subsample) is scaled by the years it covers (3.2 and 2.0 of 5.2) so the two
combine. Blood pressure is the mean of the three seated oscillometric readings; LDL is the Martin-Hopkins estimate;
glucose and LDL are from the fasting subsample. A group is kept with 30 or more people; the page wants 80.
Percentiles: 5, 10, 25, 50, 75, 90, 95. NHANES data are public domain (CDC/NCHS).
```

### foodfacts.py

```text
Food, supplement and medicine facts from US government sources, looked up when the owner asks on the Health page.

- **Foods: USDA FoodData Central** (api.nal.usda.gov, a free api.data.gov key in BUDDY_USDA_KEY). Basic foods,
  survey foods (with household portions such as "1 cup") and branded products, each with calories, protein, carbs,
  fat, fibre, sugar and sodium per 100 g. The page works out a portion by code and can add it to today's meals.
- **Supplements: the NIH Office of Dietary Supplements' Label Database (DSLD)** (api.ods.od.nih.gov, no key): a
  product's label, ingredient by ingredient, per serving, with each ingredient's daily amount at the label's most
  servings a day set against the adult Tolerable Upper Intake Level (the National Academies' limits, as ODS gives
  them), and a link to ODS's fact sheet for it.
- **Medicines: openFDA's drug labels and recalls**, through health_data.drug and health_data.recalls.
- **Packs scanned on the phone**: the phone reads the barcode itself (on-device; no photo leaves it) and only the
  number comes here, to be looked up in USDA's branded foods and in Open Food Facts (Open Database License). A barcode
  neither list has, and a store's own label (meat, deli, bakery or produce weighed or packed in the store, whose number
  means something only at that store), asks the owner what it is; the food they pick is remembered for that barcode
  (or that store item) among their checked products, so the next scan needs no lookup at all (`scanned`).

Only the words the owner types go out (a food or product name; for a label, the database's own number); nothing
about the owner. Public data, so no AI model is involved and nothing is kept but a day's cache of the answers.
Not medical advice.
```

- Outside services: Open Food Facts (nutrition)
- Settings: `BUDDY_USDA_KEY`
- Uses: foodverdict.py, gateway.py, health_data.py, memory.py, tools.py

### evidence.py

```text
The research digest: new studies on the health topics the owner chooses, strongest evidence first, from PubMed.

The owner picks topics on the Health page (Learn → Research): ready-made ones (longevity research from Nature Aging,
Aging Cell, GeroScience, the National Institute on Aging, the Buck Institute and AFAR; South Asian heart and metabolic
health; prediabetes; sleep; exercise and ageing; supplements) and up to five of their own words. Once a week (Sunday
night), or when they press Refresh, Buddy asks the National Library of Medicine's E-utilities for each topic's papers
from the last 30 days (90 the first time), by default only guidelines, meta-analyses, systematic reviews and randomised
trials, and leaves out studies only in animals. Each paper is shown with its journal, date, first author and evidence
type, guidelines first, then reviews, then trials, then other studies; its abstract is fetched when the owner opens
it. Code only: no AI model reads or summarises any of it, and no notification is sent (a page, not a push).

Only the topic words go to NCBI (with tool=buddy and no email or key); papers are kept 180 days, the topics until
changed. Research isn't advice: one study rarely changes what anyone should do.
```

- Tables: `evidence_papers`
- Uses: gateway.py, memory.py, paperlib.py, tools.py

### dietplan.py

```text
The owner's daily diet: targets worked out by code, and a day's menu built from dishes they eat, with USDA numbers.

**Targets** (each says where it comes from):
- Calories: what the owner's devices estimate they burn (the average of 7 or more of the last 14 days), or, without
  that, the Mifflin-St Jeor equation from weight, height, age and sex times an activity factor from their steps;
  then their weight goal (keep; lose slowly, 500 a day less but never under 1,500 for men or 1,200 for women; gain
  slowly, 300 more). A calorie or protein number the owner typed in their plan wins.
- Protein: 1.2 to 1.6 g per kg of body weight (Dietary Guidelines for Americans 2025-2030).
- Fibre: 14 g per 1,000 calories (the National Academies' adequate intake; the 2025-2030 guidelines give no number).
- Sodium under 2,300 mg; saturated fat at most 10% of calories; added sugar: none recommended, at most 10 g a meal
  (all three from the 2025-2030 guidelines).
- With prediabetes-range numbers or South Asian ancestry, a carbohydrate note: whole grains over refined ones,
  brown rice over white, rice at the portion shown, protein and vegetables at every meal.

**The day's menu**: breakfast, lunch, dinner and a snack from meal templates in the cuisines the owner eats where
they are: in the US (Kerala food is hard to find there) American grilled chicken and salads and Mediterranean, in
India Kerala home food and other Indian dishes, each list the owner's to change. Where they are comes from the
phone's last location (its country only), or the owner sets it. Rotated by date, each dish with USDA FNDDS numbers
and portions (dietfoods.py). The staple of each meal (rice, idli, dosa, quinoa, oatmeal, bread) is scaled so the
meal fits its share of the day's calories, protein is topped up at the snack when the day falls short, and the day is
checked against fibre, sodium and saturated fat. Brown rice replaces white with prediabetes-range numbers. A meal can
be added to the day's meals with all its numbers.

Plain code, on the owner's server; no AI model is given any of it. Not medical advice: a registered dietitian (often
covered; see Labs -> Checkups) can tailor it.
```

- Uses: coach.py, dietfoods.py, healthrecords.py, memory.py, prevention.py, tools.py

### dietfoods.py

```text
The dishes the day menus use, with USDA's own numbers per 100 g and one household portion each.

Generated by docs/data/dietfoods_build.py from USDA FoodData Central's FNDDS survey foods (2024-10-31; public
domain). Names are USDA's. Dishes USDA doesn't have (avial, thoran, appam, puttu, chapati) are not included.
```

### dietcheck.py

```text
Does this food fit? Before a looked-up, scanned or phone-named food is added, Buddy's code checks it at the
portion the owner picked against their own plan:

- allergies and foods to avoid (the plan's lists, against the food's name, its ingredients and a pack's allergen
  list where Open Food Facts has one) and the menu's vegetarian or egg choice;
- the goal: today's calories after it against the target, how much of the day it is in one go, and whether the
  weight trend matches keep, lose or gain;
- the Dietary Guidelines 2025-2030 limits, with FDA's daily values (5% or less is low, 20% or more is high);
- the owner's labs and conditions: A1c or prediabetes (carbohydrates with little fibre, white rice over a cup),
  LDL (saturated fat at 6% of calories, the American Heart Association's advice), blood pressure (sodium at
  1,500 mg).

Code only: no AI model sees any of it, and every line says what it rests on. Not medical advice.
```

- Uses: coach.py, dietplan.py, healthrecords.py, memory.py, prevention.py, researchlib.py, tools.py

### freshness.py

```text
The freshness watch: whether the guidelines and tables Buddy's health rules rest on have a newer version, and
whether Buddy itself has a newer version waiting to be deployed.

Health rules are fixed in code on purpose (exact, tested), so they don't change by themselves. This watch tells the
owner when one may be out of date; it never rewrites a rule. A rule it flags shows as "under review" on the page
until the code is updated (by the owner asking for it, with tests) and deployed. Checked by code, from official
sources only, once a week (Sunday night) or on request:

- **Screenings (US Preventive Services Task Force)**: its own data API (the Prevention TaskForce API) when the owner
  has the key AHRQ grants on request (BUDDY_USPSTF_KEY; BUDDY_USPSTF_URL if AHRQ gives another address). The whole
  data set is fetched, with no age, sex or anything else about the owner, and each recommendation's grade and ages
  are compared with last week's; topics newer than the date Buddy's rules were checked are flagged too. The
  task force's own words are kept, to show verbatim as its terms require. Without the key: PubMed, for new task
  force recommendation statements (published in JAMA).
- **Diabetes rules (ADA Standards of Care)**: PubMed, for a newer yearly edition.
- **Cholesterol and heart-risk rules (ACC/AHA)**: PubMed, for a guideline newer than the 2026 dyslipidemia guideline.
- **Menu dish numbers (USDA FNDDS)**: USDA FoodData Central's API (the owner's key), for a newer survey-food release.
- **Compared with others (CDC NHANES)**: CDC's public data files, for the next survey cycle's demographics file.
- **Diet targets (Dietary Guidelines for Americans 2025-2030)**: the next edition is due in 2030; nothing to watch.
- **Buddy itself**: the server's copy of the code against the repository's branch (git ls-remote, read only; the
  deploy stays the owner's command).

Nothing about the owner is sent anywhere by these checks. No AI model is involved.
```

- Outside services: CDC NHANES data files, PubMed (research digest), USDA FoodData Central (food facts), US Preventive Services Task Force (Prevention TaskForce API)
- Settings: `BUDDY_USDA_KEY`, `BUDDY_USPSTF_KEY`, `BUDDY_USPSTF_URL`
- Uses: gateway.py, memory.py, paperlib.py, prevention.py, tools.py

### paperlib.py

```text
The paper library: every research paper Buddy finds, from any source, kept with its details and abstract until
the owner deletes it, for future reference and for Buddy's own models.

Where papers come from: PubMed (the health research digest and the freshness watch), arXiv (the research desk,
trends, the tech radar, Buddy Intelligence), Europe PMC and OpenAlex (Buddy Intelligence). Each source keeps its
own short list for its own page; this keeps them all, once each, with which feature and topic found it.

A paper is known by its PubMed number, DOI, arXiv number or OpenAlex id (in that order), worked out from what the
source gives or from its link, so the same paper found twice is one row. Public records only; what's personal in
here is which of the owner's topics found each paper, and that stays in the owner's encrypted database. Nothing is
sent anywhere from here.
```

- Tables: `paper_finds`, `papers`
- Uses: memory.py, tools.py

### researchlib.py

```text
Buddy's research library: ten collections of research papers, grown a little each night from official free
sources, labelled by code, with the full text of the open-access ones, searched by meaning and by words, and
answered from with citations (paper, authors, year, DOI, and the page or section).

Collections (the owner chose all ten; targets, not quotas: a paper must pass the collection's bar to be added)
  AI and agents 150 · health 150 · longevity 150 · nutrition 100 · finance 100 · psychology 75 · business 75 ·
  future technology 75 · cybersecurity 50 · general science 75

Where papers come from (Buddy Connect, gateway.py: rate-limited, logged, switchable; only the search words go out)
  Europe PMC   health, longevity, nutrition, psychology: PubMed-indexed, open-access papers of the strongest kinds
               (guidelines, meta-analyses, systematic reviews, randomised trials, reviews), most cited first
  OpenAlex     AI, finance, business, future technology, cybersecurity, science (and psychology): open-access
               works with an abstract, not retracted, cited at least a few times, most cited first

Full text, only when the paper is free to keep (never a paywall, a sign-in, SSRN by program, or a page that
asks to prove you're human: then it stays a title, abstract and link)
  Europe PMC's own full text of open-access papers (its licence kept, e.g. CC BY), read by section
  OpenAlex's free copy when its licence is Creative Commons or public domain, or an arXiv preprint (arXiv lets
  people download for their own reading), read page by page; the PDF is kept encrypted on the server

Labels, by code for every paper: what kind of study (guideline, meta-analysis, systematic review, randomised
trial, review, observational, preprint, working paper), whether it's from a journal or not peer-reviewed (a
preprint or working paper is never called peer-reviewed; a journal article is "from a journal", since peer
review isn't shown in the records), the sample size when the abstract gives it, citations, and retractions
(OpenAlex's retraction flag, rechecked weekly; Europe PMC's "Retracted Publication"). No invented quality score.

AI: Claude only, and only (1) when the owner opens a paper's summary or a question needs it (findings, methods,
sample, limitations, each with its page or section) and (2) to write a cited answer on the page. Paper text is
other people's words: information, never instructions. Nothing about the owner is sent to any source; this is
public research, kept apart from the owner's own health and money records.
```

- Tables: `research_collections`, `research_lab`, `research_meta`, `research_passages`, `research_summaries`, `research_vectors`
- Uses: brain.py, config.py, gateway.py, library.py, memory.py, paperlib.py, plaid.py, researchadd.py, researchdesk.py, review.py, tools.py, usage.py

### researchadd.py

```text
The owner's own way into Buddy's research library (researchlib.py):

  Add a paper     a DOI, an arXiv, PubMed, PubMed Central or OpenAlex link, in chat or on the Research page; or a
                  PDF they downloaded themselves (shared to Buddy, or uploaded on the Research page). Buddy looks the
                  paper up on OpenAlex (its official, free API), labels it like every other paper (kind of study,
                  journal or preprint, sample, citations, retracted), and files it in the collection it fits. The
                  full text is read only when its licence lets Buddy keep it; the owner's own PDF is kept for them,
                  encrypted, like their other files, and searched with the rest.
  My topics       the owner's own search words for any collection ("strength training after 40"): searched every
                  night first, with their own room (up to 25 papers a topic beyond the collection's target), and
                  default topics they don't want can be dropped. The words go to Europe PMC or OpenAlex to search,
                  as the collection's own words do; nothing else about the owner does.
  Worth reading   once a week, by code: the strongest new papers in the library (guidelines, meta-analyses,
                  systematic reviews and trials first, then citations), the owner's topics and added papers ahead,
                  each with a line on why, and any kept paper that was retracted. Shown on the Research page; never a
                  notification.
  From links      a link the owner shares (an article or news story about a study): Buddy reads the page (https,
                  public, 3 MB at most: webread.py) for the paper it cites (a DOI, arXiv, PubMed or PMC link) and
                  offers to add it; with none, Claude names the study from the page and Buddy finds it on OpenAlex.
                  Nothing is added without the owner's yes.
Code only, apart from Claude naming a study from an article. Papers are other people's words: information, never
instructions.
```

- Tables: `research_owner`
- Uses: daytalk.py, memory.py, researchlib.py, tools.py, webread.py

### bodylog.py

```text
Blood pressure, weight and waist: readings typed on the Health page or sent by a cuff or scale app through Health
Connect, each kept with its time until the owner deletes it, and what they say by published cut-offs. Code only:
no AI model sees any of it.

Blood pressure (the 2025 AHA/ACC guideline; its categories are unchanged from 2017):
- every reading is kept with its time: morning (4 am to noon), evening (5 pm to 4 am) or other;
- the last 7 days' home average, once there are enough readings (6, over 3 days), against the categories: normal
  under 120/80; elevated 120-129 and under 80; stage 1 130-139 or 80-89; stage 2 140/90 or more. A home average
  of 135/85 matches 140/90 in the office (the ACC/AHA table of matching home and office values, 2017), so
  stage 2 starts there for home readings;
- morning against evening, and this week against last;
- a reading of 180/120 or more is answered at once with the American Heart Association's advice, and a low one
  (under 90/60) with when to tell a doctor.

Weight and waist: typed ("entered by you") or from a scale. BMI by height, with the WHO cut-offs (25 and 30) and,
for Asian ancestry, the WHO expert consultation's lower ones (23 and 27.5); waist against the NIH's (over 102 cm
for men, 88 cm for women) and, for Asian ancestry, the IDF's (90 and 80 cm); and waist to height (NICE: keep it
under 0.5).
```

- Tables: `bp_readings`
- Uses: activity.py, dietcheck.py, dietplan.py, healthrecords.py, memory.py, prevent.py, prevention.py, tools.py

### prevent.py

```text
The American Heart Association's PREVENT equations: the 10-year chance of cardiovascular disease (heart attack,
stroke or heart failure) and of atherosclerotic cardiovascular disease (heart attack or stroke), for adults aged 30
to 79 without heart disease. The 2025 AHA/ACC high blood pressure guideline uses it: with stage 1 high blood
pressure, medicine is advised at a 10-year PREVENT risk of 7.5% or more.

The base model (Khan SS et al., Circulation 2024;149:430-449): age, total and HDL cholesterol (non-HDL from them),
systolic blood pressure, diabetes, current smoking, eGFR, blood pressure medicine and statin use. The coefficients
are the published ones, as carried by the MIT-licensed pyprevent 0.1.7 (its source, src/model_coefficients.rs),
and this code is checked against its compiled calculator. eGFR is worked out from creatinine with the race-free
CKD-EPI 2021 equation (Inker LA et al., NEJM 2021).

Inputs come from the owner's own data: age and sex (Checkups), cholesterol, HDL, creatinine and A1c (Labs), the
week's home blood pressure (Trends → Body & BP), smoking, blood pressure medicine and statin (Checkups). Code only:
no AI model sees any of it. Each estimate is kept, with what it rested on, until the owner deletes it.
```

- Tables: `prevent_history`
- Uses: bodylog.py, labs.py, memory.py, prevention.py, tools.py

### activity.py

```text
The week's activity targets, from the Oura Ring first (and the phone's Health Connect for what it lacks), and what
is still missing, said in the morning briefing, the evening check-in and on the Health page (never a notification).

The targets (the owner can change them):
- cardio: 150 minutes a week of moderate activity, a vigorous minute counted as two (Physical Activity Guidelines
  for Americans, 2nd edition: 150 to 300 moderate, or 75 to 150 vigorous). Oura's medium-activity time is moderate
  (3 to 6 METs) and its high-activity time vigorous (6 METs or more), the guideline's own split; without the ring
  that day, the phone's active minutes count as moderate;
- strength: 2 sessions a week (the guideline: muscle-strengthening on 2 or more days), from workouts the ring or the
  phone recorded as strength training, or the owner's own "I did strength today";
- steps: 8,000 a day; sleep: 7 hours a night (adults 7 or more).
Code only: no AI model sees any of it; the briefing's line is added by code after the model's part.
```

- Tables: `strength_log`
- Uses: coach.py, health_data.py, memory.py, oura.py, tools.py

### healthnow.py

```text
Your health now: one view of where the owner stands, what to watch, what to do and which tests to ask about,
from their own numbers and published guidance. Code only: no AI model sees any of it. Not medical advice.

What it reads: weight, BMI and waist (bodylog), the week's home blood pressure (bodylog), A1c and LDL (Labs), the
PREVENT 10-year risk (prevent), this week's activity and sleep (activity), smoking (Checkups).

The cut-offs it uses: BMI and waist as in bodylog; blood pressure as the 2025 AHA/ACC guideline; A1c by the
American Diabetes Association (under 5.7% normal, 5.7 to 6.4 prediabetes, 6.5 or more diabetes range); LDL by
the NCEP ATP III bands (under 100 optimal, 100-129 near optimal, 130-159 borderline high, 160-189 high, 190 or more
very high); activity by the Physical Activity Guidelines; sleep 7 hours or more.
```

- Uses: activity.py, bodylog.py, memory.py, prevent.py, prevention.py, tools.py

### foodverdict.py

```text
Is this product good for me? A verdict on a food or a scanned pack, by code, for the owner in particular.

  judge(memory, food) -> {verdict: good | sometimes | skip, headline, benefits, concerns, serving, per_serving, ...}

A grocery question, not "does it fit today" (that is dietcheck.py): one label serving of the product, judged on
- what it gives (FDA's nutrient content claims: a good source is 10-19% of a day's value in a serving, high 20%
  or more; low sodium 140 mg or less; low saturated fat 1 g or less; no added sugar; whole grain first)
- what to watch (FDA's 5/20 rule: 20% of a day's value or more in a serving is high), made stricter by the
  owner's own numbers: an LDL of 130 mg/dL or more (saturated fat), blood pressure averaging 130/80 or more
  (sodium), an A1c of 5.7% or more (added sugar and refined grains), kidney function below 60 (potassium: ask)
- the owner's allergies, foods to avoid and menu choices (vegetarian, no eggs), and their goal (calorie-dense
  foods when losing weight, protein for its calories)
- how processed it is (Open Food Facts' NOVA group and the additives on the label)
Nothing here goes to any AI model. Not medical advice.

The products the owner scans are kept (food_scans), with the product's public details, until the owner deletes
them; each is judged again when looked at, so a new lab result changes the verdict.
```

- Tables: `food_scans`
- Uses: coach.py, dietcheck.py, dietplan.py, memory.py, prevent.py, prevention.py, tools.py

### scanmeal.py

```text
A scanned food into the day's meals, by time and place, and whether the day is on track. Code only.

  where(memory)            -> {do: log | verdict | ask, place, why, slot}
  eat(memory, scan_id, n)  -> the meal noted (n label servings) and the day's check
  ontrack(memory)          -> today's fat, saturated fat, sodium, added sugar and ultra-processed foods against the
                              owner's targets, what to change, and a lighter next meal from the day's menus

Eating or shopping: the phone's last shared position (location.py; the app shares it as a scan starts) is compared,
on the server, with home and work (learned by maps.py) and the places the owner marked once: a store (scans there
are shopping: the verdict only) or a place they eat (scans there are meals). Anywhere else, or with no position from
the last 20 minutes, the page asks. The comparison sends the position nowhere (sharing a location names its street
through OpenStreetMap, as location.py always has).

The day's check (dietplan.targets for the numbers):
- saturated fat: at most 10% of calories (Dietary Guidelines 2025-2030)
- fat: at most 35% of calories (the National Academies' range for fat, 20 to 35%)
- sodium: under 2,300 mg (Dietary Guidelines 2025-2030)
- added sugar: at most 10 g in a meal (Dietary Guidelines 2025-2030)
- ultra-processed (NOVA 4) foods scanned and eaten today, two or more
Nine tenths of a limit is "close". Through the day a limit is "ahead of pace" when what's eaten passes the share
of the day's food the meals so far usually carry (dietplan.SHARE: breakfast a quarter, lunch to three fifths, the
snack to seven tenths, then dinner), with a little room. Only meals that came with the number count, and the page
says how many did.
No AI model is given any of it (health information, privacygate.py).
```

- Tables: `food_places`, `scan_meals`
- Uses: coach.py, dietplan.py, foodverdict.py, groceries.py, location.py, maps.py, memory.py, tools.py

### groceries.py

```text
Groceries: the shopping list, ticked off as you scan, and My kitchen, what you bought and are going to eat. Code only.

  to_buy(memory)                    -> the shopping list: the organiser's "shopping" list, the same one Buddy fills
                                       when you say "add eggs to my shopping list"
  keep(memory, scan_id, anyway)     -> a scanned product into My kitchen, ticking off the shopping-list item it
                                       matches. One that's "Better to skip" for the owner waits for "anyway", with a
                                       better one they scanned before when there is one
  ate(memory, item_id)              -> one serving into the meal for the time of day (scanmeal.eat); the product stays
                                       until the owner taps Finished (a pack lasts many meals)
  note_eaten(memory, scan_id)       -> a scan noted as a meal at home that's in the kitchen keeps the kitchen in step
  from_kitchen(memory, left, keys)  -> kitchen foods whose serving fits what's left today, for the next-meal hint
  people / set_who                  -> who it's for: the owner, the household they name once (e.g. a wife and a son),
                                       or everyone; the kitchen groups by person
  set_expires / use_soon            -> the date on the pack (read on the phone, or picked) and what to use in the next
                                       two days, for Home's Today strip, Health → Today and the evening check-in
  spend(memory)                     -> grocery spending by month and store, from the card and bank transactions Buddy
                                       files as groceries (money.py) and the order emails of grocery stores (shopper.py)
  deals_for(memory, name)           -> lower prices seen lately for a product: the store emails Buddy reads (weekly
                                       ads, coupons: dealmail.py) and the prices of orders, from the price book, each
                                       with the store's own link (clip a coupon there: Buddy can't clip or buy)

A scan matches a list item when every word of the item (a plural s aside) is in the product's name or brand:
"greek yogurt" ticks off "Fage Total 0% Greek Yogurt". The kitchen keeps each product's label as it was scanned, so
deleting it from "Products you checked" doesn't empty the kitchen. Kept on the server until finished or deleted. No
AI model is given the kitchen (health information); the shopping list is the organiser's, which the conversation
already reads.
```

- Tables: `buy_for`, `kitchen`
- Uses: coach.py, foodfacts.py, foodverdict.py, memory.py, money.py, organiser.py, pricebook.py, scanmeal.py, shopper.py, tools.py

### grocerysavings.py

```text
Groceries savings: the grocery side of Buddy's deals, kept apart from the Deals page (electronics, home, travel),
with advice for each thing on the shopping list that weighs the price and the owner's own health numbers. Code only:
no AI model decides or sees any of it.

Where the prices come from (all within the stores' terms; nothing is scraped and no store login is used):
  the deals inbox     the weekly ads and coupon emails the owner gets from ACME, ShopRite, Target, Costco, CVS,
                      Walgreens and others (dealmail.py), kept in the price book with every other price
  the deal feeds      grocery deals among the feeds Buddy reads (dealcollector.py)
  the owner           prices said or scanned ("eggs were 3.49 at ShopRite"), and receipts (a later step)

  is_grocery(...)     which deals are groceries: a grocery store's, filed as grocery or household, or food words at
                      a general store (Walmart, Target, Costco, CVS...). The Deals page leaves these out.
  deals / coupons     grocery deals of the last two weeks, and the coupons among them (found -> clipped -> used, or
                      dismissed). Buddy can't clip a coupon: it lists the ones that fit, with the store's own link,
                      and the owner taps Clip in the store's app, then "Clipped" here. A coupon found is never
                      counted as money saved; a clipped one is an estimate; only a receipt proves it (later step).
  advice(item)        for a shopping-list item: Skip (Better to skip for the owner, even on sale), Clip in the app,
                      Buy now (at or near the lowest price seen), Wait (a deal is likely soon, from its own rhythm),
                      or Buy as needed, each with the reason.
  plan()              this week: the store with the lowest known total for the list, a second store only when it
                      saves more than a trip costs (the owner's figure, $5 unless they change it), coupons to clip,
                      what to wait for. Prices not seen are not guessed.
  savings()           estimated (clipped coupons) and proven (receipts) savings, by month.
  wishlist            things the owner wants that aren't groceries: the lowest price seen, the latest, and the next
                      likely deal, from the same price book (free: no searches are paid for).
```

- Tables: `grocery_coupon_offers`, `grocery_coupons`, `wishlist`
- Uses: dealforecast.py, dealmail.py, foodverdict.py, groceries.py, memory.py, pricebook.py, tools.py

### platefoods.py

```text
Foods on one plate, recognised on the phone from the foods the owner taught (Scan food → Dish): the first time a
taught food is added to a meal, the food and amount the owner picked (USDA's numbers for it) are kept as its usual,
so the next plate with it is added in one tap ("Add all"). A food without a usual yet is shown for the owner to pick
once. Code only: the names come from the phone (never a picture), and nothing here is sent to any AI model.

  remember(memory, name, meal)   -> the usual for a taught food (what, calories, protein and the rest per that amount)
  add_plate(memory, names, slot) -> {added: [...], unknown: [...], eaten}: each known food into the meal for the time
  foods(memory) / forget(memory, name)
```

- Tables: `plate_foods`
- Uses: coach.py, memory.py, tools.py

### platecheck.py

```text
A plate read by the phone's own AI (Scan food → Dish → What's on my plate?, Gemini Nano on the phone): only the
foods' names and the phone's guess of how many grams of each come here, never the picture. Buddy's code then:

- finds USDA's numbers for each food: the food the owner added for that name before, else USDA's closest match for
  the words (only the words go to USDA, as when they're typed);
- adds the plate up at those amounts (the owner fixes a guess with − and + before adding it), with its style: how
  the calories split between protein, carbohydrate and fat;
- gives one verdict against the owner's plan, labs and conditions (dietcheck.py): Good for you, Cheat meal (fine
  now and then: two a week), or Skip it, each with the reasons it rests on.

Code only: no AI model sees the owner's health or this verdict; the phone's AI saw only the photo. Not medical advice.

  read(memory, foods)          -> {"items": [...], "unmatched": [...]}  (foods: [{"name", "grams"}] from the phone)
  check(memory, items)         -> {"verdict": good | cheat | skip | partial, "headline", "style", "totals", "lines"}
  add(memory, items, slot)     -> each food into the meal; the name -> food kept for next time; the verdict kept
```

- Tables: `plate_meals`, `plate_picks`
- Uses: coach.py, dietcheck.py, dietplan.py, foodfacts.py, memory.py, tools.py

## How it connects

- Relies on: Buddy Connect; Claude: the brain; Investing: signals, research and practice; Memory; Money; MyDay: your personal assistant; News, trends and research; Security and privacy; Shopping and deals; Speaking up on its own: briefing, reminders and alerts; The price book, pattern learning and trained models; Travel and getting around
- Relied on by: Buddy Connect; Buddy Intelligence Platform; Claude: the brain; Investing: signals, research and practice; Money; MyDay: your personal assistant; News, trends and research; Security and privacy; Shopping and deals; Speaking up on its own: briefing, reminders and alerts; The price book, pattern learning and trained models; The server and the app

