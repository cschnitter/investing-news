"""
Market Brief collector.

Runs on a schedule (GitHub Actions). Each run it:
  1. Reads the WSJ + breaking-news RSS feeds (and Finnhub market news)
  2. Tags each article by topic, scores it, and flags "breaking" stories
  3. Fetches stock/ETF quotes from Finnhub (during market hours)
  4. Refreshes economic data + release dates from FRED (every few hours)
  5. Writes everything as JSON files in /data for the website to read

API keys come from environment variables (GitHub Secrets):
  FINNHUB_API_KEY, FRED_API_KEY

Run locally:  FINNHUB_API_KEY=... FRED_API_KEY=... python collector/collect.py
"""

import hashlib
import html
import json
import math
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import feedparser
import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
TZ = ZoneInfo(CONFIG.get("timezone", "America/New_York"))

FINNHUB_KEY = os.environ.get("FINNHUB_API_KEY", "").strip()
FRED_KEY = os.environ.get("FRED_API_KEY", "").strip()
TIINGO_KEY = os.environ.get("TIINGO_API_KEY", "").strip()

KEEP_DAYS_LOOKBACK = 3          # ignore feed items older than this
ECON_ARTICLE_DAYS = 60          # rolling window for economic-release articles
QUOTE_HISTORY_DAYS = 400

session = requests.Session()
session.headers.update({
    "User-Agent": "MarketBriefBot/1.0 (personal news dashboard; +https://github.com)",
    "Accept": "application/rss+xml, application/xml, application/json, text/xml, */*",
})

ERRORS = []


def log(msg):
    print(msg, flush=True)


def err(msg):
    ERRORS.append(msg)
    print("WARNING:", msg, flush=True)


# --------------------------------------------------------------------------
# File helpers
# --------------------------------------------------------------------------

def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path, obj, compact=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    if compact:
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(obj, ensure_ascii=False, indent=1)
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def local_date(dt):
    return dt.astimezone(TZ).strftime("%Y-%m-%d")


# --------------------------------------------------------------------------
# Text helpers: cleaning, keyword matching, headline similarity
# --------------------------------------------------------------------------

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")


def clean(text, limit=None):
    text = html.unescape(TAG_RE.sub(" ", text or ""))
    text = WS_RE.sub(" ", text).strip()
    if limit and len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "…"
    return text


_kw_cache = {}


def has_kw(text, kw):
    """Whole-word / whole-phrase match that also works for things like 's&p'."""
    pat = _kw_cache.get(kw)
    if pat is None:
        pat = re.compile(r"(?<![a-z0-9])" + re.escape(kw.lower()) + r"(?![a-z0-9])")
        _kw_cache[kw] = pat
    return pat.search(text) is not None


STOPWORDS = set("""
a an the and or but if of to in on at by for with from as is are was were be been being it its this that these those
after before over under into amid about against between than then so not no new says say said will would could may might
can just more most up down out off how why what who whom which when where there here his her their they them he she we
you your our us i me my do does did has have had also amid via report reports week today year years day news live update
updates latest first us u.s
""".split())

WORD_RE = re.compile(r"[a-z0-9&$%.']+")


def title_tokens(title):
    words = []
    for w in WORD_RE.findall(title.lower()):
        w = w.strip(".'")
        if len(w) < 3 or w in STOPWORDS:
            continue
        if w.endswith("s") and len(w) > 4 and not w.endswith("ss"):
            w = w[:-1]          # crude plural folding: tariffs -> tariff
        words.append(w)
    return set(words)


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


# --------------------------------------------------------------------------
# Article tagging + scoring
# --------------------------------------------------------------------------

def tag_and_score(article):
    text = (article["title"] + " " + article.get("summary", "")).lower()
    title = article["title"].lower()

    topics = [t for t, kws in CONFIG["topics"].items() if any(has_kw(text, k) for k in kws)]
    releases = [r["name"] for r in CONFIG["releases"] if any(has_kw(text, k) for k in r["keywords"])]

    weights = CONFIG.get("topic_weights", {})
    score = sum(weights.get(t, 2) for t in topics)
    for kw, pts in CONFIG.get("penalty_keywords", {}).items():
        if has_kw(text, kw):
            score -= pts                    # topics you've said you don't care about
    for kw, pts in CONFIG["boost_keywords"].items():
        if has_kw(title, kw):
            score += pts                    # keyword in the headline counts fully
        elif has_kw(text, kw):
            score += pts / 2                # only in the summary counts half
    if article["source"] == "WSJ":
        score += CONFIG["wsj_section_bonus"].get(article.get("section", ""), 0)
    if releases:
        score += 1

    article["topics"] = topics
    article["releases"] = releases
    article["score"] = round(score, 1)
    return article


TRACKING_PARAMS = ("utm_", "mod", "at_", "ref", "cmpid", "src", "taid", "__source")


def normalize_link(link):
    """Drop tracking tags (?mod=rss_markets_main, utm_source=..., #anchors) so the
    same article listed in two feeds gets the same id."""
    parts = urlsplit((link or "").strip())
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith(TRACKING_PARAMS)]
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/") or "/",
                       urlencode(query), ""))


def article_id(link):
    return hashlib.sha1(normalize_link(link).encode("utf-8")).hexdigest()[:16]


def make_article(source, section, title, link, summary, published):
    link = (link or "").strip()
    title = clean(title, 300)
    if not link or not title:
        return None
    return {
        "id": article_id(link),
        "source": source,
        "section": section,
        "title": title,
        "summary": clean(summary, 320),
        "link": link,
        "published": iso(published),
    }


def entry_time(entry):
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        t = entry.get(key)
        if t:
            try:
                return datetime(*t[:6], tzinfo=timezone.utc)
            except (TypeError, ValueError):
                pass
    return now_utc()


def fetch_feed(source, section, url):
    try:
        r = session.get(url, timeout=20)
        r.raise_for_status()
    except requests.RequestException as e:
        err(f"Feed failed: {source} {section} ({e.__class__.__name__}: {str(e)[:120]})")
        return []
    parsed = feedparser.parse(r.content)
    items = []
    for e in parsed.entries:
        pub = min(entry_time(e), now_utc())          # some feeds post future times
        a = make_article(source, section, e.get("title", ""), e.get("link", ""),
                         e.get("summary", "") or e.get("description", ""), pub)
        if a:
            items.append(a)
    log(f"  {source} / {section}: {len(items)} items")
    return items


def fetch_finnhub_news():
    if not FINNHUB_KEY or not CONFIG.get("use_finnhub_news"):
        return []
    try:
        r = session.get("https://finnhub.io/api/v1/news",
                        params={"category": "general", "token": FINNHUB_KEY}, timeout=20)
        r.raise_for_status()
        rows = r.json()
    except (requests.RequestException, ValueError) as e:
        err(f"Finnhub news failed ({e.__class__.__name__})")
        return []
    items = []
    for row in rows if isinstance(rows, list) else []:
        try:
            pub = datetime.fromtimestamp(int(row.get("datetime", 0)), tz=timezone.utc)
        except (TypeError, ValueError, OSError):
            continue
        src = clean(row.get("source", "")) or "Finnhub"
        a = make_article(src, "Market News", row.get("headline", ""), row.get("url", ""),
                         row.get("summary", ""), pub)
        if a:
            items.append(a)
    log(f"  Finnhub market news: {len(items)} items")
    return items


# --------------------------------------------------------------------------
# Breaking-news detection
# --------------------------------------------------------------------------

STORY_MATCH = 0.20   # same-story threshold used when picking the WSJ top 3

BREAKING_DEFAULTS = {
    "window_hours": 12,          # how far back to look for stories covered by several outlets
    "min_sources": 2,            # outlets needed for multi-source "breaking"
    "match_threshold": 0.20,     # 0-1: how alike two articles must be to count as the same story
    "single_source_hours": 3,    # a single very relevant article this fresh also counts...
    "single_source_min_score": 8,  # ...if it scores at least this (before the WSJ section bonus)
    "always_breaking_words": ["breaking", "just in"],
}


def _story_vectors(articles):
    """TF-IDF vectors over headline (weighted x2) + start of summary. Words that
    appear in many articles (e.g. 'market') count for less than rare ones
    (e.g. 'opec', 'nvidia'), so differently worded headlines about the same
    event still match."""
    toks = {}
    df = Counter()
    for a in articles:
        t = Counter()
        for w in title_tokens(a["title"]):
            t[w] += 2
        for w in title_tokens(a.get("summary", "")[:240]):
            t[w] += 1
        toks[a["id"]] = t
        df.update(t.keys())
    n = len(articles)
    idf = {w: math.log((n + 1) / (c + 1)) + 1 for w, c in df.items()}
    vecs = {}
    for aid, t in toks.items():
        v = {w: c * idf[w] for w, c in t.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs[aid] = {w: x / norm for w, x in v.items()}
    return vecs


def _cosine(a, b):
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(w, 0.0) for w, x in a.items())


def mark_breaking(articles):
    """Flag 'breaking' stories. Two ways in:
      1. the same story covered by several different outlets within the window, or
      2. a single, very relevant article published in the last few hours.
    Only stories on a topic we track count. Flags are sticky so history keeps them."""
    cfg = {**BREAKING_DEFAULTS, **{k: v for k, v in CONFIG.get("breaking", {}).items() if k != "similarity"}}
    now = now_utc()
    cutoff = now - timedelta(hours=cfg["window_hours"])
    recent = [a for a in articles if parse_iso(a["published"]) >= cutoff]
    if not recent:
        return
    vecs = _story_vectors(recent)

    parent = {a["id"]: a["id"] for a in recent}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(recent):
        va = vecs[a["id"]]
        for b in recent[i + 1:]:
            if a["source"] == b["source"] and a["section"] == b["section"]:
                continue
            vb = vecs[b["id"]]
            if len(va.keys() & vb.keys()) >= 2 and _cosine(va, vb) >= cfg["match_threshold"]:
                parent[find(a["id"])] = find(b["id"])

    clusters = {}
    for a in recent:
        clusters.setdefault(find(a["id"]), []).append(a)

    fresh = iso(now - timedelta(hours=cfg["single_source_hours"]))
    bonus = CONFIG.get("wsj_section_bonus", {})

    def base_score(m):
        return m["score"] - (bonus.get(m.get("section", ""), 0) if m["source"] == "WSJ" else 0)

    for members in clusters.values():
        sources = sorted({m["source"] for m in members})
        relevant = any(m["topics"] for m in members)
        if not relevant:
            continue
        forced = any(any(w in m["title"].lower() for w in cfg["always_breaking_words"]) for m in members)
        multi = len(sources) >= cfg["min_sources"]
        single = any(m["published"] >= fresh and base_score(m) >= cfg["single_source_min_score"] for m in members)
        if multi or forced or single:
            members.sort(key=lambda m: m["published"])
            # WSJ has its own panel, so lead with the first other outlet to report it
            # (WSJ only leads when nobody else has the story).
            others = [m for m in members if m["source"] != "WSJ"]
            lead = others[0] if others else members[0]
            for m in members:
                m["breaking"] = True
                m["cluster"] = lead["id"]
                m["covered_by"] = sources


# --------------------------------------------------------------------------
# News pipeline
# --------------------------------------------------------------------------

def collect_news():
    log("News:")
    fetched = []
    for f in CONFIG["wsj_feeds"]:
        fetched += fetch_feed("WSJ", f["name"], f["url"])
    for f in CONFIG["news_feeds"]:
        fetched += fetch_feed(f["source"], f["name"], f["url"])
    fetched += fetch_finnhub_news()

    # Load the last few days so we can de-duplicate and keep history intact.
    today = now_utc().astimezone(TZ).date()
    days = [(today - timedelta(days=i)).isoformat() for i in range(KEEP_DAYS_LOOKBACK + 1)]
    by_day = {d: read_json(DATA / "articles" / f"{d}.json", {"date": d, "articles": []}) for d in days}
    known = {}
    for d, doc in by_day.items():
        kept = []
        for a in doc["articles"]:
            a["id"] = article_id(a["link"])          # re-key older saves with the cleaned-up link
            if a["id"] in known:
                continue                             # duplicate saved under an old id: drop it
            known[a["id"]] = a
            kept.append(a)
        doc["articles"] = kept

    oldest = now_utc() - timedelta(days=KEEP_DAYS_LOOKBACK)
    added = 0
    for a in fetched:
        if parse_iso(a["published"]) < oldest:
            continue
        if a["id"] in known:
            k = known[a["id"]]
            # The same WSJ story can appear in two section feeds; keep the higher-value section.
            if a["source"] == "WSJ" and CONFIG["wsj_section_bonus"].get(a["section"], 0) > \
                    CONFIG["wsj_section_bonus"].get(k.get("section"), 0):
                k["section"] = a["section"]
            continue
        a["first_seen"] = iso(now_utc())
        a["breaking"] = False
        known[a["id"]] = a
        d = local_date(parse_iso(a["published"]))
        by_day.setdefault(d, {"date": d, "articles": []})["articles"].append(a)
        added += 1

    all_recent = list(known.values())
    for a in all_recent:
        tag_and_score(a)
    mark_breaking(all_recent)

    for d, doc in by_day.items():
        if not doc["articles"]:
            continue
        doc["articles"].sort(key=lambda a: a["published"], reverse=True)
        doc["updated"] = iso(now_utc())
        write_json(DATA / "articles" / f"{d}.json", doc, compact=True)

    log(f"  -> {added} new articles")
    rebuild_article_index()
    update_econ_articles(all_recent)
    return all_recent


def rebuild_article_index():
    days = []
    for p in sorted((DATA / "articles").glob("????-??-??.json"), reverse=True):
        doc = read_json(p, {"articles": []})
        arts = doc.get("articles", [])
        days.append({
            "date": p.stem,
            "total": len(arts),
            "wsj": sum(1 for a in arts if a["source"] == "WSJ"),
            "breaking": len({a.get("cluster") for a in arts if a.get("breaking")}),
        })
    write_json(DATA / "articles" / "index.json", {"days": days})


def update_econ_articles(recent):
    path = DATA / "econ_articles.json"
    doc = read_json(path, {"articles": []})
    keep = {a["id"]: a for a in doc["articles"]}
    for a in recent:
        if a.get("releases") and "economy" in a.get("topics", []):
            keep[a["id"]] = {k: a.get(k) for k in ("id", "source", "section", "title", "summary",
                                                    "link", "published", "releases", "score",
                                                    "cluster", "covered_by")}
    cutoff = iso(now_utc() - timedelta(days=ECON_ARTICLE_DAYS))
    arts = sorted((a for a in keep.values() if a["published"] >= cutoff),
                  key=lambda a: a["published"])
    # Group near-identical headlines from different outlets into one "story",
    # even when they're too old to count as breaking.
    sim = 0.34   # Jaccard overlap of headline words
    for i, a in enumerate(arts):
        a["cluster"] = a.get("cluster") or a["id"]
        ta, ts = title_tokens(a["title"]), parse_iso(a["published"])
        for b in arts[max(0, i - 60):i]:
            if ts - parse_iso(b["published"]) <= timedelta(hours=36) and \
                    jaccard(ta, title_tokens(b["title"])) >= sim:
                a["cluster"] = b["cluster"]
                break
    arts.reverse()
    write_json(path, {"updated": iso(now_utc()), "articles": arts}, compact=True)


# --------------------------------------------------------------------------
# Market quotes (Finnhub)
# --------------------------------------------------------------------------

def config_watchlists():
    """Permanent watchlists from config.json, as {list name: {ticker: company name}}.
    A list can also be a plain list of tickers: ["AAPL", "MSFT"]."""
    out = {}
    for name, tickers in (CONFIG.get("watchlists") or {}).items():
        if isinstance(tickers, dict):
            out[name] = {s.strip().upper(): n for s, n in tickers.items() if s.strip()}
        else:
            out[name] = {s.strip().upper(): "" for s in tickers if str(s).strip()}
    return out


def all_tickers():
    out = {}
    for group, tickers in CONFIG["ticker_groups"].items():
        for sym, name in tickers.items():
            out[sym] = {"name": name, "group": group}
    # tickers that only appear in a watchlist get tracked too
    for wl, tickers in config_watchlists().items():
        for sym, name in tickers.items():
            if sym not in out:
                out[sym] = {"name": name or sym, "group": wl}
    return out


def market_session_active():
    """True on weekdays from 9:00 to 16:45 New York time (covers open + close)."""
    n = now_utc().astimezone(TZ)
    if n.weekday() >= 5:
        return False
    minutes = n.hour * 60 + n.minute
    return 9 * 60 <= minutes <= 16 * 60 + 45


def collect_quotes(force=False):
    path = DATA / "quotes.json"
    doc = read_json(path, {"quotes": {}})
    tickers = all_tickers()
    stale = not doc.get("updated") or (now_utc() - parse_iso(doc["updated"])) > timedelta(hours=12)
    unavailable = set(doc.get("unavailable", []))
    missing = any(t not in doc.get("quotes", {}) and t not in unavailable for t in tickers)

    if not FINNHUB_KEY:
        err("FINNHUB_API_KEY not set - skipping quotes")
        return doc
    if not (force or market_session_active() or stale or missing):
        log("Quotes: market closed, keeping last prices")
        doc["market_open"] = False
        write_json(path, doc)
        return doc

    log(f"Quotes: fetching {len(tickers)} tickers")
    history = read_json(DATA / "quotes_history.json", {})
    quotes = doc.get("quotes", {})
    unavailable = []
    for sym, meta in tickers.items():
        try:
            r = session.get("https://finnhub.io/api/v1/quote",
                            params={"symbol": sym, "token": FINNHUB_KEY}, timeout=15)
            if r.status_code == 429:
                err("Finnhub rate limit hit; waiting 60s")
                time.sleep(60)
                r = session.get("https://finnhub.io/api/v1/quote",
                                params={"symbol": sym, "token": FINNHUB_KEY}, timeout=15)
            r.raise_for_status()
            q = r.json()
        except (requests.RequestException, ValueError) as e:
            err(f"Quote failed for {sym} ({e.__class__.__name__})")
            time.sleep(1.1)
            continue
        if not q or not q.get("c") or not q.get("t"):
            err(f"No quote data for {sym} (check the symbol or your plan)")
            unavailable.append(sym)
            time.sleep(1.1)
            continue
        qtime = datetime.fromtimestamp(int(q["t"]), tz=timezone.utc)
        quotes[sym] = {
            "name": meta["name"], "group": meta["group"],
            "price": q["c"], "change": q.get("d"), "pct": q.get("dp"),
            "open": q.get("o"), "high": q.get("h"), "low": q.get("l"), "prev_close": q.get("pc"),
            "time": iso(qtime),
        }
        # Build our own daily price history: the last price seen each day = that day's close.
        history.setdefault(sym, {})[local_date(qtime)] = q["c"]
        time.sleep(1.1)   # stays under Finnhub's 60 calls/minute

    # drop tickers you removed from config, trim history
    quotes = {s: v for s, v in quotes.items() if s in tickers}
    cutoff = (now_utc() - timedelta(days=QUOTE_HISTORY_DAYS)).astimezone(TZ).strftime("%Y-%m-%d")
    history = {s: {d: p for d, p in sorted(h.items()) if d >= cutoff} for s, h in history.items() if s in tickers}

    doc = {
        "updated": iso(now_utc()),
        "market_open": market_session_active(),
        "groups": {g: list(t.keys()) for g, t in CONFIG["ticker_groups"].items()
                   if g not in CONFIG.get("markets_page_hidden_groups", [])},
        "dashboard": CONFIG["dashboard_tickers"],
        "unavailable": unavailable,
        "quotes": quotes,
    }
    write_json(path, doc)
    write_json(DATA / "quotes_history.json", history, compact=True)
    return doc



# --------------------------------------------------------------------------
# Price history + returns (Tiingo end-of-day data)
# --------------------------------------------------------------------------
# Finnhub's free plan has no price history, so YTD / 1Y / 5Y returns and the
# ticker charts come from Tiingo's free end-of-day API (50 requests/hour,
# 1,000/day). The first time, each ticker's ~5 years of history is downloaded,
# a few tickers per run; after that each ticker gets one small update a day.

HISTORY = DATA / "history"
TIINGO_PER_RUN = 12          # 4 runs an hour x 12 = 48, under Tiingo's 50/hour
TIINGO_PER_RUN_FORCED = 45
DAILY_DETAIL_DAYS = 400      # keep daily closes for ~13 months, weekly closes before that


def tiingo_symbol(sym):
    return sym.replace(".", "-").lower()      # BRK.B -> brk-b


def compress_points(points):
    """Daily closes for the last ~13 months, one close per week before that (keeps files small)."""
    cutoff = (now_utc() - timedelta(days=DAILY_DETAIL_DAYS)).strftime("%Y-%m-%d")
    old, recent = [p for p in points if p[0] < cutoff], [p for p in points if p[0] >= cutoff]
    weekly = {}
    for d, v in old:
        y, w, _ = datetime.strptime(d, "%Y-%m-%d").isocalendar()
        weekly[(y, w)] = (d, v)                   # last close of each week wins
    return sorted(weekly.values()) + recent


def fetch_tiingo(sym, start):
    try:
        r = session.get(f"https://api.tiingo.com/tiingo/daily/{tiingo_symbol(sym)}/prices",
                        params={"startDate": start},
                        headers={"Authorization": f"Token {TIINGO_KEY}", "Content-Type": "application/json"},
                        timeout=30)
    except requests.RequestException as e:
        err(f"Tiingo failed for {sym} ({e.__class__.__name__})")
        return None, "error"
    if r.status_code == 429 or "rate limit" in r.text[:300].lower():
        return None, "rate_limited"
    if r.status_code == 404:
        return None, "not_found"
    if r.status_code in (401, 403):
        err("Tiingo rejected the API key - check the TIINGO_API_KEY secret")
        return None, "auth"
    try:
        r.raise_for_status()
        rows = r.json()
    except (requests.RequestException, ValueError) as e:
        err(f"Tiingo failed for {sym} ({e.__class__.__name__})")
        return None, "error"
    return (rows if isinstance(rows, list) else []), "ok"


def collect_history(force=False):
    if not TIINGO_KEY:
        err("TIINGO_API_KEY not set - skipping YTD/1Y/5Y returns and ticker charts")
        return
    state = read_json(HISTORY / "_state.json", {})
    now_et = now_utc().astimezone(TZ)
    today = now_et.strftime("%Y-%m-%d")
    after_close = now_et.hour * 60 + now_et.minute >= 18 * 60 + 30   # Tiingo posts closes by early evening

    def needs_update(sym):
        st = state.get(sym)
        if not st:
            return True                                   # never downloaded
        if st.get("missing"):
            return st.get("checked", "") < (now_et - timedelta(days=7)).strftime("%Y-%m-%d")
        if st.get("checked") == today:
            return False
        yesterday = (now_et - timedelta(days=1)).strftime("%Y-%m-%d")
        return after_close or st.get("checked", "") < yesterday

    syms = list(all_tickers().keys())
    todo = sorted((s for s in syms if needs_update(s)),
                  key=lambda s: (s in state, state.get(s, {}).get("checked", "")))
    limit = TIINGO_PER_RUN_FORCED if force else TIINGO_PER_RUN
    if not todo:
        log("History: up to date")
        return
    log(f"History: updating {min(len(todo), limit)} of {len(todo)} tickers that need it")

    five_years_ago = (now_et - timedelta(days=5 * 366 + 30)).strftime("%Y-%m-%d")
    for sym in todo[:limit]:
        path = HISTORY / f"{sym}.json"
        doc = read_json(path, {"symbol": sym, "points": []})
        pts = doc.get("points", [])
        # Fetch only new days, unless it's the first download or a weekly full refresh
        # (dividends and splits change all past adjusted prices).
        full = not pts or state.get(sym, {}).get("full", "") < (now_et - timedelta(days=7)).strftime("%Y-%m-%d")
        start = five_years_ago if full else pts[-1][0]
        rows, status = fetch_tiingo(sym, start)
        if status == "rate_limited":
            log("  Tiingo hourly limit reached; will continue next run")
            break
        if status == "auth":
            break
        if status == "not_found":
            err(f"Tiingo has no history for {sym}")
            state[sym] = {"checked": today, "missing": True}
            continue
        if rows is None:
            continue
        new = [(row["date"][:10], round(float(row.get("adjClose") or row["close"]), 4)) for row in rows
               if row.get("close") is not None]
        # any dividend/split in the new rows shifts older adjusted prices: redo a full download next run
        adjusted = any((row.get("divCash") or 0) > 0 or (row.get("splitFactor") or 1) != 1 for row in rows)
        if full:
            merged = dict(new)
        else:
            merged = dict((d, v) for d, v in pts)
            merged.update(new)
        points = compress_points(sorted(merged.items()))
        if points:
            write_json(path, {"symbol": sym, "points": [list(p) for p in points]}, compact=True)
        st = {"checked": today, "first": points[0][0] if points else None,
              "full": today if full else state.get(sym, {}).get("full", today)}
        if adjusted and not full:
            st["full"] = ""          # force a full refresh next time
        state[sym] = st
        time.sleep(0.5)
    write_json(HISTORY / "_state.json", state)


def price_on_or_before(points, target):
    """Last close on or before the target date (points are sorted [date, price])."""
    best = None
    for d, v in points:
        if d > target:
            break
        best = (d, v)
    return best


def pct_return(points, price, target, max_gap_days=10):
    if not points or not price:
        return None
    hit = price_on_or_before(points, target)
    if not hit:
        return None                                   # history doesn't go back that far (new listing)
    gap = (datetime.strptime(target, "%Y-%m-%d") - datetime.strptime(hit[0], "%Y-%m-%d")).days
    if gap > max_gap_days or not hit[1]:
        return None
    return round((price / hit[1] - 1) * 100, 2)


def apply_returns():
    """Add YTD / 1Y / 5Y % returns to every quote (returns include dividends)."""
    path = DATA / "quotes.json"
    doc = read_json(path, None)
    if not doc or not doc.get("quotes"):
        return
    now_et = now_utc().astimezone(TZ)
    ytd_base = f"{now_et.year - 1}-12-31"
    one_y = (now_et - timedelta(days=365)).strftime("%Y-%m-%d")
    five_y = (now_et - timedelta(days=round(365.25 * 5))).strftime("%Y-%m-%d")
    # permanent watchlists ride along in quotes.json so every device sees them
    doc["watchlists"] = {name: list(t.keys()) for name, t in config_watchlists().items()}
    for sym, q in doc["quotes"].items():
        pts = read_json(HISTORY / f"{sym}.json", {}).get("points", [])
        q["ytd"] = pct_return(pts, q.get("price"), ytd_base)
        q.pop("ytd_note", None)
        q["r1y"] = pct_return(pts, q.get("price"), one_y)
        q["r5y"] = pct_return(pts, q.get("price"), five_y)
        q["history_from"] = pts[0][0] if pts else None
    write_json(path, doc)

# --------------------------------------------------------------------------
# Economic data (FRED)
# --------------------------------------------------------------------------

FRED = "https://api.stlouisfed.org/fred"


def fred(endpoint, **params):
    params.update({"api_key": FRED_KEY, "file_type": "json"})
    for attempt in range(3):
        try:
            r = session.get(f"{FRED}/{endpoint}", params=params, timeout=30)
            if r.status_code == 429:
                time.sleep(20 * (attempt + 1))
                continue
            r.raise_for_status()
            time.sleep(0.6)   # well under FRED's 120 requests/minute
            return r.json()
        except (requests.RequestException, ValueError) as e:
            if attempt == 2:
                err(f"FRED {endpoint} failed ({e.__class__.__name__}) {params.get('series_id', '')}")
            time.sleep(3)
    return None


def fred_points(series_id, years):
    start = (now_utc() - timedelta(days=365 * years + 400)).strftime("%Y-%m-%d")
    data = fred("series/observations", series_id=series_id, observation_start=start)
    if not data:
        return []
    pts = []
    for o in data.get("observations", []):
        v = o.get("value")
        if v in (None, ".", ""):
            continue
        try:
            pts.append((o["date"], float(v)))
        except ValueError:
            pass
    return pts


def transform(points, kind):
    if kind == "yoy":       # monthly series -> % change vs 12 months earlier
        return [(points[i][0], round((points[i][1] / points[i - 12][1] - 1) * 100, 2))
                for i in range(12, len(points)) if points[i - 12][1]]
    if kind == "pct":       # % change vs previous observation
        return [(points[i][0], round((points[i][1] / points[i - 1][1] - 1) * 100, 2))
                for i in range(1, len(points)) if points[i - 1][1]]
    if kind == "diff":      # change vs previous observation
        return [(points[i][0], round(points[i][1] - points[i - 1][1], 1)) for i in range(1, len(points))]
    return [(d, round(v, 3)) for d, v in points]


def collect_fred(force=False):
    meta = read_json(DATA / "meta.json", {})
    last = meta.get("fred_updated")
    due = force or not last or (now_utc() - parse_iso(last)) > timedelta(hours=CONFIG["fred_refresh_hours"])
    if not FRED_KEY:
        err("FRED_API_KEY not set - skipping economic data")
        return False
    if not due:
        log("FRED: up to date")
        return False

    log("FRED: refreshing")
    years = CONFIG["history_years"]
    cutoff = (now_utc() - timedelta(days=365 * years)).strftime("%Y-%m-%d")

    indicators = []
    for s in CONFIG["fred_series"]:
        raw = fred_points(s["id"], years)
        pts = [p for p in transform(raw, s["transform"]) if p[0] >= cutoff]
        if not pts:
            err(f"No data for FRED series {s['id']}")
            continue
        write_json(DATA / "series" / f"{s['id']}.json",
                   {"id": s["id"], "name": s["name"], "unit": s["unit"], "points": pts}, compact=True)
        latest, prev = pts[-1], (pts[-2] if len(pts) > 1 else pts[-1])
        indicators.append({
            "id": s["id"], "name": s["name"], "unit": s["unit"], "group": s["group"],
            "dashboard": s.get("dashboard", False),
            "latest": latest[1], "latest_date": latest[0],
            "previous": prev[1], "previous_date": prev[0],
            "change": round(latest[1] - prev[1], 3),
        })
        log(f"  {s['id']}: {latest[1]} ({latest[0]})")

    market = []
    for s in CONFIG["fred_market_series"]:
        pts = [p for p in fred_points(s["id"], years) if p[0] >= cutoff]
        if not pts:
            err(f"No data for FRED series {s['id']}")
            continue
        write_json(DATA / "series" / f"{s['id']}.json",
                   {"id": s["id"], "name": s["name"], "unit": "", "points": pts}, compact=True)
        market.append({"id": s["id"], "name": s["name"], "latest": pts[-1][1], "latest_date": pts[-1][0]})

    write_json(DATA / "economy.json", {"updated": iso(now_utc()), "indicators": indicators, "market_series": market})
    collect_calendar()
    meta["fred_updated"] = iso(now_utc())
    write_json(DATA / "meta.json", meta)
    return True


def collect_calendar():
    today = now_utc().astimezone(TZ).date()
    start = (today - timedelta(days=45)).isoformat()
    events = []
    for rel in CONFIG["releases"]:
        if not rel.get("series"):
            continue
        info = fred("series/release", series_id=rel["series"])
        if not info or not info.get("releases"):
            continue
        rid = info["releases"][0]["id"]
        dates = fred("release/dates", release_id=rid, realtime_start=start, realtime_end="9999-12-31",
                     include_release_dates_with_no_data="true", sort_order="asc", limit=200)
        for d in (dates or {}).get("release_dates", []):
            events.append({"name": rel["name"], "release_id": rid, "date": d["date"]})
    events = sorted({(e["date"], e["name"]): e for e in events}.values(), key=lambda e: e["date"])
    t = today.isoformat()
    write_json(DATA / "calendar.json", {
        "updated": iso(now_utc()),
        "upcoming": [e for e in events if e["date"] >= t][:12],
        "recent": [e for e in events if e["date"] < t][-8:][::-1],
    })


# --------------------------------------------------------------------------
# Dashboard summary (one small file the home page loads)
# --------------------------------------------------------------------------

def distinct_stories(candidates, n):
    """Take the best n articles, skipping any that cover the same story as one already picked."""
    vecs = _story_vectors(candidates) if candidates else {}
    picked = []
    for a in candidates:
        if any(a.get("cluster") and a.get("cluster") == p.get("cluster") for p in picked):
            continue
        if any(_cosine(vecs[a["id"]], vecs[p["id"]]) >= STORY_MATCH for p in picked):
            continue
        picked.append(a)
        if len(picked) == n:
            break
    return picked


def build_latest(articles):
    now = now_utc()
    day_ago = iso(now - timedelta(hours=24))

    wsj = [a for a in articles if a["source"] == "WSJ" and a["published"] >= day_ago]
    wsj.sort(key=lambda a: (a["score"], a["published"]), reverse=True)
    wsj = distinct_stories(wsj, 8)          # top 3 lead the front page; the rest list below them

    seen, breaking, candidates = set(), [], []
    flagged = [a for a in articles if a.get("breaking") and a["published"] >= day_ago]
    if len({a["cluster"] for a in flagged}) < 4:      # quiet day (weekends): look back 48 hours
        two_days = iso(now - timedelta(hours=48))
        flagged = [a for a in articles if a.get("breaking") and a["published"] >= two_days]
    for a in sorted(flagged, key=lambda a: a["published"], reverse=True):
        if a["cluster"] in seen:
            continue
        seen.add(a["cluster"])
        lead = next((x for x in articles if x["id"] == a["cluster"]), a)
        candidates.append({**lead, "covered_by": a.get("covered_by", [lead["source"]])})
    per_source = {}
    for item in candidates:
        if per_source.get(item["source"], 0) >= 2:
            continue
        per_source[item["source"]] = per_source.get(item["source"], 0) + 1
        breaking.append(item)
        if len(breaking) >= 8:
            break
    if len(breaking) < 6:        # not enough variety: fill up with the remaining stories
        breaking += [c for c in candidates if c not in breaking][:6 - len(breaking)]
        breaking.sort(key=lambda a: a["published"], reverse=True)

    econ, seen_econ = [], set()
    for a in read_json(DATA / "econ_articles.json", {"articles": []})["articles"]:
        key = a.get("cluster") or a["id"]          # one entry per story, not per outlet
        if key in seen_econ:
            continue
        seen_econ.add(key)
        econ.append(a)
        if len(econ) >= 6:
            break
    economy = read_json(DATA / "economy.json", {"indicators": []})
    calendar = read_json(DATA / "calendar.json", {"upcoming": []})
    quotes = read_json(DATA / "quotes.json", {"quotes": {}})

    slim = lambda a: {k: a.get(k) for k in ("id", "source", "section", "title", "summary", "link",
                                             "published", "topics", "score", "covered_by", "releases")}
    write_json(DATA / "latest.json", {
        "generated": iso(now),
        "wsj_top": [slim(a) for a in wsj[:3]],
        "wsj_more": [slim(a) for a in wsj[3:8]],
        "breaking": [slim(a) for a in breaking],
        "econ_articles": econ,
        "indicators": [i for i in economy.get("indicators", []) if i.get("dashboard")],
        "upcoming": calendar.get("upcoming", [])[:3],
        "quotes": {s: quotes["quotes"][s] for s in CONFIG.get("dashboard_tickers", []) if s in quotes.get("quotes", {})},
        "sector_quotes": {s: quotes["quotes"][s] for s in CONFIG.get("dashboard_sectors", []) if s in quotes.get("quotes", {})},
        "quotes_updated": quotes.get("updated"),
        "market_open": quotes.get("market_open", False),
    })


def main():
    force = "--force" in sys.argv
    start = time.time()
    DATA.mkdir(exist_ok=True)

    # Each step is independent: if one fails (a site is down, a bad response),
    # log it and carry on so the rest of the site still updates.
    def step(name, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001
            err(f"{name} failed: {e.__class__.__name__}: {str(e)[:200]}")
            return None

    articles = step("News", collect_news) or []
    step("Quotes", collect_quotes, force=force)
    step("History", collect_history, force=force)
    step("Returns", apply_returns)
    step("FRED", collect_fred, force=force)
    step("Dashboard summary", build_latest, articles)

    meta = read_json(DATA / "meta.json", {})
    meta["last_run"] = iso(now_utc())
    meta["errors"] = ERRORS[-30:]
    meta["run_seconds"] = round(time.time() - start, 1)
    write_json(DATA / "meta.json", meta)
    log(f"Done in {meta['run_seconds']}s with {len(ERRORS)} warnings.")


if __name__ == "__main__":
    main()
