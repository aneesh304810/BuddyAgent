// Buddy money dashboard: one period at a time, every number from the server; tap anything to drill down.
// Category -> type -> shop -> each transaction; also by card or account, month, and transfer recipient.

const params = new URLSearchParams(location.search);
// The app's look (Settings → Look): light is the buddylabs.io website's style; remembered for next time.
function storageGet(k) { try { return localStorage.getItem(k); } catch { return null; } }
function storageSet(k, v) { try { localStorage.setItem(k, v); } catch {} }
if (params.get("token")) storageSet("buddyToken", params.get("token"));
const token = params.get("token") || storageGet("buddyToken") || "";
if (params.get("token") && storageGet("buddyToken") === token) history.replaceState(null, "", location.pathname);

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (v) => v == null ? "–" : (v < 0 ? "−" : "") +
  (Math.abs(v) >= 100 ? "$" + Math.round(Math.abs(v)).toLocaleString() : "$" + Math.abs(Number(v)).toFixed(2));
const COLORS = { needs: "var(--needs)", wants: "var(--wants)", fees: "var(--fees)", family: "var(--family)",
  sent: "var(--sent)", save: "var(--save)", left: "var(--left)" };
let data = null, period = storageGet("moneyPeriod") || "last_month";

async function api(path, body) {
  const res = await fetch(path, body ? { method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : { headers: { Authorization: `Bearer ${token}` } });
  if (!res.ok) {
    let msg = res.status === 401 ? "This page needs your Buddy link: open it from the Buddy app." : `Error ${res.status}`;
    try { msg = (await res.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  return res.json();
}

async function load(p) {
  period = p; storageSet("moneyPeriod", p);
  $("main").innerHTML = '<p class="muted">Loading…</p>';
  try { data = await api(`/api/money/dashboard?period=${encodeURIComponent(p)}`); render(); }
  catch (e) { $("main").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

function periodsBar() {
  const all = data ? data.periods.map((x) => [x.id, x.label]) : [["last_month", "Last month"]];
  if (period.startsWith("month:") && !all.some(([id]) => id === period)) all.unshift([period, data ? data.label : period]);
  $("periods").innerHTML = all.map(([id, label]) =>
    `<button class="chip${id === period ? " on" : ""}" data-p="${esc(id)}">${esc(label)}</button>`).join("");
  $("periods").querySelectorAll(".chip").forEach((b) => b.onclick = () => load(b.dataset.p));
}

function card(title, inner, note = "") {
  return `<section class="card"><h2>${esc(title)}</h2>${inner}${note ? `<p class="muted">${note}</p>` : ""}</section>`;
}

function barRow(name, amount, max, opts = {}) {
  const pct = max ? Math.max(2, (100 * amount) / max) : 0;
  const tick = opts.usual && max ? `<i class="tick" style="left:${Math.min(100, (100 * opts.usual) / max)}%"></i>` : "";
  const change = opts.change == null ? "" : `<span class="${opts.change > 10 ? "up" : opts.change < -10 ? "down" : "muted"}">${opts.change > 0 ? "+" : ""}${opts.change}%</span>`;
  return `<div class="row" ${opts.attrs || ""}><span class="name fixed">${esc(name)}</span>
    <span class="barwrap"><span class="bar" style="width:${pct}%;background:${opts.color || "var(--accent)"};display:block"></span>${tick}</span>
    <span class="amt">${money(amount)}</span>${change}</div>`;
}

function render() {
  const d = data;
  $("label").textContent = "· " + d.label;
  periodsBar();
  const t = d.transfers, parts = [];
  // KPIs
  parts.push(`<div class="kpis" style="margin-bottom:12px">
    <div class="kpi"><span>Came in</span><b>${money(d.income)}</b></div>
    <div class="kpi"><span>Spent</span><b>${money(d.spent)}</b></div>
    <div class="kpi"><span>Kept (with savings)</span><b>${money(d.left_over)}</b></div>
    <div class="kpi"><span>Saved</span><b>${d.savings_rate == null ? "–" : d.savings_rate + "%"}</b></div>
    <div class="kpi"><span>Could save a year</span><b style="color:var(--good)">${money(d.possible_yearly_savings)}</b></div></div>`);
  // all the connected accounts and net worth
  const acc = d.accounts;
  if (acc && acc.accounts) {
    const g = acc.groups, tt = acc.totals;
    const row = (x, right) => `<div class="row" style="cursor:default"><span class="name">${esc(x.name)}${x.last4 ? " ••" + esc(x.last4) : ""}
      <small class="muted"> ${esc(x.institution || "")}</small></span><span class="amt">${right}</span></div>`;
    const sect = (title, xs, fn) => xs && xs.length ? `<p class="muted" style="margin:10px 0 2px">${title}</p>` + xs.map(fn).join("") : "";
    parts.push(card(`Your accounts · net worth ${money(tt.net_worth)}`,
      `<div class="kpis" style="margin-bottom:6px">
        <div class="kpi"><span>Cash</span><b>${money(tt.cash)}</b></div>
        <div class="kpi"><span>Investments</span><b>${money(tt.investments)}</b></div>
        <div class="kpi"><span>Cards owed</span><b>${money(tt.cards_owed)}</b></div>
        <div class="kpi"><span>Loans owed</span><b>${money(tt.loans_owed)}</b></div></div>` +
      sect("Cash", g.cash, (x) => row(x, money(x.balance))) +
      sect("Investments", g.investments, (x) => row(x, money(x.balance))) +
      sect("Cards", g.cards, (x) => row(x, money(x.owed) + " owed")) +
      sect("Mortgages and loans", g.loans, (x) => row(x, money(x.owed) + " owed") +
        ((x.rate != null || x.next_payment) ? `<p class="muted" style="margin:-4px 0 6px">${[x.rate != null ? x.rate + "% " + esc(x.rate_type || "") : "",
          x.next_payment ? "next payment " + money(x.next_payment) + (x.next_due ? " on " + esc(x.next_due) : "") : ""].filter(Boolean).join(" · ")}</p>` : "")) +
      (acc.note ? `<p class="muted" style="margin-top:8px">${esc(acc.note)}</p>` : "")));
  }
  // credit score and anything new on the credit report
  const cr = d.credit;
  if (cr) parts.push(creditCard(cr));
  // cash flow of the accounts the pay lands in
  const cf = d.cash_flow;
  if (cf && (cf.in.total || cf.out.total)) {
    const line = (label, v, strong) => v ? `<div class="row" style="cursor:default"><span class="name">${strong ? "<b>" + esc(label) + "</b>" : esc(label)}</span>
      <span class="amt">${strong ? "<b>" + money(v) + "</b>" : money(v)}</span></div>` : "";
    const o = cf.out;
    parts.push(card(`Cash flow · ${cf.left >= 0 ? "kept" : "short"} ${money(Math.abs(cf.left))}`,
      `<p class="muted" style="margin:0 0 2px">Came in</p>` + line("Salary", cf.in.salary) + line("Other income", cf.in.other) +
      line("Total in", cf.in.total, true) +
      `<p class="muted" style="margin:10px 0 2px">Went out</p>` +
      line("Credit card bills", o.card_payments) + line("Housing (mortgage, rent)", o.housing) +
      line("Family and money sent abroad", o.family) + line("Sent to people (Zelle and others)", o.people) +
      line("To savings and investments", o.savings) + line("Debit card and account spending", o.debit_spending) +
      line("Total out", o.total, true) +
      (cf.card_bills && cf.card_bills.length ? `<p class="muted" style="margin-top:8px">Card bills paid: ${cf.card_bills.map((c) =>
        esc(c.card) + " " + money(c.paid)).join(" · ")}</p>` : "")));
  }
  // money flow
  const flow = [["Needs", d.split.needs, "needs"], ["Wants", d.split.wants, "wants"], ["Fees", d.split.fees, "fees"],
    ["Family support", t.family, "family"], ["Sent to people and abroad", t.to_people + t.abroad + t.other, "sent"],
    ["Savings", t.to_savings, "save"]];
  const used = flow.reduce((s, f) => s + (f[1] || 0), 0);
  const total = d.income && d.income > used ? d.income : used;
  if (d.income && d.income > used) flow.push(["Not spent", d.income - used, "left"]);
  parts.push(card("Where your money went", `<div class="stack">${flow.filter((f) => f[1] > 0).map((f) =>
      `<span title="${esc(f[0])}" style="width:${(100 * f[1]) / total}%;background:${COLORS[f[2]]}"></span>`).join("")}</div>
    <div class="legend">${flow.filter((f) => f[1] > 0).map((f) => `<span><i style="background:${COLORS[f[2]]}"></i>${esc(f[0])} ${money(f[1])}</span>`).join("")}</div>`));
  // categories
  const maxCat = Math.max(...d.categories.map((c) => Math.max(c.total, c.usual_per_month || 0)), 1);
  parts.push(card("Spending by category", d.categories.map((c, i) => barRow(c.label, c.total, maxCat,
      { usual: c.usual_per_month, change: c.change, color: COLORS[c.group] || "var(--accent)", attrs: `data-cat="${i}"` })).join("")
      || '<p class="muted">No spending in this period.</p>', "The thin mark = your usual month. Tap a category to drill down."));
  // trend
  parts.push(card("Six-month trend", trendSvg(d.trend), "Tap a month to open it."));
  // cards and accounts
  const maxAcc = Math.max(...d.cards_used.map((c) => c.total), 1);
  parts.push(card("By card and account", d.cards_used.map((c, i) => barRow(c.card, c.total, maxAcc, { attrs: `data-acc="${i}"` })).join("")
      || '<p class="muted">No card spending.</p>',
    d.house_by_card.length ? "House expenses paid with: " + d.house_by_card.map(([k, v]) => `${esc(k)} ${money(v)}`).join(", ") : ""));
  // transfers
  if (t.recipients.length || t.to_savings) {
    const kinds = { person: "to a person", abroad: "abroad", family: "family support", other: "transfer" };
    parts.push(card("Transfers", t.recipients.map((x, i) => `<div class="row" data-rec="${i}"><span class="name">${esc(x.to)}
        ${x.note ? `<span class="muted"> · ${esc(x.note)}</span>` : ""}</span><span class="tag">${esc(kinds[x.kind] || x.kind)}</span>
        <span class="amt">${money(x.total)}</span></div>`).join("") +
      (t.to_savings ? `<div class="row" data-sav="1"><span class="name">Your savings and investments</span><span class="tag">savings</span><span class="amt">${money(t.to_savings)}</span></div>` : ""),
      t.questions.length ? "Buddy asks: " + t.questions.map(esc).join(" ") : ""));
  }
  // subscriptions
  const subs = d.subscription_tracker;
  const sameKind = (s) => (s.flags || []).find((f) => f.startsWith("same kind as "));
  parts.push(card(`Subscriptions · ${money(d.subscriptions.monthly)} a month`, subs.map((s) => `<div class="row" data-merchant="${esc(s.service)}">
      <span class="name">${esc(s.service)}${["new", "unsure"].includes(s.status) ? ' <span class="tag">to decide</span>' : ""}${sameKind(s) ? `<small class="muted" style="display:block">${esc(sameKind(s))}: keep both?</small>` : ""}</span>
      <span class="muted">next ${esc(s.next)}</span><span class="amt">${money(s.amount)}</span></div>`).join("") || '<p class="muted">None found.</p>',
    d.subscriptions.price_up.length ? "Price rises: " + d.subscriptions.price_up.map(esc).join(", ") : ""));
  // waste and ways to save
  const rlink = (topic) => (window.researchLink ? researchLink(topic, "money") : "");
  if (d.waste.length) parts.push(card("Waste and leaks", d.waste.map((w) => `<div class="row"><span class="name" style="white-space:normal">${esc(w.what)}
      <span class="muted"> · ${esc(w.why)}</span>${rlink(w.research)}</span><span class="amt" style="color:var(--bad)">${money(w.amount)}</span></div>`).join("")));
  if (d.opportunities.length) parts.push(card(`Ways to save · ${money(d.possible_yearly_savings)} a year`,
    d.opportunities.map((o) => `<div class="save"><b>${money(o.yearly)}</b><span>${esc(o.do)}${rlink(o.research)}</span></div>`).join("")));
  parts.push('<div id="debt"></div><div id="saverank"></div><div id="cardcat"></div><div id="ideas"></div><div id="cancels"></div><div id="inout"></div><div id="moneyback"></div><div id="cardoffers"></div><div id="p2p"></div>');  // offers and payments with people: filled in when they arrive
  parts.push(card("Groceries", `<p class="muted" style="margin:0">This week's plan, coupons to clip, grocery deals and what you've saved.</p>
    <p style="margin:8px 0 0"><a href="groceries.html" style="color:var(--accent)">Open Groceries →</a></p>`));
  parts.push(card("Your email", `<p class="muted" style="margin:0">See the kinds of email you get, and choose what Buddy does with each.</p>
    <p style="margin:8px 0 0"><a href="mail.html" style="color:var(--accent)">Open your email groups →</a></p>`));
  // budget
  const maxB = Math.max(...d.budget.map((b) => Math.max(b.now, b.budget)), 1);
  parts.push(card("This month against a suggested budget", d.budget.map((b) =>
      barRow(b.label, b.now, maxB, { usual: b.budget, color: b.now > b.budget * 1.05 ? "var(--warn)" : "var(--good)" })).join(""),
    "The thin mark = suggested budget. " + esc(d.rule)));
  $("main").innerHTML = parts.join("");
  // drill-down handlers
  document.querySelectorAll("[data-cat]").forEach((el) => el.onclick = () => {
    const c = d.categories[+el.dataset.cat]; drill([{ label: c.label, q: { category: c.category } }]);
  });
  document.querySelectorAll("[data-acc]").forEach((el) => el.onclick = () => {
    const c = d.cards_used[+el.dataset.acc]; drill([{ label: c.card, q: { card: c.key } }]);
  });
  document.querySelectorAll("[data-rec]").forEach((el) => el.onclick = () => {
    const x = t.recipients[+el.dataset.rec]; drill([{ label: x.to, q: { recipient: x.to }, transfers: true }]);
  });
  document.querySelectorAll("[data-sav]").forEach((el) => el.onclick = () =>
    drill([{ label: "Savings and investments", q: { transfer: "own" }, transfers: true }]));
  document.querySelectorAll("[data-merchant]").forEach((el) => el.onclick = () =>
    drill([{ label: el.dataset.merchant, q: { merchant: el.dataset.merchant } }]));
  document.querySelectorAll("[data-month]").forEach((el) => el.onclick = () => load(el.dataset.month));
  loadDebt();
  loadSaveRank();
  loadCardCatalog();
  loadIdeas();
  loadCancels();
  loadInOut();
  loadMoneyBack();
  loadOffers();
  loadPayments();
}

// Debt & interest: every number from Buddy's tested calculator on the server (never an AI model's arithmetic).
// Rates Buddy hasn't seen are shown as unknown, a new card's limit is never assumed, and Buddy never applies,
// transfers or pays: you do, and it checks the bank feed.
const pct = (v) => v == null ? "?" : `${Number(v).toFixed(2).replace(/\.?0+$/, "")}%`;
const monthName = (ym) => ym ? new Date(ym + "-15T12:00:00").toLocaleDateString(undefined, { month: "short", year: "numeric" }) : "–";
async function loadDebt() {
  const box = $("debt");
  if (!box) return;
  let ov;
  try { ov = await api("/api/debt"); } catch { box.innerHTML = ""; return; }
  if (!ov.debts.length) { box.innerHTML = ""; return; }
  const f = ov.forecast, mine = f.your_budget, low = f.minimums_only;
  const kpis = `<div class="kpis" style="margin-bottom:10px">
    <div class="kpi"><span>Owed</span><b>${money(ov.owed)}</b></div>
    <div class="kpi"><span>Average rate</span><b>${pct(ov.weighted_apr)}</b></div>
    <div class="kpi"><span>Interest this month (est.)</span><b style="color:var(--bad)">${money(ov.interest_this_month_estimate)}</b></div>
    <div class="kpi"><span>Interest paid, last 12 months</span><b>${money(ov.interest_last_12_months_actual)}</b></div>
    <div class="kpi"><span>Debt-free${mine ? " (your budget)" : " (minimums only)"}${ov.need.length ? ", rates known" : ""}</span><b>${monthName((mine || low).debt_free)}</b></div></div>`;
  const row = (a) => {
    const others = Object.entries(a.aprs || {}).filter(([k]) => k !== "purchase" && k !== "promo")
      .map(([k, v]) => `${{ balance_transfer: "transfers", cash_advance: "cash", penalty: "penalty" }[k] || k} ${pct(v.rate)}`).join(" · ");
    const promo = a.promo ? `<span class="tag" style="color:var(--good)">${pct(a.promo.rate)} until ${shortDay(a.promo.ends)}</span> ` : "";
    return `<div class="row" style="cursor:default;align-items:flex-start"><span class="name" style="white-space:normal">${esc(a.name)}
      <small class="muted" style="display:block">${promo}${a.apr_known ? `APR ${pct(a.apr)}` : '<span style="color:var(--bad)">rate unknown</span>'}${others ? " · " + esc(others) : ""}${a.interest_last_month ? ` · interest last statement ${money(a.interest_last_month)}` : ""}</small></span>
      <span class="amt">${money(a.balance)}</span></div>`;
  };
  const need = ov.need.length ? `<p style="color:var(--bad);margin:6px 0">${ov.need.map(esc).join("<br>")}</p>` : "";
  const promos = ov.promotions.length ? `<p style="margin:8px 0 4px"><b>Promotions ending</b></p>` + ov.promotions.map((p) =>
    `<div class="row" style="cursor:default"><span class="name" style="white-space:normal">${esc(p.card)}: ${pct(p.rate)} ends ${shortDay(p.ends)}
      <small class="muted" style="display:block">Pay ${money(p.monthly_to_clear)} a month to clear ${money(p.balance)} in time${p.rate_after ? `; after, ${pct(p.rate_after)}` : ""}</small></span></div>`).join("") : "";
  const plan = `<div class="f" style="gap:8px;margin:10px 0 4px;align-items:center"><label for="debtBudget">A month for debts</label>
      <input id="debtBudget" type="number" min="0" step="10" inputmode="decimal" style="width:110px" value="${f.budget || ""}" placeholder="e.g. 600">
      <button class="btn" id="debtPlan">Plan it</button></div><div id="debtPlanOut"></div>`;
  box.innerHTML = card("Debt & interest", kpis + '<div id="debtPayoff"></div>' + ov.debts.map(row).join("") + need + promos + plan
      + '<div id="debtAsk"></div><div id="debtSaved"></div>', esc(ov.note));
  $("debtPlan").onclick = async () => {
    const v = Number($("debtBudget").value);
    try { await api("/api/debt", { action: "set_budget", monthly: v > 0 ? v : 0 }); showPlan(); } catch (e) { $("debtPlanOut").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  };
  if (f.budget) showPlan();
  loadPayoff(); loadAsk(); loadSaved();
}

async function showPlan() {
  const out = $("debtPlanOut");
  let p;
  try { p = await api("/api/debt?view=plan"); } catch (e) { out.innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (p.note || p.needs) { out.innerHTML = `<p class="muted">${esc(p.note || p.needs)}</p>`; return; }
  const line = (label, x) => `<div class="row" style="cursor:default"><span class="name">${label}</span>
    <span class="amt" style="white-space:nowrap;text-align:right">${monthName(x.debt_free)}<small style="display:block" class="muted">${money(x.total_interest)} interest</small></span></div>`;
  out.innerHTML = line("Highest rate first", p.highest_rate_first) + line("Smallest balance first", p.smallest_balance_first)
    + line("Minimums only", p.minimums_only)
    + `<p class="muted" style="margin:4px 0">Highest rate first saves ${money(p.saves_with_highest_rate_first)}; your budget saves ${money(p.extra_saves)} against minimums only. Every minimum is paid first.</p>`;
}

// The payoff plan: when a card charges interest, what to do about it, biggest saving first, all worked out by
// Buddy's code from your own balances, rates and spending. The detail sits folded under the steps.
const link = (url, text) => /^https:\/\//.test(url || "") ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(text)}</a>` : "";
async function loadPayoff() {
  const out = $("debtPayoff");
  if (!out) return;
  let p;
  try { p = await api("/api/debt?view=payoff"); } catch { out.innerHTML = ""; return; }
  if (!p.paying_interest) {   // say why there is no plan, never just leave it out
    out.innerHTML = (p.need && p.need.length) || (p.owing && p.owing.length)
      ? `<p style="margin:4px 0 2px"><b>Your payoff plan</b></p><p class="muted" style="margin:2px 0 10px">${esc((p.need && p.need.length ? p.need.join(" ") + " " : "") + p.note)}</p>` : "";
    return;
  }
  const per = (s) => s.per === "a year" ? "a year" : "over the payoff";
  const steps = p.steps.map((s) => `<div class="row" style="cursor:default;align-items:flex-start"><span class="name" style="white-space:normal"><b>${esc(s.what)}</b>
      <small class="muted" style="display:block">${esc(s.do)}</small></span>
      <span class="amt" style="white-space:nowrap;text-align:right;color:var(--good)">${money(s.saves)}<small class="muted" style="display:block">${per(s)}</small></span></div>`).join("");
  const moves = p.transfers.map((t) => `<p style="margin:8px 0 2px"><b>${esc(t.from_card)}</b> <span class="muted">${money(t.balance)} at ${pct(t.apr)}</span></p>`
    + t.best.map((b) => `<div class="row" style="cursor:default;align-items:flex-start"><span class="name" style="white-space:normal">${esc(b.card)}
        <small class="muted" style="display:block">${pct(b.rate_during)} for ${b.months_at} months · fee ${money(b.fee)} · ${money(b.pay_a_month_to_clear_in_time)} a month clears it in time · ${esc(b.why)}</small>
        ${b.issuer_page && b.issuer_page.said ? `<small class="muted" style="display:block">Its page said, ${esc(shortDay(b.issuer_page.read_on))}: ${esc(b.issuer_page.said)}</small>` : ""}
        <small class="muted" style="display:block">${esc(b.source)}${b.as_of ? ", " + esc(shortDay(b.as_of)) : ""} ${link((b.issuer_page || {}).page || b.terms, "the card's page")}${b.conditions && /assumed|No balance transfer fee/.test(b.conditions) ? " · " + esc(b.conditions.split(". ")[0]) + "." : ""}</small></span>
        <span class="amt" style="white-space:nowrap;text-align:right;color:var(--good)">${money(b.saves)}<small class="muted" style="display:block">saved</small></span></div>`).join("")).join("");
  const how = p.tricks.map((t) => `<div class="row" style="cursor:default;align-items:flex-start"><span class="name" style="white-space:normal"><b>${esc(t.what)}</b>
      <small class="muted" style="display:block">${esc(t.how)}</small><small class="muted" style="display:block">Assumes ${esc(t.assumes)}.</small></span>
      <span class="amt" style="white-space:nowrap;text-align:right;color:var(--good)">${money(t.saves_a_year)}<small class="muted" style="display:block">a year</small></span></div>`).join("");
  const loan = p.loan || {}, cash = p.cash || {};
  const loanLine = loan.rate ? `<div class="row" style="cursor:default;align-items:flex-start"><span class="name" style="white-space:normal"><b>A personal loan at ${pct(loan.rate)} for ${loan.months} months</b>
      <small class="muted" style="display:block">${money(loan.payment_a_month)} a month. The loan costs ${money(loan.loan_costs)}; the cards paid the same way cost ${money(loan.cards_cost_the_same_way)}. From ${esc(loan.basis)}.</small>
      <small class="muted" style="display:block">${esc(loan.caution)}</small></span>
      <span class="amt" style="white-space:nowrap;text-align:right;color:${loan.worth_it ? "var(--good)" : "var(--bad)"}">${money(Math.abs(loan.saves || 0))}<small class="muted" style="display:block">${loan.worth_it ? "saved" : "more"}</small></span></div>`
    : (loan.note ? `<p class="muted" style="margin:6px 0">${esc(loan.note)}</p>` : "");
  const cashLine = cash.cash_in_linked_accounts != null ? `<div class="row" style="cursor:default;align-items:flex-start"><span class="name" style="white-space:normal"><b>Cash in your linked accounts: ${money(cash.cash_in_linked_accounts)}</b>
      <small class="muted" style="display:block">${money(cash.cushion_left_alone)} is left alone (${cash.cushion_months} months of your ${money(cash.your_spending_a_month)} a month). ${cash.above_the_cushion > 0 ? `${money(cash.above_the_cushion)} sits above that.` : "Nothing sits above that."} Each $1,000 paid onto the highest rate saves ${money(cash.each_1000_saves_a_year)} a year.</small>
      <small class="muted" style="display:block">${esc(cash.caution)}</small></span>
      <span class="amt" style="white-space:nowrap;text-align:right;color:var(--good)">${cash.saves_a_year ? money(cash.saves_a_year) : ""}<small class="muted" style="display:block">${cash.saves_a_year ? "a year" : ""}</small></span></div>`
    : (cash.note ? `<p class="muted" style="margin:6px 0">${esc(cash.note)}</p>` : "");
  const m = p.months || {};
  const rows = (m.first_months || []).slice(0, 6).map((r) => `<div class="row" style="cursor:default"><span class="name" style="white-space:normal">${esc(monthName(r.month))}
      <small class="muted" style="display:block">${r.pay.map((x) => `${money(x.amount)} to ${esc(x.to)}`).join(" · ")}</small></span>
      <span class="amt" style="white-space:nowrap;text-align:right">${money(r.left)}<small class="muted" style="display:block">left</small></span></div>`).join("");
  const w = m.with_the_best_transfer;
  const monthsBlock = m.as_things_are ? `<p class="muted" style="margin:6px 0">${esc(m.said)}.</p>
      <div class="row" style="cursor:default"><span class="name">As things are</span><span class="amt" style="white-space:nowrap;text-align:right">${m.as_things_are.never_at_this_payment ? "never" : esc(monthName(m.as_things_are.debt_free))}<small class="muted" style="display:block">${money(m.as_things_are.interest)} interest</small></span></div>
      ${w ? `<div class="row" style="cursor:default;align-items:flex-start"><span class="name" style="white-space:normal">With the best transfer<small class="muted" style="display:block">Move ${esc(w.move)}</small></span><span class="amt" style="white-space:nowrap;text-align:right;color:var(--good)">${esc(monthName(w.debt_free))}<small class="muted" style="display:block">${money(w.interest_and_fees)} interest and fee</small></span></div>` : ""}
      <div class="row" style="cursor:default"><span class="name">Minimums only</span><span class="amt" style="white-space:nowrap;text-align:right;color:var(--bad)">${m.minimums_only.never ? "never" : esc(monthName(m.minimums_only.debt_free))}<small class="muted" style="display:block">${money(m.minimums_only.interest)} interest</small></span></div>
      <p style="margin:8px 0 2px"><b>The next six months</b></p>${rows}` : (m.note ? `<p class="muted">${esc(m.note)}</p>` : "");
  const t = p.on_track || {};
  const track = t.state ? `<p style="margin:6px 0;color:${t.state === "behind" ? "var(--bad)" : "var(--good)"}">${t.state === "behind" ? `Behind your plan by ${money(t.by)}` : t.state === "ahead" ? `Ahead of your plan by ${money(t.by)}` : "On track with your plan"}: you owe ${money(t.owed_now)}; the plan said ${money(t.the_plan_said)} by now.</p>`
    : (t.note ? `<p class="muted" style="margin:6px 0">${esc(t.note)}</p>` : "");
  const fold = (title, inner) => inner ? `<details style="margin:6px 0"><summary style="cursor:pointer;min-height:36px;display:flex;align-items:center"><b>${title}</b></summary>${inner}</details>` : "";
  const noOffers = !p.transfers.length ? `<p class="muted" style="margin:6px 0">${p.offers_on_file.status === "loaded" || p.offers_on_file.status === "up to date"
      ? "No 0% card on file beats your cards' own rates after its fee." : "The federal survey's 0% offers aren't loaded yet on your server (they load within a day)."}</p>` : "";
  out.innerHTML = `<p style="margin:4px 0 2px"><b>Your payoff plan</b> <span class="muted">· ${money(p.picture.interest_this_month)} a month in interest now</span></p>`
    + track + steps + `<p class="muted" style="margin:4px 0 6px">Biggest saving first. They overlap: doing one changes what the others save, so don't add them up.</p>`
    + noOffers
    + fold("0% cards to move a balance to", moves ? moves + `<p class="muted" style="margin:4px 0">Cards anyone can apply for, one per bank. Savings are net of the fee and of interest after the 0%, at the same monthly payment. The new card's limit decides how much moves.</p>` : "")
    + fold("Month by month", monthsBlock)
    + fold("A loan, and your cash, against the card's rate", loanLine + cashLine)
    + fold("How each saving was worked out", how)
    + `<p class="muted" style="margin:4px 0 10px">${esc(p.note)}</p>`;
}

async function loadAsk(cardName) {
  const out = $("debtAsk");
  let got;
  try { got = await api("/api/debt?view=negotiate" + (cardName ? "&card=" + encodeURIComponent(cardName) : "")); } catch { out.innerHTML = ""; return; }
  if (cardName) {
    out.innerHTML = `<p style="margin:12px 0 4px"><b>Asking ${esc(got.card)} for a lower rate</b></p><p class="muted" style="margin:0 0 4px">Call ${esc(got.call)}.</p>`
      + got.say.map((l) => `<p style="margin:4px 0">“${esc(l)}”</p>`).join("")
      + `<ul class="muted" style="margin:4px 0 0 18px;padding:0">${got.tips.map((t) => `<li>${esc(t)}</li>`).join("")}</ul><p class="muted">${esc(got.after)}</p>`
      + '<button class="btn" id="askBack">Back</button>';
    $("askBack").onclick = () => loadAsk();
    return;
  }
  if (!got.worth_asking.length) { out.innerHTML = ""; return; }
  out.innerHTML = `<p style="margin:12px 0 4px"><b>Worth asking for a lower rate</b></p>` + got.worth_asking.map((c, i) =>
    `<div class="row" style="cursor:default"><span class="name" style="white-space:normal">${esc(c.card)} at ${pct(c.apr)}
      <small class="muted" style="display:block">5 points lower saves about ${money(c.a_year_saved_if["5_points_lower"])} a year${c.national_average ? ` · national average ${pct(c.national_average)}` : ""}</small></span>
      <button class="btn" data-ask="${i}">Script</button></div>`).join("");
  out.querySelectorAll("[data-ask]").forEach((b) => b.onclick = () => loadAsk(got.worth_asking[+b.dataset.ask].card));
}

async function loadSaved() {
  const out = $("debtSaved");
  let s;
  try { s = await api("/api/debt?view=savings"); } catch { out.innerHTML = ""; return; }
  const v = s.verified, r = s.reported_not_yet_verified;
  if (!v.interest_avoided && !r.interest_avoided && !s.possible_from_offers_on_file) { out.innerHTML = ""; return; }
  out.innerHTML = `<p style="margin:12px 0 4px"><b>Interest avoided</b></p>
    <div class="row" style="cursor:default"><span class="name">Verified by your bank feed (after fees)</span><span class="amt" style="color:var(--good)">${money(v.net)}</span></div>
    ${r.interest_avoided ? `<div class="row" style="cursor:default"><span class="name">Reported, not yet in your bank feed</span><span class="amt">${money(r.net)}</span></div>` : ""}
    ${s.possible_from_offers_on_file ? `<div class="row" style="cursor:default"><span class="name">Possible from offers on file (a projection)</span><span class="amt muted">${money(s.possible_from_offers_on_file)}</span></div>` : ""}
    <p class="muted" style="margin:4px 0">${esc(s.note)}</p>`;
}

// Where to save first: one ranked list across debt, subscriptions, fees and rewards (net yearly impact × confidence),
// each with how it was worked out, the assumptions, sources, risks and what it needs from you.
async function loadSaveRank(body) {
  const box = $("saverank");
  if (!box) return;
  let got;
  try {
    if (body) await api("/api/debt", body);
    got = await api("/api/debt?view=opportunities");
  } catch { box.innerHTML = ""; return; }
  const ops = got.opportunities.slice(0, 8);
  if (!ops.length) { box.innerHTML = ""; return; }
  const CONF = { high: "var(--good)", medium: "var(--wants)", low: "var(--muted, #888)" };
  box.innerHTML = card("Where to save first", ops.map((o, i) => `<div class="row" style="cursor:default;align-items:flex-start"><span class="name" style="white-space:normal">
      <b>${esc(o.what)}</b> <span class="tag" style="color:${CONF[o.confidence] || ""}">${esc(o.confidence)} confidence</span>
      <small style="display:block;margin-top:4px">${esc(o.action)}</small>
      <details style="margin-top:4px"><summary class="muted">How Buddy worked it out</summary>
        <small style="display:block">Now: ${esc(o.situation)}</small>
        <small style="display:block">Method: ${esc(o.method)}</small>
        ${o.assumptions.length ? `<small style="display:block">Assumes: ${o.assumptions.map(esc).join("; ")}</small>` : ""}
        ${o.sources.length ? `<small style="display:block">Sources: ${o.sources.map(esc).join("; ")}</small>` : ""}
        <small style="display:block">Risks: ${esc(o.risks)} · Eligibility: ${esc(o.eligibility)}</small>
        <small style="display:block">Needs from you: ${esc(o.approval)} · Checked by: ${esc(o.verify)}</small></details>
      <span class="f" style="gap:6px;margin-top:6px"><button class="btn" data-rank="${i}" data-a="yes">I'll do it</button><button class="btn" data-rank="${i}" data-a="not_now">Not now</button><button class="btn" data-rank="${i}" data-a="no">No</button></span></span>
      <span class="amt" style="white-space:nowrap;text-align:right;color:var(--good)">${o.impact == null ? "?" : money(o.impact)}<small class="muted" style="display:block">${esc(o.impact_per)}</small></span></div>`).join(""),
    esc(got.note));
  box.querySelectorAll("[data-rank]").forEach((b) => b.onclick = () =>
    loadSaveRank({ action: "decide", what: ops[+b.dataset.rank].key, answer: b.dataset.a }));
}

// The card catalog: Buddy's own, collected on your server. The list of US card plans comes from the CFPB's public
// survey; each issuer's own page is read slowly, a few cards a day. Best new cards for your real spending come from
// what has been read so far (published terms; the issuer's own page, never an affiliate link).
async function loadCardCatalog(body) {
  const box = $("cardcat");
  if (!box) return;
  let st, best;
  try {
    if (body) { try { await api("/api/cardbook", body); } catch {} }
    st = await api("/api/cardbook");
    best = st.read ? await api("/api/cardbook?view=best") : { cards: [] };
  } catch { box.innerHTML = ""; return; }
  let zero = [];
  if (best.paying_interest) {   // a card charges interest: the 0% cards come before any rewards card
    try {   // the 0% cards for the balance where a transfer saves the most; the rest are in the payoff plan
      const t = ((await api("/api/debt?view=payoff")).transfers || []).sort((a, b) => b.best[0].saves - a.best[0].saves)[0];
      zero = t ? t.best.map((b) => ({ ...b, from: t.from_card })) : [];
    } catch {}
  }
  const zeroRows = zero.slice(0, 3).map((b) => `<div class="row" style="cursor:default;align-items:flex-start"><span class="name" style="white-space:normal"><b>${esc(b.card)}</b>
      <small class="muted" style="display:block">For ${esc(b.from)}: ${pct(b.rate_during)} for ${b.months_at} months · fee ${money(b.fee)} · ${money(b.pay_a_month_to_clear_in_time)} a month clears it in time</small>
      <small style="display:block">${link((b.issuer_page || {}).page || b.terms, "The card's page")} <span class="muted">· ${esc(b.source)}${b.as_of ? ", " + esc(shortDay(b.as_of)) : ""}</span></small></span>
      <span class="amt" style="white-space:nowrap;text-align:right;color:var(--good)">${money(b.saves)}<small class="muted" style="display:block">saved</small></span></div>`).join("");
  const top = (best.cards || []).map((c) => `<div class="row" style="cursor:default;align-items:flex-start"><span class="name" style="white-space:normal"><b>${esc(c.label || c.card)}</b>${c.who ? ` <span class="tag">${esc(c.who)}</span>` : ""}${c.issuer ? ` <span class="muted">· ${esc(c.issuer)}</span>` : ""}
      <small class="muted" style="display:block">Wins on ${esc(c.where_it_wins.join(", ") || "—")} · annual fee ${money(c.annual_fee || 0)}</small>
      ${c.welcome_offer ? `<small class="muted" style="display:block">Welcome offer: ${esc(c.welcome_offer)}</small>` : ""}
      ${/^https:\/\//.test(c.page || "") ? `<small style="display:block"><a href="${esc(c.page)}" target="_blank" rel="noopener">Issuer's page</a> <span class="muted">· read ${esc(c.verified ? shortDay(c.verified) : "")}</span></small>` : ""}</span>
      <span class="amt" style="white-space:nowrap;text-align:right;color:var(--good)">+${money(c.extra_a_year)}<small class="muted" style="display:block">a year</small></span></div>`).join("");
  const pace = !st.per_day ? "Reading is switched off."
    : st.waiting_now ? `${st.waiting_now} still to read, ${st.per_day} a day: about ${st.days_to_finish} day${st.days_to_finish === 1 ? "" : "s"}.`
    : st.cards ? "Nothing is waiting to be read." : "";
  const counts = st.cards
    ? `<b>${st.cards}</b> US cards listed${st.survey_date ? ` (CFPB survey of ${esc(shortDay(st.survey_date))})` : ""} · <b>${st.read}</b> read on their issuer's page${st.could_not_be_read ? ` · ${st.could_not_be_read} couldn't be read` : ""}. ${pace}`
    : `The list isn't loaded yet (${esc(st.list)}). <button class="btn" id="cc-refresh">Load it now</button>`;
  let lists = [];
  if (st.read) { try { lists = (await api("/api/cardbook?view=lists")).lists; } catch {} }
  const chips = lists.length ? `<p style="margin:12px 0 4px"><b>Best cards for…</b></p>` + lists.map((g) =>
      `<p class="muted" style="margin:8px 0 4px">${esc(g.group)}</p><div class="chips" style="flex-wrap:wrap;overflow:visible">${g.lists.map((l) =>
        `<button class="chip" data-best="${esc(l.key)}">${esc(l.title)}</button>`).join("")}</div>`).join("") + `<div id="cc-best"></div>` : "";
  box.innerHTML = card("Card catalog", `<p style="margin:0 0 8px">${counts}</p>`
      + (zeroRows ? `<p style="margin:10px 0 4px"><b>You're paying interest: a 0% card comes first</b></p>` + zeroRows
          + `<p class="muted" style="margin:4px 0">Moving a balance to one of these saves more than any rewards card earns. The whole plan is under Debt &amp; interest above.</p>` : "")
      + (top ? (zeroRows ? `<details style="margin:6px 0"><summary style="cursor:pointer;min-height:36px;display:flex;align-items:center"><b>Rewards cards, for after the interest is gone</b></summary>` : `<p style="margin:10px 0 4px"><b>Best new card for your spending</b></p>`)
          + top + `<p class="muted" style="margin:4px 0">${esc(best.note)}</p>` + (zeroRows ? "</details>" : "") : "")
      + chips,
    "Buddy's own catalog, collected on your server from the CFPB's public survey and each issuer's own page. To look at a card, ask Buddy (\"what does the Venture X give me?\").");
  if ($("cc-refresh")) $("cc-refresh").onclick = () => { $("cc-refresh").textContent = "Loading…"; loadCardCatalog({ action: "refresh" }); };
  box.querySelectorAll("[data-best]").forEach((b) => b.onclick = () => showBestFor(b.dataset.best, box));
}

// One "best cards for…" list, under the chips: each card with its reason, fee, page and the day it was read.
async function showBestFor(key, box) {
  const out = $("cc-best");
  if (!out) return;
  const was = box.querySelector(".chip.on");
  box.querySelectorAll("[data-best]").forEach((b) => b.classList.toggle("on", b.dataset.best === key && b !== was));
  if (was && was.dataset.best === key) { out.innerHTML = ""; return; }                // a second tap closes it
  out.innerHTML = `<p class="muted" style="margin:8px 0">Working it out…</p>`;
  let got;
  try { got = await api("/api/cardbook?view=best_for&what=" + encodeURIComponent(key)); }
  catch (e) { out.innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  const rows = got.cards.map((c, i) => `<div class="row" style="cursor:default;align-items:flex-start"><span class="name" style="white-space:normal"><b>${i + 1}. ${esc(c.card)}</b>${c.you_have ? ' <span class="tag">you have this</span>' : ""}${c.who ? ` <span class="tag">${esc(c.who)}</span>` : ""}
      <small class="muted" style="display:block">${esc(c.why)}</small>
      ${c.the_issuers_page_said ? `<small class="muted" style="display:block">Its page said: ${esc(c.the_issuers_page_said)}</small>` : ""}
      <small style="display:block">${/^https:\/\//.test(c.page || "") ? `<a href="${esc(c.page)}" target="_blank" rel="noopener">Issuer's page</a> ` : ""}<span class="muted">${c.from ? esc(c.from) : (c.read_on ? "· read " + esc(shortDay(c.read_on)) : "")}</span></small></span></div>`).join("");
  out.innerHTML = `<p style="margin:10px 0 2px"><b>${esc(got.title)}</b></p><p class="muted" style="margin:0 0 4px">${esc(got.how_ranked)}</p>`
    + (rows || "") + `<p class="muted" style="margin:6px 0">${esc(got.note)}</p>`;
  out.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

// Ideas from research: once a month, Claude fits the strongest papers in your research library (money, investing,
// travel) to your own records and suggests up to three changes, each with the papers it rests on. Never health.
async function loadIdeas(body) {
  const box = $("ideas");
  if (!box) return;
  let got;
  try { got = await api(body ? "/api/research" : "/api/research/ideas", body); } catch { box.innerHTML = ""; return; }
  if (!got.ideas || !got.ideas.length) { box.innerHTML = ""; return; }
  const AREA = { money: "Money", investing: "Investing", travel: "Travel" };
  box.innerHTML = card("Ideas from research", got.ideas.map((x, i) => `<div class="row" style="cursor:default;align-items:flex-start"><span class="name" style="white-space:normal">
      <span class="tag">${esc(AREA[x.area] || x.area)}</span> <b>${esc(x.title)}</b>
      <small style="display:block;margin-top:4px">${esc(x.idea)}</small>
      <small class="muted" style="display:block;margin-top:4px">Why you: ${esc(x.why_you)}</small>
      <small class="muted" style="display:block;margin-top:4px">Evidence: ${esc(x.strength)}</small>
      ${x.papers.map((p) => `<small style="display:block;margin-top:2px">• ${/^https:\/\//.test(p.url || "") ? `<a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.title)}</a>` : esc(p.title)} <span class="muted">(${esc([p.kind, p.year].filter(Boolean).join(", "))})</span></small>`).join("")}</span>
      <button class="btn" data-idea-off="${i}" aria-label="Dismiss this idea">✕</button></div>`).join(""),
    esc(got.note) + " " + `<a href="research.html">Ask the library →</a>`);
  box.querySelectorAll("[data-idea-off]").forEach((b) => b.onclick = () => loadIdeas({ action: "dismiss_idea", n: Number(b.dataset.ideaOff) }));
}

// Cancelling: each cancellation Buddy did or is doing (by email, a call, or on your phone) and what it saves.
// "Saved" counts only charges that were due after a cancellation and didn't come.
async function loadCancels() {
  const box = $("cancels");
  if (!box) return;
  let got;
  try { got = await api("/api/subscriptions/cancels"); } catch { box.innerHTML = ""; return; }
  if (!got.cancellations.length) { box.innerHTML = ""; return; }
  const ROUTE = { email: "by email", phone: "by phone call", guided: "on your phone" };
  const said = (c) => ({
    waiting: [`Asked ${shortDay(c.started)}: waiting for their confirmation`, ""],
    confirmed: [`Cancelled${c.active_until ? `, active until ${shortDay(c.active_until)}` : ""}: checking the next charge doesn't come`, "var(--good)"],
    stopped: ["Stopped: the next charge didn't come", "var(--good)"],
    still_charging: ["Charged after cancelling: ask Buddy for the dispute letter", "var(--bad)"],
    failed: ["Didn't get through: ask Buddy to try another way", "var(--bad)"],
  }[c.status] || [c.status, ""]);
  const seen = new Set();
  const rows = got.cancellations.filter((c) => !seen.has(c.merchant) && seen.add(c.merchant)).slice(0, 12).map((c) => {
    const [words, color] = said(c);
    return `<div class="row" style="cursor:default"><span class="name" style="white-space:normal">${esc(c.merchant)}
      <small class="muted" style="display:block${color ? `;color:${color}` : ""}">${esc(words)}</small></span><span class="tag">${esc(ROUTE[c.route] || c.route)}</span></div>`;
  }).join("");
  const s = got.savings.USD || Object.values(got.savings)[0] || null;
  const top = s ? `<p style="margin:0 0 8px">${s.saved ? `<b>Saved so far: ${money(s.saved)}</b> (${s.missed_charges} charge${s.missed_charges === 1 ? "" : "s"} that didn't come)` : "Nothing counted as saved yet"}${s.yearly_from_stopped ? ` · ${money(s.yearly_from_stopped)} a year` : ""}${s.potential_yearly ? `<br><span class="muted">Waiting to be proven: ${money(s.potential_yearly)} a year</span>` : ""}</p>` : "";
  box.innerHTML = card("Cancelling", top + rows,
    "Say \"cancel\" and the name: one yes, and Buddy does it by email, a call, or by tapping through the cancel page on your phone. Saved counts only charges that were due and didn't come.");
}

// Money in and out for each linked card and bank account (this month or last)
let inOutPeriod = "this_month";
async function loadInOut() {
  const box = $("inout");
  if (!box) return;
  let got;
  try { got = await api(`/api/money/in-out?period=${inOutPeriod}`); } catch { box.innerHTML = ""; return; }
  const chips = `<div class="f" style="gap:8px;margin:0 0 8px">${[["this_month", "This month"], ["last_month", "Last month"]].map(([k, l]) =>
    `<button class="chip${k === inOutPeriod ? " on" : ""}" data-inout="${k}">${l}</button>`).join("")}</div>`;
  const line = (label, v, sign) => v ? `<small class="muted" style="display:block">${label}: ${sign}${money(v)}</small>` : "";
  const row = (a) => `<div class="row" style="cursor:default;align-items:flex-start"><span class="name" style="white-space:normal">${esc(a.account)}
      ${a.type === "card" ? line("Charged", a.charged, "") + line("Refunds and credits", a.refunds_and_credits, "+") + line("Payments received", a.payments_received, "+")
        : line("Debit card spending", a.debit_card_spending, "") + line("Transfers out", a.transfers_out, "") + line("Card bills paid", a.card_bills_paid, "") + line("Refunds", a.refunds, "+")}</span>
      <span class="amt" style="white-space:nowrap;text-align:right">−${money(a.money_out)}<small style="display:block;color:var(--good)">+${money(a.money_in)}</small></span></div>`;
  box.innerHTML = card("Money in and out, by account", chips + (got.accounts.length ? got.accounts.map(row).join("")
      + (got.income ? `<div class="row" style="cursor:default"><span class="name">Deposits and pay (all accounts)</span><span class="amt" style="color:var(--good)">+${money(got.income)}</span></div>` : "")
      : '<p class="muted">No card or bank account linked yet.</p>'), esc(got.note));
  box.querySelectorAll("[data-inout]").forEach((b) => b.onclick = () => { inOutPeriod = b.dataset.inout; loadInOut(); });
}

// Money back: refunds and statement credits on the cards, refunds you're waiting for, and the cards Buddy can't see
async function loadMoneyBack(body) {
  const box = $("moneyback");
  if (!box) return;
  let got;
  try { got = await api("/api/refunds", body); } catch (e) { if (body) alert(e.message); box.innerHTML = ""; return; }
  const total = got.credits.reduce((s, c) => s + c.amount, 0);
  const row = (c) => `<div class="row" style="cursor:default"><span class="name" style="white-space:normal">${esc(c.merchant)}
      <small class="muted" style="display:block">${esc(c.kind)} · ${esc(shortDay(c.day))}${c.card ? " · card " + esc(c.card) : ""} · from ${esc(c.from)}</small></span>
      <span class="amt" style="color:var(--good)">+${money(c.amount)}</span></div>`;
  const wait = (r) => `<div class="row" style="cursor:default"><span class="name" style="white-space:normal">⏳ ${esc(r.merchant)}${r.amount != null ? " · " + money(r.amount) : ""}
      <small class="muted" style="display:block">Waiting, expected by ${esc(shortDay(r.expected_by))}${r.card ? " · " + esc(r.card) : ""}${String(r.source).startsWith("email:") ? " · from their email" : ""}</small></span>
      <span style="white-space:nowrap"><button class="btn" data-refund-got="${r.id}">Came</button> <button class="btn" data-refund-cancel="${r.id}" aria-label="Stop watching">✕</button></span></div>`;
  const cov = got.coverage;
  const unseen = cov.unseen.length ? `<p class="muted" style="margin:8px 0 0">Can't see refunds on: ${esc(cov.unseen.join(", "))}. Link ${cov.unseen.length === 1 ? "it" : "them"} in Profile → Connections (read-only).</p>`
    : (!cov.linked.length ? `<p class="muted" style="margin:8px 0 0">No card is linked yet: Buddy sees refunds only from emails, statements and what you add. Link your cards in Profile → Connections (read-only).</p>` : "");
  const form = `<form class="f" id="refund-form" style="margin-top:10px;gap:6px;flex-wrap:wrap"><input name="merchant" placeholder="Refund from, e.g. Marriott" aria-label="Refund from" style="flex:2 1 160px"><input name="amount" inputmode="decimal" placeholder="Amount" aria-label="Amount" style="flex:1 1 80px"><input name="card" placeholder="Card, e.g. Amex" aria-label="Card" style="flex:1 1 90px"><button class="btn">Watch for it</button></form>`;
  const posted = (got.posted || []).map((n) => `<p style="margin:0 0 8px"><b>${esc(n)}</b></p>`).join("");
  box.innerHTML = card(`Money back · ${money(total)} in the last 6 months`,
    posted + (got.owed.length ? got.owed.map(wait).join("") : "")
    + (got.credits.length ? got.credits.slice(0, 15).map(row).join("") : '<p class="muted">No refunds or statement credits found.</p>')
    + unseen + form,
    "Refunds and statement credits on your cards, and refunds you're owed: Buddy tells you in the app when one posts, or reminds you when it's late. Worked out by Buddy's code.");
  box.querySelectorAll("[data-refund-got]").forEach((b) => b.onclick = () => loadMoneyBack({ action: "received", id: Number(b.dataset.refundGot) }));
  box.querySelectorAll("[data-refund-cancel]").forEach((b) => b.onclick = () => loadMoneyBack({ action: "cancel", id: Number(b.dataset.refundCancel) }));
  const f = $("refund-form");
  if (f) f.onsubmit = (e) => { e.preventDefault(); if (!f.merchant.value.trim()) return;
    loadMoneyBack({ action: "expect", merchant: f.merchant.value.trim(), amount: f.amount.value.trim() || null, card: f.card.value.trim() }); };
}

async function loadPayments() {
  const box = $("p2p");
  if (!box) return;
  let got;
  try { got = await api("/api/money/payments?days=90"); } catch { box.innerHTML = ""; return; }
  if (!got.payments.length) { box.innerHTML = ""; return; }
  const row = (p) => `<div class="row" style="cursor:default"><span class="name" style="white-space:normal">${p.direction === "out" ? "To" : "From"} ${esc(p.person)}
      <small class="muted" style="display:block">${esc(p.app)} · ${esc(shortDay(p.day))}${p.note ? " · " + esc(p.note) : ""}</small></span>
      <span class="amt" style="color:${p.direction === "out" ? "var(--text)" : "var(--good)"}">${p.direction === "out" ? "" : "+"}${money(p.amount)}</span></div>`;
  box.innerHTML = card(`Payments with people · ${money(got.paid)} paid, ${money(got.received)} received`,
    got.payments.slice(0, 12).map(row).join(""),
    "From Venmo, Zelle, PayPal and Cash App emails, last 90 days. Not added to Spent: your bank or card already counts money that leaves it.");
}

const shortDay = (iso) => new Date(iso + "T12:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" });
async function loadOffers() {
  const box = $("cardoffers");
  if (!box) return;
  let got;
  try { got = await api("/api/money/offers"); } catch { box.innerHTML = ""; return; }
  const note = "From your card issuers' offer emails, read each night. Most offers must be added to the card in the issuer's app before you pay.";
  box.innerHTML = got.offers.length
    ? card(`Offers on your cards · ${got.offers.length}`, got.offers.map((o) => `<div class="row" style="cursor:default">
        <span class="name" style="white-space:normal">${esc(o.merchant)}<small class="muted" style="display:block">${esc(o.issuer)}${o.ends ? " · until " + esc(shortDay(o.ends)) : ""}</small></span>
        <span class="amt" style="white-space:nowrap">${esc(o.reward)}</span></div>`).join(""), note)
    : card("Offers on your cards", '<p class="muted">None found yet.</p>', note);
}

function creditCard(cr) {
  const band = (v) => v >= 800 ? ["Exceptional", "var(--good)"] : v >= 740 ? ["Very good", "var(--good)"] :
    v >= 670 ? ["Good", "var(--accent)"] : v >= 580 ? ["Fair", "var(--warn)"] : ["Poor", "var(--bad)"];
  const scores = cr.latest.map((s) => {
    const [name, color] = band(s.score), pct = Math.max(0, Math.min(100, (100 * (s.score - 300)) / 550));
    return `<div class="row" style="cursor:default"><span class="name">${esc(s.bureau || "Score")}
      <small class="muted"> ${esc([s.model, s.day].filter(Boolean).join(" · "))}</small></span>
      <span class="barwrap"><span class="bar" style="width:${pct}%;background:${color};display:block"></span></span>
      <span class="amt"><b>${s.score}</b> <small style="color:${color}">${name}</small></span></div>`;
  }).join("");
  const h = cr.history;
  let spark = "";
  if (h.length > 1) {
    const w = 320, ht = 60, lo = Math.min(...h.map((x) => x.score)) - 10, hi = Math.max(...h.map((x) => x.score)) + 10;
    const pts = h.map((x, i) => `${(i * w) / (h.length - 1)},${ht - ((x.score - lo) * ht) / (hi - lo || 1)}`).join(" ");
    spark = `<svg viewBox="0 0 ${w} ${ht}" style="width:100%;height:60px;margin:6px 0" role="img" aria-label="Score history">
      <polyline points="${pts}" fill="none" stroke="var(--accent)" stroke-width="2"/></svg>`;
  }
  const flag = (e) => e.status === "mine" ? "✓ you" : e.status === "not_mine" ? "⚠ not you" :
    ["hard_inquiry", "new_account", "late_payment", "collection", "public_record", "address_change", "fraud_alert"].includes(e.kind) ? "check" : "";
  const events = cr.events.map((e) => `<div class="row" style="cursor:default"><span class="name" style="white-space:normal">
    <b>${esc(e.label)}</b>${e.lender ? " · " + esc(e.lender) : ""}<small class="muted"> ${esc([e.bureau, e.day].filter(Boolean).join(" · "))}</small></span>
    <span class="amt"><small class="${e.status === "not_mine" ? "up" : "muted"}">${flag(e)}</small></span></div>`).join("");
  const util = cr.utilization == null ? "" : `<div class="kpis" style="margin:8px 0"><div class="kpi"><span>Card limits used</span>
    <b style="color:${cr.utilization < 10 ? "var(--good)" : cr.utilization < 30 ? "var(--accent)" : "var(--bad)"}">${cr.utilization}%</b></div>
    ${cr.cards.slice(0, 3).map((c) => `<div class="kpi"><span>${esc(c.name)}</span><b>${c.used}%</b></div>`).join("")}</div>`;
  const empty = !cr.latest.length && !cr.events.length;
  return card(cr.latest.length ? `Credit · ${cr.latest[0].score}` : "Credit",
    (empty ? `<p class="muted">No score yet. Turn on the free score emails or notifications in an app you already have
      (Credit Karma, Chase Credit Journey, Amex MyCredit Guide), or tell Buddy your score.</p>` : scores + spark) + util +
    (events ? `<p class="muted" style="margin:10px 0 2px">Recent changes on your report</p>` + events : ""),
    "Under 30% of your limits used helps the score; under 10% is best. " + esc(cr.how)
      + (window.researchLink ? researchLink("credit utilization credit score", "money") : ""));
}

function trendSvg(trend) {
  const w = 340, h = 150, pad = 26, n = trend.length, bw = (w - pad) / n - 10;
  const max = Math.max(...trend.map((t) => Math.max(t.spent, t.income || 0)), 1);
  const y = (v) => h - 20 - ((h - 34) * v) / max;
  const bars = trend.map((t, i) => {
    const x = pad + i * ((w - pad) / n) + 5, on = t.id === period;
    return `<g data-month="${esc(t.id)}" style="cursor:pointer"><rect x="${x}" y="${y(t.spent)}" width="${bw}" height="${h - 20 - y(t.spent)}"
      rx="4" fill="${on ? "var(--accent)" : "var(--spent)"}"/><text x="${x + bw / 2}" y="${h - 6}" text-anchor="middle">${esc(t.month.slice(0, 3))}</text>
      <rect x="${x - 4}" y="0" width="${bw + 8}" height="${h}" fill="transparent"/></g>`;
  }).join("");
  const pts = trend.map((t, i) => t.income == null ? null : `${pad + i * ((w - pad) / n) + 5 + bw / 2},${y(t.income)}`).filter(Boolean);
  const line = pts.length > 1 ? `<polyline points="${pts.join(" ")}" fill="none" stroke="var(--good)" stroke-width="2"/>` : "";
  const dots = pts.map((p) => `<circle cx="${p.split(",")[0]}" cy="${p.split(",")[1]}" r="3" fill="var(--good)"/>`).join("");
  return `<svg viewBox="0 0 ${w} ${h}" width="100%" role="img" aria-label="Spending by month">
    <text x="0" y="12">${money(max)}</text>${bars}${line}${dots}</svg>
    <div class="legend"><span><i style="background:var(--spent)"></i>Spent</span><span><i style="background:var(--good)"></i>Came in</span></div>`;
}

// --- drill-down: a stack of levels (category -> type -> shop -> transactions) -------------------------------------
async function drill(stack) {
  $("sheet").classList.add("open");
  const level = stack[stack.length - 1], q = Object.assign({}, ...stack.map((s) => s.q));
  const qs = new URLSearchParams({ start: data.from, end: data.to, ...q });
  const crumbs = [`<a data-depth="-1">${esc(data.label)}</a>`].concat(stack.map((s, i) =>
    i === stack.length - 1 ? `<b>${esc(s.label)}</b>` : `<a data-depth="${i}">${esc(s.label)}</a>`)).join(" › ");
  $("panel").innerHTML = `<button class="close" aria-label="Close">×</button><div class="crumbs">${crumbs}</div><p class="muted">Loading…</p>`;
  wirePanel(stack);
  let got;
  try { got = await api(`/api/money/transactions?${qs}`); }
  catch (e) { $("panel").querySelector("p").outerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  const rows = got.rows, parts = [`<h2>${esc(level.label)} · ${money(got.total)} <span class="muted">(${got.count})</span></h2>`];
  if (!stack.some((s) => s.transfers)) {
    // The server adds these up over every transaction in the slice. Never add up `rows` here: only the newest
    // few hundred are sent, so their sum falls short of the total above them.
    const group = (key) => ((got.by || {})[key] || []).map((g) => [g.name, g.total, g.count]);
    const MOST = 60;
    // the next level down: by type, then by place; a level with only one group is skipped
    const keys = [];
    if (q.category && !q.detail) keys.push("detail");
    if (!q.merchant) keys.push("what");
    for (const key of keys) {
      const groups = group(key);
      if (groups.length > 1) {
        const max = groups[0][1];
        const rest = groups.slice(MOST), restSum = rest.reduce((s, g) => s + g[1], 0);
        parts.push(`<p class="muted">${key === "detail" ? "By type" : "By place"} · tap to go deeper</p>` +
          groups.slice(0, MOST).map(([k, v], i) => barRow(k, v, max, { attrs: `data-next="${i}"` })).join("") +
          (rest.length ? `<p class="muted">And ${rest.length} more, ${money(restSum)} in all.</p>` : ""));
        level._groups = groups; level._key = key;
        break;
      }
    }
  }
  parts.push(`<p class="muted" style="margin-top:14px">Transactions</p>` + rows.map((r) => `<div class="tx"><span class="muted">${esc(r.day.slice(5))}</span>
    <span>${esc(r.what)}<small>${esc([r.detail || r.to, r.account].filter(Boolean).join(" · "))}</small></span>
    <span class="amt">${money(r.amount)}</span></div>`).join("") + (got.count > rows.length ? `<p class="muted">Showing ${rows.length} of ${got.count}.</p>` : ""));
  $("panel").innerHTML = `<button class="close" aria-label="Close">×</button><div class="crumbs">${crumbs}</div>` + parts.join("");
  wirePanel(stack);
  $("panel").querySelectorAll("[data-next]").forEach((el) => el.onclick = () => {
    const [k] = level._groups[+el.dataset.next];
    drill(stack.concat([{ label: k, q: { [level._key === "what" ? "merchant" : "detail"]: k } }]));
  });
}

function wirePanel(stack) {
  $("panel").querySelector(".close").onclick = () => $("sheet").classList.remove("open");
  $("panel").querySelectorAll("[data-depth]").forEach((a) => a.onclick = () => {
    const depth = +a.dataset.depth;
    if (depth < 0) $("sheet").classList.remove("open"); else drill(stack.slice(0, depth + 1));
  });
}
$("sheet").onclick = (e) => { if (e.target === $("sheet")) $("sheet").classList.remove("open"); };

if (!token) $("main").innerHTML = '<p class="err">Open this page from the Buddy app (☰ → Money dashboard).</p>';
else load(period);
