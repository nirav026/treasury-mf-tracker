# Treasury MF Tracker (V1 to V3)

A daily dashboard for a corporate treasury's mutual fund book. A GitHub Actions job collects
data, works out the V1 analytics and publishes an **encrypted** page to GitHub Pages. You open it
on any device with your email and password; the page decrypts the data in your browser.

## Dashboard

The first page: portfolio value, gain for one chosen period (1D, 1W, 1M, FYTD, ALL), fund performance and
market indicators. Definitions, sources and limits: [docs/dashboard-calculations.md](docs/dashboard-calculations.md).

## Funds

One fund at a time, chosen from the list at the top: one chart of our fund against its benchmark
(and the three best similar funds, when switched on), with an assessment badge (Keep, Watch or Review). Each fund has its own address, `#funds/<scheme code>`.
Definitions, sources and limits: [docs/funds-calculations.md](docs/funds-calculations.md).

## Worked out in the background

The site has only the two pages above. The earlier Analysis, Peers, Market, Risk and News & events pages were
removed. What they showed (listed below) is still worked out on each run, because the badge and the Dashboard's
notes use parts of it, but it is not published. The "Where" columns say which page used to show each item.

## V1 analytics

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

## V2 analytics

| ID | Analytic | Where |
|---|---|---|
| B2 | Each move split into usual carry, category-wide (market) surprise and fund-specific part, in rupees, labelled Normal / Market-driven / Fund-specific, with the rate moves, events and headlines from the period. Market-pulse heatmap across categories | Funds › Why it moved; Overview |
| A2b | Quartile in category, week by week for 26 weeks (1M, 3M, 1Y returns) | Funds |
| C2b | Peer scorecard 0–100: 1Y and 3M return, consistency, worst month, max drawdown, Sharpe (percentiles within category) | Funds; Peers › Scorecard |
| B3 | Style drift: factsheet duration vs benchmark over time; NAV volatility vs category | Funds |
| A3 | Earning power: net yield after expenses and tax vs TREPS, T-bills, repo, your FD rate and hurdle | Overview |
| C4 | Rising risk in rupees: loss if yields rise 50 bps, and bad-month shortfall, month by month | Risk |

## V3 analytics

| ID | Analytic | Where |
|---|---|---|
| D1 | Switch test: after-tax wealth at a chosen horizon (1–36 months) from moving a holding to each of the 5 higher-scoring peers vs staying, lot by lot, after exit load and tax (including the 12-month clock for arbitrage funds). Conservative / 1-year / 6-month return assumptions; break-even; how often the peer actually beat your fund | Funds › Switch test |
| C5 | Health check: one red / amber / green status per fund from nine checks (NAV behaviour, peers, quartile trend, scorecard, drift, earning power, AUM, switch test, data freshness) | Overview matrix; Funds |
| C3 | Arbitrage fund size: quarterly average AUM from AMFI (whole scheme), change on quarter and year, size rank; alert when AUM falls 15% or more in a quarter | Funds (arbitrage funds) |

A switch is flagged only if the conservative case gains at least `switch_min_gain_inr` (default Rs 25,000)
and `switch_min_gain_bps` of the holding (default 10 bps) over 12 months, and the peer beat your fund in
at least 60% of 1-month windows over the past year.

V2 alerts: style drift, bottom-quartile scorecard, net yield below TREPS, bad-month shortfall up 25% in 3 months.

## Data sources

| Data | Source | Notes |
|---|---|---|
| NAVs, categories, peers | AMFI daily NAV file and NAV history | Free, official |
| 10-year G-sec yield | CNBC public quote feed | Unofficial; FBIL's free data runs about a week late |
| 52-week T-bill and 2, 3, 5 and 10-year G-sec yields (Dashboard) | TradingEconomics India bond page | Web page, no licensed feed; day and month changes as published there |
| USD/INR, Brent crude | Yahoo Finance chart feed | Unofficial; same source as the USD/INR tracker |
| T-bill rates | FBIL | Official; free site shows them a few days late |
| TREPS, call money | RBI daily *Money Market Operations* release | Official |
| Repo rate | RBI home page | Official |
| Nifty futures premium | NSE F&O bhavcopy | Official |
| Headlines | Google News RSS | Headline and link only |
| Events | `events.json` in this repo | Maintained by hand |
| Arbitrage fund AUM | AMFI scheme-wise average AUM | Official; quarterly |
| Official benchmarks (Funds page) | AMFI fund performance page; NSE daily index file | Free to read; values are licensed, so never committed |
| Benchmark stand-ins (Funds page) | AMFI NAVs of index funds and ETFs | Used only if the official values are missing |

Pages other than Funds compare each fund with its **category median**.

## Privacy

- Holdings are **never** in the repo. They are read from the `HOLDINGS_JSON` secret.
- Everything about the portfolio is encrypted (AES-256-GCM, with a new key each build that only
  the accounts in `site/accounts.json` can unlock) before publishing. The public site holds only `data.enc`.
- `data/` (committed) holds public market data and the NAVs of every scheme in the tracked
  categories, which shows which categories are tracked but not what you hold or how much.

- Email and password sign-in, one account per person: see [docs/sign-in.md](docs/sign-in.md).

## Setting your real holdings

1. Copy `holdings.example.json` to `holdings.json` (git-ignored) and edit it:
   - `scheme_code`: AMFI scheme code (from the AMFI NAV file, mfapi.in or your CAS).
   - `units`, `cost_inr`: from your registrar statement.
   - `mod_duration_yrs`, `ytm_pct`, `expense_ratio_pct`, `avg_maturity_yrs`, `factsheet_date`: from the latest
     monthly factsheet. Update them every month.
   - `benchmark`: the official benchmark, spelled as in `tracker/indices.py`.
   - `benchmark_duration_yrs` (optional): the benchmark's duration, for style drift.
   - `history` (optional): earlier monthly factsheet figures,
     e.g. `[{"date": "2026-10-31", "mod_duration_yrs": 2.05}]`. Add last month's figures here each
     time you update the current ones; style drift and the rising-risk chart use them.
   - `transactions` (recommended): every purchase and redemption, by date and amount:
     `[{"date": "2026-04-10", "type": "buy", "amount_inr": 50000}, {"date": "2026-09-01", "type": "sell", "amount_inr": 20000}]`.
     Units are worked out from the NAV that applies to that date. For a full redemption use `"units": "all"` and no amount.
     Add `"units"` from the statement if you want an exact match; it is then used instead.
     Keep a fund in the file after selling it, so its past gains still count.
   - `decisions` (optional, top level): `[{"title": "Approve redemption", "amount_inr": 100000, "due": "2027-01-15", "status": "pending"}]`.
     Pending ones show on the Dashboard; set `status` to `done` to clear. Add `scheme_code` to show it on that
     fund's page, and `"type": "exit"` to mark the fund "Exit proposed".
   - `purchase_date`, or `lots` (`[{"date", "units", "cost_inr"}]`) if you bought in several tranches:
     used by the switch test for exit load and tax.
   - `exit_load` (optional): e.g. `{"days": 30, "pct": 0.25}`. Without it the switch test assumes SEBI's graded
     load for liquid funds, 0.25% within 30 days for arbitrage funds, and nil otherwise.
   - `settings`: tax rates (`debt_tax_pct`, `arbitrage_stcg_pct`, `arbitrage_ltcg_pct`, all including
     surcharge and cess), switch thresholds, alert limits, and optionally `fd_rate_pct` and `hurdle_rate_pct`
     for the earning-power comparison.
2. Save it as the secret and rebuild:

   ```
   gh secret set HOLDINGS_JSON < holdings.json
   # an optional "note" in the file is shown at the top of both pages, e.g. that dates are tentative
   gh workflow run build.yml
   ```

## Schedule

Runs every 4 hours: 03:45, 07:45, 11:45 (after RBI's TREPS release), 15:45, 19:45 and 23:45 IST (after AMFI's NAVs). The Worker in `helper/` starts the runs on time; GitHub's own schedule, often hours late, is the backup.
The reload icon next to "Last updated" fetches the latest published data. It does not start a collection run: that would need a GitHub token in the page.
Run it by hand from the Actions tab (**Build tracker → Run workflow**).

## Local run

```
pip install -r requirements.txt
python tracker/build.py --plain --sample   # preview portfolio; writes site/data.json (unencrypted, git-ignored)
python -m unittest discover tests          # calculation tests
python -m http.server 8765 --directory site
```

`--sample` uses `holdings.preview.json` if there is one, otherwise `holdings.example.json`. Keep planned funds in
the preview file, never in the example: it is git-ignored, so their names and amounts stay out of this public repo.
Its `preview_note` is the text of the banner at the top of both pages.
A fund with an empty `transactions` list is not shown until its first purchase is added.
