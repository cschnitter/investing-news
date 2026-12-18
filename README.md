# Market Brief

A personal markets and economics news dashboard that runs entirely on GitHub:

- **GitHub Actions** runs a Python collector every 15 minutes. It reads WSJ and other news feeds, gets stock/ETF quotes from Finnhub and economic data from FRED, and saves everything as JSON files in `data/`.
- **GitHub Pages** hosts the website (plain HTML/JS), which reads those JSON files.

Your API keys are stored as GitHub Secrets. They never appear in the code or in the website.

## Pages

| Page | What it shows |
|---|---|
| `index.html` | Dashboard: Economy, Markets, Breaking News, and the WSJ top 3 |
| `wsj.html` | WSJ archive by date, filterable by topic, section and keyword |
| `breaking.html` | Breaking stories (covered by 2+ outlets within 6 hours), with past days |
| `markets.html` | All tracked tickers, index charts, and watchlists saved in your browser |
| `economy.html` | All indicators with 10-year charts, release calendar, and coverage of each release |

## Setup (about 15 minutes)

1. **Get two free API keys**
   - FRED: create an account at https://fredaccount.stlouisfed.org and request an API key.
   - Finnhub: sign up at https://finnhub.io and copy your API key from the dashboard.

2. **Create the repository**
   - On GitHub, click **New repository** and name it, for example `market-brief`.
   - Make it **Public**. Free GitHub Pages needs a public repo, and Actions minutes are unlimited on public repos. Your keys stay private either way.
   - Upload all of these files, keeping the folders as they are, including the hidden `.github` folder and `.nojekyll`. The easiest way is GitHub Desktop or
     `git init && git add . && git commit -m "first commit" && git remote add origin <your repo URL> && git push -u origin main`.
     If you drag files into the web uploader, check afterwards that `.github/workflows/collect.yml` was uploaded.

3. **Add your keys as secrets**
   - In the repo, go to **Settings → Secrets and variables → Actions → New repository secret**.
   - Add `FRED_API_KEY` with your FRED key.
   - Add `FINNHUB_API_KEY` with your Finnhub key.

4. **Run the collector once**
   - Open the **Actions** tab (click "I understand… enable workflows" if GitHub asks).
   - Choose **Collect market data**, click **Run workflow**, tick **Force a full refresh**, and run it.
   - After about a minute, a `data/` folder appears in the repo. From now on the collector runs every 15 minutes on its own.
   - If the run fails at "Commit new data" with a permission error, go to **Settings → Actions → General → Workflow permissions**, choose **Read and write permissions**, and run it again.

5. **Turn on the website**
   - Go to **Settings → Pages → Build and deployment**. Under Source choose **Deploy from a branch**, then branch `main` and folder `/ (root)`, and click **Save**.
   - After a minute or two your site is live at `https://<your-username>.github.io/market-brief/`.

## Customizing (edit `config.json`; no code changes needed)

- **Tickers**: edit `ticker_groups` to add or remove symbols. `dashboard_tickers` sets which ones appear on the home page.
- **News sources**: add any RSS feed to `news_feeds`.
- **What counts as relevant**: edit the keyword lists in `topics` and the point values in `boost_keywords`. Raise `wsj_relevance_threshold` to make "Relevant only" stricter.
- **Breaking news sensitivity**: in `breaking`, `min_sources` is how many outlets must cover a story, `window_hours` is how close together, and `similarity` is how alike the headlines must be (0–1).
- **Economic data**: add any FRED series to `fred_series`. You can find series IDs on fred.stlouisfed.org; the ID is in the URL.

Changes take effect on the next collector run.

## Good to know

- **History starts when you turn the collector on.** RSS feeds only show recent headlines, so the WSJ and breaking-news archives grow day by day. FRED charts have 10 years of data from day one.
- **Ticker charts** on the Markets page are built from the closing prices the collector saves each day. Finnhub's free plan doesn't include price history, so these charts fill in over time. The S&P 500, Nasdaq, Dow and VIX charts come from FRED and are complete right away.
- **Quotes** are only fetched on weekdays from 9:00 am to 4:45 pm ET, and may be delayed. Finnhub's free plan is for personal use; check its terms if the site becomes more than a personal or portfolio project.
- **Schedules can be delayed** when GitHub is busy. GitHub also pauses scheduled workflows in public repos with no activity for 60 days; the collector's data commits should count as activity, but if updates ever stop, re-enable the workflow on the Actions tab.
- **Problems?** `data/meta.json` lists warnings from the last run, such as a feed that failed or a ticker Finnhub didn't return.
- **WSJ articles** are shown as headline + summary + link only. Readers open the article on wsj.com.

## Preview locally

```bash
pip install -r collector/requirements.txt
FINNHUB_API_KEY=xxx FRED_API_KEY=yyy python collector/collect.py --force
python -m http.server 8000      # then open http://localhost:8000
```

(Opening `index.html` by double-clicking won't load the data; browsers block that for local files. Use the command above.)
