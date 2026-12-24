# Funds page: calculations and data

Code: `tracker/funds.py` (figures), `site/funds.js` (page). Tests: `tests/test_funds.py`. All gains are **before tax**.
Units, periods and the portfolio figures are the Dashboard's: see [dashboard-calculations.md](dashboard-calculations.md).

## Two kinds of return

| | What it measures | Where |
|---|---|---|
| Our investment | Rupees gained on our money, on our dates. Same figures as the Dashboard. | Headline gain and return |
| The fund | Change in NAV, whether or not we held it | Return chart, benchmark comparison, risk |

The two returns can differ slightly, because the first counts when money was added or taken out.

## Performance chart

Our fund and its benchmark, plus the three best similar funds when Peer Comparison is on.

| Choice | How |
|---|---|
| Start | First day of the period, or the day our first purchase was priced if later. Every line starts on the same day. |
| Return (%) | NAV that day ÷ NAV on the start day − 1, for every line |
| Missing prices | Left as "no price" for that day. Nothing is estimated for the line. |

## Benchmark

Each fund is compared with its official benchmark, named in `benchmark` in the holdings. An index has no costs; the fund's return is after its costs.

| Index | Source |
|---|---|
| CRISIL and NIFTY A-I indices: ultra short, money market, liquid | AMFI's fund performance page. Its unrounded returns over 7 and 15 days and 1, 3, 6 and 12 months fix the daily value. If several figures are given for one index, the most common is used. A day on which fewer than two returns agree (within 0.002%) is left out. |
| NIFTY 50 Arbitrage, NIFTY 1D Rate | NSE's daily index file, closing value |

AMFI usually publishes a day after the NAVs. Until then the benchmark line stops a day early, and the fund and benchmark are compared up to that day. The benchmark for the latest day alone can be missing.

If the official benchmark has no value in the past 7 days, or none is named, a listed index fund or ETF stands in. Its return is after its own costs.

| Category | Stand-in | Match |
|---|---|---|
| Overnight | Zerodha CASE Nifty 1D Rate Liquid ETF | Close |
| Ultra short, money market | Aditya Birla Sun Life 3 to 6 Months Debt Index Fund | Close |
| Low duration | Aditya Birla Sun Life 9-12 Months Debt Index Fund | Close |
| Liquid | Aditya Birla Sun Life 3 to 6 Months Debt Index Fund | Loose: holds slightly longer paper |
| Short duration | Edelweiss 50:50 Gilt Plus SDL Short Duration Index Fund | Loose: government bonds only |
| Banking & PSU | BHARAT Bond ETF, April 2030 | Loose: fixed 2030 maturity |
| Arbitrage and all others | None. Shown as "Benchmark unavailable"; the category's median fund is drawn instead. | - |

Official benchmarks and close matches count in the assessment. Loose matches do not.

- **Against benchmark** (headline): our fund's NAV return minus the benchmark's, as in the Return chart. 1 bps = 0.01%.
- If the benchmark has no price on the start day (a holiday for some funds only), its starting price is worked out between the two nearest days.

## Prices between published dates

Between two published NAVs no more than 6 days apart (weekends, holidays), growth is spread evenly over the days. A NAV is never extended past the last one published.

## Similar funds

| Item | Rule |
|---|---|
| Group | Same AMFI category, same plan type (direct with direct, regular with regular), growth option, one entry per scheme. Our fund and special plans are left out. |
| Top three | Highest NAV return between the first and last day of the chart. Chosen again for each fund and period, then fixed for the whole chart. |
| Left out | Funds without a price on the first or last day, or on fewer than 80% of the days between |
| Used only in the assessment | Rank for each of the last 24 full months. Counts funds that existed then, including ones since closed. Blank with fewer than 5 other funds. |

The best funds of a past period are often not the best in the next one.

## Risk

Not shown as a section of its own. Used only in the assessment, over the dates that the fund, its benchmark and similar funds share. Up to three years of NAVs; needs at least six months.

| Figure | Definition |
|---|---|
| Deepest fall | Largest drop from an earlier high |
| Worst month | Lowest return over 30 days |
| Weeks that lost money | Share of all 7-day windows below zero |
| Volatility | Spread of daily returns, as a yearly figure |
| 90-day periods ahead of the benchmark | Share of all 90-day windows in the history. Needs at least 60 windows. They overlap, so they are not independent results. |

## Assessment

Only the badge at the top of the page is shown. The section with its reasons is hidden for now (`ASSESSMENT` in `site/funds.js`).

| Check | Watch | Concern |
|---|---|---|
| Peer ranking (last 12 full months, at least 6 needed) | Bottom quarter in a third of months or more | In half or more |
| Benchmark (official or close match) | Beat it in under 25% of 90-day windows | - |
| Downside | Deepest fall over 0.25 points worse than the middle fund and over 1.5 times as deep; or a cash-like fund losing money in over 2% of weeks and over twice the middle fund's share | - |
| Fund character | Duration or volatility has changed | - |
| Fund size (arbitrage) | Down 15% or more in a quarter | - |
| Recent alerts | Any Dashboard note on the fund | A red alert |

| Result | Rule |
|---|---|
| Keep | Nothing needs attention |
| Watch | One concern, or any watch item |
| Review | A red alert, two concerns, or one concern with two watch items |
| Exit proposed | Only when a person records it. The rules never propose it. |
| Not assessed | NAV out of date, or too little history |

To record a decision, add it to `decisions` in the holdings secret. The page never starts a transaction.

```json
{"scheme_code": 128629, "type": "exit", "title": "Move to a shorter fund", "status": "pending", "by": "Finance", "date": "2026-12-20"}
```

## Fund facts

Not shown on the page. Used only in the assessment.

| Fact | Source |
|---|---|
| YTM, duration, average maturity, expense ratio | The fund's monthly factsheet, typed into the holdings secret. Otherwise "Awaiting latest factsheet". |
| Fund size (arbitrage only) | AMFI, quarterly average for the whole scheme |
| Futures premium (arbitrage only) | NSE. Latest reading at least 10 days before the contract expires, since the yearly rate is unreliable after that. |
| Exit load | From the holdings secret, else a typical value for the category (labelled) |
| Redemption time | Typical for the category, not read from the scheme document |

## Stored data

| File in `data/` | Contents |
|---|---|
| `nav_archive.csv`, `schemes_archive.csv` | Older NAVs for every fund in the tracked categories |
| `benchmarks.csv` | NAVs of all the stand-ins above |
| `index_levels.csv` | Official index values. Licensed data, so git-ignored: kept in the GitHub Actions cache and downloaded again (about 5 minutes) if lost |

Whole categories and all stand-ins are stored, so the files show which categories are tracked but not which funds are held. Holdings and everything worked out from them are published only inside the encrypted file.

## Limits

- Stand-ins, when used, are not the funds' official benchmarks.
- The first build with a fund in a new category downloads three years of prices and takes longer.
- The page lists funds held now. Fully redeemed funds are not selectable.
- Fit with the company's investment objective and cash needs is not checked.
