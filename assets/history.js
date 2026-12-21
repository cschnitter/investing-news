// Shared logic for the WSJ archive and Breaking News pages.
// Each page calls initHistory({ mode: "wsj" }) or initHistory({ mode: "breaking" }).

async function initHistory({ mode }) {
  const config = await loadJSON("config.json", {});
  const threshold = config.wsj_relevance_threshold ?? 3;
  const index = await loadJSON("data/articles/index.json", { days: [] });
  const isWSJ = mode === "wsj";

  const state = {
    date: index.days.length ? index.days[0].date : todayET(),
    range: 1, topic: "all", q: "", relevantOnly: true, section: "all",
  };

  const $ = id => document.getElementById(id);
  const dayOptions = () => index.days.map(d =>
    `<option value="${d.date}"${d.date === state.date ? " selected" : ""}>${fmtDateShort(d.date)} (${isWSJ ? d.wsj : d.breaking})</option>`).join("");
  const sections = (config.wsj_feeds || []).map(f => `<option value="${esc(f.name)}">${esc(f.name)}</option>`).join("");

  $("controls").innerHTML = `
    <label>${isWSJ ? "Date" : "Day"} <select id="f-date">${dayOptions() || `<option>${fmtDateShort(state.date)}</option>`}</select></label>
    <div class="seg" id="f-range" role="group" aria-label="How many days">
      <button data-v="1" class="on">That day</button><button data-v="7">7 days</button><button data-v="30">30 days</button>
    </div>
    <div class="chips" id="f-topic" role="group" aria-label="Topic">
      <button data-v="all" class="on">All topics</button>
      ${Object.entries(TOPIC_LABELS).map(([k, v]) => `<button data-v="${k}">${v}</button>`).join("")}
    </div>
    ${isWSJ ? `
      <label>Section <select id="f-section"><option value="all">All</option>${sections}</select></label>
      <label title="Hide stories that score low on your topics"><input type="checkbox" id="f-rel" checked> Relevant only</label>` : ""}
    <input type="search" id="f-q" aria-label="Search headlines" placeholder="Search headlines…" style="min-width: 200px">
    <span class="count" id="count"></span>`;

  $("f-date").onchange = e => { state.date = e.target.value; load(); };
  $("f-range").onclick = e => {
    const b = e.target.closest("button"); if (!b) return;
    $("f-range").querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
    state.range = +b.dataset.v; load();
  };
  $("f-topic").onclick = e => {
    const b = e.target.closest("button"); if (!b) return;
    $("f-topic").querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
    state.topic = b.dataset.v; draw();
  };
  $("f-q").oninput = e => { state.q = e.target.value.trim().toLowerCase(); draw(); };
  if (isWSJ) {
    $("f-rel").onchange = e => { state.relevantOnly = e.target.checked; draw(); };
    $("f-section").onchange = e => { state.section = e.target.value; draw(); };
  }

  let docs = [];
  async function load() {
    $("list").innerHTML = `<div class="empty">Loading…</div>`;
    docs = (await loadArticleDays(state.date, state.range)).docs;
    draw();
  }

  function pick(articles, applyFilters = true) {
    let out = articles;
    if (isWSJ) {
      out = out.filter(a => a.source === "WSJ");
      if (applyFilters && state.relevantOnly) out = out.filter(a => a.score >= threshold);
      if (applyFilters && state.section !== "all") out = out.filter(a => a.section === state.section);
    } else {
      // one entry per story: keep the lead article of each cluster
      const seen = new Map();
      for (const a of out.filter(a => a.breaking)) {
        const prev = seen.get(a.cluster);
        if (!prev || a.id === a.cluster) seen.set(a.cluster, a);
      }
      out = [...seen.values()];
    }
    if (applyFilters && state.topic !== "all") out = out.filter(a => (a.topics || []).includes(state.topic));
    if (applyFilters && state.q) out = out.filter(a => (a.title + " " + (a.summary || "")).toLowerCase().includes(state.q));
    return out.sort((a, b) => b.published.localeCompare(a.published));
  }

  // Breaking: time in the margin, then source · topic, headline, summary, who else reported it
  function wireRow(a) {
    const [time, ap] = fmtTime(a.published).split(" ");
    const topic = (a.topics || []).map(t => TOPIC_LABELS[t] || t)[0] || "";
    const others = (a.covered_by || []).filter(s => s !== a.source);
    return `
      <article class="wire-row">
        <div><div class="t">${time}</div><div class="ap">${ap === "AM" ? "A.M." : "P.M."}</div></div>
        <div>
          <div class="kicker" style="font-size: 11px">${esc(a.source)}${topic ? " · " + esc(topic) : ""}</div>
          <h3><a href="${esc(a.link)}" target="_blank" rel="noopener">${esc(a.title)}</a></h3>
          ${a.summary ? `<p>${esc(a.summary)}</p>` : ""}
          ${others.length ? `<div class="meta">Also reporting: ${esc(others.join(", "))}</div>` : ""}
        </div>
      </article>`;
  }

  function sidebar() {
    const all = docs.flatMap(d => pick(d.articles || [], false));
    const outlets = new Set(all.flatMap(a => a.covered_by || [a.source]));
    const topics = {};
    all.forEach(a => (a.topics || []).forEach(t => topics[t] = (topics[t] || 0) + 1));
    const top = Object.entries(topics).sort((a, b) => b[1] - a[1]).slice(0, 6);
    const max = top.length ? top[0][1] : 1;
    const earlier = index.days.filter(d => d.date < state.date && d.breaking > 0).slice(0, 5);
    return `
      <div style="border-top: 2px solid var(--ink); padding-top: 10px">
        <h2 style="margin: 0 0 12px; font: 700 22px var(--serif)">${state.range === 1 ? "That day on the wire" : `Last ${state.range} days on the wire`}</h2>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 16px">
          <div><div style="font: 800 40px/1 var(--serif)">${all.length}</div><div class="note" style="margin: 2px 0 0">breaking stories</div></div>
          <div><div style="font: 800 40px/1 var(--serif)">${outlets.size}</div><div class="note" style="margin: 2px 0 0">outlets reporting</div></div>
        </div>
      </div>
      ${top.length ? `
      <div style="border-top: 2px solid var(--ink); padding-top: 10px; margin-top: 28px">
        <h2 style="margin: 0 0 6px; font: 700 22px var(--serif)">By topic</h2>
        ${top.map(([t, n]) => `
          <div style="display: grid; grid-template-columns: minmax(0, 1fr) 28px; gap: 10px; align-items: center; padding: 6px 0; font: 13px var(--sans)">
            <div>${esc(TOPIC_LABELS[t] || t)}<div class="bar"><div style="width: ${Math.round(n / max * 100)}%"></div></div></div>
            <b style="text-align: right">${n}</b>
          </div>`).join("")}
      </div>` : ""}
      ${earlier.length ? `
      <div style="border-top: 2px solid var(--ink); padding-top: 10px; margin-top: 28px">
        <h2 style="margin: 0 0 6px; font: 700 22px var(--serif)">Earlier days</h2>
        ${earlier.map(d => `<button class="day-link" data-d="${d.date}" style="display: flex; justify-content: space-between; width: 100%; border: 0; border-bottom: 1px dotted var(--dotted); padding: 7px 0; font-size: 14px"><span>${fmtDateLong(d.date).replace(/, \d{4}$/, "")}</span><span class="flat">${d.breaking} stories</span></button>`).join("")}
      </div>` : ""}`;
  }

  function draw() {
    let total = 0;
    const groups = docs.map(doc => {
      const items = pick(doc.articles || []);
      total += items.length;
      if (!items.length) return "";
      const saved = isWSJ ? (doc.articles || []).filter(a => a.source === "WSJ").length : 0;
      return `<section class="day-group">
        <div class="day-head"><h2>${fmtDateLong(doc.date).replace(/, \d{4}$/, "")}</h2>
          <span>${isWSJ ? `${items.length} shown of ${saved} saved` : `${items.length} ${items.length === 1 ? "story" : "stories"}`}</span></div>
        ${isWSJ ? `<div class="day-grid">${items.map(a => articleHTML(a, { topics: true })).join("")}</div>` : items.map(wireRow).join("")}
      </section>`;
    }).join("");
    $("count").textContent = `${total} ${isWSJ ? "articles" : "stories"}`;
    const empty = `<div class="empty">${index.days.length ? "Nothing matches these filters." : "No articles saved yet. History starts the first time the collector runs."}</div>`;
    if (isWSJ) {
      $("list").innerHTML = groups || empty;
    } else {
      $("list").innerHTML = `<div class="spread"><section class="main">${groups || empty}</section><aside class="side" style="padding-top: 26px">${sidebar()}</aside></div>`;
      $("list").querySelectorAll(".day-link").forEach(b => b.onclick = () => {
        state.date = b.dataset.d;
        $("f-date").innerHTML = dayOptions();
        window.scrollTo({ top: 0 });
        load();
      });
    }
  }

  load();
}
