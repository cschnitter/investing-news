// Market Brief — shared helpers used by every page.

const TZ = "America/New_York";
const TOPIC_LABELS = { markets: "Markets", economy: "Economy", politics: "Politics", geopolitics: "Geopolitics", corporate: "Corporate", wealth: "Wealth Mgmt" };

// Fetch a JSON file from the repo. The ?v= changes every minute so browsers
// don't keep showing an old copy after the collector updates the data.
async function loadJSON(path, fallback = null) {
  try {
    const r = await fetch(`${path}?v=${Math.floor(Date.now() / 60000)}`);
    if (!r.ok) throw new Error(r.status);
    return await r.json();
  } catch (e) {
    return fallback;
  }
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function timeAgo(iso) {
  if (!iso) return "";
  const mins = Math.round((Date.now() - new Date(iso)) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const h = Math.round(mins / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.round(h / 24)}d ago`;
}

function fmtTime(iso) {
  return new Date(iso).toLocaleTimeString("en-US", { timeZone: TZ, hour: "numeric", minute: "2-digit" });
}

function fmtDateLong(ymd) {
  const [y, m, d] = ymd.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d, 12)).toLocaleDateString("en-US", { timeZone: "UTC", weekday: "long", month: "long", day: "numeric", year: "numeric" });
}

function fmtDateShort(ymd) {
  const [y, m, d] = ymd.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d, 12)).toLocaleDateString("en-US", { timeZone: "UTC", month: "short", day: "numeric", year: "numeric" });
}

function todayET() {
  return new Date().toLocaleDateString("en-CA", { timeZone: TZ }); // YYYY-MM-DD
}

function fmtNum(v, digits = 2) {
  if (v === null || v === undefined || isNaN(v)) return "—";
  return Number(v).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

function fmtValue(v, unit) {
  if (unit === "%") return fmtNum(v, 2) + "%";
  if (unit === "$") return "$" + fmtNum(v, 2);
  if (unit === "K") return (v > 0 ? "+" : "") + fmtNum(v, 0) + "K";
  if (unit === "pts") return fmtNum(v, 2);
  return fmtNum(v, Math.abs(v) >= 1000 ? 0 : 2);
}

// Direction gets an arrow AND a color, so it never relies on color alone.
// Changes that round to 0.00 count as flat.
function dirClass(v) { return v >= 0.005 ? "up" : v <= -0.005 ? "down" : "flat"; }
function arrow(v) { return v >= 0.005 ? "▲" : v <= -0.005 ? "▼" : "■"; }

function chgHTML(change, pct) {
  const c = dirClass(change);
  const p = pct !== undefined && pct !== null ? ` (${pct > 0 ? "+" : ""}${fmtNum(pct, 2)}%)` : "";
  return `<span class="chg ${c}">${arrow(change)} ${change > 0 ? "+" : ""}${fmtNum(change, 2)}${p}</span>`;
}

// A % return with arrow + color; "—" when there isn't enough history (e.g. a new listing).
function pctHTML(v, title = "") {
  if (v === null || v === undefined || isNaN(v)) return `<span class="pct flat" title="${esc(title || "Not enough price history yet")}">—</span>`;
  const digits = Math.abs(v) >= 100 ? 0 : 1;
  const shown = Number(v.toFixed(digits)) || 0;        // -0.04 shows as a flat 0.0%, not "▼ -0.0%"
  return `<span class="pct ${dirClass(shown)}">${arrow(shown)} ${shown > 0 ? "+" : ""}${fmtNum(shown, digits)}%</span>`;
}

function whenText(a, showDate) {
  const d = new Date(a.published).toLocaleDateString("en-CA", { timeZone: TZ });
  return showDate ? `${fmtDateShort(d)}, ${fmtTime(a.published)}` : `${fmtTime(a.published)} · ${timeAgo(a.published)}`;
}

function alsoText(a) {
  const others = (a.covered_by || []).filter(s => s !== a.source);
  return others.length ? `Also covered by ${esc(others.join(", "))}` : "";
}

function topicText(a) {
  return (a.topics || []).map(t => esc(TOPIC_LABELS[t] || t)).join(", ");
}

// A story in the archive / grid style: kicker (section + time), headline, summary, metadata.
function articleHTML(a, opts = {}) {
  const kicker = a.source === "WSJ" ? (a.section || "WSJ") : a.source;
  const meta = [alsoText(a), opts.topics !== false ? topicText(a) : ""].filter(Boolean).join(" · ");
  return `
    <article class="article">
      <div class="kick"><span>${esc(kicker)}</span><span>${whenText(a, opts.showDate)}</span></div>
      <h3><a href="${esc(a.link)}" target="_blank" rel="noopener">${esc(a.title)}</a></h3>
      ${opts.summary !== false && a.summary ? `<p>${esc(a.summary)}</p>` : ""}
      ${meta ? `<div class="meta">${meta}</div>` : ""}
    </article>`;
}

// A short wire item: "1:58 P.M. · CNBC", headline, who else has it.
function wireHTML(a, opts = {}) {
  const t = opts.date
    ? new Date(a.published).toLocaleDateString("en-US", { timeZone: TZ, month: "short", day: "numeric" }).toUpperCase()
    : fmtTime(a.published).toUpperCase().replace("AM", "A.M.").replace("PM", "P.M.");
  const also = alsoText(a);
  return `
    <div class="wire-item">
      <div class="when">${t} · ${esc(a.source)}</div>
      <div class="hed"><a href="${esc(a.link)}" target="_blank" rel="noopener">${esc(a.title)}</a></div>
      ${also ? `<div class="also">${also}</div>` : ""}
    </div>`;
}

const NAV = [["index.html", "Front page"], ["wsj.html", "WSJ"], ["breaking.html", "Breaking"], ["markets.html", "Markets"], ["economy.html", "Economy"]];

function longDate() {
  return new Date().toLocaleDateString("en-US", { timeZone: TZ, weekday: "long", month: "long", day: "numeric", year: "numeric" });
}

// opts.front = true draws the big front-page nameplate; other pages get a slim one.
function renderHeader(active, opts = {}) {
  const nav = `<nav class="nav" aria-label="Sections">${NAV.map(([h, t]) => `<a href="${h}" class="${h === active ? "active" : ""}"${h === active ? ' aria-current="page"' : ""}>${t}</a>`).join("")}</nav>`;
  const html = opts.front ? `
    <header class="masthead-bar">
      <div class="topline"><span>${longDate()}</span>${nav}<span class="meta-right" id="header-meta"></span></div>
      <div class="nameplate"><h1>Market Brief</h1><div class="tagline">The day's markets, money and the world — before the closing bell</div></div>
      <div class="strip" id="strip"></div>
    </header>` : `
    <header class="masthead-bar">
      <div class="slim"><a class="brand" href="index.html">Market Brief</a><div class="topline">${nav}</div><span class="topline meta-right" id="header-meta"></span></div>
    </header>`;
  document.body.insertAdjacentHTML("afterbegin", html);
  loadJSON("data/meta.json").then(meta => {
    const el = document.getElementById("header-meta");
    if (!meta || !meta.last_run) { el.textContent = "No data yet — run the collector"; return; }
    const t = new Date(meta.last_run).toLocaleTimeString("en-US", { timeZone: TZ, hour: "numeric", minute: "2-digit" });
    el.textContent = opts.front ? `Updated ${t} ET` : `${longDate()} · Updated ${t} ET`;
    el.title = timeAgo(meta.last_run);
  });
  document.body.insertAdjacentHTML("beforeend", `
    <footer class="site-footer">
      Headlines link to the original publishers. Market data from Finnhub and Tiingo (may be delayed); economic data from FRED, Federal Reserve Bank of St. Louis. Not investment advice.
    </footer>`);
}

// ---- Charts (Chart.js, loaded from a CDN in each page) ----

function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

function filterRange(points, range) {
  if (!points.length || range === "all") return points;
  const days = { "1m": 31, "3m": 92, "6m": 183, "1y": 366, "2y": 731, "5y": 1827, "10y": 3653 }[range] || 366;
  const last = new Date(points[points.length - 1][0]);
  const cutoff = new Date(last - days * 86400000).toISOString().slice(0, 10);
  return points.filter(p => p[0] >= cutoff);
}

// X axis. With opts.xTicks = N, show exactly N dates, evenly spaced: each sits in
// the middle of its own equal slice of the chart (1 date = the middle).
// Short ranges show the day ("Nov 21, 2026"); longer ones show month + year ("Nov 2026").
function xAxis(points, opts, text2, grid) {
  const n = opts.xTicks;
  const withDay = ["1m", "3m", "6m"].includes(opts.range);
  // opts.compact (small charts): "Nov 21" or "Nov '26" so four dates fit side by side
  const label = l => {
    if (!l) return "";
    const full = fmtDateShort(l);                       // "Nov 21, 2026"
    if (opts.compact) return withDay ? full.replace(/, \d{4}$/, "") : full.replace(/^(\w+) \d+, \d{2}(\d{2})$/, "$1 \u2019$2");
    return withDay ? full : full.replace(/^(\w+) \d+, /, "$1 ");
  };
  const axis = {
    grid: { display: false }, border: { color: grid },
    ticks: { color: text2, maxRotation: 0, callback: function (v) { return label(this.getLabelForValue(v)); } },
  };
  if (!n) {
    axis.ticks.maxTicksLimit = 7;
    return axis;
  }
  axis.ticks.autoSkip = false;
  axis.afterBuildTicks = scale => {
    const len = points.length;
    if (!len) return;
    const idx = [...new Set(Array.from({ length: n }, (_, i) => Math.round(((2 * i + 1) / (2 * n)) * (len - 1))))];
    scale.ticks = idx.map(value => ({ value }));
  };
  return axis;
}

// Charts space points evenly, so the data must have even time steps. Longer
// ranges mix weekly (older) and daily (recent) closes; use one close per week.
function evenSpacing(points) {
  if (points.length < 2) return points;
  const days = (new Date(points[points.length - 1][0]) - new Date(points[0][0])) / 86400000;
  if (days <= 420) return points;
  const weekly = new Map();
  for (const p of points) {
    const d = new Date(p[0] + "T12:00:00Z");
    const monday = new Date(d - ((d.getUTCDay() + 6) % 7) * 86400000).toISOString().slice(0, 10);
    weekly.set(monday, p);            // last close of each week
  }
  return [...weekly.values()];
}

function lineChart(canvas, points, opts = {}) {
  if (canvas._chart) canvas._chart.destroy();
  points = evenSpacing(points);
  const text2 = cssVar("--muted"), grid = cssVar("--rule"), series = cssVar("--chart-line");
  const unit = opts.unit || "";
  Chart.defaults.font.family = cssVar("--sans") || "Inter, sans-serif";
  const extra = opts.target === undefined ? [] : [{
    label: opts.targetLabel || "Target", data: points.map(() => opts.target),
    borderColor: cssVar("--accent"), borderWidth: 1.5, borderDash: [5, 5], pointRadius: 0, pointHoverRadius: 0, fill: false,
  }];
  canvas._chart = new Chart(canvas, {
    type: "line",
    data: {
      labels: points.map(p => p[0]),
      datasets: [{
        label: opts.label || "",
        data: points.map(p => p[1]),
        borderColor: series, borderWidth: 2, pointRadius: 0, pointHoverRadius: 5,
        pointHoverBackgroundColor: series, pointHoverBorderColor: cssVar("--bg"), pointHoverBorderWidth: 2,
        tension: 0, fill: opts.fill ? "start" : false, backgroundColor: cssVar("--chart-fill"), stepped: !!opts.stepped,
      }, ...extra],
    },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          displayColors: false, backgroundColor: "#161616", cornerRadius: 0,
          filter: item => item.datasetIndex === 0,
          callbacks: {
            title: items => fmtDateShort(items[0].label),
            label: item => (opts.label ? opts.label + ": " : "") + fmtValue(item.parsed.y, unit === "K" ? "" : unit),
          },
        },
      },
      scales: {
        x: xAxis(points, opts, text2, grid),
        y: { grid: { color: grid }, ticks: { color: text2, maxTicksLimit: 6, callback: v => unit === "%" ? v + "%" : unit === "$" ? "$" + v : Number(v).toLocaleString("en-US") }, border: { display: false } },
      },
    },
    plugins: [{
      // vertical crosshair on hover
      id: "crosshair",
      afterDatasetsDraw(chart) {
        const a = chart.tooltip && chart.tooltip.getActiveElements();
        if (!a || !a.length) return;
        const x = a[0].element.x, { top, bottom } = chart.chartArea, ctx = chart.ctx;
        ctx.save(); ctx.strokeStyle = text2; ctx.globalAlpha = 0.35; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke(); ctx.restore();
      },
    }],
  });
  return canvas._chart;
}

function rangeButtons(container, ranges, current, onChange) {
  container.innerHTML = ranges.map(r => `<button data-r="${r}" class="${r === current ? "on" : ""}">${r.toUpperCase()}</button>`).join("");
  container.onclick = e => {
    const b = e.target.closest("button");
    if (!b) return;
    container.querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
    onChange(b.dataset.r);
  };
}

// ---- History pages: load one or more daily article files ----

async function loadArticleDays(endDate, nDays) {
  const index = await loadJSON("data/articles/index.json", { days: [] });
  const available = index.days.map(d => d.date).filter(d => d <= endDate).slice(0, nDays);
  const docs = await Promise.all(available.map(d => loadJSON(`data/articles/${d}.json`, { date: d, articles: [] })));
  return { index, docs };
}
