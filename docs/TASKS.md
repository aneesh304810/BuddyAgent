# Tasks Buddy does for you

On 27 December 2026 the owner chose that Buddy finishes real tasks for them, start to end, after **one yes per
task**: calls to companies, web forms and bookings, messages and email. **Nothing that costs money.** Before that,
Buddy prepared things and the owner pressed the last button.

## The rule, in one place

1. You ask ("my refund never came, sort it out", "book me in with Dr Lee on that page", "tell Neha I'm late").
2. Buddy says exactly what it will do: who it calls or which page, what it will say or send, and every detail
   about you it will give.
3. You say yes once. The yes is read by Buddy's code from your own next message; no AI model can approve
   anything, and a yes heard through Listen-in doesn't count.
4. Buddy finishes the task and reports back with proof: what was agreed or what the site confirmed, any
   reference number, and a screenshot for a form.
5. It is written down under **Done for you** (MyDay, and "what have you done for me?" in chat).

A no, or no answer within 15 minutes, means nothing is sent.

## What Buddy does

| Task | How | What the one yes covers | Where it stops and asks again |
|---|---|---|---|
| **A problem with a company** (a refund, a late or missing delivery, a wrong bill, a return, a booking change) | A phone call (`phone_call`, kind `service`): Buddy gets through the menu, waits on hold and speaks to the person itself. Up to 45 minutes | The goal, and each detail it may give, listed in the question (your name, callback number, an order or booking number, the email on the account) | It accepts only what the goal asks for. Any other offer (store credit instead of a refund, part of the amount, a fee, a new plan) is noted and waits for you |
| **Appointments, tables, questions** | A phone call (kinds `appointment`, `reservation`, `question`) | As before: see [CALLS.md](CALLS.md) | A deposit or a card to hold a table: Buddy never gives one |
| **A web form or booking** | Buddy's own browser on the server (`browse`). It fills the form and shows you a screenshot with the answers | Sending that form, and pressing the Next, Continue and Confirm buttons that follow, to the end | A later page wants something about you that you haven't seen, or has a box to tick: then no button on that page is pressed, whatever it is called (checked in code against the values you approved); after 8 buttons; a login; a captcha |
| **A message or an email** | Your own WhatsApp, Messages, Telegram or Signal reply, or your Gmail | The exact text to that person | Every message is its own yes |
| **Cancelling a subscription** | The cancel service, unchanged: see [MONEY.md](MONEY.md) | One cancellation | Each is its own yes |

## What Buddy never does, whoever asks

- **Spend money:** it never pays, buys, checks out, transfers or trades, and never agrees to a fee. The browser
  refuses to press a button that pays or buys, in the browser's own code; a call ends rather than agree to one.
- **Give secrets:** a card or account number, a Social Security number, a password, a security answer or a
  one-time code. On a service call the details you list are checked in code before anyone is called: a number
  shaped like a payment card that passes the card check digit is refused even if it is called an order number.
- **Speak for you to a bank or card company:** they verify the account holder only. Buddy gets a person on the
  line and rings you (`hold_connect`).
- **Type a password or log in** to a site, upload a file, or get around a captcha or a "you look like a bot" page.
- **Send a form by pressing Enter.** On a page with a sending button, Buddy's code leaves Enter out: only the
  button sends, after your yes.
- **Pretend to be you.** On calls it says it is your assistant, and that it is an AI if asked.

## Done for you

Each finished task is kept once (`donefor.py`): what it was, when, Buddy's note of the outcome, a reference
number when one was said or shown (found by code), the page a form was sent on and its screenshot. MyDay's
**Done for you** card shows the last 7 days; chat answers "what have you done for me?", "did that go through?"
and "what's the reference number for the refund call?" (`done_for_you`). Kept 180 days.

Only things that went out are recorded. The outcome is Buddy's own note from the call or the page: the
company's confirmation email is the record.

## What hasn't been tested

The code is tested against stand-ins for the phone line and the browser. No real customer-service call and no
real multi-page booking has been run yet: the first ones are on your server. Start with something small.
