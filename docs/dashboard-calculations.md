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
Market changes are measured from each indicator's own latest reading.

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
| 2Y, 3Y, 5Y, 10Y G-sec | TradingEconomics | bps. 1D and 1M as published there; other periods from stored readings |
| USD/INR, Brent | Yahoo Finance | %, from stored readings |

If no reading exists within 5 days of the period's start, N/A is shown. Nothing is interpolated.

## Limits

- G-sec 1W, FYTD and ALL fill in as daily readings build up (stored since 23 Dec 2026).
- NAV history is kept for 800 days. Gains since the first investment stay correct beyond that, but the chart starts later.
- The latest USD/INR, Brent and G-sec values can be intraday; the next run replaces them.
- IDCW (dividend) payouts and bonus units are not supported; use growth plans.
