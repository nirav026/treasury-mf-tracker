"""V2 analytics from the Analytics Roadmap.

B2  Named market drivers, full: each move split into normal carry,
    category-wide (market) shock and fund-specific part, in rupees, labelled,
    with matching rate moves, events and headlines.
A2b Category quartile over time.
C2b Full peer scorecard: return, consistency, downside, risk-adjusted (0-100).
B3  Style drift: duration vs benchmark (factsheet history) and NAV volatility
    vs category.
A3  Earning power: net yield after costs (and tax) vs TREPS, T-bills, FD.
C4  Rising risk in rupees: rate sensitivity and bad-month loss, with trend.
"""

import bisect
import datetime as dt
import math
import re
import statistics

D = dt.timedelta


# ------------------------------------------------------------- helpers
def daily(store, code, start, end):
    """[(date, return, gap_days)] for NAV dates in (start, end]."""
    ds, vs = store.sorted(code)
    i0 = max(bisect.bisect_left(ds, start), 1)
    i1 = bisect.bisect_right(ds, end)
    return [(ds[i], vs[i] / vs[i - 1] - 1, (ds[i] - ds[i - 1]).days) for i in range(i0, i1)]


def period_ret(store, code, start, end, gap_start=6, gap_end=4):
    a, b = store.on(code, start, gap_start), store.on(code, end, gap_end)
    if not a or not b or a[0] >= b[0]:
        return None
    return b[1] / a[1] - 1


def ann_vol(rets):
    xs = [r / math.sqrt(g) for _, r, g in rets if g > 0]
    return statistics.pstdev(xs) * math.sqrt(365) if len(xs) > 20 else None


def peers(store, code):
    s = store.schemes[code]
    return [c for c, p in store.schemes.items()
            if p["cat"] == s["cat"] and p["direct"] == s["direct"] and (store.peer_ok(c) or c == code)]


def cat_peers(store, cat, direct=True):
    return [c for c, p in store.schemes.items() if p["cat"] == cat and p["direct"] == direct and store.peer_ok(c)]


def median_or_none(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def pctile_rank(values, v, higher_better=True):
    vals = [x for x in values if x is not None]
    if v is None or not vals:
        return None
    below = sum(1 for x in vals if (x < v if higher_better else x > v))
    equal = sum(1 for x in vals if x == v)
    return (below + 0.5 * equal) / len(vals)


def brand(amc):
    """'HDFC Mutual Fund' -> 'HDFC'; 'Aditya Birla Sun Life Mutual Fund' -> 'Aditya Birla'."""
    b = re.sub(r"\s*Mutual Fund.*$", "", amc or "").strip()
    words = b.split()
    return " ".join(words[:2]) if len(words) > 2 else b


# ================================================================= C2b
def scorecard(store, asof, rf, direct=True):
    """Per category, one plan type: metrics and a 0-100 score for every scheme
    with at least ~10 months of history."""
    start = asof - D(days=365)
    out = {}
    cats = sorted({p["cat"] for p in store.schemes.values()})
    for cat in cats:
        codes = [c for c in cat_peers(store, cat, direct) if store.on(c, start + D(days=60), 70)]
        if len(codes) < 4:
            continue
        # consistency: rolling 1-month windows every 7 days
        windows = []
        e = asof
        while e - D(days=30) >= start:
            windows.append((e - D(days=30), e)); e -= D(days=7)
        wr = {c: [period_ret(store, c, s, e2) for s, e2 in windows] for c in codes}
        wmed = [median_or_none([wr[c][i] for c in codes]) for i in range(len(windows))]
        rows = {}
        for c in codes:
            r1y = period_ret(store, c, start, asof, gap_start=10)
            r3m = period_ret(store, c, asof - D(days=91), asof)
            rets = daily(store, c, start, asof)
            vol = ann_vol(rets)
            ds, vs = store.sorted(c)
            i0, i1 = bisect.bisect_left(ds, start), bisect.bisect_right(ds, asof)
            peak, mdd = 0, 0.0
            for v in vs[i0:i1]:
                peak = max(peak, v); mdd = min(mdd, v / peak - 1)
            worst = min([x for x in wr[c] if x is not None], default=None)
            beats = [x >= m for x, m in zip(wr[c], wmed) if x is not None and m is not None]
            cons = sum(beats) / len(beats) if beats else None
            neg = [r / math.sqrt(g) for _, r, g in rets if r < 0 and g > 0]
            ddev = math.sqrt(sum(x * x for x in neg) / max(len(rets), 1)) * math.sqrt(365) if rets else None
            sharpe = (r1y - rf) / vol if r1y is not None and vol else None
            sortino = (r1y - rf) / ddev if r1y is not None and ddev else None
            rows[c] = {"r1y": r1y, "r3m": r3m * 365 / 91 if r3m is not None else None, "vol": vol, "mdd": mdd,
                       "worst1m": worst * 365 / 30 if worst is not None else None, "consistency": cons,
                       "sharpe": sharpe, "sortino": sortino}
        weights = [("r1y", 15, True), ("r3m", 10, True), ("consistency", 25, True),
                   ("worst1m", 12.5, True), ("mdd", 12.5, True), ("sharpe", 25, True)]
        for c, r in rows.items():
            tot, wsum, parts = 0, 0, {}
            for k, w, hb in weights:
                p = pctile_rank([x[k] for x in rows.values()], r[k], hb)
                if p is not None:
                    tot += p * w; wsum += w; parts[k] = round(p * 100)
            r["score"] = round(tot / wsum * 100) if wsum else None
            r["parts"] = parts
        ranked = sorted([c for c in rows if rows[c]["score"] is not None], key=lambda c: -rows[c]["score"])
        for i, c in enumerate(ranked):
            rows[c]["score_rank"] = i + 1
        out[cat] = {"count": len(ranked), "rows": rows}
    return out


# ================================================================== B2
def drivers(store, m, funds, asof, headlines, events, m_on, m_change):
    """Split each fund's move into normal carry, category-wide shock and
    fund-specific part; label it and attach the evidence."""
    out = {}
    for f in funds:
        code = f["code"]
        ps = [c for c in peers(store, code) if c != code]
        D_ = float(f.get("mod_duration_yrs") or 0)
        nav_d = dt.date.fromisoformat(f["nav_date"])
        # normal daily drift of the category, and noise levels, from the 60 days before
        base_s = nav_d - D(days=75)
        med_daily = {}
        for c in ps:
            for d, r, g in daily(store, c, base_s, nav_d):
                med_daily.setdefault(d, []).append(r / g)
        med_series = {d: statistics.median(v) for d, v in med_daily.items() if len(v) >= 3}
        own = {d: r / g for d, r, g in daily(store, code, base_s, nav_d)}
        res = {}
        for label, days in [("1D", None), ("1W", 7), ("1M", 30)]:
            if days is None:
                p = store.prev(code, nav_d)
                if not p:
                    continue
                start = p[0]
            else:
                start = nav_d - D(days=days)
            span = (nav_d - start).days
            rf = period_ret(store, code, start, nav_d, gap_start=4)
            rm = median_or_none([period_ret(store, c, start, nav_d, gap_start=4) for c in ps])
            if rf is None or rm is None:
                continue
            hist = [v for d, v in med_series.items() if d <= start]
            normal_rate = statistics.mean(hist[-60:]) if len(hist) >= 10 else rm / span
            sd_m = statistics.pstdev(hist[-60:]) if len(hist) >= 10 else 0
            diffs = [own[d] - med_series[d] for d in own if d in med_series and d <= start]
            sd_f = statistics.pstdev(diffs[-60:]) if len(diffs) >= 10 else 0
            n_obs = max(1, sum(1 for d in med_series if start < d <= nav_d))
            normal = normal_rate * span
            market = rm - normal
            specific = rf - rm
            base = f["mv"] / (1 + rf)
            z_m = abs(market) / (sd_m * math.sqrt(n_obs) * 1) if sd_m else 0
            z_f = abs(specific) / (sd_f * math.sqrt(n_obs)) if sd_f else 0
            if max(z_m, z_f) < 2:
                kind = "normal"
            elif z_m >= z_f:
                kind = "market"
            else:
                kind = "fund"
            # evidence: rate moves
            rates = []
            for k, name in [("y10", "10-year G-sec"), ("treps", "TREPS"), ("tbill_3m", "3-month T-bill"),
                            ("tbill_12m", "12-month T-bill"), ("fut_ann_premium_pct", "Futures premium")]:
                ch = m_change(m, k, start, nav_d)
                if ch is not None and abs(ch) >= 0.005:
                    eff = None
                    if k in ("y10", "tbill_12m") and D_ >= 0.5 or k in ("tbill_3m",) and 0.1 <= D_ < 1:
                        eff = -D_ * ch / 100 * base
                    rates.append({"name": name, "chg_bps": ch * 100, "inr_effect": eff})
            ev = [e for e in events if (start - D(days=1)).isoformat() <= e["date"] <= (nav_d + D(days=1)).isoformat()]
            lo, hi = (start - D(days=1)).isoformat(), (nav_d + D(days=2)).isoformat()
            hs = [h for h in headlines if lo <= h["time"][:10] <= hi]
            b = brand(store.schemes[code].get("amc", ""))
            if kind == "fund" and b:
                rel = [h for h in hs if b.lower() in h["title"].lower()]
            else:
                want = {"Rates", "RBI", "Liquidity", "Inflation", "Global"} if "Arbitrage" not in f["category"] else {"Equity", "Liquidity", "RBI"}
                rel = [h for h in hs if want & set(h["tags"])]
            res[label] = {
                "start": start.isoformat(), "days": span, "kind": kind,
                "fund_ret": rf, "median_ret": rm, "normal": normal, "market": market, "specific": specific,
                "inr": {"normal": base * normal, "market": base * market, "specific": base * specific, "total": base * rf},
                "z_market": round(z_m, 2), "z_fund": round(z_f, 2), "rates": rates,
                "events": [{"date": e["date"], "event": e["event"]} for e in ev],
                "headlines": [{"title": h["title"], "link": h["link"], "source": h["source"], "time": h["time"]} for h in rel[:5]],
                "summary": summary(f, kind, market, specific, base, rates, ev, span),
            }
        out[code] = res
    return out


def inr_s(v):
    a = abs(v); s = "+" if v > 0 else "-" if v < 0 else ""
    return f"{s}Rs {a/1e5:.2f} lakh" if a >= 1e5 else f"{s}Rs {a:,.0f}"


def summary(f, kind, market, specific, base, rates, ev, span):
    per = "day" if span <= 4 else "week" if span <= 8 else "month"
    cat = f["category"].lower()
    if kind == "normal":
        return f"Normal {per}: the fund earned its usual carry; no unusual market or fund-specific move."
    if kind == "market":
        why = ""
        r = sorted([x for x in rates if x["name"] != "Futures premium" or "Arbitrage" in f["category"]],
                   key=lambda x: -abs(x["chg_bps"]))
        if r:
            why = f", with the {r[0]['name']} {'up' if r[0]['chg_bps'] > 0 else 'down'} {abs(r[0]['chg_bps']):.0f} bps"
        if ev:
            why += f" around {ev[0]['event']}"
        return (f"Market-driven: {cat}s as a group moved {'more' if market > 0 else 'less'} than usual "
                f"({inr_s(base * market)} for this holding){why}.")
    return (f"Fund-specific: the fund {'beat' if specific > 0 else 'lagged'} its category by {abs(specific)*1e4:.1f} bps "
            f"({inr_s(base * specific)}), more than its normal tracking. Check its portfolio and AMC news.")


def heatmap(store, asof, days=30):
    """Category median daily move vs its normal, as a z-score, for recent NAV dates."""
    cats = sorted({p["cat"] for c, p in store.schemes.items() if p["direct"] and store.peer_ok(c)})
    out = []
    for cat in cats:
        codes = cat_peers(store, cat)
        if len(codes) < 4:
            continue
        per = {}
        for c in codes:
            for d, r, g in daily(store, c, asof - D(days=days + 75), asof):
                per.setdefault(d, []).append(r / g)
        series = sorted((d, statistics.median(v)) for d, v in per.items() if len(v) >= 3)
        cells = []
        for i, (d, v) in enumerate(series):
            if d < asof - D(days=days):
                continue
            hist = [x for _, x in series[max(0, i - 60):i]]
            if len(hist) < 15:
                continue
            mu, sd = statistics.mean(hist), statistics.pstdev(hist)
            cells.append({"date": d.isoformat(), "z": round((v - mu) / sd, 2) if sd else 0,
                          "bps": round(v * 1e4, 3), "normal_bps": round(mu * 1e4, 3)})
        out.append({"category": cat.split(" - ")[-1], "cells": cells})
    return out


# ================================================================= A2b
def quartile_history(store, code, asof, weeks=26):
    out = []
    for k in range(weeks - 1, -1, -1):
        e = asof - D(days=7 * k)
        row = {"date": e.isoformat()}
        for lbl, days in [("1M", 30), ("3M", 91), ("1Y", 365)]:
            rs = []
            for c in peers(store, code):
                r = period_ret(store, c, e - D(days=days), e)
                if r is not None:
                    rs.append((c, r))
            rs.sort(key=lambda x: -x[1])
            idx = next((i for i, (c, _) in enumerate(rs) if c == code), None)
            if idx is not None and len(rs) >= 4:
                row[lbl] = {"rank": idx + 1, "count": len(rs), "q": 4 * idx // len(rs) + 1}
        out.append(row)
    return out


# ================================================================== B3
def style_drift(store, f, cfg, asof):
    code = f["code"]
    # duration vs benchmark over time from factsheet history in the holdings file
    pts = []
    for h in sorted(cfg.get("history", []), key=lambda x: x["date"]):
        if h.get("mod_duration_yrs") is not None:
            pts.append({"date": h["date"], "fund": h["mod_duration_yrs"],
                        "bench": h.get("benchmark_duration_yrs", cfg.get("benchmark_duration_yrs"))})
    if f.get("mod_duration_yrs") is not None and f.get("factsheet_date"):
        if not pts or pts[-1]["date"] != f["factsheet_date"]:
            pts.append({"date": f["factsheet_date"], "fund": f["mod_duration_yrs"], "bench": f.get("benchmark_duration_yrs")})
    # NAV volatility vs category median volatility, rolling 30 days, weekly
    vr = []
    ps = [c for c in peers(store, code) if c != code]
    for k in range(39, -1, -1):
        e = asof - D(days=7 * k)
        s = e - D(days=30)
        fv = ann_vol30(store, code, s, e)
        pv = median_or_none([ann_vol30(store, c, s, e) for c in ps])
        if fv is not None and pv:
            vr.append({"date": e.isoformat(), "ratio": round(fv / pv, 3), "fund_vol": fv, "median_vol": pv})
    latest = pts[-1] if pts else None
    flags = []
    if latest and latest.get("bench"):
        gap = latest["fund"] - latest["bench"]
        if abs(gap) > 0.25 and abs(gap) > 0.3 * latest["bench"]:
            flags.append(f"Duration {latest['fund']} yrs vs benchmark {latest['bench']} yrs ({'longer' if gap > 0 else 'shorter'} by {abs(gap):.2f} yrs).")
    if len(pts) >= 2 and pts[0]["fund"]:
        ch = pts[-1]["fund"] - pts[0]["fund"]
        if abs(ch) > 0.25 and abs(ch) > 0.3 * pts[0]["fund"]:
            flags.append(f"Duration changed from {pts[0]['fund']} to {pts[-1]['fund']} yrs since {pts[0]['date']}.")
    if vr and vr[-1]["ratio"] > 1.75:
        flags.append(f"NAV is {vr[-1]['ratio']:.1f}x as volatile as the category median over the last month.")
    return {"duration": pts, "vol_ratio": vr, "flags": flags}


def ann_vol30(store, code, s, e):
    rets = daily(store, code, s, e)
    xs = [r / math.sqrt(g) for _, r, g in rets if g > 0]
    return statistics.pstdev(xs) * math.sqrt(365) if len(xs) >= 8 else None


# ================================================================== A3
def earning_power(funds, mkt, settings, fut_prem):
    debt_tax = settings.get("debt_tax_pct", 25.17) / 100
    arb_tax = settings.get("arbitrage_stcg_pct", 20) / 100
    rows = []
    for f in funds:
        arb = "Arbitrage" in f["category"]
        exp = f.get("expense_ratio_pct") or 0
        if arb:
            gross = fut_prem
            src = "current futures premium"
        else:
            gross = f.get("ytm_pct")
            src = "factsheet YTM"
        net = gross - exp if gross is not None else None
        tax = arb_tax if arb else debt_tax
        r3m = (f["peers"].get("3M") or {}).get("fund")
        rows.append({"name": f["name"], "gross": gross, "expense": exp, "net": net,
                     "post_tax": net * (1 - tax) if net is not None else None, "tax_pct": tax * 100,
                     "realised_3m": r3m * 100 if r3m is not None else None, "source": src, "mv": f["mv"]})
    w = [r for r in rows if r["net"] is not None]
    tot = sum(r["mv"] for r in w)
    book = {"net": sum(r["mv"] * r["net"] for r in w) / tot if tot else None,
            "post_tax": sum(r["mv"] * r["post_tax"] for r in w) / tot if tot else None}
    refs = []
    for k, name in [("treps", "Overnight TREPS"), ("tbill_3m", "3-month T-bill"), ("tbill_12m", "12-month T-bill"), ("repo", "RBI repo")]:
        if k in mkt:
            refs.append({"name": name, "value": mkt[k]["value"], "post_tax": mkt[k]["value"] * (1 - debt_tax)})
    if settings.get("fd_rate_pct"):
        refs.append({"name": "Bank FD (your rate)", "value": settings["fd_rate_pct"], "post_tax": settings["fd_rate_pct"] * (1 - debt_tax)})
    if settings.get("hurdle_rate_pct"):
        refs.append({"name": "Hurdle rate", "value": settings["hurdle_rate_pct"], "post_tax": settings["hurdle_rate_pct"] * (1 - debt_tax)})
    return {"funds": rows, "book": book, "refs": refs}


# ================================================================== C4
def rising_risk(store, funds_cfg, funds, asof):
    """Monthly points over 6 months: rupee loss if yields rise 50 bps, and the
    bad-month shortfall: how much less a bad month (5th percentile of rolling
    1-month returns over the prior 6 months) earns than a normal (median)
    month, in rupees, per fund and for the book."""
    units = {f["code"]: f["units"] for f in funds}
    cfg = {int(c["scheme_code"]): c for c in funds_cfg}
    dur_now = {f["code"]: float(f.get("mod_duration_yrs") or 0) for f in funds}

    def duration_at(code, d):
        hist = sorted(cfg[code].get("history", []), key=lambda h: h["date"])
        best = None
        for h in hist:
            if h["date"] <= d.isoformat() and h.get("mod_duration_yrs") is not None:
                best = h["mod_duration_yrs"]
        if best is None and hist:  # before the first factsheet on file, use the earliest known figure
            best = next((h["mod_duration_yrs"] for h in hist if h.get("mod_duration_yrs") is not None), None)
        return best if best is not None else dur_now[code]

    def value_at(d):
        vals = {c: store.on(c, d, 6) for c in units}
        if not all(vals.values()):
            return None, {}
        per = {c: units[c] * v[1] for c, v in vals.items()}
        return sum(per.values()), per

    def bad_month(codes_units, end):
        # book (or fund) value series over the 6 months before `end`, rolling 30-day returns
        dates = []
        d = end - D(days=182)
        while d <= end:
            dates.append(d); d += D(days=1)
        vals = []
        for d in dates:
            vs = [store.on(c, d, 6) for c in codes_units]
            if all(vs):
                vals.append((d, sum(codes_units[c] * v[1] for c, v in zip(codes_units, vs))))
        idx = {d: v for d, v in vals}
        rets = [idx[d] / idx[d - D(days=30)] - 1 for d, _ in vals if d - D(days=30) in idx]
        if len(rets) < 30:
            return None
        rets.sort()
        return rets[max(0, int(len(rets) * 0.05) - 1)], statistics.median(rets)

    points = []
    for k in range(6, -1, -1):
        d = asof - D(days=30 * k)
        total, per = value_at(d)
        if total is None:
            continue
        rate50 = {c: -duration_at(c, d) * 0.005 * per[c] for c in per}
        bm_book = bad_month(units, d)
        bm_fund = {c: bad_month({c: units[c]}, d) for c in units}
        sf = lambda x, v: (x[1] - x[0]) * v if x else None  # noqa: E731  shortfall vs a normal month, Rs
        points.append({"date": d.isoformat(), "value": total,
                       "rate50": sum(rate50.values()), "rate50_by_fund": rate50,
                       "bad_month_pct": bm_book[0] if bm_book else None, "normal_month_pct": bm_book[1] if bm_book else None,
                       "shortfall_inr": sf(bm_book, total),
                       "shortfall_by_fund": {c: sf(bm_fund[c], per[c]) for c in per}})
    return points
