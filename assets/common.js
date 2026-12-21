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
  return `<span class="pct ${dirClass(v)}">${arrow(v)} ${v > 0 ? "+" : ""}${fmtNum(v, Math.abs(v) >= 100 ? 0 : 1)}%</span>`;
}

function articleHTML(a, opts = {}) {
  const topics = (a.topics || []).map(t => `<span class="chip">${esc(TOPIC_LABELS[t] || t)}</span>`).join(" ");
  const covered = a.covered_by && a.covered_by.length > 1
    ? `<span>Also covered by ${esc(a.covered_by.filter(s => s !== a.source).join(", "))}</span>` : "";
  const when = opts.showDate ? `${fmtDateShort(new Date(a.published).toLocaleDateString("en-CA", { timeZone: TZ }))}, ${fmtTime(a.published)}` : `${fmtTime(a.published)} · ${timeAgo(a.published)}`;
  const section = a.section && a.source === "WSJ" ? ` · ${esc(a.section)}` : "";
  return `
    <article class="article">
      ${opts.rank ? `<div class="rank">${opts.rank}</div>` : ""}
      <div class="body">
        <h3><a href="${esc(a.link)}" target="_blank" rel="noopener">${esc(a.title)}</a></h3>
        ${opts.summary !== false && a.summary ? `<p>${esc(a.summary)}</p>` : ""}
        <div class="meta">
          ${opts.breaking ? `<span class="tag-breaking">Breaking</span>` : ""}
          <span class="src">${esc(a.source)}${section}</span>
          <span>${when}</span>
          ${covered}
          ${opts.topics !== false ? topics : ""}
        </div>
      </div>
    </article>`;
}

function renderHeader(active) {
  const links = [
    ["index.html", "Dashboard"], ["wsj.html", "WSJ"], ["breaking.html", "Breaking News"],
    ["markets.html", "Markets"], ["economy.html", "Economy"],
  ];
  document.body.insertAdjacentHTML("afterbegin", `
    <header class="site-header"><div class="inner">
      <a class="brand" href="index.html">Market Brief</a>
      <nav class="nav">${links.map(([h, t]) => `<a href="${h}" class="${h === active ? "active" : ""}">${t}</a>`).join("")}</nav>
      <div class="header-meta" id="header-meta"></div>
    </div></header>`);
  loadJSON("data/meta.json").then(meta => {
    const el = document.getElementById("header-meta");
    if (!meta || !meta.last_run) {
      el.textContent = "No data yet — run the collector";
      return;
    }
    el.textContent = `Updated ${timeAgo(meta.last_run)}`;
    el.title = new Date(meta.last_run).toLocaleString("en-US", { timeZone: TZ }) + " ET";
  });
  document.body.insertAdjacentHTML("beforeend", `
    <footer class="site-footer">
      Headlines link to the original publishers. Market data from Finnhub (may be delayed); economic data from FRED, Federal Reserve Bank of St. Louis.
      Not investment advice.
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

function lineChart(canvas, points, opts = {}) {
  if (canvas._chart) canvas._chart.destroy();
  const text2 = cssVar("--text-2"), grid = cssVar("--border"), series = cssVar("--series");
  const unit = opts.unit || "";
  canvas._chart = new Chart(canvas, {
    type: "line",
    data: {
      labels: points.map(p => p[0]),
      datasets: [{
        label: opts.label || "",
        data: points.map(p => p[1]),
        borderColor: series, borderWidth: 2, pointRadius: 0, pointHoverRadius: 5,
        pointHoverBackgroundColor: series, pointHoverBorderColor: cssVar("--surface"), pointHoverBorderWidth: 2,
        tension: 0, fill: false, stepped: !!opts.stepped,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          displayColors: false,
          callbacks: {
            title: items => fmtDateShort(items[0].label),
            label: item => (opts.label ? opts.label + ": " : "") + fmtValue(item.parsed.y, unit === "K" ? "" : unit),
          },
        },
      },
      scales: {
        x: { grid: { display: false }, ticks: { color: text2, maxTicksLimit: 7, maxRotation: 0, callback: function (v) { const l = this.getLabelForValue(v); return l ? fmtDateShort(l).replace(/^(\w+) \d+, /, "$1 ") : ""; } }, border: { color: grid } },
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
