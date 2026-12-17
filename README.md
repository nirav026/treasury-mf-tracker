# Treasury MF Tracker (V1 + V2)

A daily dashboard for a corporate treasury's mutual fund book. A GitHub Actions job collects
data, works out the V1 analytics and publishes an **encrypted** page to GitHub Pages. You open it
on any device with a passphrase; the page decrypts the data in your browser.

## What V1 shows

| ID | Analytic |
|---|---|
| A1 | Rupee move per fund and for the book: latest day, week, month, financial year to date |
| A2 | Gap to the category median in bps and rupees; weeks in a row below median |
| C1 | Alerts: any NAV fall in liquid / overnight / money market funds, unusual days, persistent lag, stale data |
| C2a | Rank among every scheme in the same SEBI category and plan, with change over the week |
| B1 | Return split into carry, duration effect of rate moves, and unexplained |
| B2a | Market drivers beside each fund's move: 10-year G-sec, T-bills, TREPS, repo, futures premium, events, headlines |
| D2 | Rupee impact of yields moving ±25 / 50 / 100 bps |
| D3 | Arbitrage vs liquid funds, before and after tax |
| D4 | Plain-language daily brief |

## What V2 adds

| ID | Analytic | Where |
|---|---|---|
| B2 | Each move split into usual carry, category-wide (market) surprise and fund-specific part, in rupees, labelled Normal / Market-driven / Fund-specific, with the rate moves, events and headlines from the period. Market-pulse heatmap across categories | Funds › Why it moved; Overview |
| A2b | Quartile in category, week by week for 26 weeks (1M, 3M, 1Y returns) | Funds |
| C2b | Peer scorecard 0–100: 1Y and 3M return, consistency, worst month, max drawdown, Sharpe (percentiles within category) | Funds; Peers › Scorecard |
| B3 | Style drift: factsheet duration vs benchmark over time; NAV volatility vs category | Funds |
| A3 | Earning power: net yield after expenses and tax vs TREPS, T-bills, repo, your FD rate and hurdle | Overview |
| C4 | Rising risk in rupees: loss if yields rise 50 bps, and bad-month shortfall, month by month | Risk |

V2 alerts: style drift, bottom-quartile scorecard, net yield below TREPS, bad-month shortfall up 25% in 3 months.

## Data sources

| Data | Source | Notes |
|---|---|---|
| NAVs, categories, peers | AMFI daily NAV file and NAV history | Free, official |
| 10-year G-sec yield | CNBC public quote feed | Unofficial; FBIL's free data runs about a week late |
| T-bill rates | FBIL | Official; free site shows them a few days late |
| TREPS, call money | RBI daily *Money Market Operations* release | Official |
| Repo rate | RBI home page | Official |
| Nifty futures premium | NSE F&O bhavcopy | Official |
| Headlines | Google News RSS | Headline and link only |
| Events | `events.json` in this repo | Maintained by hand |

Benchmark index (TRI) data isn't free daily, so V1 compares each fund with its **category median**.

## Privacy

- Holdings are **never** in the repo. They are read from the `HOLDINGS_JSON` secret.
- Everything about the portfolio is encrypted (AES-256-GCM, key from the passphrase with
  PBKDF2-SHA256, 310,000 rounds) before publishing. The public site holds only `data.enc`.
- `data/` (committed) holds public market data and the NAVs of every scheme in the tracked
  categories, which shows which categories are tracked but not what you hold or how much.

## Setting your real holdings

1. Copy `holdings.example.json` to `holdings.json` (git-ignored) and edit it:
   - `scheme_code`: AMFI scheme code (from the AMFI NAV file, mfapi.in or your CAS).
   - `units`, `cost_inr`: from your registrar statement.
   - `mod_duration_yrs`, `ytm_pct`, `expense_ratio_pct`, `factsheet_date`: from the latest
     monthly factsheet. Update them every month.
   - `benchmark_duration_yrs` (optional): the benchmark's duration, for style drift.
   - `history` (optional): earlier monthly factsheet figures,
     e.g. `[{"date": "2026-10-31", "mod_duration_yrs": 2.05}]`. Add last month's figures here each
     time you update the current ones; style drift and the rising-risk chart use them.
   - `settings`: tax rates, alert limits, and optionally `fd_rate_pct` and `hurdle_rate_pct`
     for the earning-power comparison.
2. Save it as the secret and rebuild:

   ```
   gh secret set HOLDINGS_JSON < holdings.json
   gh workflow run build.yml
   ```

## Schedule

Runs daily at 00:15 IST (after AMFI's NAVs) and 10:30 IST (after RBI's TREPS release).
Run it by hand from the Actions tab (**Build tracker → Run workflow**).

## Local run

```
pip install -r requirements.txt
python tracker/build.py --plain      # writes site/data.json (unencrypted, git-ignored)
python -m http.server 8765 --directory site
```
