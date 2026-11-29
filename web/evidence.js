// "Research" beside a recommendation (Money, Intelligence, Deals): the strongest papers in your research library on
// its topic, found by Buddy's code on your server from the topic's words (never your numbers). Pages call
// researchLink(topic, area) where they draw a recommendation; a tap shows or hides the papers under it.
(function () {
  const params = new URLSearchParams(location.search);
  const token = () => { try { return params.get("token") || localStorage.getItem("buddyToken") || ""; } catch { return params.get("token") || ""; } };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  window.researchLink = (topic, area) => topic
    ? ` <button class="btn" type="button" data-research="${esc(topic)}" data-area="${esc(area || "money")}" style="padding:1px 9px;font-size:12px">Research</button><span data-research-box hidden></span>`
    : "";
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-research]");
    if (!b) return;
    e.preventDefault(); e.stopPropagation();
    const box = b.nextElementSibling;
    if (!box || !box.hasAttribute("data-research-box")) return;
    if (!box.hidden) { box.hidden = true; b.textContent = "Research"; return; }
    box.hidden = false; b.textContent = "Hide research";
    if (box.dataset.loaded) return;
    box.innerHTML = `<span class="muted" style="display:block;font-size:12.5px">Looking in your research library…</span>`;
    try {
      const res = await fetch(`/api/research/evidence?q=${encodeURIComponent(b.dataset.research)}&area=${encodeURIComponent(b.dataset.area)}`,
        { headers: { Authorization: `Bearer ${token()}` } });
      const got = await res.json();
      if (!res.ok) throw new Error(got.detail || `Error ${res.status}`);
      const label = (q) => [q.kind, q.reviewed === "preprint" || q.reviewed === "working paper" ? "not peer-reviewed" : "", q.year, q.sample].filter(Boolean).map(esc).join(" · ");
      box.innerHTML = got.papers.length
        ? `<span style="display:block;margin:4px 0 0;padding-left:10px;border-left:2px solid var(--line);font-size:12.5px">${got.papers.map((q) =>
            `<span style="display:block;margin:3px 0">${/^https:\/\//.test(q.url || "") ? `<a href="${esc(q.url)}" target="_blank" rel="noopener">${esc(q.title)}</a>` : esc(q.title)} <span class="muted">(${label(q)})</span></span>`).join("")}
            <span class="muted" style="display:block;margin:3px 0">${esc(got.note)} <a href="research.html">Ask the library →</a></span></span>`
        : `<span class="muted" style="display:block;font-size:12.5px;margin:4px 0 0">Nothing in your research library on this yet: it grows each night. <a href="research.html">Ask the library →</a></span>`;
      box.dataset.loaded = "1";
    } catch (err) { box.innerHTML = `<span style="display:block;color:var(--bad);font-size:12.5px">${esc(err.message)}</span>`; }
  }, true);  // before the page's own click handlers, which may redraw the row
})();
