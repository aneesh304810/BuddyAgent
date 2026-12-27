// MyDay: Buddy as your personal assistant and manager. Today (the hand-over: priorities, a plan with times, what
// needs you, email that needs you by group, what Buddy is handling), Week, Month, and Trips (each a whole plan from
// your booking emails: day by day, to-dos, travel agent, guide, safety and security, money, packing, documents in
// your vault). Every number and date comes from the server; every piece of text is escaped.

const params = new URLSearchParams(location.search);
function storageGet(k) { try { return localStorage.getItem(k); } catch { return null; } }
function storageSet(k, v) { try { localStorage.setItem(k, v); } catch {} }
if (params.get("token")) storageSet("buddyToken", params.get("token"));
const token = params.get("token") || storageGet("buddyToken") || "";
if (params.get("token") && storageGet("buddyToken") === token) history.replaceState(null, "", location.pathname);
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u) => /^https:\/\//.test(String(u || "")) ? String(u) : "";
const link = (u, text) => safeUrl(u) ? `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(text)}</a>` : esc(text);
const card = (title, body, foot) => `<section class="card"><h2>${title}</h2>${body}${foot ? `<p class="note">${foot}</p>` : ""}</section>`;
function notice(text) {
  const n = $("notice"); n.textContent = text; n.style.display = "block";
  clearTimeout(notice.t); notice.t = setTimeout(() => { n.style.display = "none"; }, 5000);
}
async function api(path, body) {
  const res = await fetch(path, body ? { method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : { headers: { Authorization: `Bearer ${token}` } });
  const out = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(out.detail || (res.status === 401 ? "Open MyDay from the Buddy app." : `Error ${res.status}`));
  return out;
}
const day = (iso) => new Date(iso + "T12:00:00").toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
const ICON = { bill: "💳", trip: "✈️", todo: "☑️", appointment: "📅", event: "🗓️", reminder: "⏰", promise: "🤝",
  task: "✔️", renewal: "🔁", ends: "⌛", notice: "📄" };

const TABS = [["today", "Today"], ["week", "Week"], ["month", "Month"], ["trips", "Trips"], ["email", "Email"]];
let tab = storageGet("mydayTab") || "today";
let monthAt = "", monthPick = "", openTrip = storageGet("mydayTrip") || "";

function tabs() {
  $("tabs").innerHTML = TABS.map(([k, l]) => `<button class="chip${k === tab ? " on" : ""}" role="tab" data-tab="${k}">${l}</button>`).join("");
  $("tabs").querySelectorAll("[data-tab]").forEach((b) => b.onclick = () => { tab = b.dataset.tab; storageSet("mydayTab", tab); if (tab !== "trips") openTrip = ""; show(); });
}

async function show() {
  tabs();
  $("main").innerHTML = '<p class="muted">Loading…</p>';
  try {
    if (tab === "today") await showToday();
    else if (tab === "week") await showWeek();
    else if (tab === "month") await showMonth();
    else if (tab === "trips") await (openTrip ? showTrip(openTrip) : showTrips());
    else await showEmail();
  } catch (e) { $("main").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

// Every item has a tick (done) and ⋯ (hide it, or take it out of a trip). The item changes at once; when the
// correction could teach a rule, Buddy asks first (the bar at the bottom), and only a yes makes it a rule.
const tripish = (i) => i.kind === "trip" || i.source === "Your bookings" || i.source === "Your trip";
function itemRow(i) {
  return `<div class="slot item${i.done ? " done" : ""}" data-key="${esc(i.key)}" data-title="${esc(i.title)}" data-kind="${esc(i.kind)}" data-tripish="${tripish(i) ? "1" : ""}">
    <input type="checkbox" class="tick" ${i.done ? "checked" : ""} aria-label="Done">
    <span class="t">${esc(i.time || "")}</span><span class="what">${ICON[i.kind] || "•"} ${esc(i.title)}
    ${i.detail ? `<small>${esc(i.detail)}</small>` : ""}${i.advice ? `<small>💡 ${esc(i.advice)}</small>` : ""}
    <small>${esc(i.source)}</small></span><button class="more" aria-label="More for this item">⋯</button></div>`;
}

async function correct(body) {
  const got = await api("/api/myday", { action: "correct", ...body });
  notice(got.said);
  if (got.ask) askBar(got.ask);
  return got;
}

function askBar(q) {
  const bar = $("ask");
  bar.innerHTML = `<p style="margin:0 0 8px">🧠 ${esc(q.said)}</p><div class="f"><button class="btn solid" data-a="1">Yes</button><button class="btn" data-a="0">No</button></div>`;
  bar.style.display = "block";
  bar.querySelectorAll("[data-a]").forEach((b) => b.onclick = async () => {
    bar.style.display = "none";
    try { const got = await api("/api/myday", { action: "answer", id: q.id, yes: b.dataset.a === "1" }); notice(got.said); if (got.ask) askBar(got.ask); show(); }
    catch (e) { notice(e.message); }
  });
}

function learnCards(l) {
  const out = [];
  if (l.asks.length) out.push(card("🧠 Buddy would like to learn", l.asks.map((q) => `<div class="slot"><span class="what">${esc(q.said)}</span>
      <span class="f" style="margin:0"><button class="btn solid" data-answer="${q.id}" data-yes="1">Yes</button><button class="btn" data-answer="${q.id}" data-yes="0">No</button></span></div>`).join(""),
    "Nothing changes for other items until you say yes."));
  if (l.review) out.push(card(esc(l.review.title), `<p class="muted" style="margin:0 0 6px">${esc(l.review.asked)} For example: ${esc(l.review.hint)}</p>
      <textarea id="reviewText" placeholder="Tell Buddy in your own words"></textarea>
      <div class="f"><button class="btn solid" id="reviewSend">Send</button><button class="btn" id="reviewFine">All good</button></div><div id="reviewOut"></div>`));
  return out;
}

function learnedCard(l) {
  return l.learned.length ? card("What Buddy learned from you", l.learned.map((r) => `<div class="slot"><span class="what">${esc(r.said.replace(/\?$/, "."))}
      <small>Since ${esc(r.created)} · used on ${r.uses} day${r.uses === 1 ? "" : "s"}</small></span><button class="btn" data-undorule="${r.id}">Undo</button></div>`).join(""),
    "Each one is a rule you said yes to. Undo stops it; the items it hid come back.") : "";
}

function wireLearn() {
  document.querySelectorAll("[data-answer]").forEach((b) => b.onclick = async () => {
    try { const got = await api("/api/myday", { action: "answer", id: Number(b.dataset.answer), yes: b.dataset.yes === "1" }); notice(got.said); if (got.ask) askBar(got.ask); show(); }
    catch (e) { notice(e.message); }
  });
  document.querySelectorAll("[data-undorule]").forEach((b) => b.onclick = async () => {
    try { notice((await api("/api/myday", { action: "undo_rule", id: Number(b.dataset.undorule) })).said); show(); } catch (e) { notice(e.message); }
  });
  const send = async (text) => {
    $("reviewOut").innerHTML = '<p class="muted">Reading it…</p>';
    try {
      const got = await api("/api/myday", { action: "review", text });
      notice(got.said);
      show();
    } catch (e) { $("reviewOut").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  };
  if ($("reviewSend")) $("reviewSend").onclick = () => { const t = $("reviewText").value.trim(); if (t) send(t); };
  if ($("reviewFine")) $("reviewFine").onclick = () => send("all good");
}

// --- Today --------------------------------------------------------------------------------------------------------
// --- Meals and water: by code on your server from Oura and your day; no AI model sees them -----------------------
function waterCard(w) {
  if (!w) return "";
  if (!w.target_ml) return card("💧 Water", `<p class="muted" style="margin:0">${esc(w.how.join(" "))}</p>${limitForm(w)}`);
  const pct = Math.min(100, Math.round(100 * w.had_ml / w.target_ml));
  const pace = w.behind_ml >= 250 ? `<span class="pill warn">${(w.behind_ml / 1000).toFixed(2)} L behind the day's pace</span>` : '<span class="pill good">on pace</span>';
  return card("💧 Water", `<p class="m-top" style="display:flex;justify-content:space-between;margin:0"><b>${(w.had_ml / 1000).toFixed(2)} of ${(w.target_ml / 1000).toFixed(1)} L</b>${pace}</p>
    <div class="bar"><i style="width:${pct}%"></i></div>
    <div class="f" style="margin-top:10px"><button class="btn solid" data-water="${w.glass}">+ Glass (${w.glass} ml)</button><button class="btn" data-water="${w.bottle}">+ Bottle (${w.bottle} ml)</button>${w.log.length ? '<button class="btn" id="waterUndo">Undo</button>' : ""}</div>
    <p class="why">Today's target: ${esc(w.how.join(", "))}. Reminders come only when you're behind, between ${esc(w.awake.from)} and ${esc(w.awake.to)}, and never in a meeting.</p>
    ${w.tips.length ? `<ul class="plain">${w.tips.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}${limitForm(w)}`);
}

function limitForm(w) {
  return `<details style="margin-top:8px"><summary class="muted">My doctor gave me a fluid limit</summary><div class="f"><input id="waterLimit" class="narrow" inputmode="numeric" placeholder="ml a day" value="${w.limit_ml || ""}"><button class="btn" id="waterLimitSave">Save</button></div></details>`;
}

function mealsCard(m) {
  if (!m || !m.meals.length) return "";
  const rows = m.meals.map((x) => `<div class="slot"><span class="t">${esc(x.time)}</span><span class="what"><b>${esc(x.name)}</b> <span class="muted">· ${x.kcal} kcal · ${x.protein_g} g protein</span>
      <small>${x.items.map((i) => `${esc(i.name)} (${esc(i.amount)})`).join(", ")}</small>${x.why.map((y) => `<small>💡 ${esc(y)}</small>`).join("")}</span></div>`).join("");
  const top = m.signals.length ? `<p class="muted" style="margin:0 0 6px">From your Oura Ring: ${esc(m.signals.join(" · "))}</p>` : (m.oura ? "" : '<p class="muted" style="margin:0 0 6px">Link your Oura Ring (Health) and the meals follow your sleep and activity.</p>');
  return card("🍽️ Your meals today", top + rows + (m.tips.length ? `<ul class="plain">${m.tips.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "")
    + (m.missing.length ? `<p class="note">For calorie targets Buddy needs ${esc(m.missing.join(", "))}.</p>` : ""), esc(m.note));
}

function wireBody() {
  document.querySelectorAll("[data-water]").forEach((b) => b.onclick = async () => {
    try { const w = await api("/api/myday", { action: "water", ml: Number(b.dataset.water) }); $("waterBox").innerHTML = waterCard(w); wireBody(); notice(`${(w.had_ml / 1000).toFixed(2)} L today`); }
    catch (e) { notice(e.message); }
  });
  if ($("waterUndo")) $("waterUndo").onclick = async () => { try { $("waterBox").innerHTML = waterCard(await api("/api/myday", { action: "water_undo" })); wireBody(); } catch (e) { notice(e.message); } };
  if ($("waterLimitSave")) $("waterLimitSave").onclick = async () => {
    try { const w = await api("/api/myday", { action: "water_limit", ml: Number($("waterLimit").value || 0) }); notice(w.said); $("waterBox").innerHTML = waterCard(w); wireBody(); }
    catch (e) { notice(e.message); }
  };
}

async function showToday() {
  const [t, body] = await Promise.all([api("/api/myday?view=today"), api("/api/myday?view=body").catch(() => null)]);
  const parts = [];
  parts.push(`<section class="card"><p class="hero">${esc(t.hello)} · ${esc(day(t.day))}</p>
    ${t.weather ? `<p class="muted" style="margin:0">☀️ ${esc(t.weather)}</p>` : ""}
    <div class="f" style="margin-top:10px"><button class="btn solid" id="planDay">Plan my day</button><button class="btn" id="planTomorrow">Plan tomorrow</button></div>
    <div id="planText"></div></section>`);
  const learn = t.learn || { asks: [], learned: [], review: null };
  parts.push(...learnCards(learn));
  if (t.trip_today) {
    const d = t.trip_today.today;
    parts.push(card(`✈️ Today on your ${esc(t.trip_today.title)} trip`, d ? (d.entries.map((e) => `<div class="slot"><span class="t">${esc(e.time)}</span><span class="what">${esc(e.what)}${e.detail ? `<small>${esc(e.detail)}</small>` : ""}</span></div>`).join("") || '<p class="muted">A free day.</p>')
      + (d.night ? `<p class="note">Tonight: ${esc(d.night)}</p>` : "") : "",
      `<a href="#" data-trip="${esc(t.trip_today.key)}">The whole plan: guide, safety, what's next →</a>`));
  }
  if (t.priorities.length) parts.push(card("Top priorities", t.priorities.map((p, n) => `<div class="slot"><span class="t">${n + 1}</span><span class="what">${ICON[p.kind] || "•"} ${esc(p.title)}${p.why ? `<small>${esc(p.why)}</small>` : ""}</span></div>`).join("")));
  if (t.needs_you.length) parts.push(card("Needs you", `<ul class="plain">${t.needs_you.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>`));
  if (t.plan.length) parts.push(card("Your plan for today", t.plan.map((p) => `<div class="slot${p.fixed ? "" : " sugg"}"><span class="t">${esc(p.time)}</span><span class="what">${ICON[p.kind] || "•"} ${esc(p.what)}${p.fixed ? "" : "<small>suggested time</small>"}</span></div>`).join(""),
    "Fixed times stay; dashed ones are Buddy's suggestion for your free hours."));
  if (body) parts.push(mealsCard(body.meals), `<div id="waterBox">${waterCard(body.water)}</div>`);
  if (t.email && t.email.count) parts.push(emailCard(t.email, true));
  if (t.nudges.length) parts.push(card("Heads-up", `<ul class="plain">${t.nudges.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>`));
  if (t.items.length) parts.push(card("Everything due today", t.items.map(itemRow).join("")));
  if (t.tomorrow.length) parts.push(card("Tomorrow", t.tomorrow.map(itemRow).join("")));
  if (t.handling.length) parts.push(card("Buddy is handling", `<ul class="plain">${t.handling.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>`));
  if (t.done_for_you && t.done_for_you.length) parts.push(doneCard(t.done_for_you));
  if (!t.items.length && !t.trip_today) parts.push(card("A clear day", '<p class="muted">Nothing is due today. Ask Buddy to plan the week, or look at the month.</p>'));
  parts.push(learnedCard(learn));
  $("main").innerHTML = parts.join("");
  wireCommon();
  wireLearn();
  wireBody();
  const plan = (scope) => async () => {
    $("planText").innerHTML = '<p class="muted">Writing your plan…</p>';
    try { const got = await api("/api/myday", { action: "plan", scope }); $("planText").innerHTML = `<p class="answer">${esc(got.plan)}</p>`; }
    catch (e) { $("planText").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  };
  $("planDay").onclick = plan("day");
  $("planTomorrow").onclick = plan("tomorrow");
}

// Done for you: what Buddy finished on your behalf this week (calls, forms, emails, messages), with the proof.
function doneCard(list) {
  const when = (iso) => new Date(iso + ":00Z").toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });
  return card("Done for you", list.map((d) => `<div class="slot"><span class="t" style="min-width:74px">${esc(when(d.when))}</span><span class="what"><b>${esc(d.what)}</b> · ${esc(d.title)}
      ${d.outcome ? `<small>${esc(d.outcome)}</small>` : ""}
      ${d.reference ? `<small>Reference: <b>${esc(d.reference)}</b></small>` : ""}
      ${/^https:\/\//.test(d.page || "") ? `<small><a href="${esc(d.page)}" target="_blank" rel="noopener">The page it was sent on</a></small>` : ""}</span></div>`).join(""),
    "The last 7 days. Each was done after your yes. Ask Buddy \"what have you done for me?\" for more.");
}

// --- Email that needs you, by group -----------------------------------------------------------------------------
function emailCard(mail, brief) {
  const groups = mail.groups.map((g) => `<p class="grp">${esc(g.group)}</p>` + g.emails.slice(0, brief ? 4 : 50).map((m) =>
    `<div class="check mail" data-mkey="${esc(m.key)}" data-subject="${esc(m.subject)}" data-sender="${esc(m.address || "")}" data-from="${esc(m.from)}" data-group="${esc(g.group)}"><input type="checkbox" data-done="${esc(m.key)}" aria-label="Done"><span class="what">
      ${m.urgent ? '<span class="pill bad">urgent</span> ' : ""}${m.reply ? '<span class="pill warn">reply</span> ' : ""}<b>${esc(m.from)}</b>${m.relation ? ` <span class="muted">(${esc(m.relation)})</span>` : ""}
      <small>${esc(m.subject)}</small><small>${esc(m.why)} · ${esc(m.received)}</small></span><button class="more" aria-label="More for this email">⋯</button></div>`).join("")).join("");
  return card(`Email that needs you (${mail.count})`, groups, brief ? `<a href="#" data-tabgo="email">All of it, and who always shows →</a>` : "");
}

async function showEmail() {
  const mail = await api("/api/myday?view=email");
  $("main").innerHTML = (mail.count ? emailCard(mail, false) : card("Email that needs you", '<p class="muted">Nothing urgent, nobody waiting on a reply, nothing from the people you follow in the last 3 days.</p>'))
    + card("Always show email from", `<p class="muted" style="margin:0 0 6px">Family and the people Buddy knows as family or work show by themselves. Add anyone else (a name or an address, like 1800WHK Updates).</p>
      <div class="f"><input id="pinWho" class="grow" placeholder="Suvro, 1800WHK Updates, someone@example.com"><button class="btn solid" id="pinAdd">Add</button></div>
      <div>${(mail.pinned || []).map((p) => `<span class="pick">${esc(p)} <button class="btn" data-unpin="${esc(p)}" aria-label="Remove">✕</button></span>`).join("")}</div>`);
  wireCommon();
  $("pinAdd").onclick = async () => {
    const who = $("pinWho").value.trim();
    if (!who) return;
    try { notice((await api("/api/myday", { action: "pin", who })).said); show(); } catch (e) { notice(e.message); }
  };
  document.querySelectorAll("[data-unpin]").forEach((b) => b.onclick = async () => {
    try { await api("/api/myday", { action: "unpin", who: b.dataset.unpin }); show(); } catch (e) { notice(e.message); }
  });
}

// --- Week and Month ---------------------------------------------------------------------------------------------
async function showWeek() {
  const w = await api("/api/myday?view=week");
  const max = Math.max(1, ...Object.values(w.load || {}));
  const body = w.days.length ? w.days.map((d) => `<p class="day">${esc(day(d.day))} <span class="muted">· ${d.items.length}</span></p>
    <div class="loadbar"><i style="width:${Math.round(100 * d.items.length / max)}%"></i></div>${d.items.map(itemRow).join("")}`).join("")
    : '<p class="muted">Nothing due in the next 7 days.</p>';
  $("main").innerHTML = `<section class="card"><div class="f"><button class="btn solid" id="planWeek">Plan my week</button></div><div id="planText"></div></section>`
    + card("The next 7 days", body);
  $("planWeek").onclick = async () => {
    $("planText").innerHTML = '<p class="muted">Writing your week…</p>';
    try { $("planText").innerHTML = `<p class="answer">${esc((await api("/api/myday", { action: "plan", scope: "week" })).plan)}</p>`; }
    catch (e) { $("planText").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  };
}

async function showMonth() {
  const m = await api("/api/myday?view=month" + (monthAt ? `&month=${encodeURIComponent(monthAt)}` : ""));
  monthAt = m.month;
  const first = new Date(m.month + "-01T12:00:00");
  const days = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
  const byDay = Object.fromEntries(m.days.map((d) => [d.day, d.items]));
  const today = new Date().toISOString().slice(0, 10);
  const inTrip = (iso) => m.trips.some((t) => t.start <= iso && iso <= t.end);
  const cells = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].map((d) => `<span class="dow">${d}</span>`);
  for (let i = 0; i < (first.getDay() + 6) % 7; i++) cells.push("<span></span>");
  for (let n = 1; n <= days; n++) {
    const iso = `${m.month}-${String(n).padStart(2, "0")}`;
    const count = (byDay[iso] || []).length;
    cells.push(`<button data-day="${iso}" class="${iso === today ? "today " : ""}${iso === monthPick ? "on " : ""}${inTrip(iso) ? "trip" : ""}">${n}${count ? `<i>${count}</i>` : ""}</button>`);
  }
  const label = first.toLocaleDateString(undefined, { month: "long", year: "numeric" });
  const pick = monthPick && byDay[monthPick] ? `<p class="day">${esc(day(monthPick))}</p>${byDay[monthPick].map(itemRow).join("")}` : "";
  const trips = m.trips.length ? `<p class="note">${m.trips.map((t) => `✈️ <a href="#" data-trip="${esc(t.key)}">${esc(t.title)}</a> ${esc(day(t.start))} – ${esc(day(t.end))}`).join("<br>")}</p>` : "";
  const total = m.days.reduce((a, d) => a + d.items.length, 0);
  $("main").innerHTML = card(`<span style="display:flex;justify-content:space-between;align-items:center"><button class="btn" id="mPrev" aria-label="Previous month">‹</button>${esc(label)}<button class="btn" id="mNext" aria-label="Next month">›</button></span>`,
    `<div class="cal">${cells.join("")}</div>${trips}<p class="muted">${total} things this month. Tap a day.</p>${pick}`)
    + (m.days.length ? card("The month, day by day", m.days.map((d) => `<p class="day">${esc(day(d.day))}</p>${d.items.map(itemRow).join("")}`).join("")) : "");
  wireCommon();
  const move = (k) => () => { const d = new Date(first.getFullYear(), first.getMonth() + k, 1); monthAt = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`; monthPick = ""; show(); };
  $("mPrev").onclick = move(-1); $("mNext").onclick = move(1);
  document.querySelectorAll("[data-day]").forEach((b) => b.onclick = () => { monthPick = b.dataset.day; show(); });
}

// --- Trips -------------------------------------------------------------------------------------------------------
async function showTrips() {
  const got = await api("/api/myday?view=trips");
  const held = got.forwards_waiting.map((h) => `<div class="check"><span class="what"><b>${esc(h.name || h.forwarder)}</b> forwarded ${h.emails.length} booking${h.emails.length === 1 ? "" : "s"}
      <small>${h.emails.slice(0, 3).map(esc).join(" · ")}</small>
      <span class="f"><button class="btn solid" data-approve="${esc(h.forwarder)}">They're mine: add them</button><button class="btn" data-reject="${esc(h.forwarder)}">No</button></span></span></div>`).join("");
  const STATUS = { now: "on now", coming: "coming", past: "just back" };
  $("main").innerHTML = (held ? card("Forwarded bookings waiting for you", held, "Bookings forwarded by someone Buddy doesn't know yet wait for your yes.") : "")
    + card("Your trips", got.trips.length ? got.trips.map((t) => `<button class="part" data-trip="${esc(t.key)}"><span>✈️ ${esc(t.title)}<small>${esc(day(t.start))} – ${esc(day(t.end))} · ${t.days} days · ${esc(STATUS[t.status] || t.status)}</small></span><span>›</span></button>`).join("")
      : '<p class="muted">No trips yet. Buddy builds them from your booking emails (forwarded ones too) and flights it finds.</p>',
      `<a href="#" id="readNow">Read my booking emails now</a>`);
  wireCommon();
  $("readNow").onclick = async (e) => { e.preventDefault(); notice("Reading your booking emails…"); try { const r = await api("/api/myday", { action: "refresh" }); notice((r.said || []).join(" ") || "Nothing new."); show(); } catch (err) { notice(err.message); } };
  document.querySelectorAll("[data-approve]").forEach((b) => b.onclick = async () => { notice("Adding them…"); try { notice((await api("/api/myday", { action: "approve", who: b.dataset.approve })).said); show(); } catch (e) { notice(e.message); } });
  document.querySelectorAll("[data-reject]").forEach((b) => b.onclick = async () => { try { notice((await api("/api/myday", { action: "reject", who: b.dataset.reject })).said); show(); } catch (e) { notice(e.message); } });
}

// Ratings from each review source, each with its own name and link (the sources' terms). Only the places' IDs and
// links are kept; a tap reads today's ratings live.
const srcLinks = (links) => Object.entries(links || {}).map(([s, u]) => link(u, s)).join(" · ");
const ratingsBtn = (ids) => ids && Object.keys(ids).length ? ` <button class="btn" data-ratings="${esc(JSON.stringify(ids))}">Ratings</button>` : "";
const stars = (reviews) => (reviews || []).map((r) => `${link(r.url, r.source)} ${esc(r.rating)}★${r.count ? ` (${Number(r.count).toLocaleString()})` : ""}${r.rank ? ` · ${esc(r.rank)}` : ""}`).join(" · ");
const PRICE = ["free", "$", "$$", "$$$", "$$$$"];
function dayPlan(dp) {
  if (!dp) return "";
  const sights = dp.sights.map((s) => `<div class="slot"><span class="t">${esc(s.leave_by || s.arrive)}</span><span class="what">🚗 ${s.leave_by ? `Leave by ${esc(s.leave_by)} for` : "Be at"} <b>${esc(s.title)}</b>
      <small>Arrive ${esc(s.arrive)}${s.at_opening ? " (when it opens)" : ""}${s.travel_min ? ` · ${s.travel_min} min from ${esc(s.from)}, ${esc(s.how)}` : ""}</small>
      ${s.why_time ? `<small>⏰ ${esc(s.why_time)}</small>` : ""}<small>${srcLinks(s.links)}${ratingsBtn(s.ids)}</small></span></div>`).join("");
  const eat = (label, list) => list.length ? `<p class="grp">${label}</p>` + list.map((r) => `<div class="slot"><span class="t">${r.cheap ? "$" : ""}</span><span class="what">🍽️ ${esc(r.name)}${r.metres != null ? ` <span class="muted">· ${r.metres} m</span>` : ""}<small>Well rated on ${esc((r.sources || []).join(", "))} · ${srcLinks(r.links)}${ratingsBtn(r.ids)}</small></span></div>`).join("") : "";
  return sights + eat("Lunch near the sights (cheap, well reviewed)", dp.lunch || []) + eat(`Dinner near ${esc(dp.stay || "your stay")}`, dp.dinner || []);
}

const MEAL = { breakfast: "🥐 Breakfast", lunch: "🍽️ Lunch", dinner: "🍽️ Dinner", coffee: "☕ Coffee", snack: "🥙 Snack" };
function dishRow(d) {
  const tags = [d.veg === true ? "🌱 vegetarian" : "", d.spicy ? "🌶️".repeat(d.spicy) : "", d.price, (d.contains || []).length ? `contains ${d.contains.join(", ")}` : ""].filter(Boolean);
  return `<div class="slot"><span class="t">${d.must_try ? "⭐" : "•"}</span><span class="what"><b>${esc(d.name)}</b>${d.local_name && d.local_name !== d.name ? ` <span class="muted">(${esc(d.local_name)})</span>` : ""}${d.must_try ? ' <span class="pill good">must try</span>' : ""}${d.fits_you === false ? ' <span class="pill warn">not for you</span>' : ""}
    <small>${esc(d.what)}</small>${d.how ? `<small>🍴 ${esc(d.how)}</small>` : ""}${(d.where || []).length ? `<small>📍 Try it at ${esc(d.where.join(", "))}</small>` : ""}
    ${tags.length ? `<small>${tags.map(esc).join(" · ")}</small>` : ""}${d.tip ? `<small>💡 ${esc(d.tip)}</small>` : ""}</span></div>`;
}

function eatToday(list, dishes) {
  if (!list.length && !(dishes || []).length) return "";
  return `<p class="grp">Eat today</p>` + ((dishes || []).length ? `<p class="note" style="margin:0 0 4px">🥘 Try: ${dishes.map(esc).join(", ")} (details under Dishes to try)</p>` : "") + list.map((p) => `<div class="slot"><span class="t">${esc((MEAL[p.meal] || "🍴").split(" ")[0])}</span><span class="what">${p.must_try ? "<b>Must try:</b> " : ""}${link(p.link, p.name)}${p.area ? ` <span class="muted">· ${esc(p.area)}</span>` : ""}
      ${p.speciality ? `<small>Order: <b>${esc(p.speciality)}</b></small>` : ""}<small>${[p.meal && (MEAL[p.meal] || "").split(" ").slice(1).join(" "), p.rating, p.price].filter(Boolean).map(esc).join(" · ")}</small>
      ${p.why ? `<small>${esc(p.why)}</small>` : ""}${p.links && Object.keys(p.links).length ? `<small>${srcLinks(p.links)}${ratingsBtn(p.ids)}</small>` : ""}</span></div>`).join("");
}

async function showTrip(key) {
  const p = await api(`/api/myday?view=trip&trip=${encodeURIComponent(key)}`);
  const a = p.advice;
  const parts = [`<p><a href="#" id="back">‹ All trips</a></p>`,
    `<section class="card"><p class="hero">✈️ ${esc(p.title)}</p><p class="muted" style="margin:0">${esc(day(p.start))} – ${esc(day(p.end))} · ${p.days} days</p>
     <div class="f" style="margin-top:10px"><button class="btn solid" id="advise">${a ? "Refresh the advice" : "Make the whole plan: agent, guide, safety"}</button></div>
     ${a && a.outdated ? '<p class="pill warn" style="display:inline-block;margin-top:8px">Made before restaurants by day, transport and the money plan were added: tap Refresh the advice</p>' : ""}
     ${a ? `<p class="note">Advice made ${esc(a.made)}, refreshed weekly (every 3 days near and during the trip)${a.weather ? ` · ${esc(a.weather)}` : ""}</p>` : ""}</section>`];
  parts.push(card("Day by day", p.itinerary.map((d, n) => `<p class="day">Day ${n + 1} · ${esc(day(d.day))}${d.city ? ` · ${esc(d.city)}` : ""}</p>`
    + (d.entries.map((e) => `<div class="slot"><span class="t">${esc(e.time)}</span><span class="what">${esc(e.what)}${e.detail ? `<small>${esc(e.detail)}</small>` : ""}${e.confirmation ? `<small>Confirmation ${esc(e.confirmation)}</small>` : ""}</span></div>`).join("") || `<p class="muted">${d.free ? "Free day: see the guide's picks below." : "Nothing booked."}</p>`)
    + (d.night ? `<small class="muted">🛏️ ${esc(d.night)}</small>` : "") + (d.no_stay ? '<p class="pill bad">No place to stay booked for this night</p>' : "")
    + (a ? (a.guide || []).filter((g) => g.day === d.day).map((g) => `<p class="note">⭐ ${link(g.link, g.title)} — ${esc(g.why)}${g.links && Object.keys(g.links).length ? `<br><small>${srcLinks(g.links)}${ratingsBtn(g.ids)}</small>` : ""}</p>`).join("") : "")
    + (a ? eatToday((a.eat_by_day || {})[d.day] || [], (a.dishes_by_day || {})[d.day] || []) : "")
    + (a ? dayPlan((a.days_plan || []).find((x) => x.day === d.day)) : "")).join(""),
    a && (a.review_sources || []).length > 1 ? `Ratings from ${esc(a.review_sources.join(", "))}; times to leave from opening hours, the best time to be there and the travel time from your stay.` : ""));
  parts.push(card("To do", p.todo.map((c) => `<div class="check${c.done ? " done" : ""}"><input type="checkbox" data-done="${esc(c.key)}" ${c.done ? "checked" : ""} aria-label="Done"><span class="what">${esc(c.text)}<small>By ${esc(day(c.by))}${c.why ? ` · ${esc(c.why)}` : ""}</small></span></div>`).join("")));
  if (a) {
    if (a.agent.length) parts.push(card("Your travel agent: to arrange", a.agent.map((x) => `<div class="slot"><span class="t">${x.by ? esc(day(x.by)) : ""}</span><span class="what">${link(x.link, x.title)}<small>${esc(x.why)}</small></span></div>`).join(""), "Buddy never books or pays: these link to the official or the provider's own page."));
    const guide = a.guide.filter((g) => !g.day);
    if (guide.length) parts.push(card("Your guide: see, eat, do", guide.map((g) => `<div class="slot"><span class="t">${{ see: "👀", eat: "🍽️", do: "🎟️", shop: "🛍️" }[g.kind] || "•"}</span><span class="what">${link(g.link, g.title)}${g.city ? ` <span class="muted">· ${esc(g.city)}</span>` : ""}<small>${esc(g.why)}</small></span></div>`).join("")));
    const s = a.safety;
    parts.push(card("Safety and security", `${s.advisory ? `<p style="margin:0 0 6px"><b>${esc(s.advisory)}</b> ${s.source ? link(s.source, "(source)") : ""}</p>` : ""}
      ${s.emergency.length ? `<p class="grp">Emergency</p><ul class="plain">${s.emergency.map((e) => `<li>${esc(e.what)}: <b>${esc(e.number)}</b></li>`).join("")}</ul>` : ""}
      ${s.embassy && s.embassy.name ? `<p class="grp">Embassy</p><p style="margin:0">${link(s.embassy.link, s.embassy.name)}<br><span class="muted">${esc(s.embassy.phone)} · ${esc(s.embassy.address)}</span></p>` : ""}
      ${[["Scams to avoid", s.scams], ["Avoid", s.avoid], ["Stay safe", s.tips], ["Health", s.health]].filter(([, v]) => v && v.length).map(([h, v]) => `<p class="grp">${h}</p><ul class="plain">${v.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`).join("")}`,
      "From official sources (the government's travel advisory, the embassy, health notices); check them again before you go."));
    if ((a.transport || []).length) parts.push(card("🚇 Getting around (cheapest well-reviewed)", a.transport.map((x) => `<div class="slot"><span class="t">${esc(x.city)}</span><span class="what"><b>${esc(x.route || x.city)}</b>: ${link(x.link, x.how)}<small>${[x.price, x.rating].filter(Boolean).map(esc).join(" · ")}</small>${x.tip ? `<small>💡 ${esc(x.tip)}</small>` : ""}</span></div>`).join(""),
      "From what travellers' reviews say; prices change, so check before you go."));
    const f = a.food || { dishes: [], places: [], tips: [] };
    if (f.dishes.length) parts.push(card("🥘 Dishes to try", f.dishes.map(dishRow).join(""),
      "Must-try first. 🌱 vegetarian · 🌶️ how spicy. \"Not for you\" is worked out on your server from your diet plan (eggs, fish or meat), never sent to any AI."));
    if (f.places.length || f.tips.length) parts.push(card("🍽️ Food adviser", ""
      + (f.places.length ? `<p class="grp">Cheap and well reviewed</p>${f.places.map((p) => `<div class="slot"><span class="t">${esc(p.city)}</span><span class="what">${link(p.link, p.name)}${p.area ? ` <span class="muted">· ${esc(p.area)}</span>` : ""}${p.speciality ? `<small>Order: <b>${esc(p.speciality)}</b></small>` : ""}<small>${[p.rating, p.price].filter(Boolean).map(esc).join(" · ")}${p.links && Object.keys(p.links).length ? ` · ${srcLinks(p.links)}${ratingsBtn(p.ids)}` : ""}</small><small>${esc(p.why)}</small></span></div>`).join("")}` : "")
      + (f.tips.length ? `<p class="grp">Food and water</p><ul class="plain">${f.tips.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""),
      "When you're near one of these at a mealtime, Buddy tells you."));
    const m = a.money_plan || {};
    if (m.verdict || (m.options || []).length) parts.push(card("💵 Money plan", `${m.currency || m.rate ? `<p class="muted" style="margin:0 0 6px">${esc([m.currency, m.rate].filter(Boolean).join(" · "))}</p>` : ""}
      ${m.verdict ? `<p style="margin:0 0 8px"><b>${esc(m.verdict)}</b></p>` : ""}
      ${(m.options || []).map((o) => `<div class="slot"><span class="what">${esc(o.option)}<small>${esc(o.cost)}</small><small>${esc(o.why)}</small></span></div>`).join("")}
      ${(m.cards || []).length ? `<p class="grp">Your cards</p>${m.cards.map((c) => `<div class="slot"><span class="what"><b>${esc(c.card)}</b>: ${esc(c.use_for)}<small>${esc(c.why)}</small></span></div>`).join("")}` : ""}
      ${m.cash ? `<p class="grp">Cash</p><p style="margin:0">${esc(m.cash)}</p>` : ""}
      ${(m.tips || []).length ? `<ul class="plain">${m.tips.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}`,
      "From your cards' published fees (names only went to Claude, never numbers) and today's rates found on the web."));
    if (a.money.length) parts.push(card("Money and customs", `<ul class="plain">${a.money.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`));
    if (a.packing.length) parts.push(card("Packing list", a.packing.map((x) => `<div class="check${x.done ? " done" : ""}"><input type="checkbox" data-done="${esc(x.key)}" ${x.done ? "checked" : ""} aria-label="Packed"><span class="what">${esc(x.item)}${x.why ? `<small>${esc(x.why)}</small>` : ""}</span></div>`).join("")));
  }
  parts.push(card("Bookings", p.bookings.map((b) => `<div class="slot"><span class="t">${esc(day(b.start).split(",")[0])}</span><span class="what">${esc(b.what)}<small>${[b.provider, b.confirmation && `Confirmation ${b.confirmation}`, b.travellers.length && b.travellers.join(", ")].filter(Boolean).map(esc).join(" · ")}</small><small>From ${esc(b.source)}</small></span><button class="btn" data-out="${esc(b.id)}" data-outtitle="${esc(b.what)}">Not part of this trip</button></div>`).join("")));
  if (p.files.length || p.documents.length) parts.push(card("Documents (in your vault)", p.files.map((f) => `<div class="slot"><span class="t">📎</span><span class="what">${esc(f.name)}</span><button class="btn" data-open="${esc(f.item_id)}">Open</button></div>`).join("")
    + p.documents.map((d) => `<div class="slot"><span class="t">📄</span><span class="what">${esc(d.title)}<small>${[d.who, d.reference, d.expires && `until ${d.expires}`].filter(Boolean).map(esc).join(" · ")}</small></span></div>`).join(""),
    "Tickets and vouchers from your booking emails are kept encrypted in your library's vault. Opening one here is your yes to unlock it."));
  if (a && (a.research || []).length) parts.push(card("What research says", `<ul class="plain">${a.research.map((r) => `<li>${link(r.url, r.title)} <span class="muted">(${esc([r.kind, r.year].filter(Boolean).join(", "))})</span></li>`).join("")}</ul>`,
    "From Buddy's research library, used for the jet lag and staying-well advice. Research describes groups of people, not you."));
  if (a && a.sources.length) parts.push(card("Sources", `<ul class="plain">${a.sources.map((u) => `<li>${link(u, u.replace(/^https:\/\//, "").slice(0, 70))}</li>`).join("")}</ul>`));
  $("main").innerHTML = parts.join("");
  wireCommon();
  $("back").onclick = (e) => { e.preventDefault(); openTrip = ""; storageSet("mydayTrip", ""); show(); };
  $("advise").onclick = async () => {
    $("advise").disabled = true; notice("Putting the plan together: the agent, the guide and safety (about a minute)…");
    try { await api("/api/myday", { action: "advise", trip: p.key }); show(); } catch (e) { notice(e.message); $("advise").disabled = false; }
  };
  document.querySelectorAll("[data-open]").forEach((b) => b.onclick = async () => {
    try { const got = await api(`/api/library/${encodeURIComponent(b.dataset.open)}/link`, {}); location.href = got.url; } catch (e) { notice(e.message); }
  });
}

// --- shared wiring ----------------------------------------------------------------------------------------------------
function wireCommon() {
  document.querySelectorAll("[data-trip]").forEach((el) => el.onclick = (e) => { e.preventDefault(); tab = "trips"; openTrip = el.dataset.trip; storageSet("mydayTab", tab); storageSet("mydayTrip", openTrip); show(); });
  document.querySelectorAll("[data-tabgo]").forEach((el) => el.onclick = (e) => { e.preventDefault(); tab = el.dataset.tabgo; storageSet("mydayTab", tab); show(); });
  document.querySelectorAll(".item .tick").forEach((el) => el.onchange = async () => {
    const row = el.closest(".item");
    try {
      if (el.checked) await correct({ what: "done", key: row.dataset.key, title: row.dataset.title, kind: row.dataset.kind });
      else notice((await api("/api/myday", { action: "put_back", what: "done", key: row.dataset.key })).said);
      row.classList.toggle("done", el.checked);
    } catch (e) { notice(e.message); el.checked = !el.checked; }
  });
  document.querySelectorAll(".more").forEach((b) => b.onclick = () => {
    const row = b.closest(".item, .mail");
    const open = row.nextElementSibling && row.nextElementSibling.classList.contains("acts");
    document.querySelectorAll(".acts").forEach((a) => a.remove());
    if (open) return;
    const acts = document.createElement("div");
    acts.className = "acts f";
    if (row.classList.contains("mail")) {
      acts.innerHTML = `<button class="btn" data-act="not_urgent">Not urgent</button><button class="btn" data-act="hide">Hide</button>
        <select aria-label="Move to group" data-act="group"><option value="">Move to…</option>${["Family", "Work", "Finance", "Home", "Kids & school", "Travel", "Health", "Other"].filter((g) => g !== row.dataset.group).map((g) => `<option>${g}</option>`).join("")}</select>
        <button class="btn" data-act="pin">Always show ${esc(row.dataset.from)}</button>`;
    } else {
      acts.innerHTML = `<button class="btn" data-act="hide">Hide</button>${row.dataset.tripish ? '<button class="btn" data-act="not_trip">Not part of a trip</button>' : ""}`;
    }
    row.after(acts);
    const mailBody = () => ({ key: row.dataset.mkey, title: row.dataset.subject, sender: row.dataset.sender, kind: "email" });
    const itemBody = () => ({ key: row.dataset.key, title: row.dataset.title, kind: row.dataset.kind });
    acts.querySelectorAll("button[data-act]").forEach((x) => x.onclick = async () => {
      try {
        if (x.dataset.act === "pin") notice((await api("/api/myday", { action: "pin", who: row.dataset.from })).said);
        else await correct({ what: x.dataset.act, ...(row.classList.contains("mail") ? mailBody() : itemBody()) });
        show();
      } catch (e) { notice(e.message); }
    });
    const sel = acts.querySelector("select");
    if (sel) sel.onchange = async () => { if (!sel.value) return; try { await correct({ what: "group", value: sel.value, ...mailBody() }); show(); } catch (e) { notice(e.message); } };
  });
  document.querySelectorAll("[data-ratings]").forEach((b) => b.onclick = async () => {
    b.disabled = true; b.textContent = "…";
    try { const got = await api(`/api/myday?view=ratings&ids=${encodeURIComponent(b.dataset.ratings)}`); b.outerHTML = got.ratings.length ? `<span>${stars(got.ratings)}</span>` : '<span class="muted">No ratings found</span>'; }
    catch (e) { notice(e.message); b.disabled = false; b.textContent = "Ratings"; }
  });
  document.querySelectorAll("[data-out]").forEach((b) => b.onclick = async () => {
    try { await correct({ what: "not_trip", key: b.dataset.out, title: b.dataset.outtitle, kind: "booking" }); show(); } catch (e) { notice(e.message); }
  });
  document.querySelectorAll("[data-done]").forEach((el) => el.onchange = async () => {
    try { await api("/api/myday", { action: "done", key: el.dataset.done, done: el.checked }); el.closest(".check")?.classList.toggle("done", el.checked); }
    catch (e) { notice(e.message); el.checked = !el.checked; }
  });
}

show();
