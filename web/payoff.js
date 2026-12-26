// The payoff plan and the "Best cards for…" lists, drawn the same way on the Money page and the Cards page.
// Everything shown is worked out on the server by Buddy's code (payoff.py, cardbest.py); this file only draws it.
(function () {
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const money = (v) => v == null ? "–" : (v < 0 ? "−" : "") +
    (Math.abs(v) >= 100 ? "$" + Math.round(Math.abs(v)).toLocaleString() : "$" + Math.abs(Number(v)).toFixed(2));
  const pct = (v) => v == null ? "?" : `${Number(v).toFixed(2).replace(/\.?0+$/, "")}%`;
  const monthName = (ym) => ym ? new Date(ym + "-15T12:00:00").toLocaleDateString(undefined, { month: "short", year: "numeric" }) : "–";
  const shortDay = (iso) => new Date(iso + "T12:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" });
  const link = (url, text) => /^https:\/\//.test(url || "") ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(text)}</a>` : "";
  const fold = (title, inner) => inner ? `<details style="margin:6px 0"><summary style="cursor:pointer;min-height:36px;display:flex;align-items:center"><b>${title}</b></summary>${inner}</details>` : "";

  if (!document.getElementById("pf-style")) {   // its own few styles, so it looks the same on either page
    const st = document.createElement("style");
    st.id = "pf-style";
    st.textContent = `.pf-row{display:flex;gap:10px;align-items:flex-start;justify-content:space-between;padding:8px 0;border-top:1px solid var(--line)}
.pf-what{flex:1;min-width:0;white-space:normal;overflow-wrap:anywhere}.pf-what small{display:block}
.pf-amt{flex:none;text-align:right;white-space:nowrap;font-weight:600}.pf-amt small{display:block;font-weight:400}
.pf-chips{display:flex;flex-wrap:wrap;gap:6px}.pf-tag{font-size:11px;border:1px solid var(--line);border-radius:999px;padding:1px 7px;color:var(--muted)}`;
    document.head.appendChild(st);
  }

  // What Buddy took as "this card carries a balance", with one tap to put it right (never a form).
  function said(p) {
    return (p.picture.on || []).map((c) => c.assumed
      ? `<p class="muted" style="margin:4px 0">${esc(c.name)}: ${esc(c.because)}. <button class="btn" data-carries="no" data-card="${esc(c.name)}">I pay it in full</button></p>`
      : c.because === "you said so"
        ? `<p class="muted" style="margin:4px 0">${esc(c.name)}: you said it carries a balance. <button class="btn" data-carries="forget" data-card="${esc(c.name)}">Undo</button></p>` : "").join("");
  }

  // No plan: say why, and let a tap say which card is charging interest.
  function whyNot(p, opts) {
    const need = p.need || [], owing = p.owing || [];
    if (!need.length && !owing.length) return opts.always ? `<p class="muted" style="margin:4px 0">${esc(p.note)}</p>` : "";
    const rows = owing.map((o) => `<div class="pf-row"><span class="pf-what"><b>${esc(o.name)}</b>
        <small class="muted">${money(o.balance)} owed${o.rate != null ? ` at ${pct(o.rate)}` : " · interest rate not known yet"}${o.you_said ? ` · you said ${esc(o.you_said)}` : ""}</small></span>
        ${o.you_said ? `<button class="btn" data-carries="forget" data-card="${esc(o.name)}">Undo</button>`
          : `<button class="btn" data-carries="yes" data-card="${esc(o.name)}">It charges me interest</button>`}</div>`).join("");
    return `<p style="margin:4px 0 2px"><b>Your payoff plan</b></p>
      <p class="muted" style="margin:2px 0 6px">${esc((need.length ? need.join(" ") + " " : "") + p.note)}</p>${rows}
      ${need.length ? `<p class="muted" style="margin:6px 0">To give a rate, tell Buddy in chat, for example "my Freedom's rate is 27.49%", or share the card's statement.</p>` : ""}`;
  }

  function whole(p) {
  const per = (s) => s.per === "a year" ? "a year" : "over the payoff";
  const steps = p.steps.map((s) => `<div class="pf-row"><span class="pf-what"><b>${esc(s.what)}</b>
      <small class="muted" style="display:block">${esc(s.do)}</small></span>
      <span class="pf-amt" style="color:var(--good)">${money(s.saves)}<small class="muted" style="display:block">${per(s)}</small></span></div>`).join("");
  const moves = p.transfers.map((t) => `<p style="margin:8px 0 2px"><b>${esc(t.from_card)}</b> <span class="muted">${money(t.balance)} at ${pct(t.apr)}</span></p>`
    + t.best.map((b) => `<div class="pf-row"><span class="pf-what">${esc(b.card)}
        <small class="muted" style="display:block">${pct(b.rate_during)} for ${b.months_at} months · fee ${money(b.fee)} · ${money(b.pay_a_month_to_clear_in_time)} a month clears it in time · ${esc(b.why)}</small>
        ${b.issuer_page && b.issuer_page.said ? `<small class="muted" style="display:block">Its page said, ${esc(shortDay(b.issuer_page.read_on))}: ${esc(b.issuer_page.said)}</small>` : ""}
        <small class="muted" style="display:block">${esc(b.source)}${b.as_of ? ", " + esc(shortDay(b.as_of)) : ""} ${link((b.issuer_page || {}).page || b.terms, "the card's page")}${b.conditions && /assumed|No balance transfer fee/.test(b.conditions) ? " · " + esc(b.conditions.split(". ")[0]) + "." : ""}</small></span>
        <span class="pf-amt" style="color:var(--good)">${money(b.saves)}<small class="muted" style="display:block">saved</small></span></div>`).join("")).join("");
  const how = p.tricks.map((t) => `<div class="pf-row"><span class="pf-what"><b>${esc(t.what)}</b>
      <small class="muted" style="display:block">${esc(t.how)}</small><small class="muted" style="display:block">Assumes ${esc(t.assumes)}.</small></span>
      <span class="pf-amt" style="color:var(--good)">${money(t.saves_a_year)}<small class="muted" style="display:block">a year</small></span></div>`).join("");
  const loan = p.loan || {}, cash = p.cash || {};
  const loanLine = loan.rate ? `<div class="pf-row"><span class="pf-what"><b>A personal loan at ${pct(loan.rate)} for ${loan.months} months</b>
      <small class="muted" style="display:block">${money(loan.payment_a_month)} a month. The loan costs ${money(loan.loan_costs)}; the cards paid the same way cost ${money(loan.cards_cost_the_same_way)}. From ${esc(loan.basis)}.</small>
      <small class="muted" style="display:block">${esc(loan.caution)}</small></span>
      <span class="pf-amt" style="color:${loan.worth_it ? "var(--good)" : "var(--bad)"}">${money(Math.abs(loan.saves || 0))}<small class="muted" style="display:block">${loan.worth_it ? "saved" : "more"}</small></span></div>`
    : (loan.note ? `<p class="muted" style="margin:6px 0">${esc(loan.note)}</p>` : "");
  const cashLine = cash.cash_in_linked_accounts != null ? `<div class="pf-row"><span class="pf-what"><b>Cash in your linked accounts: ${money(cash.cash_in_linked_accounts)}</b>
      <small class="muted" style="display:block">${money(cash.cushion_left_alone)} is left alone (${cash.cushion_months} months of your ${money(cash.your_spending_a_month)} a month). ${cash.above_the_cushion > 0 ? `${money(cash.above_the_cushion)} sits above that.` : "Nothing sits above that."} Each $1,000 paid onto the highest rate saves ${money(cash.each_1000_saves_a_year)} a year.</small>
      <small class="muted" style="display:block">${esc(cash.caution)}</small></span>
      <span class="pf-amt" style="color:var(--good)">${cash.saves_a_year ? money(cash.saves_a_year) : ""}<small class="muted" style="display:block">${cash.saves_a_year ? "a year" : ""}</small></span></div>`
    : (cash.note ? `<p class="muted" style="margin:6px 0">${esc(cash.note)}</p>` : "");
  const m = p.months || {};
  const rows = (m.first_months || []).slice(0, 6).map((r) => `<div class="pf-row"><span class="pf-what">${esc(monthName(r.month))}
      <small class="muted" style="display:block">${r.pay.map((x) => `${money(x.amount)} to ${esc(x.to)}`).join(" · ")}</small></span>
      <span class="pf-amt">${money(r.left)}<small class="muted" style="display:block">left</small></span></div>`).join("");
  const w = m.with_the_best_transfer;
  const monthsBlock = m.as_things_are ? `<p class="muted" style="margin:6px 0">${esc(m.said)}.</p>
      <div class="pf-row"><span class="pf-what">As things are</span><span class="pf-amt">${m.as_things_are.never_at_this_payment ? "never" : esc(monthName(m.as_things_are.debt_free))}<small class="muted" style="display:block">${money(m.as_things_are.interest)} interest</small></span></div>
      ${w ? `<div class="pf-row"><span class="pf-what">With the best transfer<small class="muted" style="display:block">Move ${esc(w.move)}</small></span><span class="pf-amt" style="color:var(--good)">${esc(monthName(w.debt_free))}<small class="muted" style="display:block">${money(w.interest_and_fees)} interest and fee</small></span></div>` : ""}
      <div class="pf-row"><span class="pf-what">Minimums only</span><span class="pf-amt" style="color:var(--bad)">${m.minimums_only.never ? "never" : esc(monthName(m.minimums_only.debt_free))}<small class="muted" style="display:block">${money(m.minimums_only.interest)} interest</small></span></div>
      <p style="margin:8px 0 2px"><b>The next six months</b></p>${rows}` : (m.note ? `<p class="muted">${esc(m.note)}</p>` : "");
  const t = p.on_track || {};
  const track = t.state ? `<p style="margin:6px 0;color:${t.state === "behind" ? "var(--bad)" : "var(--good)"}">${t.state === "behind" ? `Behind your plan by ${money(t.by)}` : t.state === "ahead" ? `Ahead of your plan by ${money(t.by)}` : "On track with your plan"}: you owe ${money(t.owed_now)}; the plan said ${money(t.the_plan_said)} by now.</p>`
    : (t.note ? `<p class="muted" style="margin:6px 0">${esc(t.note)}</p>` : "");
  const fold = (title, inner) => inner ? `<details style="margin:6px 0"><summary style="cursor:pointer;min-height:36px;display:flex;align-items:center"><b>${title}</b></summary>${inner}</details>` : "";
  const noOffers = !p.transfers.length ? `<p class="muted" style="margin:6px 0">${p.offers_on_file.status === "loaded" || p.offers_on_file.status === "up to date"
      ? "No 0% card on file beats your cards' own rates after its fee." : "The federal survey's 0% offers aren't loaded yet on your server (they load within a day)."}</p>` : "";
  return `<p style="margin:4px 0 2px"><b>Your payoff plan</b> <span class="muted">· ${money(p.picture.interest_this_month)} a month in interest now</span></p>`
    + track + steps + `<p class="muted" style="margin:4px 0 6px">Biggest saving first. They overlap: doing one changes what the others save, so don't add them up.</p>`
    + noOffers
    + fold("0% cards to move a balance to", moves ? moves + `<p class="muted" style="margin:4px 0">Cards anyone can apply for, one per bank. Savings are net of the fee and of interest after the 0%, at the same monthly payment. The new card's limit decides how much moves.</p>` : "")
    + fold("Month by month", monthsBlock)
    + fold("A loan, and your cash, against the card's rate", loanLine + cashLine)
    + fold("How each saving was worked out", how)
    + `<p class="muted" style="margin:4px 0 10px">${esc(p.note)}</p>`;
  }

  // The short version for the top of a page: what it costs now, and the steps that save the most.
  function brief(p) {
    const t = p.on_track || {};
    const track = t.state ? `<p style="margin:4px 0;color:${t.state === "behind" ? "var(--bad)" : "var(--good)"}">${t.state === "behind" ? `Behind your plan by ${money(t.by)}` : t.state === "ahead" ? `Ahead of your plan by ${money(t.by)}` : "On track with your plan"}</p>` : "";
    const steps = p.steps.slice(0, 3).map((s) => `<div class="pf-row"><span class="pf-what"><b>${esc(s.what)}</b><small class="muted">${esc(s.do)}</small></span>
        <span class="pf-amt" style="color:var(--good)">${money(s.saves)}<small class="muted">${s.per === "a year" ? "a year" : "over the payoff"}</small></span></div>`).join("");
    const pic = p.picture;
    return `<p style="margin:0 0 4px">${money(pic.owed_at_interest)} is being charged interest${pic.average_rate != null ? ` at ${pct(pic.average_rate)}` : ""}: about <b style="color:var(--bad)">${money(pic.interest_this_month)}</b> this month.</p>`
      + track + steps
      + `<p style="margin:8px 0 0"><button class="btn" data-payoff-open="1">See the whole plan</button></p>`;
  }

  function draw(out, p, api, opts = {}) {
    if (!out) return;
    if (!p) { out.innerHTML = ""; return; }
    out.innerHTML = p.paying_interest ? (opts.compact ? brief(p) : whole(p) + said(p)) : whyNot(p, opts);
    out.querySelectorAll("[data-carries]").forEach((b) => b.onclick = async () => {
      b.disabled = true;
      try { await api("/api/debt", { action: "carries", card: b.dataset.card, carrying: b.dataset.carries }); }
      catch (e) { b.disabled = false; b.textContent = e.message; return; }
      if (opts.onChange) opts.onChange(); else plan(out, api, opts);
    });
    if (opts.onOpen) out.querySelectorAll("[data-payoff-open]").forEach((b) => b.onclick = opts.onOpen);
  }

  async function load(api) { try { return await api("/api/debt?view=payoff"); } catch { return null; } }
  async function plan(out, api, opts = {}) { const p = await load(api); draw(out, p, api, opts); return p; }

  // "Best cards for…": the lists as chips, and one list under them.
  function chips(lists, outId) {
    return lists && lists.length ? `<p style="margin:12px 0 4px"><b>Best cards for…</b></p>` + lists.map((g) =>
      `<p class="muted" style="margin:8px 0 4px">${esc(g.group)}</p><div class="pf-chips">${g.lists.map((l) =>
        `<button class="chip" data-best="${esc(l.key)}">${esc(l.title)}</button>`).join("")}</div>`).join("") + `<div id="${esc(outId)}"></div>` : "";
  }

  async function bestFor(api, key, box, out) {
    if (!out) return;
    const was = box.querySelector("[data-best].on");
    box.querySelectorAll("[data-best]").forEach((b) => b.classList.toggle("on", b.dataset.best === key && b !== was));
    if (was && was.dataset.best === key) { out.innerHTML = ""; return; }                // a second tap closes it
    out.innerHTML = `<p class="muted" style="margin:8px 0">Working it out…</p>`;
    let got;
    try { got = await api("/api/cardbook?view=best_for&what=" + encodeURIComponent(key)); }
    catch (e) { out.innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
    const rows = got.cards.map((c, i) => `<div class="pf-row"><span class="pf-what"><b>${i + 1}. ${esc(c.card)}</b>${c.you_have ? ' <span class="pf-tag">you have this</span>' : ""}${c.who ? ` <span class="pf-tag">${esc(c.who)}</span>` : ""}
        <small class="muted">${esc(c.why)}</small>
        ${c.the_issuers_page_said ? `<small class="muted">Its page said: ${esc(c.the_issuers_page_said)}</small>` : ""}
        <small>${link(c.page, "Issuer's page")} <span class="muted">${c.from ? esc(c.from) : (c.read_on ? "· read " + esc(shortDay(c.read_on)) : "")}</span></small></span></div>`).join("");
    out.innerHTML = `<p style="margin:10px 0 2px"><b>${esc(got.title)}</b></p><p class="muted" style="margin:0 0 4px">${esc(got.how_ranked)}</p>`
      + (rows || "") + `<p class="muted" style="margin:6px 0">${esc(got.note)}</p>`;
    out.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  window.BuddyPayoff = { load, draw, plan, chips, bestFor };
})();
