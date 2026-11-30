// Buddy's research library: ten collections of public research papers, grown nightly from Europe PMC and OpenAlex,
// labelled by Buddy's code (kind of study, journal or preprint, sample, retracted), with the open-access ones' full
// text. Ask it a question (Claude writes the answer from the passages found, citing each), or open a paper and ask
// for its summary (Claude reads it once). Every piece of text is escaped: paper text is other people's words.

const params = new URLSearchParams(location.search);
function storageGet(k) { try { return localStorage.getItem(k); } catch { return null; } }
function storageSet(k, v) { try { localStorage.setItem(k, v); } catch {} }
if (params.get("token")) storageSet("buddyToken", params.get("token"));
const token = params.get("token") || storageGet("buddyToken") || "";
if (params.get("token") && storageGet("buddyToken") === token) history.replaceState(null, "", location.pathname);
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u) => /^https:\/\//.test(String(u || "")) ? String(u) : "";
const card = (title, body, foot) => `<section class="card"><h2>${title}</h2>${body}${foot ? `<p class="note">${foot}</p>` : ""}</section>`;
function notice(text) {
  const n = $("notice"); n.textContent = text; n.style.display = "block";
  clearTimeout(notice.t); notice.t = setTimeout(() => { n.style.display = "none"; }, 5000);
}
async function api(path, body) {
  const res = await fetch(path, body ? { method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : { headers: { Authorization: `Bearer ${token}` } });
  const out = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(out.detail || (res.status === 401 ? "Open Research from the Buddy app." : `Error ${res.status}`));
  return out;
}

const TABS = [["ask", "Ask"], ["yours", "Yours"], ["collections", "Collections"], ["papers", "Papers"]];
let tab = storageGet("researchTab") || "ask";
let status = null, asked = null, askBusy = false, question = "", askIn = "";
let list = null, listIn = "", listQ = "", listKind = "", listFull = false, open = null, sumBusy = false;

const REVIEWED = { journal: ["From a journal", "good"], preprint: ["Preprint: not peer-reviewed", "warn"],
  "working paper": ["Working paper: not peer-reviewed", "warn"], unknown: ["Publication unknown", ""] };
function labels(p) {
  const r = REVIEWED[p.reviewed] || ["", ""];
  return [p.retracted ? `<span class="pill bad">Retracted: not used in answers</span>` : "",
    p.kind && !["preprint", "working paper"].includes(p.kind) ? `<span class="pill">${esc(p.kind)}</span>` : "",
    r[0] ? `<span class="pill ${r[1]}">${esc(r[0])}</span>` : "",
    p.sample ? `<span class="pill">${esc(p.sample)}</span>` : "",
    p.full_text === "xml" || p.full_text === "pdf" ? `<span class="pill">Full text</span>` : ""].filter(Boolean).join(" ");
}
const cite = (s) => `${esc(s.authors)}${s.year ? ` (${esc(s.year)})` : ""}${s.journal ? `, ${esc(s.journal)}` : ""}${s.doi ? ` · doi:${esc(s.doi)}` : ""}${s.where ? ` · ${esc(s.where)}` : ""}`;

function render() {
  $("tabs").innerHTML = TABS.map(([k, l]) => `<button class="chip${k === tab ? " on" : ""}" role="tab" aria-selected="${k === tab}" data-tab="${k}">${l}</button>`).join("");
  $("tabs").querySelectorAll("[data-tab]").forEach((b) => b.onclick = () => { tab = b.dataset.tab; storageSet("researchTab", tab); open = null; render(); });
  if (!status) { $("main").innerHTML = `<p class="muted">Loading…</p>`; return; }
  if (status.failed) { $("main").innerHTML = `<p class="err">${esc(status.failed)}</p>`; return; }
  if (open) return renderPaper();
  if (tab === "yours") return renderYours();
  if (tab === "ask") return renderAsk();
  if (tab === "collections") return renderCollections();
  return renderPapers();
}

function collectionOptions(selected) {
  return `<option value="">All collections</option>` + status.collections.map((c) =>
    `<option value="${esc(c.key)}"${c.key === selected ? " selected" : ""}>${esc(c.title)}</option>`).join("");
}

function renderAsk() {
  const head = `<div class="kpis"><div class="kpi"><b>${status.papers}</b><span>of ${status.target} papers</span></div>
    <div class="kpi"><b>${status.full_text}</b><span>with full text</span></div><div class="kpi"><b>${status.passages}</b><span>passages to search</span></div></div>`;
  let out = "";
  if (askBusy) out = `<p class="muted">Finding passages and writing the answer…</p>`;
  else if (asked && asked.failed) out = `<p class="err">${esc(asked.failed)}</p>`;
  else if (asked) out = `${asked.enough ? "" : `<p><span class="pill warn">Not enough evidence in the library</span></p>`}<p class="answer">${esc(asked.answer)}</p>
    <h3>Sources</h3>${asked.sources.map((s) => `<div class="src"><b>[${s.n}]</b> ${safeUrl(s.url) ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)}</a>` : esc(s.title)}
      <small class="muted" style="display:block">${cite(s)}</small><div style="margin-top:4px">${labels(s)}</div><q>${esc(s.passage)}</q>
      <button class="btn" data-open="${esc(s.key)}" style="margin-top:6px">Open the paper</button></div>`).join("")}
    <p class="note">${esc(asked.note || "")} Written by Claude from the passages above, found by Buddy's code.</p>`;
  $("main").innerHTML = head + card("Ask the library", `<form id="ask-form"><textarea name="q" maxlength="500" placeholder="e.g. What does research say about improving metabolic health in healthy ageing?" aria-label="Your question">${esc(question)}</textarea>
      <div class="f"><select name="c" aria-label="Collection">${collectionOptions(askIn)}</select><button class="btn solid"${askBusy ? " disabled" : ""}>Ask</button></div></form>${out}`,
    "Answers come only from papers in the library, each claim cited with the page or section. Your question goes to Claude: leave your own health numbers out. Research describes groups of people, not you: it isn't advice.");
  $("ask-form").onsubmit = async (e) => {
    e.preventDefault(); question = e.target.q.value.trim(); askIn = e.target.c.value;
    if (!question) return;
    askBusy = true; render();
    try { asked = await api("/api/research", { action: "answer", question, collection: askIn }); } catch (err) { asked = { failed: err.message }; }
    askBusy = false; render();
  };
  wireOpen();
}

function renderCollections() {
  const rows = status.collections.map((c) => `<div class="line"><div class="what">${esc(c.title)}
      <small>${c.papers} of ${c.target} · ${c.full_text} with full text · from ${esc(c.source)}</small>
      <div class="bar"><i style="width:${Math.min(100, Math.round(100 * c.papers / c.target))}%"></i></div></div>
      <button class="btn" data-coll="${esc(c.key)}">Papers</button></div>`).join("");
  $("main").innerHTML = card(`Collections · ${status.papers} of ${status.target}`, rows + `<div class="f" style="margin-top:10px">
      <button class="btn" id="pause">${status.paused ? "Resume growing" : "Pause growing"}</button><button class="btn" id="grow">Grow now</button></div>
      <p class="muted" style="margin:6px 0 0">${status.paused ? "Paused: no new papers until you resume." : `Grows each night (1 to 6 am), a little at a time.${status.last_run ? ` Last: ${esc(status.last_run)}.` : ""}`}
      ${status.retracted ? ` ${status.retracted} retracted paper${status.retracted === 1 ? "" : "s"} marked.` : ""}</p>`,
    "Health, longevity, nutrition and psychology from Europe PMC (open-access guidelines, meta-analyses, reviews and trials, most cited first); the rest from OpenAlex (open-access, cited works). Full text only when it's free to keep: never a paywall or a sign-in. Only the search words are sent.");
  $("main").querySelectorAll("[data-coll]").forEach((b) => b.onclick = () => { listIn = b.dataset.coll; list = null; tab = "papers"; storageSet("researchTab", tab); render(); });
  $("pause").onclick = async () => { try { status = await api("/api/research", { action: status.paused ? "resume" : "pause" }); render(); } catch (e) { notice(e.message); } };
  $("grow").onclick = async () => { try { status = await api("/api/research", { action: "grow" }); notice("Growing now: new papers appear over the next minutes."); render(); } catch (e) { notice(e.message); } };
}

async function openPaper(key) {
  open = { busy: true }; render();
  try { open = await api(`/api/research?key=${encodeURIComponent(key)}`); } catch (e) { open = null; notice(e.message); }
  render();
}

// --- Yours: this week's worth reading, add a paper, your topics, what came in through you ----------------------------
let yours = null;
async function loadYours() {
  yours = { busy: true };
  try { yours = await api("/api/research?view=yours"); } catch (e) { yours = { failed: e.message }; }
  render();
}
function renderYours() {
  if (!yours) { loadYours(); $("main").innerHTML = '<p class="muted">Loading…</p>'; return; }
  if (yours.busy) { $("main").innerHTML = '<p class="muted">Loading…</p>'; return; }
  if (yours.failed) { $("main").innerHTML = `<p class="err">${esc(yours.failed)}</p>`; return; }
  const d = yours.digest;
  const picks = d.picks.length ? d.picks.map((p) => `<div class="line"><div class="what"><a href="#" data-paper="${esc(p.key)}">${esc(p.title)}</a>
      <small>${esc([p.year, p.collection].filter(Boolean).join(" · "))}</small><small>${esc(p.why)}</small></div></div>`).join("")
    : `<p class="muted">${d.made ? "Nothing strong and new this week." : "The first one is made after tonight's round."}</p>`;
  const retracted = d.retracted.length ? `<p class="err" style="padding:6px 0">Retracted this week: ${d.retracted.map((r) => esc(r.title)).join("; ")}</p>` : "";
  const opts = yours.collections.map((c) => `<option value="${esc(c.key)}">${esc(c.title)}</option>`).join("");
  const topics = yours.topics.map((t) => `<div class="line" style="align-items:flex-start"><div class="what"><b>${esc(t.title)}</b>
      <div>${t.mine.map((x) => `<span class="pill good" style="display:inline-block;margin:3px 4px 0 0">${esc(x)} <a href="#" data-rm="${esc(t.collection)}|${esc(x)}" aria-label="Remove">✕</a></span>`).join("")}
      ${t.defaults.map((x) => `<span class="pill" style="display:inline-block;margin:3px 4px 0 0">${esc(x)} <a href="#" data-rm="${esc(t.collection)}|${esc(x)}" aria-label="Don't search">✕</a></span>`).join("")}
      ${t.dropped.map((x) => `<span class="pill warn" style="display:inline-block;margin:3px 4px 0 0;text-decoration:line-through">${esc(x.split(":").pop())} <a href="#" data-restore="${esc(t.collection)}|${esc(x)}" aria-label="Search again">↺</a></span>`).join("")}</div></div></div>`).join("");
  const mine = yours.mine.length ? yours.mine.map((m) => `<div class="line"><div class="what"><a href="#" data-paper="${esc(m.key)}">${esc(m.title)}</a><small>${esc(m.how)}${m.topic ? `: “${esc(m.topic)}”` : ""} · ${esc(m.at.slice(0, 10))}</small></div></div>`).join("")
    : '<p class="muted">None yet.</p>';
  $("main").innerHTML = card(`Worth reading this week${d.new ? ` · ${d.new} new` : ""}`, picks + retracted,
      "Picked by Buddy's code: guidelines, meta-analyses, systematic reviews and trials first, then citations; your topics and the papers you added ahead. Made once a week.")
    + card("Add a paper", `<form id="add-form" class="f"><input name="text" class="grow" placeholder="A DOI, or an arXiv, PubMed or journal link" aria-label="DOI or link">
        <select name="collection" aria-label="Collection"><option value="">Buddy picks the collection</option>${opts}</select><button class="btn solid">Add</button></form>
        <div class="f"><label class="btn" style="margin:0">Upload a paper's PDF<input type="file" id="pdf" accept="application/pdf" hidden></label></div>`,
      "Or share a paper's link or PDF to Buddy from any app, or say “add this paper …” in chat. Looked up on OpenAlex; the full text is kept only when its licence allows; your own PDF is kept encrypted for you.")
    + card("Your topics", `<form id="topic-form" class="f"><input name="topic" class="grow" placeholder="e.g. strength training after 40" aria-label="Topic">
        <select name="collection" aria-label="Collection">${opts}</select><button class="btn solid">Add topic</button></form>${topics}`,
      "Green: yours, searched first each night (up to 25 papers each beyond the collection's size). Grey: the collection's own; ✕ stops searching it. The words are sent to Europe PMC or OpenAlex to search, nothing else about you.")
    + card("Papers that came in through you", mine);
  $("main").querySelectorAll("[data-paper]").forEach((a) => a.onclick = (e) => { e.preventDefault(); openPaper(a.dataset.paper); });
  $("add-form").onsubmit = async (e) => {
    e.preventDefault(); const f = new FormData(e.target);
    try { notice((await api("/api/research", { action: "add", text: f.get("text"), collection: f.get("collection") })).said); yours = null; render(); } catch (err) { notice(err.message); }
  };
  $("pdf").onchange = async () => {
    const file = $("pdf").files[0]; if (!file) return;
    notice("Reading the paper…");
    try {
      const res = await fetch(`/api/research/pdf?name=${encodeURIComponent(file.name)}`, { method: "POST", headers: { Authorization: `Bearer ${token}` }, body: file });
      const out = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(out.detail || `Error ${res.status}`);
      notice(out.said); yours = null; render();
    } catch (err) { notice(err.message); }
  };
  $("topic-form").onsubmit = async (e) => {
    e.preventDefault(); const f = new FormData(e.target);
    try { const got = await api("/api/research", { action: "add_topic", collection: f.get("collection"), topic: f.get("topic") }); notice(got.said); yours.topics = got.topics; render(); } catch (err) { notice(err.message); }
  };
  const topicAct = (action, attr) => $("main").querySelectorAll(`[data-${attr}]`).forEach((a) => a.onclick = async (e) => {
    e.preventDefault(); const [collection, topic] = a.dataset[attr].split(/\|(.*)/s);
    try { const got = await api("/api/research", { action, collection, topic }); notice(got.said); yours.topics = got.topics; render(); } catch (err) { notice(err.message); }
  });
  topicAct("remove_topic", "rm"); topicAct("restore_topic", "restore");
}

async function loadList() {
  list = { busy: true };
  try { list = await api(`/api/research?view=papers&collection=${encodeURIComponent(listIn)}&q=${encodeURIComponent(listQ)}&kind=${encodeURIComponent(listKind)}&full=${listFull}&offset=0`); }
  catch (e) { list = { failed: e.message }; }
  render();
}
function renderPapers() {
  if (!list) { loadList(); $("main").innerHTML = `<p class="muted">Loading…</p>`; return; }
  const kinds = ["", "guideline", "meta-analysis", "systematic review", "randomised trial", "review", "observational study", "article", "preprint", "working paper"];
  const form = `<form class="f" id="list-form"><input class="grow" name="q" value="${esc(listQ)}" placeholder="Title, author or DOI" aria-label="Search papers" maxlength="120">
    <select name="c" aria-label="Collection">${collectionOptions(listIn)}</select>
    <select name="k" aria-label="Kind of study">${kinds.map((k) => `<option value="${esc(k)}"${k === listKind ? " selected" : ""}>${k ? esc(k) : "Any kind"}</option>`).join("")}</select>
    <label style="display:flex;align-items:center;gap:6px;margin:0"><input type="checkbox" name="full"${listFull ? " checked" : ""}> Full text</label>
    <button class="btn solid">Search</button></form>`;
  const body = list.busy ? `<p class="muted">Loading…</p>` : list.failed ? `<p class="err">${esc(list.failed)}</p>`
    : list.papers.length ? list.papers.map((p) => `<div class="line" style="align-items:flex-start"><div class="what">${esc(p.title)}
        <small>${esc([p.authors.split(",").slice(0, 3).join(","), p.venue, (p.published || "").slice(0, 4)].filter(Boolean).join(" · "))}${p.cited ? ` · cited ${p.cited}` : ""}</small>
        <div style="margin-top:4px">${labels(p)}</div></div><button class="btn" data-open="${esc(p.key)}">Open</button></div>`).join("")
    : `<p class="muted">No papers here yet: the library grows each night.</p>`;
  $("main").innerHTML = card(`Papers${list.total != null ? ` · ${list.total}` : ""}`, form + body);
  $("list-form").onsubmit = (e) => { e.preventDefault(); listQ = e.target.q.value.trim(); listIn = e.target.c.value; listKind = e.target.k.value; listFull = e.target.full.checked; loadList(); };
  wireOpen();
}

function wireOpen() {
  $("main").querySelectorAll("[data-open]").forEach((b) => b.onclick = async () => {
    open = { busy: true }; render();
    try { open = await api(`/api/research?key=${encodeURIComponent(b.dataset.open)}`); } catch (e) { open = null; notice(e.message); }
    render(); window.scrollTo(0, 0);
  });
}

function renderPaper() {
  const p = open;
  if (p.busy) { $("main").innerHTML = `<p class="muted">Loading…</p>`; return; }
  const s = p.summary;
  const summary = s ? `<p><b>What it set out to do:</b> ${esc(s.objective)}</p><p><b>Design:</b> ${esc(s.design)}${s.population ? ` · ${esc(s.population)}` : ""}${s.sample_size ? ` · ${esc(s.sample_size)}` : ""}</p>
      <h3>Findings</h3>${s.findings.map((f) => `<p class="why" style="color:var(--text)">• ${esc(f.finding)} <span class="muted">(${esc(f.where)})</span></p>`).join("")}
      <h3>Limitations</h3>${s.limitations.map((l) => `<p class="why">• ${esc(l)}</p>`).join("")}
      <p class="why"><b>Funding and conflicts:</b> ${esc(s.conflicts)}</p><p class="why"><b>How strong:</b> ${esc(s.evidence_note)}</p>
      <p class="note">Summary by Claude from the ${esc(s.read || "paper")}, ${esc((s.made || "").slice(0, 10))}. Check the paper before relying on it.</p>`
    : `<button class="btn solid" id="summarise"${sumBusy ? " disabled" : ""}>${sumBusy ? "Reading the paper…" : "Summarise it"}</button>
       <p class="muted" style="margin:6px 0 0">Claude reads the paper once (its full text when kept) and the summary is kept. Costs a little.</p>`;
  $("main").innerHTML = `<p><button class="btn" id="back">← Back</button></p>` + card(esc(p.title),
    `<p class="muted" style="margin:0">${esc(p.authors)}</p><p class="muted" style="margin:4px 0">${esc([p.venue, (p.published || "").slice(0, 10)].filter(Boolean).join(" · "))}${p.cited ? ` · cited ${p.cited} times` : ""}${p.doi ? ` · doi:${esc(p.doi)}` : ""}</p>
     <div style="margin:6px 0">${labels(p)}</div>
     ${safeUrl(p.url) ? `<p style="margin:6px 0"><a href="${esc(p.url)}" target="_blank" rel="noopener">Open the original</a></p>` : ""}
     <p class="muted" style="margin:4px 0">${esc(p.full_text_note || (p.full_text ? "" : "Full text not looked for yet"))}${p.license ? ` · licence: ${esc(p.license)}` : ""}</p>
     ${p.abstract ? `<details open><summary class="why" style="cursor:pointer">Abstract</summary><p class="why" style="color:var(--text)">${esc(p.abstract)}</p></details>` : ""}`)
    + card("Summary", summary)
    + (p.finance && !p.retracted ? card("Trading strategy", p.in_lab
      ? `<p class="muted" style="margin:0">Sent to the strategy lab ${esc(p.in_lab.slice(0, 10))}. Claude reads it into a rule, it's replayed over past prices, and if it passes it waits for your yes in Intelligence → Strategies before paper trading.</p>`
      : `<button class="btn solid" id="to-lab">Make a strategy</button><p class="muted" style="margin:6px 0 0">Claude reads the paper into a trading rule, it's tested on past prices, and if it passes it waits for your yes before paper trading (pretend money; no real order is ever placed).</p>`) : "");
  $("back").onclick = () => { open = null; render(); };
  if ($("to-lab")) $("to-lab").onclick = async () => {
    try {
      await api("/api/research", { action: "to_lab", key: p.key });
      p.in_lab = new Date().toISOString();
      notice("Sent to the strategy lab: Buddy tells you in the app when it's read and tested.");
      render();
    } catch (e) { notice(e.message); }
  };
  if ($("summarise")) $("summarise").onclick = async () => {
    sumBusy = true; render();
    try { p.summary = await api("/api/research", { action: "summarise", key: p.key }); } catch (e) { notice(e.message); }
    sumBusy = false; render();
  };
}

(async () => {
  render();
  try { status = await api("/api/research"); } catch (e) { status = { failed: e.message }; }
  if (params.get("collection")) { listIn = params.get("collection"); tab = "papers"; }
  render();
})();
