// Shared logic for the WSJ archive and Breaking News pages.
// Each page calls initHistory({ mode: "wsj" }) or initHistory({ mode: "breaking" }).

async function initHistory({ mode }) {
  const config = await loadJSON("config.json", {});
  const threshold = config.wsj_relevance_threshold ?? 3;
  const index = await loadJSON("data/articles/index.json", { days: [] });

  const state = {
    date: index.days.length ? index.days[0].date : todayET(),
    range: 1,
    topic: "all",
    q: "",
    relevantOnly: true,
    section: "all",
  };

  const controls = document.getElementById("controls");
  const dayOptions = index.days.map(d =>
    `<option value="${d.date}">${fmtDateShort(d.date)} (${mode === "wsj" ? d.wsj : d.breaking})</option>`).join("");
  const sections = (config.wsj_feeds || []).map(f => `<option value="${esc(f.name)}">${esc(f.name)}</option>`).join("");

  controls.innerHTML = `
    <label>Date <select id="f-date">${dayOptions || `<option>${fmtDateShort(state.date)}</option>`}</select></label>
    <div class="seg" id="f-range">
      <button data-v="1" class="on">That day</button><button data-v="7">7 days</button><button data-v="30">30 days</button>
    </div>
    <div class="chips" id="f-topic">
      <button data-v="all" class="on">All topics</button>
      ${Object.entries(TOPIC_LABELS).map(([k, v]) => `<button data-v="${k}">${v}</button>`).join("")}
    </div>
    ${mode === "wsj" ? `
      <label>Section <select id="f-section"><option value="all">All</option>${sections}</select></label>
      <label title="Hide stories that score low on your topics"><input type="checkbox" id="f-rel" checked> Relevant only</label>` : ""}
    <input type="search" id="f-q" placeholder="Search headlines…" style="min-width:180px">
    <span class="count" id="count"></span>`;

  const $ = id => document.getElementById(id);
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
  if (mode === "wsj") {
    $("f-rel").onchange = e => { state.relevantOnly = e.target.checked; draw(); };
    $("f-section").onchange = e => { state.section = e.target.value; draw(); };
  }

  let docs = [];
  async function load() {
    $("list").innerHTML = `<div class="empty">Loading…</div>`;
    docs = (await loadArticleDays(state.date, state.range)).docs;
    draw();
  }

  function pick(articles) {
    let out = articles;
    if (mode === "wsj") {
      out = out.filter(a => a.source === "WSJ");
      if (state.relevantOnly) out = out.filter(a => a.score >= threshold);
      if (state.section !== "all") out = out.filter(a => a.section === state.section);
    } else {
      // one entry per story: keep the lead article of each cluster
      const seen = new Map();
      for (const a of out.filter(a => a.breaking)) {
        const prev = seen.get(a.cluster);
        if (!prev || a.id === a.cluster) seen.set(a.cluster, a);
      }
      out = [...seen.values()];
    }
    if (state.topic !== "all") out = out.filter(a => (a.topics || []).includes(state.topic));
    if (state.q) out = out.filter(a => (a.title + " " + (a.summary || "")).toLowerCase().includes(state.q));
    return out.sort((a, b) => b.published.localeCompare(a.published));
  }

  function draw() {
    let total = 0;
    const html = docs.map(doc => {
      const items = pick(doc.articles || []);
      total += items.length;
      if (!items.length) return "";
      return `<section class="day-group">
        <div class="day-head">${fmtDateLong(doc.date)} <span>${items.length} ${mode === "wsj" ? "articles" : "stories"}</span></div>
        ${items.map(a => articleHTML(a, { breaking: false })).join("")}
      </section>`;
    }).join("");
    $("count").textContent = `${total} ${mode === "wsj" ? "articles" : "stories"}`;
    $("list").innerHTML = html || `<div class="day-group"><div class="empty">${
      index.days.length ? "Nothing matches these filters." : "No articles saved yet. History starts the first time the collector runs."}</div></div>`;
  }

  load();
}
