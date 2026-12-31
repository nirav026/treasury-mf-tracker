# Dashboard: calculations and data

Code: `tracker/dashboard.py`. Tests: `tests/test_dashboard.py`. All gains are **before tax**.

## Units

Needed per investment: fund, date, amount. Units = amount x (1 - 0.005% stamp duty) / applicable NAV.
From then on, the fund's value each day is units x that day's NAV, which gives the gain or loss for any period.

| Fund type | NAV used (order placed before the cut-off time) |
|---|---|
| Liquid, overnight | Purchase: previous day's NAV. Redemption: NAV of the day before the next business day. |
| All others | That day's closing NAV; the next published NAV if the date is a holiday. |

Units entered from a statement replace the calculated ones. A transaction whose NAV is not out yet waits, and is listed under "Last updated".

## Portfolio and fund figures

| Figure | Definition |
|---|---|
| Valuation date | Latest date on which every fund held has a NAV. Liquid funds also publish on weekends; those days are skipped so all funds are compared over the same dates. |
| Value | Units held x NAV on the valuation date |
| Capital invested | Cost of units still held, first in first out (FIFO). Hover shows total ever invested and withdrawn. |
| Gain or loss | End value - start value - purchases + redemptions. Covers realised and unrealised gains. Money added or withdrawn never counts as a gain. |
| Return % | Gain / average capital at work on the days money was invested (Modified Dietz). Not annualised. For a single purchase this equals gain / cost. |
| Chart | Gain or loss since the start of the chosen period, day by day. The curve passes through every daily figure; only the line between days is smoothed. Green if the period ends in gain, red if in loss. |

Fund gains add up exactly to the portfolio gain. Funds sold during a period appear as one "Redeemed funds" row.

## Periods

| Period | Measured from |
|---|---|
| 1D | Previous valuation date |
| 1W, 1M | 7 and 30 days before the valuation date, or the last valuation before that |
| FYTD | Close of 31 March |
| ALL | First investment |

A fund bought part-way through a period is measured from its purchase and marked "since ...".
The market cards do not follow the period: they always show the change from the previous day.

## Explanation under the chart

Estimates, worded as such.

- **Interest:** average capital x (YTM - expenses) x days / 365. Uses the latest factsheet figures, so it is only used for 1D, 1W and 1M.
- **Bond yields:** -modified duration x yield change x capital, for funds with duration of a year or more, using the closest G-sec tenor. If the yield change for those dates is unknown, no cause is named and the text says "bond price gains/falls".
- **Arbitrage gains:** gain of funds without a YTM.
- **Similar funds:** what the same money on the same dates would have earned in the category's median fund (same plan type as ours).

## Status and flags

Shown in the Fund performance section only. The badge beside the heading gives the worst condition; a * beside a fund's name shows its own reasons on hover, tap or keyboard focus.

1. **Review required:** a red alert on a fund held, such as a NAV fall in a liquid, overnight or money market fund.
2. **Decision pending:** an entry in `decisions` with status `pending`.
3. **Status unavailable:** NAVs over 5 days old, a missing NAV, a transaction that does not fit that day's NAV (over 1.5% apart), or no update for 36 hours.
4. **Under observation:** 4 or more weeks behind similar funds, changed duration, a sharp fall in fund size, an unusual daily move, or rising bad-month risk. One weak month alone does not count.
5. **No action required.**

## Market data

| Indicator | Source | Change shown |
|---|---|---|
| Overnight TREPS | RBI daily release | bps, from stored readings |
| 2Y, 3Y, 5Y, 10Y G-sec | TradingEconomics | bps, the day change as published there |
| USD/INR, Brent | Yahoo Finance | %, from stored readings |

The change is from the reading before the latest one. If that is more than 5 days older, N/A is shown.
Brent prices after 18:00 New York time belong to the next trading day.

G-sec readings before 23 Dec 2026 were read once, on 31 Dec 2026, from the daily charts on TradingEconomics' own pages (from 16 Nov 2026).
The yield curve's "a month ago" uses our saved reading, or the source's one-month change if there is none.

## Limits

- NAV history is kept for 800 days. Gains since the first investment stay correct beyond that, but the chart starts later.
- The latest USD/INR, Brent and G-sec values can be intraday; the next run replaces them.
- IDCW (dividend) payouts and bonus units are not supported; use growth plans.

## Fixed deposit line

`"fd_rate"` in the holdings file (% a year) adds a fixed deposit line to the main
graph. It puts the same money on the same dates in a deposit: the portfolio's value
when the period starts, plus each later purchase, less each redemption. Interest is
compounded quarterly and shown before tax. It ignores the lower rates banks pay on
short deposits and the penalty for breaking one early. Remove `"fd_rate"` to hide it.
