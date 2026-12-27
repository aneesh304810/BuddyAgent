# MyDay: your personal assistant (`myday.py`, `web/myday.html`)

MyDay sits in the app's menu above Health, right under Home. It is Buddy as your personal manager and assistant: everything due
and planned, from every part of Buddy, organised; a plan for the day; the email that needs you; and each trip as
a whole plan. Buddy never books, pays or replies for you: it organises, plans, advises and reminds.

## Today
- **The hand-over:** a greeting, the weather (where you are, or where your trip is), and **Plan my day** /
  **Plan tomorrow**: Claude writes the plan as a personal assistant would (priorities, a realistic schedule with
  times, what to prepare, a few specific suggestions).
- **Top priorities:** overdue first, then what has a time, then money.
- **Your plan for today:** fixed times (calendar, appointments, flights, tours) stay; the rest (a bill to pay, a
  trip to-do, a task) gets a suggested slot in your free hours.
- **Needs you:** email asking you to reply or marked urgent, forwarded bookings waiting for your yes, card
  matches to confirm. A payment confirmation ("We've received your payment", "Your bill payment of $1,000.00 was
  made", "Your credit card payment is scheduled") is nothing to do and never shows here; a payment that failed or
  was returned does.
- **Email that needs you,** grouped Family, Work, Finance, Home, Kids & school, Travel, Health: urgent ones (the
  email manager's judgement or your rule for the sender), anyone asking you something, and everything from the
  people you follow: those Buddy knows as family or work (confirmed in your circle) and anyone you pin ("always
  show Suvro's email", "1800WHK Updates"). Tick one off and it goes. The last three days.
- **Heads-up:** the trip that starts tomorrow (pack tonight), when to leave for the airport, overdue things,
  what tomorrow starts with. **Buddy is handling:** the flights it tracks, the bills it watches, the trips it plans.
- **Done for you:** what Buddy finished on your behalf in the last 7 days (calls it made and what was agreed,
  forms and bookings it sent, emails and messages), each after your yes, with any reference number and the page
  it was sent on. See [TASKS.md](TASKS.md).
- **Everything due today** with a short piece of advice for each, worked out by code (pay the full statement
  balance; overdue: pay today and ask them to waive the fee; a medical appointment: bring your ID, insurance card
  and a list of your medicines).

## Week and Month
Every dated thing by day: reminders, calendar events, appointments and documents ending (from your email), bills
and card payments (overdue ones on today; one with a payment confirmation in your email since its statement
shows as paid, ticked, and isn't a priority), subscription renewals, 0% promotions ending, promises, tasks, trips and
their to-dos. The week shows how busy each day is and **Plan my week**; the month is a calendar (tap a day; trip
days underlined) with the whole month listed below.

## Trips
Built from your booking emails, including ones forwarded to you (Neha's forwards of Hilton, GetYourGuide or
EgyptAir confirmations): the forwarded part is read in full, with its PDF tickets and vouchers, by Claude only.
A forward from someone Buddy doesn't know yet waits for your yes ("They're mine: add them"); your own addresses
and people confirmed in your circle are trusted. Confirmation numbers are found by code; card and account numbers
are masked before Claude reads anything. Flights Buddy already found and tracks join the same trip, once.

A trip runs from the flight out from home to the flight back home (or bookings close together without flights).
**Home** is what you told Buddy ("my home airport is EWR"), else the airport nearest your home on the map, else
the airport of your own flights in your time zone, else where your trips start and end or where you spend the
time between flights; never just the first flight's origin, which may be the far end of a trip. Newark, JFK and
LaGuardia are all New York; "Abu Dhabi (AUH)" is read as the city. A change of planes isn't a stop. A flight
home from far away (Kochi → Abu Dhabi → New York) is its own short trip, not the start of the next one. Bookings
from the trip's emails inside its dates join it; a reservation Buddy found elsewhere joins only when it's in one
of the trip's cities, and a health-related one (a doctor, a lab, Optum) never does: it shows on its day as a
private appointment. For each trip:
- **Day by day:** flights (times, terminal, seat), check-in and check-out, tours (time, meeting point), the
  night's stay, free days, and **nights with nowhere to stay** flagged.
- **To do,** each with the day to do it by: passports (6 months' validity is common), entry and visa rules for
  each passport, online check-in (about 24 hours before), when to leave for the airport, free-cancellation
  deadlines, paying at the hotel, the ride from the airport when none is booked, travel insurance when none is in
  your email, a stay for each night. Tick them off.
- **The advice** (Claude with web search; safety, visas and health notices from official sources only: the State
  Department's advisory and country page, the US embassy, the CDC's travel health page, the destination's own
  e-visa site):
  - **Travel agent:** what still needs booking or arranging, and by when.
  - **Guide:** what to see, eat and do in the free time and around each stay, fitted to your taste, by day and city.
  - **Safety and security:** the advisory level, emergency numbers, the embassy, scams, areas or times to avoid,
    tips for each place on the itinerary, health precautions (public advice).
  - **Getting around:** for each airport arrival and city, the cheapest option travellers' reviews rate well
    (metro, bus, train, a ride-hailing app that works there, an official taxi), its typical price in the local
    money and in dollars, and a tip (how to pay, touts and unmetered taxis to avoid).
  - **Dishes to try** (8 to 12, must-try first): each with its local name, what it is (ingredients, taste,
    texture), how and when it's eaten, where to try it, the typical price, whether it's vegetarian, what it contains
    (meat, fish, dairy, egg, gluten, nuts, sesame), how spicy, and a tip for ordering or eating it. "Not for you"
    marks a dish that doesn't fit your diet plan's choice (eggs, fish or meat): worked out on your server, never
    sent to any AI. Each day says which dishes to try at that day's places.
  - **Food adviser:** under each day of the itinerary **Eat today**: the must-try
    places, cheapest well-reviewed first (a lunch near that day's sights, a dinner near the stay, and a breakfast,
    coffee, street food or dessert stop where it's special), each with **the dish to order there**, the rating and
    where it's from, the price per person and the area; a place the advice didn't give a day goes to the day whose
    sights are nearest, else to the day with least to eat. Plus food and water tips.
  - **Money plan:** today's rate; the cheapest way to get cash (change dollars in the US, change cash there, or
    an ATM there with your debit card), each with what it really costs and a verdict; which of your cards to pay
    with (no foreign transaction fee, as its issuer's own page says) and which bank's card to use at ATMs; always pay in
    the local money (say no to "pay in dollars?"); how much cash to carry. Your card and bank names and their
    published fees go to Claude, never numbers, balances or limits.
  - **Money and customs,** and a **packing list** for the forecast and the activities (tick as you pack).
  - **What research says:** the strongest papers in your research library for travellers (jet lag, staying
    well), picked by code and cited; the health advice rests on them.
  Advice made before a new part was added (restaurants by day, transport, the money plan) is remade on the next
  round, and the trip shows "tap Refresh the advice" until it is.
  Buddy's own intelligence goes in: your learned taste, the research library, the forecast, and the debt engine
  for money advice (a card payment says what paying in full saves in interest). Made once a trip is within 45
  days, again whenever its bookings change, refreshed weekly ahead of it and every 3 days in its last two weeks
  and during it (advisories, openings and events change). Claude is told the places, dates and bookings; never
  confirmation numbers or travellers' names.
- **Ratings and times to leave** (with a Google Places key, and Tripadvisor or Yelp if set: KEYS.md 5e and 5f;
  official APIs only): each guide pick and food place has its sources' links, and **Ratings** reads today's
  ratings live from each, side by side (Google 4.7 (180,000) · Tripadvisor 4.5, #1 of 400 things to do in Giza),
  each with its own name and link. Each day with
  sights gets a plan: the time to be at each sight (its opening time, or the best time reviews give: before the
  crowds and the heat), the travel time from your stay (Google Routes with traffic, else estimated from the
  distance) and the **time to leave**; then the next sight after the visit. **Lunch near the sights** and **dinner
  near your stay**: the cheapest places reviews rate well (4.2 or more on 100 or more reviews), every source merged.
  On the day, 15 minutes before: "Leave by 07:15 for Giza Pyramids: about 35 min by car with traffic, to be there
  at 08:00, when it opens." Only public names and the places' own locations go to these services; your stay's
  location goes rounded (about 100 m for travel times, about 1 km for dinner nearby); never your phone's position.
  The ratings and opening hours are read live when the plan is made and when you tap Ratings; what's kept follows
  each source's terms: Google, a place's ID (and where it is, 30 days); Tripadvisor, a place's ID; Yelp, its answers
  for 24 hours. X/Twitter isn't used: its
  official search API is paid monthly; Claude's web search still sees public posts search engines show.
- Tapping **Refresh the advice** or **Plan my day** is your own request, so it runs even while Buddy's background
  AI work is paused for the month's pace.
- **Near a good place:** on a trip day, when your phone is within about 600 m of one of the guide's places (food
  around mealtimes, sights and things to do from 8 am to 10 pm), Buddy tells you: "Hungry? You're 150 m from
  Koshary Abou Tarek (4.5 on reviews, EGP 80): the classic." Each place once a trip, at most one an hour and 5 a
  day. Where you are stays on your server; places without a location in the advice are looked up once on
  OpenStreetMap by their public name only.
- **Documents (in your vault):** the tickets and vouchers attached to the trip's booking emails are kept
  encrypted in your library's vault (with travel documents life memory already files: visas, insurance). **Open**
  is your yes to unlock one; it opens in the phone's browser for 10 minutes.

**On travel days Buddy speaks up, in the app:** the evening before you leave (from 6 pm): tomorrow's first
bookings, what's still to do, the packing left, the advisory. Each morning of the trip (from 7 am): the day's
plan, tonight's stay, the guide's picks for the day or the city, a safety tip and the emergency number, today's
to-dos. About two hours before each booked thing: where to be.

## Meals and water (Today)
Worked out by code on your server from your Oura Ring, your day and your diet plan (Health → Diet: USDA numbers,
your cuisines); no AI model sees any of it. Not medical advice.
- **Your meals today:** breakfast, lunch, a snack and dinner, each with a time and what changed and why. After a
  short or restless night (under 6 hours, or a sleep score or readiness under 70): a protein-first breakfast, more
  of the day's food earlier, dinner earlier (3.5 hours before your usual bedtime) and lighter, and the last coffee
  8 hours before bed. A very active day (30% over your usual active calories, or 45 minutes of medium or vigorous
  activity): 10% more food and protein after the workout; a quiet day: a little less. A meeting over lunch moves
  lunch to a free slot; a flight: eat before you leave and pack snacks; dinner out: what to choose there; on a
  trip: your trip guide's food picks for that city. Times follow your usual wake and bed times from Oura.
- **Water:** today's target with its reasons (about 3.0 L from drinks for men and 2.2 L for women, from the
  National Academies; more for the day's activity, heat over 25 °C, and a flight), what you've had, and whether
  you're on pace. Tap **+ Glass** or **+ Bottle**. A fluid limit from your doctor, set on the card, wins; with
  very low kidney function in your labs (an eGFR under 30) Buddy sets no target and sends no reminder until you
  set your doctor's limit.
- **Water reminders** come only when you're 400 ml or more behind the day's pace, while you're awake (your usual
  wake time to an hour before bed), never in a meeting or around a flight, at least 90 minutes apart, at most 6 a
  day. Buddy learns when you want them: three in a row without a glass after them and it waits 3 hours; an hour
  of the day where the last three went unanswered gets none. Your thumbs on them quiet them too.

## Plans in your messages
Buddy reads every chat message you get (Messages, WhatsApp, Signal, Telegram) and booking notifications for
sessions, classes, appointments and meet-ups: "Neha or Aneesh meets Yohan at 10 am on Tuesday". Claude reads them
(personal details go to Claude only; anything about health is cut out first), with what Buddy already knows about
the people, so once Buddy knows Yohan is your strength trainer, "meets Yohan" is strength training. Tell Buddy
who people are ("Yohan is my strength trainer", "Dr. Rao is our dentist"): its code keeps it, plans with them
become that kind (a workout, a visit), and anyone who isn't about your health goes into Buddy's memory for reading
new messages. Who your doctors are stays with Buddy's code only.
- **Whose is it?** When a message leaves it open, Buddy asks once ("Is it you or Neha?"); answer "me" or a name.
  The same person, weekday and time answered the same way twice is decided by itself after that. Someone else's
  (Advaitha's slot) is remembered without reminders.
- **Reminders:** the evening before (from 7 pm) and an hour before. It's on MyDay's day too.
- **Did you go?** Half an hour after it ends. A yes: done in MyDay; a strength session counts in Health's week
  (with Oura's workout when the ring saw it); a doctor, dentist or lab visit is kept in Health as attended
  (private, never put in Buddy's memory for Claude); anything else goes into Buddy's memory so it learns your
  routine. "Neha went" makes it Neha's; a no is noted as missed. You can also just say "I went to strength
  training", "I didn't go to the swim class", or tick it in MyDay.
- Promises found in messages are labelled as reminders (not travel). A plan that was noted before as a promise
  becomes one plan.

## Just tell Buddy
Water, meals, weight and blood pressure can be said instead of tapped. Buddy's own code reads these words before
any AI model would, and logs them where the pages do. The words aren't kept in the conversation that later turns
send to Claude.
- **Water:** "hey, I drank water" (a glass, 250 ml), "two glasses", "a bottle", "750 ml", "1.5 liters"; "how much
  water have I had?"; "undo the last water"; "stop / start the water reminders". When Buddy reminds you ("Tell me
  when you've had it"), a plain **yes** or **done** in the next hour logs a glass; **not yet** leaves it.
- **Meals:** "I had the suggested lunch"; "I ate oatmeal and eggs for breakfast" (each food with its usual numbers
  if you taught it with Scan food, else the diet plan's USDA dish, else just the name); "I had dinner" (Buddy asks
  what); "skipped lunch"; "what should I eat for dinner?". About an hour after each meal's time, if nothing is
  logged and you're not in a meeting, Buddy asks once: "Did you have lunch?". Answer "yes, the suggested one" or
  name the foods. A meal whose last three questions went unanswered isn't asked about again until you say "ask me
  about meals again"; "stop asking about meals" stops them all.
- **Body:** "I weigh 82 kg" (or 180 lb), "my blood pressure is 128 over 82, pulse 70" go to Health's body log; a
  very high reading gets the American Heart Association's advice at once.
- **Everything else in MyDay** works in conversation too: "I paid the Cloudflare bill", "the Optum one isn't
  travel", "Chase emails go in Finance", "my home airport is EWR", "plan my day", "what needs my attention".
  Something you say about one item is made at once; a rule it could teach is still asked first.

## Your feedback, and what Buddy learns from it
Every item has a tick (done) and **⋯**: Hide, Not part of a trip (bookings), and for email Not urgent, Hide, Move
to another group, Always show this sender. A trip's bookings have **Not part of this trip**. The item changes at
once. When the correction could apply to more than that one item, Buddy words a rule and **asks first**: "Treat
emails from chase.com that say 'your autopay amount changed' as not urgent from now on?", "Never add bookings
with 'optum' to your trips?", "Always put email from neha.s@gmail.com in Family?", "Hide things like 'cloudflare
bill' from MyDay from now on?". Only a yes makes it a rule; a no is remembered, so it isn't asked again.
**What Buddy learned from you** (at the end of Today) lists each rule with the days it was used, and Undo.

From 6 pm, Today asks **How did MyDay do today?** Answer in your own words ("the Optum one isn't travel", "Chase
payment emails aren't urgent", "my home airport is EWR"), or tap All good. The same works in chat. Buddy's code
finds the items you name and what you want done; each one waits for your yes (and may lead to a rule, asked in
turn). When code can't place it and you wrote nothing about health, Claude reads it with the day's items (health
items only as "a private appointment") and suggests the corrections, still each waiting for your yes. Anything
about health is read by code only. Your words, corrections and rules stay on your server; feedback is kept a
year.

## In conversation
"What's my day", "plan my week", "how does my month look", "what needs my attention", "any urgent email",
"plan our Egypt trip", "what should we do in Cairo on the free day", "is Cairo safe at night", "always show
Suvro's email" -> the my_day tool. API: `GET /api/myday?view=today|week|month|trips|trip|email`,
`POST /api/myday` (done, advise, plan, refresh, approve, reject, pin, unpin, home, correct, put_back, answer,
undo_rule, review); `GET /api/myday?view=learn`. In chat: "that Optum thing isn't travel" (feedback), "what
have you learned" (learned), "undo that rule".

## Privacy
Health stays private from every AI model (the Privacy Gateway): in a plan Claude writes, a medical appointment is
only "a private appointment" with its time, and a health email is "a private email". MyDay's own page shows you
everything. Trip bookings and their advice are deleted 90 days after the trip ends.
