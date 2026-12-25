// Buddy card benefits: every card, its credits (used / left / days left), and each credit's details.
// Every number comes from Buddy's server; bank and card text is always escaped.

const params = new URLSearchParams(location.search);
function storageGet(k) { try { return localStorage.getItem(k); } catch { return null; } }
function storageSet(k, v) { try { localStorage.setItem(k, v); } catch {} }
if (params.get("token")) storageSet("buddyToken", params.get("token"));
const token = params.get("token") || storageGet("buddyToken") || "";
if (params.get("token") && storageGet("buddyToken") === token) history.replaceState(null, "", location.pathname);

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (v) => v == null ? "–" : (v < 0 ? "−" : "") +
  (Math.abs(v) >= 100 ? "$" + Math.round(Math.abs(v)).toLocaleString() : "$" + Math.abs(Number(v)).toFixed(Number(v) % 1 ? 2 : 0));
const day = (iso) => { if (!iso) return ""; const d = new Date(iso + "T12:00:00"); return d.toLocaleDateString(undefined, { month: "short", day: "numeric" }); };
const card = (title, body, extra = "") => `<section class="card" ${extra}><h2>${title}</h2>${body}</section>`;
const PERIOD = { monthly: "every month", quarterly: "every quarter", semiannual: "every 6 months", annual: "every year", once: "one time" };
let data = null;

async function api(path, body) {
  const res = await fetch(path, body ? { method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify(body) } : { headers: { Authorization: `Bearer ${token}` } });
  const out = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(out.detail || `Error ${res.status}`);
  return out;
}

async function load() {
  try { data = await api("/api/cards/dashboard"); render(); }
  catch (e) { $("main").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

function progress(x) {
  const pct = x.amount ? Math.min(100, (100 * (x.used || 0)) / x.amount) : 0;
  const late = x.left > 0 && x.days_left <= 14;
  return `<span class="prog${late ? " warn" : ""}"><i style="width:${pct}%"></i></span>`;
}

function creditRow(c, x, ci, xi) {
  const meta = [PERIOD[x.period] || x.period, x.resets === "anniversary" ? "card anniversary" : ""].filter(Boolean).join(" · ");
  const chips = (x.enrollment ? '<span class="chip2">enroll first</span>' : "") +
    (x.tracked && x.left > 0 && x.days_left <= 14 ? `<span class="chip2 warn">${x.days_left}d left</span>` : "");
  const right = x.tracked
    ? `${progress(x)}<span class="rt">${money(x.left)} left<br>${x.days_left}d · ${esc(day(x.ends))}</span>`
    : `<span class="rt">${money(x.amount)}</span><button class="btn" data-track="${ci}:${xi}">+ Track</button>`;
  const note = x.note ? `<span class="ev">${esc(x.note)}</span>` : "";
  return `<div class="credit" data-open="${ci}:${xi}"><div class="nm"><b>${esc(x.name)}${chips}</b><small>${money(x.amount)} ${esc(meta)}</small>${note}${evidence(x)}</div>${right}</div>`;
}

const TAB_KEY = "cardsTab";
let tab = storageGet(TAB_KEY) || "overview";

function evidence(x) {  // what the card's own statement (Plaid) says about this credit
  if (x.tracked) {
    const seen = (x.credits_seen || []).slice(-1)[0];
    if (seen) return `<span class="ev good">✓ ${money(seen.amount)} statement credit on ${esc(day(seen.day))}</span>`;
    if (x.maybe_pending) return `<span class="ev">You spent there; ${money(x.maybe_pending)} of credit may still post</span>`;
    if (x.used > 0) return `<span class="ev good">✓ ${money(x.used)} marked used</span>`;
    return x.statement_through ? `<span class="ev warn">Not used yet: no statement credit through ${esc(day(x.statement_through))}</span>` : "";
  }
  if ((x.seen || []).length) return `<span class="ev good">✓ Looks used: ${money(x.seen_used)} statement credit on ${esc(day(x.seen.slice(-1)[0].day))}</span>`;
  return x.statement_through ? `<span class="ev">No statement credit this period (through ${esc(day(x.statement_through))})</span>` : "";
}

function tabs() {
  const all = [["overview", "Overview"], ["category", "By category"], ["best", "Best card"], ["missed", "Missed rewards"], ["rewards", "Points & bonuses"], ["cards", "My cards"]];
  return `<div class="chips" style="margin:2px 0 12px">${all.map(([k, l]) => `<button class="chip${k === tab ? " on" : ""}" data-tab="${k}">${l}</button>`).join("")}</div>`;
}

function comingUp(d, limit) {
  const rows = d.coming_up.slice(0, limit);
  if (!rows.length) return card("Coming up", `<p class="muted">Nothing tracked is running out. ${d.cards.some((c) => c.credits.some((x) => !x.tracked)) ?
    "Track your credits (My cards → Track all) and Buddy shows each one here with its date." : ""}</p>`);
  return card("Coming up", `<p class="muted" style="margin:-6px 0 6px">Credits with money left, by the date they reset or expire</p>` + rows.map((x) => {
    const dt = new Date((x.ends || "") + "T12:00:00");
    const ci = d.cards.findIndex((c) => c.card === x.card), xi = ci >= 0 ? d.cards[ci].credits.findIndex((y) => y.id === x.id) : -1;
    return `<div class="soon" data-open="${ci}:${xi}"><div class="date"><b>${dt.toLocaleDateString(undefined, { month: "short" })}</b><span>${dt.getDate()}</span></div>
      <div class="what"><b>${money(x.year_value)} ${esc(x.name)}</b><span>${money(x.left)} ${x.days_left <= 31 ? "expiring" : "left"} · ${esc(x.card)}</span>${evidence(x)}</div>
      ${x.days_left <= 14 ? `<span class="chip2 warn">${x.days_left}d</span>` : ""}</div>`;
  }).join("") + (d.coming_up.length > limit ? `<p><button class="btn" data-tab="cards">Show all</button></p>` : ""));
}

function categoryTiles(d) {
  return card("Browse by category", `<p class="muted" style="margin:-6px 0 6px">Benefits you might be missing</p>` + d.browse.map((g) =>
    `<div class="cat" data-cat="${esc(g.category)}"><span class="icon">${g.icon}</span><div class="what"><b>${esc(g.category)}</b><span>${esc(g.preview)}</span></div>
      <div class="rt">${g.year_value ? money(g.year_value) + "/yr" : ""}${g.expiring ? `<br><span class="chip2 warn">${g.expiring} expiring</span>` : ""}</div></div>`).join(""));
}

function byCategory(d) {
  return d.browse.map((g) => card(`${g.icon} ${esc(g.category)} <span class="muted" style="font-weight:400">· ${g.count} benefit${g.count === 1 ? "" : "s"}</span>`,
    g.subs.map((s, si) => `<div class="sub" data-sub="${esc(g.category)}|${si}"><div class="what"><b>${esc(s.name)}</b>
        <span>${s.count} benefit${s.count === 1 ? "" : "s"} from ${s.cards} card${s.cards === 1 ? "" : "s"}</span>
        ${s.expiring ? `<span class="chip2 warn" style="margin:4px 0 0">${s.expiring} expiring</span>` : ""}</div>
      <div class="rt">${s.year_value ? `<b>${money(s.year_value)}</b><br><span class="muted">a year</span>` : ""}</div></div>`).join(""),
    `id="cat-${esc(g.category).replace(/[^A-Za-z]/g, "")}"`)).join("");
}

function openSub(d, cat, si) {
  const s = d.browse.find((g) => g.category === cat).subs[si];
  sheet(`<div class="crumbs">${esc(cat)}</div><h2 style="margin:0 0 8px">${esc(s.name)}</h2>` + s.items.map((x) => {
    const ci = d.cards.findIndex((c) => c.card === x.card);
    const cx = ci >= 0 && x.type === "credit" ? d.cards[ci].credits.find((y) => y.name === x.name) : null;
    return `<div class="sub" ${cx ? `data-open="${ci}:${d.cards[ci].credits.indexOf(cx)}"` : ""}><div class="what"><b>${esc(x.name)}</b>
      <span>${esc(x.card)}${x.type === "credit" ? ` · ${money(x.amount)} ${esc(PERIOD[x.period] || x.period || "")}` : " · perk"}</span>${cx ? evidence(cx) : ""}</div>
      <div class="rt">${x.tracked ? `${money(x.left)} left` : x.type === "credit" ? '<span class="muted">not tracked</span>' : ""}</div></div>`;
  }).join(""));
  $("panel").querySelectorAll("[data-open]").forEach((el) => el.onclick = () => {
    const [ci, xi] = el.dataset.open.split(":").map(Number); openCredit(d.cards[ci], d.cards[ci].credits[xi]);
  });
}

function bestCard(d) {
  if (!d.earn_guide.length) return card("Rewards earning guide", `<p class="muted">Buddy needs your cards' earn rates: say "set up my card benefits".</p>`);
  return card("Rewards earning guide", `<p class="muted" style="margin:-6px 0 6px">The best of your cards for each kind of spending.
    Points and miles counted at ${d.missed.point_cents || 1}¢ each.</p>` + d.earn_guide.map((g) => `<div class="guide">
      <div class="what"><b>${esc(g.label)}: ${esc(g.best.label)}</b><span>${esc(g.best.card)}${g.best.last4 ? " ••" + esc(g.best.last4) : ""}</span>
      <div class="pills">${g.ties.length ? `<span class="pill">tied with ${g.ties.length} other card${g.ties.length === 1 ? "" : "s"}</span>` : ""}
        ${g.limited.map((l) => `<span class="pill">${esc(l.card.split(" ").slice(-2).join(" "))}: up to ${esc(l.label)} (${esc(l.category)})</span>`).join("")}</div></div>
      <div class="rt"><b>${g.best.value.toFixed(g.best.value % 1 ? 1 : 0)}%</b></div></div>`).join(""));
}

function missed(d) {
  const m = d.missed;
  if (!m.items.length) return card("Missed rewards", `<p class="muted">No missed rewards in the last ${m.days} days: you used the best card, or Buddy needs your cards' earn rates and the bank feed.</p>`);
  return card(`Missed rewards · ${money(m.total)}`, `<p class="muted" style="margin:-6px 0 6px">In the last ${m.days} days, using your best card each time would have earned ${money(m.total)} more
    (about ${money(m.yearly)} a year).</p>` + m.items.map((x) => `<div class="miss">
      <div class="head"><b>${esc(x.merchant)}</b><span>${money(x.amount)} · ${esc(day(x.day))}</span></div>
      <div class="swap"><span>${x.used.value}%<br><small>${esc(x.used.card)}</small></span><i>→</i><span>${x.better.value}%<br><small>${esc(x.better.card)}</small></span>
        <b class="lost">${money(x.missed)}<br><small>missed</small></b></div></div>`).join(""));
}

function render() {
  const d = data, t = d.totals, s = d.summary || {};
  $("label").textContent = d.cards.length ? `· ${d.cards.length} card${d.cards.length === 1 ? "" : "s"}` : "";
  if (tab === "rewards") {  // works without a connected card too: bonuses and balances can be told to Buddy
    $("main").innerHTML = tabs() + rewardsTab();
    const on = document.querySelector(".chip.on"); if (on) on.scrollIntoView({ inline: "center", block: "nearest" });
    document.querySelectorAll("[data-tab]").forEach((el) => el.onclick = () => { tab = el.dataset.tab; storageSet(TAB_KEY, tab); render(); scrollTo(0, 0); });
    wireRewards();
    return;
  }
  if (!d.cards.length) {
    $("main").innerHTML = tabs() + card("No cards yet", `<p class="muted">Connect your bank in Buddy, or tell Buddy which cards you have. Then say "set up my card benefits".</p>`);
    document.querySelectorAll("[data-tab]").forEach((el) => el.onclick = () => { tab = el.dataset.tab; storageSet(TAB_KEY, tab); render(); scrollTo(0, 0); });
    return;
  }
  const parts = [`<div class="kpis" style="margin-bottom:10px">
    <div class="kpi"><span>Total benefits</span><b>${s.benefits ?? "–"}</b></div>
    <div class="kpi"><span>Credits a year</span><b>${money(t.year_value)}</b></div>
    <div class="kpi"><span>Used this year</span><b style="color:var(--good)">${money(t.used_this_year)}</b></div>
    <div class="kpi"><span>Annual fees</span><b>${money(t.fees)}</b></div>
    <div class="kpi"><span>Missed (30 days)</span><b style="color:${s.missed_30d ? "var(--warn)" : "var(--good)"}">${money(s.missed_30d || 0)}</b></div></div>`, tabs()];
  if (d.questions && d.questions.length) parts.push(card("Which card is this?", d.questions.map((q) => `<p class="muted">${esc(q)}</p>`).join("") +
    `<p class="muted">Tell Buddy, e.g. "0457 is my Sapphire Preferred".</p>`));
  if (tab === "overview") parts.push(comingUp(d, 5), categoryTiles(d), bestCard(d));
  else if (tab === "category") parts.push(byCategory(d));
  else if (tab === "best") parts.push(bestCard(d));
  else if (tab === "missed") parts.push(missed(d));
  else myCards(d, parts);
  parts.push(`<p class="muted">Used or not is read from your cards' own statements (Plaid): a statement credit that names the benefit counts.
    Benefits come from each issuer's website; your card's terms win.</p>`);
  $("main").innerHTML = parts.join("");
  document.querySelectorAll("[data-tab]").forEach((el) => el.onclick = () => { tab = el.dataset.tab; storageSet(TAB_KEY, tab); render(); scrollTo(0, 0); });
  document.querySelectorAll("[data-cat]").forEach((el) => el.onclick = () => {
    tab = "category"; storageSet(TAB_KEY, tab); render();
    const target = document.getElementById("cat-" + el.dataset.cat.replace(/[^A-Za-z]/g, "")); if (target) target.scrollIntoView();
  });
  document.querySelectorAll("[data-sub]").forEach((el) => el.onclick = () => { const [c, i] = el.dataset.sub.split("|"); openSub(d, c, Number(i)); });
  document.querySelectorAll("[data-open]").forEach((el) => el.onclick = (e) => {
    if (e.target.closest("button")) return;
    const [ci, xi] = el.dataset.open.split(":").map(Number);
    openCredit(d.cards[ci], d.cards[ci].credits[xi]);
  });
  document.querySelectorAll("[data-track]").forEach((el) => el.onclick = () => {
    const [ci, xi] = el.dataset.track.split(":").map(Number);
    track(d.cards[ci], [d.cards[ci].credits[xi]]);
  });
  document.querySelectorAll("[data-lookup]").forEach((el) => el.onclick = async () => {
    const c = d.cards[Number(el.dataset.lookup)];
    el.disabled = true; el.textContent = "Reading the issuer's page… about a minute";
    try { const r = await api("/api/cards/action", { action: "lookup", card: c.card }); notice(r.text); await load(); }
    catch (e) { notice(e.message); el.disabled = false; el.textContent = "Try again"; }
  });
  document.querySelectorAll("[data-trackall]").forEach((el) => el.onclick = () => {
    const c = d.cards[Number(el.dataset.trackall)];
    track(c, c.credits.filter((x) => !x.tracked));
  });
}


function myCards(d, parts) {
  d.cards.forEach((c, ci) => {
    const tracked = c.credits.filter((x) => x.tracked).length, untracked = c.credits.length - tracked;
    const fee = c.annual_fee || 0, top = Math.max(fee, c.year_value, c.used_this_year, 1);
    const worth = fee ? `<p class="muted" style="margin:4px 0 0">Used this year ${money(c.used_this_year)} of a ${money(fee)} fee ·
        up to ${money(c.year_value)} in credits a year</p>
      <div class="worth"><i style="width:${(100 * c.used_this_year) / top}%"></i><span class="fee" style="left:${(100 * fee) / top}%"></span></div>
      <p class="muted" style="margin:0 0 8px;font-size:12px">${c.used_this_year >= fee ? "✓ The credits you've used already cover the fee." :
        `${money(fee - c.used_this_year)} more in credits and the fee pays for itself. The line marks the fee.`}</p>` : "";
    const head = `${esc(c.card)}${c.last4 ? ` <span class="muted">••${esc(c.last4)}</span>` : ""}`;
    const body = worth +
      (c.credits.length ? c.credits.map((x, xi) => creditRow(c, x, ci, xi)).join("") :
        `<p class="muted">${c.needs_name ? "Tell Buddy which card this is to see its benefits." : c.checked ?
          `No statement credits on this card${c.annual_fee ? "" : " and no annual fee"}: its value is what it earns and the protections below.` :
          "Not looked up yet."}</p>`) +
      (!c.needs_name && !c.credits.length && !(c.perk_details || []).length ? `<p class="muted" style="margin:6px 0 0">${c.from_catalog && !c.looked_up ?
          "The card catalog knows this card's earn rates, but its free plan leaves credits and perks out, and the issuer's own page hasn't been read yet." :
          "Buddy reads a card's credits and perks from its issuer's own website."}</p>
        <p style="margin:8px 0 0"><button class="btn solid" data-lookup="${ci}">Look up its benefits now</button></p>` : "") +
      ((c.offers || []).length ? `<p class="muted" style="margin:12px 0 2px">Offers on this card</p>` + c.offers.map((o) => `<div class="offer">
          <span><b>${esc(o.merchant)}</b><small>${esc(o.text)}${o.added ? "" : " · not added yet"}</small></span>
          <span class="rt${o.days_left != null && o.days_left <= 7 ? " soon" : ""}">${o.days_left == null ? "" : o.days_left === 0 ? "ends today" : o.days_left + "d left"}</span></div>`).join("") : "") +
      (untracked > 1 ? `<p style="margin:10px 0 0"><button class="btn solid" data-trackall="${ci}">Track all ${untracked}</button></p>` : "") +
      ((c.perk_details || []).some((p) => p.what) ? `<details class="perklist" open><summary>${c.perk_details.length} perks</summary>${c.perk_details.map((p) =>
          `<div class="perk"><b>${esc(p.name)}</b>${p.what ? `<small>${esc(p.what)}</small>` : ""}</div>`).join("")}</details>` :
        c.perks.length ? `<p class="muted" style="margin:12px 0 0">Perks</p><div class="perks">${c.perks.map((p) => `<span>${esc(p)}</span>`).join("")}</div>` : "") +
      (c.app_seen ? `<p class="muted" style="margin:10px 0 0;font-size:12px">Includes what your card's own app showed on ${esc(day(c.app_seen))}. Share its benefit and offer screens with Buddy again to refresh usage and offers.</p>` :
        !c.needs_name ? `<p class="muted" style="margin:10px 0 0;font-size:12px">How much you've used, "not unlocked" and offers added to the card are only in the issuer's app: share those screens with Buddy and it fills them in.</p>` : "") +
      (c.earn_rates.length ? `<p class="muted" style="margin:12px 0 2px">Earns</p><p style="margin:0;font-size:13px">${c.earn_rates.map(esc).join(" · ")}</p>` : "") +
      (c.checked ? `<p class="muted" style="margin:12px 0 0;font-size:12px">From the issuer's site, checked ${esc(c.checked)}${c.sources.length ?
        " · " + c.sources.map((u) => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(new URL(u).hostname.replace("www.", ""))}</a>`).join(" ") : ""}.
        Issuers change benefits; your card's terms win.</p>` : "");
    parts.push(card(head, body));
  });
}

function notice(text) {
  let n = $("notice");
  if (!n) { n = document.createElement("div"); n.id = "notice"; document.body.appendChild(n); }
  n.textContent = text;
  n.style.cssText = "position:fixed;left:16px;right:16px;bottom:18px;z-index:20;background:var(--text);color:var(--bg);" +
    "padding:12px 14px;border-radius:12px;font-size:14px;max-width:868px;margin:0 auto";
  clearTimeout(notice.t); notice.t = setTimeout(() => n.remove(), 4500);
}

async function track(c, credits, anniversary = "") {
  // Credits that reset on the card's anniversary need its month and day: asked in the panel, not a pop-up.
  if (!anniversary && credits.some((x) => x.resets === "anniversary")) {
    sheet(`<div class="crumbs">${esc(c.card)}</div><h2 style="margin:0 0 6px">When did you open this card?</h2>
      <p class="muted">${credits.filter((x) => x.resets === "anniversary").map((x) => esc(x.name)).join(", ")} reset on your card anniversary.</p>
      <p><input id="anniv" placeholder="MM-DD, e.g. 03-15" inputmode="numeric" maxlength="5"
        style="font:inherit;padding:8px 10px;border-radius:10px;border:1px solid var(--line);background:var(--card);color:var(--text)"></p>
      <p style="display:flex;gap:8px"><button class="btn solid" id="annivok">Track</button><button class="btn" id="annivskip">Skip those</button></p>`);
    $("annivok").onclick = () => {
      const v = $("anniv").value.trim();
      if (!/^\d{2}-\d{2}$/.test(v)) { notice("Month and day like 03-15."); return; }
      $("sheet").classList.remove("open"); track(c, credits, v);
    };
    $("annivskip").onclick = () => {
      $("sheet").classList.remove("open");
      const rest = credits.filter((x) => x.resets !== "anniversary");
      if (rest.length) track(c, rest, "-");
    };
    return;
  }
  try {
    for (const x of credits) {
      await api("/api/cards/action", { action: "track", card: c.card, name: x.name, anniversary: anniversary === "-" ? "" : anniversary });
    }
    notice(`Tracking ${credits.length} credit${credits.length === 1 ? "" : "s"}. Buddy reminds you before each runs out.`);
    await load();
  } catch (e) { notice(e.message); }
}

function sheet(html) {
  $("panel").innerHTML = `<button class="close" aria-label="Close">×</button>${html}`;
  $("panel").querySelector(".close").onclick = () => $("sheet").classList.remove("open");
  $("sheet").classList.add("open");
}
$("sheet").onclick = (e) => { if (e.target.id === "sheet") $("sheet").classList.remove("open"); };

async function openCredit(c, x) {
  const head = `<div class="crumbs">${esc(c.card)}</div><h2 style="margin:0 0 4px">${esc(x.name)}</h2>`;
  if (!x.tracked) {
    sheet(head + `<p class="big">${money(x.amount)} <span class="muted" style="font-size:15px;font-weight:400">${esc(PERIOD[x.period] || x.period)}</span></p>
      ${x.enrollment ? '<p><span class="chip2 warn">Enroll in the issuer\'s app first</span></p>' : ""}
      ${x.note ? `<p class="muted">${esc(x.note)}</p>` : ""}
      <p class="muted">Worth up to ${money(x.year_value)} a year. Track it and Buddy shows what's left, reminds you before it runs out,
      and finds good ways to use it.</p>
      <p><button class="btn solid" id="trackone">Track it</button></p>
      ${x.source ? `<p class="muted" style="font-size:12px">Source: <a href="${esc(x.source)}" target="_blank" rel="noopener">${esc(new URL(x.source).hostname)}</a></p>` : ""}`);
    $("trackone").onclick = () => { $("sheet").classList.remove("open"); track(c, [x]); };
    return;
  }
  sheet(head + '<p class="muted">Loading…</p>');
  let v;
  try { v = await api(`/api/cards/credit/${x.id}`); } catch (e) { sheet(head + `<p class="err">${esc(e.message)}</p>`); return; }
  const pct = v.amount ? Math.min(100, (100 * v.used) / v.amount) : 0;
  const list = (title, rows, fn) => rows && rows.length ? `<p class="muted" style="margin:14px 0 4px">${title}</p>` + rows.map(fn).join("") : "";
  const tx = (r) => `<div class="tx"><span>${esc(day(r.day))}</span><span>${esc(r.merchant || r.note || "")}<small>${esc(r.card ? "••" + r.card : "")}</small></span><b>${money(r.amount)}</b></div>`;
  const top = Math.max(v.amount, ...v.history.map((h) => h.used), 1);
  const deals = v.deals && v.deals.deals ? v.deals.deals : [];
  sheet(head + `
    <p class="big">${money(v.left)} <span class="muted" style="font-size:15px;font-weight:400">left of ${money(v.amount)} · ${v.days_left === 0 ? "ends today" : v.days_left + " days left"}</span></p>
    <span class="prog${v.left > 0 && v.days_left <= 14 ? " warn" : ""}" style="display:block;height:12px"><i style="width:${pct}%"></i></span>
    <p class="muted" style="margin:8px 0 0">This period: ${esc(day(v.starts))} to ${esc(day(v.ends))} (${esc(PERIOD[v.period] || v.period)})</p>
    ${v.enrollment ? '<p><span class="chip2 warn">Make sure you\'ve enrolled in the issuer\'s app</span></p>' : ""}
    ${v.maybe_pending ? `<p class="muted">You spent there this period; ${money(v.maybe_pending)} of credit may still be on its way.</p>` : ""}
    ${v.reminders.length ? `<p class="muted">Buddy reminds you on ${v.reminders.map(day).join(", ")}.</p>` : ""}
    ${list("Statement credits that counted", v.statement_credits, tx)}
    ${list("You marked as used", v.marked_used, tx)}
    ${list("Purchases there this period", v.purchases, tx)}
    ${v.history.length ? `<p class="muted" style="margin:14px 0 2px">Earlier periods</p><div class="hist">${v.history.slice().reverse().map((h) =>
      `<div><i style="height:${Math.max(3, (52 * h.used) / top)}px"></i>${money(h.used)}<br>${esc(day(h.from))}</div>`).join("")}</div>` : ""}
    ${deals.length ? list(v.kind === "dining" ? "Places near you it covers" : v.kind === "hotel" ? "Hotels it covers" : "Good ways to use it", deals,
      (d) => `<div class="save"><span><a href="${esc(d.url)}" target="_blank" rel="noopener">${esc(d.item)}</a><br><span class="muted">${esc(d.note || "")}</span></span><b>${money(d.price)}</b></div>`) : ""}
    <p style="margin-top:16px;display:flex;gap:8px;flex-wrap:wrap">
      ${v.left > 0 ? '<button class="btn solid" id="used">I used it</button>' : ""}
      <button class="btn" id="untrack">Stop tracking</button></p>
    ${v.source ? `<p class="muted" style="font-size:12px">Source: <a href="${esc(v.source)}" target="_blank" rel="noopener">${esc(new URL(v.source).hostname)}</a></p>` : ""}`);
  const act = async (body) => {
    try { const r = await api("/api/cards/action", body); $("sheet").classList.remove("open"); notice(r.text); await load(); }
    catch (e) { notice(e.message); }
  };
  if ($("used")) $("used").onclick = () => act({ action: "used", id: v.id });
  $("untrack").onclick = () => act({ action: "untrack", id: v.id });
}

// --- Rewards tab: welcome bonuses, points and miles, award flights. Numbers come from the server (rewards.py, awards.py).
let rewards = null, awardResult = null, awardError = "", awardAsked = {};
const num = (v) => Math.round(Number(v) || 0).toLocaleString();
const longDay = (iso) => { if (!iso) return ""; const d = new Date(iso + "T12:00:00"); return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }); };
const field = (id, label, attrs = "", value = "") => `<label class="fld"><span>${label}</span><input id="${id}" ${attrs} value="${esc(value)}"></label>`;

async function loadRewards() {
  try { rewards = await api("/api/rewards"); } catch (e) { rewards = { error: e.message }; }
  if (tab === "rewards") render();
}

function bonusCards(r) {
  const rows = r.bonuses.map((b) => `<div class="bonus">
      <div class="head"><b>${esc(b.card)}${b.last4 ? ` <span class="muted">••${esc(b.last4)}</span>` : ""}</b>
        <span>${b.reward ? esc(b.reward) + " · " : ""}by ${esc(longDay(b.deadline))}</span></div>
      <span class="prog${b.on_track ? "" : " warn"}" style="display:block;height:12px;margin:8px 0 6px"><i style="width:${b.percent}%"></i></span>
      <p style="margin:0">${esc(b.say)}</p>
      <p class="muted" style="margin:4px 0 0">${b.last4 ? (b.latest_purchase ? `Counted from your bank feed through ${esc(day(b.latest_purchase))}.` :
        "No purchases on this card in the bank feed yet.") : "Buddy can't see this card: tell it what you've spent."}
        Returns and fees don't count; the issuer decides what does.</p>
      <p style="margin:10px 0 0;display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn" data-bonus="bonus_done:${b.id}">I got it</button>
        <button class="btn" data-bonus="bonus_drop:${b.id}">Stop tracking</button></p></div>`).join("");
  const offers = (r.suggestions || []).map((s) => `<div class="bonus">
      <div class="head"><b>${esc(s.card)} <span class="muted">••${esc(s.last4)}</span></b><span>looks like a new card</span></div>
      <p style="margin:6px 0 0">${esc(s.text)}</p>
      <p class="muted" style="margin:4px 0 0">From the card catalog${s.verified ? ", checked " + esc(day(s.verified)) : ""}. Buddy counts this card's purchases from ${esc(day(s.starts))}.</p>
      <p style="margin:10px 0 0;display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn solid" data-bonus="bonus_track:${esc(s.last4)}">Track it</button>
        <button class="btn" data-bonus="bonus_skip:${esc(s.last4)}">Not this card</button></p></div>`).join("");
  const form = `<details class="add"><summary>Track one yourself</summary>
      <div class="form">${field("b_card", "Card", 'placeholder="Sapphire Preferred"')}${field("b_target", "Spend ($)", 'inputmode="decimal" placeholder="4000"')}
      ${field("b_months", "Months to do it", 'inputmode="numeric"', "3")}${field("b_starts", "Card opened", 'type="date"')}
      ${field("b_reward", "The bonus", 'placeholder="80,000 points"')}</div>
      <p style="margin:10px 0 0"><button class="btn solid" id="b_add">Track it</button></p></details>`;
  return card("Welcome bonuses", (rows + offers || `<p class="muted">None in progress. Buddy watches your connected cards and offers to track
    a welcome bonus when a new card shows up, using the card catalog's published offer. Nothing to enter.</p>`) + form);
}

function pointsCard(r) {
  const p = r.points || { programs: [], cash_back: { total: 0, cards: [] }, no_rates: [] };
  const rows = p.programs.map((x) => {
    const byCard = x.cards.length > 1 ? ` · ${x.cards.map((c) => `${esc(c.card)} ${num(c.points)}`).join(", ")}` : "";
    const lines = x.known ? [
      `${num(x.balance)} as of ${esc(day(x.as_of))} (${esc(x.source)})`,
      x.earned_since ? `About ${num(x.earned_since)} earned from your spending since, so about <b>${num(x.estimate_now)}</b> now` : "",
    ] : [
      "Balance not known: your bank doesn't share points.",
      x.earned_year ? `Your spending earned about <b>${num(x.earned_year)}</b> in the last year${byCard}` : "",
    ];
    return `<div class="bal"><div class="what"><b>${esc(x.name)}</b>${lines.filter(Boolean).map((l) => `<span>${l}</span>`).join("")}
        <span>Valued at ${x.cents}¢ each: ${esc(x.basis)}</span>
        ${x.expires ? `<span class="ev warn">${num(x.expiring || x.balance)} lapse on ${esc(longDay(x.expires))}</span>` : ""}</div>
      <div class="rt"><b>${money(x.value)}</b><br><span class="muted">${x.known ? "held (est.)" : "earned (est.)"}</span><br>
        <button class="btn" data-setbal="${esc(x.name)}">${x.known ? "Update" : "I know my balance"}</button>
        ${x.known ? `<button class="btn" data-forget="${esc(x.program)}">Forget</button>` : ""}</div></div>`;
  }).join("");
  const cash = p.cash_back.total ? `<p style="margin:10px 0 0">Cash back earned in the last year (estimate): <b>${money(p.cash_back.total)}</b>
    <span class="muted">${p.cash_back.cards.map((c) => `${esc(c.card)} ${money(c.dollars)}`).join(" · ")}</span></p>` : "";
  const missing = p.no_rates.length ? `<p class="muted" style="margin:10px 0 0">No earn rates known yet for ${p.no_rates.map(esc).join(", ")}.
    Say "set up my card benefits" to Buddy, or confirm them under Card catalog.</p>` : "";
  const empty = `<p class="muted">Nothing to show yet. Buddy works this out from your connected cards, each card's earn rates and your purchases:
    connect a card, or say "set up my card benefits".</p>`;
  const form = `<details class="add" id="p_form"><summary>Add or update a balance yourself</summary>
      <div class="form">${field("p_program", "Program", 'placeholder="Amex points, Delta SkyMiles…"')}${field("p_balance", "Points or miles", 'inputmode="numeric" placeholder="182000"')}
      ${field("p_expires", "Lapse on (if they do)", 'type="date"')}${field("p_cents", "Your own value, cents each (optional)", 'inputmode="decimal" placeholder="1.5"')}</div>
      <p style="margin:10px 0 0"><button class="btn solid" id="p_add">Save</button></p></details>`;
  return card("Points and miles", `<p class="muted" style="margin:-6px 0 6px">Worked out for you from your cards' earn rates and your purchases. You don't need to enter anything.</p>` +
    (rows || cash ? rows + cash : empty) + missing + form +
    `<p class="muted" style="margin:10px 0 0;font-size:12px">${esc(p.note || "")} A dollar value is points × cents each, an estimate, not an offer.</p>`);
}

function awardCard(r) {
  const a = r.awards || {};
  const found = awardResult ? awardResult.options : null;
  const rows = found ? (found.length ? found.map((o) => `<div class="award">
      <div class="head"><b>${esc(day(o.date))} · ${num(o.miles)} ${esc(o.program_name)} miles</b>
        <span>${o.taxes == null ? "" : "+ " + Number(o.taxes).toFixed(2) + " " + esc(o.taxes_currency || "USD") + " taxes · "}${o.direct ? "direct" : "with a stop"}${o.seats ? " · " + o.seats + " left" : ""}</span></div>
      ${o.cash ? `<p style="margin:6px 0 0">Cash fare ${num(o.cash)} ${esc(o.cash_currency)}${o.cents != null ? `: about <b>${o.cents}¢ a mile</b>${o.cents_note ? " " + esc(o.cents_note) : ""}
        ${o.valued_known ? `<span class="muted">(Buddy values these miles at ${o.valued_at}¢: ${esc(o.valued_by)})</span>` : ""}` : ""}</p>` : ""}
      ${o.pay.map((p) => `<p class="ev ${p.enough ? "good" : ""}" style="margin:4px 0 0">${p.how === "direct" ? `You hold ${num(p.have)} ${esc(p.name)}: ${p.enough ? "enough" : "not enough"}` :
        `Your ${num(p.have)} ${esc(p.name)} can move to this program (${p.enough ? "enough" : "not enough"} at 1:1)`}</p>`).join("")}</div>`).join("") :
      `<p class="muted">None seen on these days${awardResult.other_cabins.length ? ", but there are seats in " + esc(awardResult.other_cabins.join(", ")) : ""}. Seats.aero tracks mostly routes with direct flights: try a bigger airport or other days.</p>`) : "";
  const notes = awardResult ? `<p class="muted" style="margin:10px 0 0;font-size:12px">${awardResult.notes.map(esc).join(" ")}
      ${awardResult.cached ? "Kept from an earlier search. " : ""}${awardResult.searches_left_today} searches left today.</p>` : "";
  const q = awardAsked, pick = (v) => (q.cabin || "") === v ? " selected" : "";
  const form = `<div class="form">${field("a_from", "From (airport)", 'maxlength="3" placeholder="JFK" style="text-transform:uppercase"', q.origin)}${field("a_to", "To (airport)", 'maxlength="3" placeholder="CDG" style="text-transform:uppercase"', q.destination)}
      ${field("a_day", "First day", 'type="date"', q.depart)}${field("a_day2", "Last day (optional)", 'type="date"', q.depart_to)}
      <label class="fld"><span>Cabin</span><select id="a_cabin"><option value=""${pick("")}>My usual</option><option value="economy"${pick("economy")}>Economy</option><option value="premium"${pick("premium")}>Premium economy</option><option value="business"${pick("business")}>Business</option><option value="first"${pick("first")}>First</option></select></label></div>
      <p style="margin:10px 0 0"><button class="btn solid" id="a_go">Find award seats</button></p>`;
  const best = awardResult && awardResult.verdict && awardResult.verdict.text ? `<p class="pick">${esc(awardResult.verdict.text)}</p>` : "";
  const body = a.ready ? form + (awardError ? `<p class="err" style="padding:8px 0 0">${esc(awardError)}</p>` : "") + best + rows + notes :
    `<p class="muted">${esc(a.setup || "Award search isn't set up.")}</p>
     <p class="muted">It is your own Seats.aero Pro subscription, for personal use. Buddy sends it only the two airports and the dates.</p>`;
  return card("Award flights", `<p class="muted" style="margin:-6px 0 8px">Seats you could book with miles, beside the cash fare, so you see what a mile is worth on that trip. Buddy never transfers points or books.</p>` + body);
}

function adviceCard(r) {
  if (!r.advice || !r.advice.length) return "";
  return card("What Buddy would do", r.advice.map((a) => `<p style="margin:0 0 8px">${esc(a.text)}</p>`).join("") +
    '<p class="muted" style="margin:0;font-size:12px">Worked out from your own spending and balances. Ask Buddy in chat for the research behind a choice.</p>');
}

function rewardsTab() {
  if (!rewards) { loadRewards(); return '<p class="muted">Loading…</p>'; }
  if (rewards.error) return `<p class="err">${esc(rewards.error)}</p>`;
  return adviceCard(rewards) + bonusCards(rewards) + pointsCard(rewards) + awardCard(rewards);
}

function wireRewards() {
  const val = (id) => ($(id) ? $(id).value.trim() : "");
  const run = async (body, after) => {
    try { const r = await api("/api/rewards/action", body); if (after) after(r); else { notice(r.text); rewards = null; await loadRewards(); } }
    catch (e) { if (body.action === "awards") { awardError = e.message; awardResult = null; render(); } else notice(e.message); }
  };
  document.querySelectorAll("[data-bonus]").forEach((el) => el.onclick = () => { const [action, id] = el.dataset.bonus.split(":"); run({ action, which: id }); });
  document.querySelectorAll("[data-forget]").forEach((el) => el.onclick = () => run({ action: "forget", program: el.dataset.forget }));
  document.querySelectorAll("[data-setbal]").forEach((el) => el.onclick = () => {
    $("p_form").open = true; $("p_program").value = el.dataset.setbal; $("p_balance").focus(); $("p_form").scrollIntoView({ block: "center" });
  });
  if ($("b_add")) $("b_add").onclick = () => run({ action: "bonus_add", card: val("b_card"), target: Number(val("b_target").replace(/[$,]/g, "")) || null,
    months: Number(val("b_months")) || 3, starts: val("b_starts"), reward: val("b_reward") });
  if ($("p_add")) $("p_add").onclick = async () => {
    const program = val("p_program"), cents = val("p_cents");
    if (cents) { try { await api("/api/rewards/action", { action: "value", program, cents: Number(cents) }); } catch (e) { notice(e.message); return; } }
    run({ action: "balance", program, balance: Number(val("p_balance").replace(/,/g, "")) || null, expires: val("p_expires") });
  };
  if ($("a_go")) $("a_go").onclick = () => {
    const body = { action: "awards", origin: val("a_from").toUpperCase(), destination: val("a_to").toUpperCase(), depart: val("a_day"), depart_to: val("a_day2"), cabin: val("a_cabin") };
    awardAsked = body; $("a_go").disabled = true; $("a_go").textContent = "Looking…";
    run(body, (r) => { awardResult = r.result; awardError = ""; render(); });
  };
}

if (!token) $("main").innerHTML = '<p class="err">Open this page from the Buddy app (☰ → Card benefits).</p>';
else load();
