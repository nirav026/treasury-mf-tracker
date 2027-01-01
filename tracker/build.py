"""Daily build for the Treasury MF Tracker (V1).

1. Collect: AMFI NAVs (holdings and category peers), 10-year G-sec yield,
   FBIL T-bill rates, RBI TREPS and repo rate, NSE Nifty futures spread,
   headlines. Market data and NAVs are appended to data/*.csv so history
   builds up run after run.
2. Analyse: the V1 analytics from the Analytics Roadmap (A1, A2, C1, C2a,
   B1, B2a, D2, D3, D4).
3. Publish: everything about the portfolio goes into site/data.enc,
   encrypted so that only the accounts in site/accounts.json can open it. Holdings never sit in the repo:
   they come from the HOLDINGS_JSON secret (or the sample file).

Run locally:  python tracker/build.py --plain   (also writes site/data.json)
"""

import argparse
import base64
import bisect
import csv
import datetime as dt
import json
import os
import secrets
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sources as S  # noqa: E402
import v2  # noqa: E402
import v3  # noqa: E402
import dashboard  # noqa: E402
import indices  # noqa: E402
import funds as fundpages  # noqa: E402
import record  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA, SITE = ROOT / "data", ROOT / "site"
NAV_CSV, SCHEMES_CSV = DATA / "nav.csv", DATA / "schemes.csv"
MARKET_CSV, NEWS_JSON, META_JSON = DATA / "market.csv", DATA / "headlines.json", DATA / "meta.json"
# Collected whatever is held, so the public data files do not hint at the holdings.
ALWAYS_TRACK = ["Debt Scheme - Liquid Fund", "Debt Scheme - Overnight Fund", "Debt Scheme - Ultra Short Duration Fund",
                "Debt Scheme - Money Market Fund", "Debt Scheme - Short Duration Fund", "Debt Scheme - Banking and PSU Fund",
                "Hybrid Scheme - Arbitrage Fund"]
KEEP_DAYS = 800  # in data/nav.csv; older NAVs move to the archive
BACKFILL_DAYS = 560  # a year of daily NAVs plus 26 weeks, for 1-year quartile history
SHORT_CATS = ("Overnight", "Liquid", "Money Market")  # NAV should never fall
YAHOO_SERIES = [("USDINR=X", "usdinr", "USD/INR"), ("BZ=F", "brent", "Brent crude")]
PERIODS = [("1D", None), ("1W", 7), ("1M", 30), ("3M", 91), ("1Y", 365)]


# ============================================================== helpers
def is_growth(r):
    s = (r["option"] + " " + (r["name"] if not r["option"] else "")).lower()
    return "growth" in s and not any(k in s for k in ("idcw", "dividend", "bonus"))


SPECIAL = ("unclaimed", "i.e.f", "ief", "segregat", "investor education", "brokerage", "refund")


def is_special(r):
    """Unclaimed-redemption, investor-education and segregated plans: not real peers."""
    s = (r["name"] + " " + r["plan"] + " " + r["option"]).lower()
    return any(k in s for k in SPECIAL)


def is_direct(r):
    return "direct" in (r["plan"] + " " + r["name"]).lower()


def load_json(p, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def today_ist():
    return dt.datetime.now(S.IST).date()


# ============================================================ NAV store
class NavStore:
    def __init__(self):
        self.schemes: dict[int, dict] = {}
        self.series: dict[int, dict] = {}
        if SCHEMES_CSV.exists():
            for r in csv.DictReader(SCHEMES_CSV.open(encoding="utf-8")):
                r["code"] = int(r["code"]); r["direct"] = r["direct"] == "1"
                r.setdefault("amc", "")
                self.schemes[r["code"]] = r
        if NAV_CSV.exists():
            for r in csv.DictReader(NAV_CSV.open(encoding="utf-8")):
                self.series.setdefault(int(r["code"]), {})[dt.date.fromisoformat(r["date"])] = float(r["nav"])

    def add(self, rows, cats, extra_codes=()):
        n = 0
        oldest = today_ist() - dt.timedelta(days=KEEP_DAYS)
        for r in rows:
            if r["date"] < oldest:  # AMFI's latest file still lists closed schemes with years-old NAVs
                continue
            keep = (r["cat"] in cats and is_growth(r)) or r["code"] in extra_codes
            if not keep:
                continue
            self.schemes[r["code"]] = {"code": r["code"], "name": r["name"], "plan": r["plan"],
                                       "option": r["option"], "cat": r["cat"], "direct": is_direct(r),
                                       "amc": r.get("amc") or self.schemes.get(r["code"], {}).get("amc", "")}
            self.series.setdefault(r["code"], {})[r["date"]] = r["nav"]
            n += 1
        return n

    def save(self):
        DATA.mkdir(exist_ok=True)
        with SCHEMES_CSV.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f); w.writerow(["code", "name", "plan", "option", "cat", "direct", "amc"])
            for c in sorted(self.schemes):
                s = self.schemes[c]
                w.writerow([c, s["name"], s["plan"], s["option"], s["cat"], "1" if s["direct"] else "0", s.get("amc", "")])
        cutoff = today_ist() - dt.timedelta(days=KEEP_DAYS)
        aged = [(d, c, v) for c in sorted(self.series) if c in self.schemes and not is_special(self.schemes[c])
                for d, v in sorted(self.series[c].items()) if d < cutoff]
        if aged and ARCHIVE_CSV.exists():  # keep them for the Funds page
            with ARCHIVE_CSV.open("a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows([d.isoformat(), c, v] for d, c, v in aged)
        with NAV_CSV.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f); w.writerow(["date", "code", "nav"])
            for c in sorted(self.series):
                for d in sorted(self.series[c]):
                    if d >= cutoff:
                        w.writerow([d.isoformat(), c, self.series[c][d]])
        self._idx = {}

    def peer_ok(self, code):
        """Eligible as a peer: growth option, not a special plan, and the
        main code when AMFI lists several codes under one identical name."""
        if not hasattr(self, "_peer_ok"):
            groups = {}
            for c, sc in self.schemes.items():
                if is_growth(sc) and not is_special(sc):
                    groups.setdefault((sc["cat"], sc["name"].strip().lower(), sc["direct"]), []).append(c)
            ok = set()
            for codes in groups.values():
                live = [c for c in codes if self.series.get(c)]
                if live:  # keep the code marked Regular or Direct, then the most NAV history, then the oldest code
                    marked = lambda c: any(k in (self.schemes[c]["plan"] + self.schemes[c]["name"]).lower() for k in ("regular", "direct"))  # noqa: E731
                    ok.add(sorted(live, key=lambda c: (not marked(c), -len(self.series[c]), c))[0])
            self._peer_ok = ok
        return code in self._peer_ok

    def sorted(self, code):
        if not hasattr(self, "_idx"):
            self._idx = {}
        if code not in self._idx:
            s = self.series.get(code, {})
            ds = sorted(s)
            self._idx[code] = (ds, [s[d] for d in ds])
        return self._idx[code]

    def on(self, code, d, max_gap=5):
        """(date, nav) on or before d, provided it is within max_gap days."""
        ds, vs = self.sorted(code)
        i = bisect.bisect_right(ds, d) - 1
        if i < 0 or (d - ds[i]).days > max_gap:
            return None
        return ds[i], vs[i]

    def prev(self, code, d):
        ds, vs = self.sorted(code)
        i = bisect.bisect_left(ds, d) - 1
        return (ds[i], vs[i]) if i >= 0 else None

    def latest(self, code):
        ds, vs = self.sorted(code)
        return (ds[-1], vs[-1]) if ds else None


def collect_navs(store, held_codes, meta):
    today = today_ist()
    latest = S.amfi_latest()
    if latest:
        meta.setdefault("source_ok", {})["amfi"] = dt.datetime.now(S.IST).isoformat(timespec="minutes")
    held_cats = {r["cat"] for r in latest if r["code"] in held_codes}
    held_cats |= {store.schemes[c]["cat"] for c in held_codes if c in store.schemes}
    cats = set(ALWAYS_TRACK) | held_cats
    missing = [c for c in held_codes if c not in {r["code"] for r in latest}]
    if missing:
        S.warn(f"Scheme codes not in today's AMFI file: {missing}")
    store.add(latest, cats, held_codes)
    recent = S.amfi_history(today - dt.timedelta(days=7), today)
    collect_benchmarks(latest + recent, meta)

    done = set(meta.get("backfilled_cats", []))
    full = meta.get("backfill_days", 0) >= BACKFILL_DAYS
    if not cats <= done or not full:
        # V2 needs a year of daily NAVs for every peer (risk metrics, scorecard)
        print("Backfilling", BACKFILL_DAYS, "days of NAV history for", sorted(cats))
        start = today - dt.timedelta(days=BACKFILL_DAYS)
        while start < today:
            end = min(start + dt.timedelta(days=9), today)
            store.add(S.amfi_history(start, end), cats, held_codes)
            start = end + dt.timedelta(days=1)
        meta["backfilled_cats"] = sorted(cats | done)
        meta["backfill_days"] = BACKFILL_DAYS
    else:
        # fill any gaps from missed runs
        store.add(recent, cats, held_codes)
    store.save()
    collect_archive(store, cats, meta)
    return cats


ARCHIVE_CSV, ARCHIVE_SCHEMES, BENCH_CSV = DATA / "nav_archive.csv", DATA / "schemes_archive.csv", DATA / "benchmarks.csv"


def history_windows(start, end, days=30):
    while start <= end:
        stop = min(start + dt.timedelta(days=days - 1), end)
        yield start, stop
        start = stop + dt.timedelta(days=1)


def fetch_windows(windows):
    """AMFI history for several date ranges, three at a time. (rows, True if nothing failed)"""
    windows = list(windows)
    with ThreadPoolExecutor(3) as ex:
        got = list(ex.map(lambda w: S.amfi_history(*w), windows))
    return got, bool(got) and all(got)


def collect_benchmarks(rows, meta):
    """NAVs of the index funds that stand in for benchmarks. Every stand-in is
    kept, whatever is held, so the file says nothing about the holdings."""
    want = fundpages.PROXY_CODES
    have = {(int(r["code"]), r["date"]): r["nav"] for r in fundpages._read(BENCH_CSV)}
    if set(meta.get("bench_codes", [])) != want:
        print("Backfilling benchmark stand-ins")
        today = today_ist()
        got, ok = fetch_windows(history_windows(today - dt.timedelta(days=fundpages.HISTORY_DAYS), today))
        rows = rows + [r for g in got for r in g]
        if ok:  # otherwise try again on the next run
            meta["bench_codes"] = sorted(want)
    have.update({(r["code"], r["date"].isoformat()): r["nav"] for r in rows if r["code"] in want})
    with BENCH_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["date", "code", "nav"])
        w.writerows([d, c, v] for (c, d), v in sorted(have.items()))


def collect_archive(store, cats, meta):
    """NAVs of both plans from before data/nav.csv begins, for risk and rolling
    returns. Fetched once per category, always the whole category."""
    done = set(meta.get("archived_cats", [])) if meta.get("archive_plans") == "all" else set()  # was direct plans only
    new = sorted(set(cats) - done)
    if not new:
        return
    print("Fetching older NAV history for", new)
    first = min((min(s) for s in store.series.values() if s), default=today_ist())
    navs = {(int(r["code"]), r["date"]): r["nav"] for r in fundpages._read(ARCHIVE_CSV)}
    names = {int(r["code"]): r for r in fundpages._read(ARCHIVE_SCHEMES)}
    got, ok = fetch_windows(history_windows(today_ist() - dt.timedelta(days=fundpages.HISTORY_DAYS), first - dt.timedelta(days=1)))
    for rows in got:
        archive_rows(rows, new, navs, names)
    save_archive(navs, names)
    if ok:
        meta["archived_cats"], meta["archive_plans"] = sorted(done | set(new)), "all"


def archive_rows(rows, cats, navs, names):
    for r in rows:
        if r["cat"] in cats and is_growth(r) and not is_special(r):
            navs[(r["code"], r["date"].isoformat())] = r["nav"]
            names[r["code"]] = {"code": r["code"], "name": r["name"], "cat": r["cat"], "direct": "1" if is_direct(r) else "0", "amc": r.get("amc", "")}


def save_archive(navs, names):
    with ARCHIVE_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["date", "code", "nav"])
        w.writerows([d, c, v] for (c, d), v in sorted(navs.items()))
    with ARCHIVE_SCHEMES.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["code", "name", "cat", "direct", "amc"]); w.writeheader()
        w.writerows(names[c] for c in sorted(names))


# ========================================================= market store
def load_market():
    m: dict[str, dict] = {}
    if MARKET_CSV.exists():
        for r in csv.DictReader(MARKET_CSV.open(encoding="utf-8")):
            m.setdefault(r["series"], {})[dt.date.fromisoformat(r["date"])] = r["value"]
    return m


def save_market(m):
    with MARKET_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["date", "series", "value"])
        rows = [(d, s, v) for s, dv in m.items() for d, v in dv.items()]
        for d, s, v in sorted(rows):
            w.writerow([d.isoformat(), s, v])


def settle(m, key, r):
    """TradingEconomics finishes a day's yield after midnight, when our last
    reading of it is already saved. The next day's reading and its published
    change give the final figure. A change still carried over from the day
    before is ignored; a later run has the new one."""
    past = [d for d in m.get(key, {}) if d < r["date"] and (r["date"] - d).days <= 5]
    if not past:
        return
    p = max(past)
    final, old = round(r["value"] - r["d"], 3), m.get(key + "_d", {}).get(p)
    if (old is None or float(old) != r["d"]) and abs(float(m[key][p]) - final) > 0.01:
        if old is not None:  # that day's own change moves by as much
            m[key + "_d"][p] = round(float(old) + final - float(m[key][p]), 3)
        m[key][p] = final


def collect_market(m, ok=lambda name: None):
    """ok(name) is called for each source that returned data in this run."""
    today = today_ist()
    put = lambda s, d, v: m.setdefault(s, {}).__setitem__(d, v)  # noqa: E731
    y = S.gsec_10y()
    if y:
        put("y10", y["date"], round(y["value"], 4)); ok("cnbc")
    te = S.gsec_yields(today)
    for k, r in te.items():
        settle(m, k, r)
        put(k, r["date"], r["value"])
        for c in "dmy":  # changes as published: day, month, year
            put(f"{k}_{c}", r["date"], r[c])
    if te:
        ok("tradingeconomics")
    for sym, key, label in YAHOO_SERIES:
        got = S.yahoo_closes(sym, label, "1mo" if len(m.get(key, {})) > 300 else "2y")
        for d, v in got.items():
            put(key, d, v)
        if got:
            ok(key)
    tb = S.fbil_tbills()
    if tb:
        ok("fbil")
    for d, rates in tb.items():
        for k, v in rates.items():
            put(k, d, v)
    mm = S.rbi_money_market()
    if mm:
        ok("rbi")
    for d, rates in mm.items():
        for k, v in rates.items():
            put(k, d, v)
    repo = S.rbi_policy_rates()
    if repo is not None:
        put("repo", today, repo)
    fut = S.nifty_futures(today)
    if fut:
        d = fut.pop("date")
        for k, v in fut.items():
            put(k, d, v if isinstance(v, str) else round(v, 4))
    save_market(m)


def mseries(m, name):
    s = m.get(name, {})
    ds = sorted(s)
    return ds, [float(s[d]) for d in ds]


def m_on(m, name, d):
    ds, vs = mseries(m, name)
    i = bisect.bisect_right(ds, d) - 1
    return (ds[i], vs[i]) if i >= 0 else None


def m_change(m, name, start, end):
    a, b = m_on(m, name, start), m_on(m, name, end)
    if not a or not b or a[0] == b[0]:
        return None
    return b[1] - a[1]


def market_snapshot(m, asof):
    out = {}
    for name in ["y10", "tbill_3m", "tbill_6m", "tbill_12m", "treps", "call", "repo",
                 "nifty_spot", "nifty_fut", "fut_premium_pct", "fut_ann_premium_pct", "fut_days"]:
        ds, vs = mseries(m, name)
        if not ds:
            continue
        last_d, last_v = ds[-1], vs[-1]
        prev = (ds[-2], vs[-2]) if len(ds) > 1 else None
        out[name] = {
            "date": last_d.isoformat(), "value": last_v,
            "prev_date": prev[0].isoformat() if prev else None,
            "chg": (last_v - prev[1]) if prev else None,
            "chg_1w": m_change(m, name, last_d - dt.timedelta(days=7), last_d),
            "chg_1m": m_change(m, name, last_d - dt.timedelta(days=30), last_d),
            "history": [[d.isoformat(), v] for d, v in zip(ds[-400:], vs[-400:])],
        }
    exp = m.get("fut_expiry", {})
    if exp:
        out["fut_expiry"] = exp[max(exp)]
    if "treps" in out and "repo" in out:
        out["treps_minus_repo_bps"] = round((out["treps"]["value"] - out["repo"]["value"]) * 100, 1)
    return out


# ============================================================ analytics
def ret(store, code, start, end):
    a, b = store.on(code, start), store.on(code, end, max_gap=4)
    if not a or not b or a[0] >= b[0]:
        return None
    days = (b[0] - a[0]).days
    r = b[1] / a[1] - 1
    return {"abs": r, "days": days, "ann": r * 365 / days if days else None}


def peers_of(store, code):
    s = store.schemes[code]
    return [c for c, p in store.schemes.items()
            if p["cat"] == s["cat"] and p["direct"] == s["direct"] and (store.peer_ok(c) or c == code)]


def period_start(end, days, store=None, code=None):
    if days is None:  # 1D: previous NAV date of this fund
        p = store.prev(code, end)
        return p[0] if p else None
    return end - dt.timedelta(days=days)


def peer_table(store, code, end):
    """Returns per period: fund return, median, rank, count, quartile, top3."""
    peers = peers_of(store, code)
    res = {}
    for label, days in PERIODS:
        start = period_start(end, days, store, code)
        if not start:
            continue
        rows = []
        for p in peers:
            r = ret(store, p, start, end)
            if r and (days is None or r["days"] >= days * 0.7):
                rows.append((p, r))
        if not rows:
            continue
        key = (lambda x: x[1]["ann"]) if (days or 1) <= 91 else (lambda x: x[1]["abs"])
        rows.sort(key=key, reverse=True)
        vals = [key(x) for x in rows]
        med = statistics.median(vals)
        me = next((i for i, x in enumerate(rows) if x[0] == code), None)
        res[label] = {
            "start": start.isoformat(), "count": len(rows), "median": med,
            "basis": "ann" if (days or 1) <= 91 else "abs",
            "fund": vals[me] if me is not None else None,
            "fund_abs": rows[me][1]["abs"] if me is not None else None,
            "median_abs": statistics.median([x[1]["abs"] for x in rows]),
            "rank": me + 1 if me is not None else None,
            "quartile": (4 * me // len(rows)) + 1 if me is not None else None,
            "top": [{"code": p, "name": store.schemes[p]["name"], "value": key((p, r))} for p, r in rows[:3]],
        }
    return res


def weeks_below(store, code, end, n=12):
    streak, history = 0, []
    for k in range(n):
        e = end - dt.timedelta(days=7 * k)
        s = e - dt.timedelta(days=7)
        f = ret(store, code, s, e)
        peers = [ret(store, p, s, e) for p in peers_of(store, code)]
        peers = [p["abs"] for p in peers if p]
        if not f or not peers:
            break
        gap = f["abs"] - statistics.median(peers)
        history.append({"week_end": e.isoformat(), "gap_bps_ann": gap * 365 / 7 * 1e4})
    for h in history:
        if h["gap_bps_ann"] < 0:
            streak += 1
        else:
            break
    return streak, list(reversed(history))


def daily_returns(store, code, end, n=60):
    ds, vs = store.sorted(code)
    i = bisect.bisect_right(ds, end)
    ds, vs = ds[max(0, i - n - 1):i], vs[max(0, i - n - 1):i]
    return [(ds[j], vs[j] / vs[j - 1] - 1, (ds[j] - ds[j - 1]).days) for j in range(1, len(ds))]


def ref_rate_for(fund):
    cat = fund["category"]
    if "Arbitrage" in cat:
        return None
    if "Overnight" in cat:
        return "treps"
    if (fund.get("mod_duration_yrs") or 0) >= 1:
        return "y10"
    return "tbill_3m"


def analyse(holdings, store, m):
    st = holdings.get("settings", {})
    funds_cfg = holdings["funds"]
    asof = max((store.latest(f["scheme_code"])[0] for f in funds_cfg if store.latest(f["scheme_code"])),
               default=today_ist())
    fy_start = dt.date(asof.year if asof.month >= 4 else asof.year - 1, 3, 31)

    funds, alerts = [], []
    for f in funds_cfg:
        code = f["scheme_code"]
        if code not in store.schemes or not store.latest(code):
            alerts.append({"level": "red", "fund": str(code), "text": "Scheme code not found in AMFI data; check the holdings file."})
            continue
        sch = store.schemes[code]
        nav_d, nav = store.latest(code)
        units = float(f["units"])
        mv = units * nav
        cost = float(f.get("cost_inr") or 0)
        fund = {
            "code": code, "name": f.get("label") or sch["name"], "amfi_name": sch["name"],
            "plan": "Direct" if sch["direct"] else "Regular", "category": sch["cat"].split(" - ")[-1],
            "category_full": sch["cat"], "nav": nav, "nav_date": nav_d.isoformat(), "units": units,
            "mv": mv, "cost": cost, "gain": mv - cost if cost else None,
            "mod_duration_yrs": f.get("mod_duration_yrs"), "ytm_pct": f.get("ytm_pct"),
            "expense_ratio_pct": f.get("expense_ratio_pct"), "factsheet_date": f.get("factsheet_date"),
            "benchmark": f.get("benchmark"), "benchmark_duration_yrs": f.get("benchmark_duration_yrs"),
        }
        # ---- A1: rupee moves (units assumed unchanged over each period)
        moves = {}
        for label, start in [("1D", None), ("1W", asof - dt.timedelta(days=7)),
                             ("1M", asof - dt.timedelta(days=30)), ("FYTD", fy_start)]:
            if label == "1D":
                p = store.prev(code, nav_d)
            else:
                p = store.on(code, start, max_gap=7)
            if p:
                moves[label] = {"inr": units * (nav - p[1]), "pct": nav / p[1] - 1, "from": p[0].isoformat()}
        fund["moves"] = moves
        # ---- A2 / C2a: peers
        fund["peers"] = peer_table(store, code, nav_d)
        prev_week = peer_table(store, code, nav_d - dt.timedelta(days=7))
        for lbl in fund["peers"]:
            fund["peers"][lbl]["rank_1w_ago"] = prev_week.get(lbl, {}).get("rank")
        fund["weeks_below"], fund["weekly_gaps"] = weeks_below(store, code, nav_d)
        fund["peer_count"] = len(peers_of(store, code))
        # ---- B1: carry + duration expectation vs actual
        ref = ref_rate_for(fund)
        b1 = {}
        if ref and fund["ytm_pct"] is not None:
            D = float(fund["mod_duration_yrs"] or 0)
            for label, days in [("1D", None), ("1W", 7), ("1M", 30)]:
                start = period_start(nav_d, days, store, code)
                r = ret(store, code, start, nav_d) if start else None
                if not r:
                    continue
                dy = m_change(m, ref, start, nav_d)
                carry = (fund["ytm_pct"] - (fund["expense_ratio_pct"] or 0)) / 100 * r["days"] / 365
                dur = -D * (dy or 0) / 100
                exp = carry + dur
                base = mv / (1 + r["abs"])  # value at the start of the period
                b1[label] = {"days": r["days"], "actual": r["abs"], "carry": carry, "duration": dur,
                             "dy_bps": dy * 100 if dy is not None else None, "residual": r["abs"] - exp,
                             "inr_actual": base * r["abs"], "inr_carry": base * carry,
                             "inr_duration": base * dur, "inr_residual": base * (r["abs"] - exp)}
        fund["b1"] = {"ref": ref, "periods": b1}
        # ---- D2: rate scenarios
        D = float(fund["mod_duration_yrs"] or 0)
        fund["scenarios"] = {str(b): -D * b / 1e4 * mv for b in (-100, -50, -25, 25, 50, 100)}
        # ---- C1: alerts
        name = fund["name"]
        d1 = moves.get("1D")
        short = any(k in fund["category"] for k in SHORT_CATS)
        if short and d1 and d1["inr"] < 0:
            alerts.append({"level": "red", "fund": name,
                           "text": f"NAV fell {d1['pct']*100:.3f}% on {nav_d:%d %b} ({inr(d1['inr'], True)}). A {fund['category'].lower()} NAV should not fall; check for a credit event or mark-down."})
        rets = [x[1] for x in daily_returns(store, code, nav_d)]
        if len(rets) >= 20 and d1:
            sd = statistics.pstdev(rets[:-1]) or 0
            mu = statistics.mean(rets[:-1])
            if sd and abs((rets[-1] - mu) / sd) > 3:
                alerts.append({"level": "amber", "fund": name,
                               "text": f"Unusual day: return {rets[-1]*100:.3f}% vs a normal {mu*100:.3f}% ± {sd*100:.3f}% (more than 3 standard deviations)."})
        p1m = fund["peers"].get("1M")
        if p1m and p1m["fund"] is not None:
            gap_bps = (p1m["fund"] - p1m["median"]) * 1e4 if p1m["basis"] == "ann" else (p1m["fund"] - p1m["median"]) * 1e4
            limit = st.get("alert_gap_bps_short", 25) if short else st.get("alert_gap_bps_other", 100)
            if gap_bps < -limit:
                alerts.append({"level": "amber", "fund": name,
                               "text": f"1-month return {abs(gap_bps):.0f} bps (annualised) below the category median."})
            if p1m["quartile"] == 4:
                alerts.append({"level": "amber", "fund": name,
                               "text": f"Bottom quartile in its category over 1 month (rank {p1m['rank']} of {p1m['count']})."})
        if fund["weeks_below"] >= 4:
            alerts.append({"level": "amber", "fund": name,
                           "text": f"Below the category median {fund['weeks_below']} weeks in a row."})
        if (asof - nav_d).days > 3:
            alerts.append({"level": "amber", "fund": name, "text": f"NAV not updated since {nav_d:%d %b %Y}."})
        if fund["factsheet_date"]:
            age = (asof - dt.date.fromisoformat(fund["factsheet_date"])).days
            if age > 45:
                alerts.append({"level": "info", "fund": name,
                               "text": f"YTM and duration are from the {fund['factsheet_date']} factsheet ({age} days old); update them from the latest factsheet."})
        funds.append(fund)

    # ---- book totals
    book_mv = sum(f["mv"] for f in funds)
    book = {"mv": book_mv, "cost": sum(f["cost"] for f in funds), "moves": {}}
    for lbl in ["1D", "1W", "1M", "FYTD"]:
        tot = sum(f["moves"].get(lbl, {}).get("inr", 0) for f in funds)
        book["moves"][lbl] = tot
        for f in funds:
            mvv = f["moves"].get(lbl)
            if mvv:
                mvv["share"] = mvv["inr"] / tot if tot else None
    for f in funds:
        f["weight"] = f["mv"] / book_mv if book_mv else 0
    book["mod_duration_yrs"] = sum(f["weight"] * float(f["mod_duration_yrs"] or 0) for f in funds)
    ytm_f = [f for f in funds if f["ytm_pct"] is not None]
    book["ytm_pct"] = (sum(f["mv"] * f["ytm_pct"] for f in ytm_f) / sum(f["mv"] for f in ytm_f)) if ytm_f else None
    book["scenarios"] = {k: sum(f["scenarios"][k] for f in funds) for k in funds[0]["scenarios"]} if funds else {}
    book["gain"] = book_mv - book["cost"] if book["cost"] else None

    return asof, funds, book, alerts


def arbitrage_vs_liquid(store, m, settings, asof):
    def cat_median(cat, start, end):
        codes = [c for c, p in store.schemes.items() if p["cat"] == cat and p["direct"] and store.peer_ok(c)]
        rs = [ret(store, c, start, end) for c in codes]
        rs = [r["abs"] for r in rs if r and r["days"] >= 20]
        return (statistics.median(rs), len(rs)) if rs else (None, 0)
    end = asof
    out = {"windows": []}
    debt_tax = settings.get("debt_tax_pct", 25.17) / 100
    arb_tax = settings.get("arbitrage_stcg_pct", 20) / 100
    for days in (28, 91):
        start = end - dt.timedelta(days=days)
        liq, nl = cat_median("Debt Scheme - Liquid Fund", start, end)
        arb, na = cat_median("Hybrid Scheme - Arbitrage Fund", start, end)
        if liq is None or arb is None:
            continue
        la, aa = liq * 365 / days, arb * 365 / days
        out["windows"].append({"days": days, "liquid_ann": la, "arb_ann": aa,
                               "liquid_post_tax": la * (1 - debt_tax), "arb_post_tax": aa * (1 - arb_tax),
                               "liquid_n": nl, "arb_n": na})
    out["debt_tax_pct"], out["arb_tax_pct"] = debt_tax * 100, arb_tax * 100
    fp = m_on(m, "fut_ann_premium_pct", end + dt.timedelta(days=3))
    out["fut_ann_premium_pct"] = fp[1] if fp else None
    return out


def window_events(events, asof):
    lo, hi = asof - dt.timedelta(days=10), asof + dt.timedelta(days=45)
    return [e for e in events if lo <= dt.date.fromisoformat(e["date"]) <= hi]


def inr(v, sign=False):
    """Rupees in lakh / crore, e.g. Rs 1.84 lakh, Rs 36.00 crore."""
    a = abs(v)
    s = ("+" if v > 0 else "-" if v < 0 else "") if sign else ("-" if v < 0 else "")
    if a >= 1e7:
        return f"{s}Rs {a/1e7:,.2f} crore"
    if a >= 1e5:
        return f"{s}Rs {a/1e5:,.2f} lakh"
    return f"{s}Rs {a:,.0f}"


def brief(asof, funds, book, alerts, mkt, arb, settings):
    lines = []
    d1 = book["moves"].get("1D", 0)
    lines.append(f"Book value {inr(book['mv'])}; moved {inr(d1, True)} on the latest NAV day ({asof:%d %b %Y}).")
    if funds:
        top = max(funds, key=lambda f: abs(f["moves"].get("1D", {}).get("inr", 0)))
        t1 = top["moves"].get("1D")
        if t1:
            lines.append(f"Largest contributor: {top['name']} ({inr(t1['inr'], True)}).")
    kinds = [(f["name"], f.get("drivers", {}).get("1D", {}).get("kind")) for f in funds]
    mk = [n for n, k in kinds if k == "market"]
    fs = [n for n, k in kinds if k == "fund"]
    if mk:
        lines.append("Market-driven moves (whole category moved): " + ", ".join(mk) + ".")
    if fs:
        lines.append("Fund-specific moves (fund broke from its peers): " + ", ".join(fs) + ".")
    if not mk and not fs and any(k for _, k in kinds):
        lines.append("Normal day for every fund: moves match their usual carry.")
    reds = [a for a in alerts if a["level"] == "red"]
    ambers = [a for a in alerts if a["level"] == "amber"]
    if not reds and not ambers:
        lines.append("No alerts: every fund behaved within its normal range.")
    else:
        parts = []
        if reds:
            parts.append(f"{len(reds)} need action")
        if ambers:
            parts.append(f"{len(ambers)} to watch")
        lines.append("Alerts: " + " and ".join(parts) + " (" + ", ".join(sorted({a['fund'] for a in reds + ambers})) + ").")
    parts = []
    if "y10" in mkt and mkt["y10"]["chg"] is not None:
        parts.append(f"10-year G-sec {mkt['y10']['value']:.2f}% ({mkt['y10']['chg']*100:+.0f} bps)")
    if "treps" in mkt:
        c = mkt["treps"]["chg"]
        parts.append(f"TREPS {mkt['treps']['value']:.2f}%" + (f" ({c*100:+.0f} bps)" if c is not None else ""))
    if "fut_ann_premium_pct" in mkt:
        parts.append(f"Nifty futures premium {mkt['fut_ann_premium_pct']['value']:.2f}% a year")
    if parts:
        lines.append("Market: " + "; ".join(parts) + ".")
    lag = [f for f in funds if f["peers"].get("1M", {}).get("quartile") == 4]
    if lag:
        lines.append("Bottom quartile over 1 month: " + ", ".join(f["name"] for f in lag) + ".")
    if book.get("scenarios"):
        lines.append(f"If yields rise 50 bps, the book would lose about {inr(abs(book['scenarios']['50']))} (duration {book['mod_duration_yrs']:.2f} yrs).")
    if arb["windows"]:
        w = arb["windows"][0]
        diff = (w["arb_post_tax"] - w["liquid_post_tax"]) * 100
        lines.append(f"Over 4 weeks, arbitrage funds are {'ahead of' if diff >= 0 else 'behind'} liquid funds by {abs(diff):.2f}% a year after tax (category medians).")
    return lines


# =========================================================== encryption
# ======================================================= chart series
def short_name(name):
    """'HDFC Liquid Fund - Direct Plan - Growth' -> 'HDFC Liquid Fund'."""
    n = name.split(" - ")[0]
    for cut in ("(Formerly", "(formerly", "(Erstwhile", "(erstwhile", "(no. of"):
        n = n.split(cut)[0]
    return n.strip().rstrip("-").strip()


def index_series(store, codes, start, end):
    """Value of 100 invested at start, on every date with data, for one code
    (list of one) or the median across several codes."""
    dates = sorted({d for c in codes for d in store.series.get(c, {}) if start <= d <= end})
    base = {c: store.on(c, start, max_gap=7) for c in codes}
    base = {c: b[1] for c, b in base.items() if b}
    out = []
    for d in dates:
        vals = []
        for c, b in base.items():
            p = store.on(c, d, max_gap=4)
            if p:
                vals.append(p[1] / b * 100)
        if vals:
            out.append([d.isoformat(), round(statistics.median(vals), 4)])
    return out


def chart_data(holdings, store, funds, book, asof, settings):
    start90 = asof - dt.timedelta(days=91)
    units = {f["code"]: f["units"] for f in funds}
    # book value history (units held constant)
    dates = sorted({d for c in units for d in store.series.get(c, {}) if start90 <= d <= asof})
    hist = []
    for d in dates:
        vals = [store.on(c, d, max_gap=4) for c in units]
        if all(vals):
            hist.append([d.isoformat(), round(sum(units[c] * v[1] for c, v in zip(units, vals)), 2)])
    book["history"] = hist
    # per fund: indexed growth vs category median, weekly rank history
    for f in funds:
        peers = peers_of(store, f["code"])
        f["growth"] = {"fund": index_series(store, [f["code"]], start90, asof),
                       "median": index_series(store, peers, start90, asof)}
        rh = []
        for k in range(11, -1, -1):
            e = asof - dt.timedelta(days=7 * k)
            p = peer_table_one(store, f["code"], e, 30)
            if p:
                rh.append({"date": e.isoformat(), "rank": p[0], "count": p[1]})
        f["rank_history"] = rh
    # every tracked category, direct plans: returns for the peer explorer
    held = {f["code"] for f in funds}
    cats = {}
    for c, s in store.schemes.items():
        if s["direct"] and (store.peer_ok(c) or c in held):
            cats.setdefault(s["cat"], []).append(c)
    explorer = []
    for cat, codes in sorted(cats.items()):
        rows = []
        for c in codes:
            r = {}
            for lbl, days in [("1W", 7), ("1M", 30), ("3M", 91), ("1Y", 365)]:
                x = ret(store, c, asof - dt.timedelta(days=days), asof)
                if x and x["days"] >= days * 0.7:
                    r[lbl] = round(x["ann"] if days <= 91 else x["abs"], 6)
            if r:
                rows.append({"code": c, "name": short_name(store.schemes[c]["name"]), "r": r, "held": c in held})
        if len(rows) >= 3:
            explorer.append({"category": cat.split(" - ")[-1], "schemes": rows})
    # arbitrage vs liquid: rolling 4-week returns after tax, weekly points
    debt_tax = settings.get("debt_tax_pct", 25.17) / 100
    arb_tax = settings.get("arbitrage_stcg_pct", 20) / 100
    def cmed(cat, s, e):
        rs = [ret(store, c, s, e) for c, p in store.schemes.items() if p["cat"] == cat and p["direct"] and store.peer_ok(c)]
        rs = [x["abs"] for x in rs if x and x["days"] >= 20]
        return statistics.median(rs) * 365 / 28 if rs else None
    arb_series = []
    for k in range(10, -1, -1):
        e = asof - dt.timedelta(days=7 * k)
        s = e - dt.timedelta(days=28)
        lq, ab = cmed("Debt Scheme - Liquid Fund", s, e), cmed("Hybrid Scheme - Arbitrage Fund", s, e)
        if lq is not None and ab is not None:
            arb_series.append({"date": e.isoformat(), "liquid": lq * (1 - debt_tax), "arb": ab * (1 - arb_tax)})
    return explorer, arb_series


def peer_table_one(store, code, end, days):
    rows = []
    for p in peers_of(store, code):
        r = ret(store, p, end - dt.timedelta(days=days), end)
        if r and r["days"] >= days * 0.7:
            rows.append((p, r["ann"]))
    rows.sort(key=lambda x: x[1], reverse=True)
    for i, (p, _) in enumerate(rows):
        if p == code:
            return i + 1, len(rows)
    return None


def run_v2(holdings, store, m, funds, book, alerts, asof, mkt, settings, news, all_events, explorer):
    cfg = {int(c["scheme_code"]): c for c in holdings["funds"]}
    rf = (mkt.get("treps") or {}).get("value", 6.0) / 100
    sc = v2.scorecard(store, asof, rf)
    regular = v2.scorecard(store, asof, rf, direct=False) if any(not store.schemes[f["code"]]["direct"] for f in funds) else {}
    card = lambda f: (sc if store.schemes[f["code"]]["direct"] else regular).get(f["category_full"], {})  # noqa: E731  same plan type only
    drv = v2.drivers(store, m, funds, asof, news, all_events, m_on, m_change)
    for f in funds:
        cat = card(f)
        f["scorecard"] = cat.get("rows", {}).get(f["code"])
        f["scorecard_count"] = cat.get("count")
        f["quartiles"] = v2.quartile_history(store, f["code"], dt.date.fromisoformat(f["nav_date"]))
        f["drift"] = v2.style_drift(store, f, cfg[f["code"]], asof)
        f["drivers"] = drv.get(f["code"], {})
        for msg in f["drift"]["flags"]:
            alerts.append({"level": "amber", "fund": f["name"], "text": "Style drift: " + msg})
        s_ = f["scorecard"]
        if s_ and s_.get("score_rank") and cat.get("count") and s_["score_rank"] > cat["count"] * 0.75:
            alerts.append({"level": "info", "fund": f["name"],
                           "text": f"Peer scorecard {s_['score']}/100, rank {s_['score_rank']} of {cat['count']} (bottom quartile). Review at the next switch check."})
    # explorer rows get the scorecard metrics
    by_cat = {c.split(" - ")[-1]: v for c, v in sc.items()}
    for c in explorer:
        rows = by_cat.get(c["category"], {}).get("rows", {})
        for r in c["schemes"]:
            x = rows.get(r["code"])
            if x:
                r["sc"] = {k: x.get(k) for k in ("score", "score_rank", "parts", "vol", "mdd", "worst1m", "consistency", "sharpe", "r1y")}
    fut = (mkt.get("fut_ann_premium_pct") or {}).get("value")
    earn = v2.earning_power(funds, mkt, settings, fut)
    for r in earn["funds"]:
        if r["net"] is not None and "treps" in mkt and r["net"] < mkt["treps"]["value"] and "Overnight" not in r["name"]:
            alerts.append({"level": "info", "fund": r["name"], "text": f"Net yield {r['net']:.2f}% is below overnight TREPS ({mkt['treps']['value']:.2f}%)."})
    risk = v2.rising_risk(store, holdings["funds"], funds, asof) if funds else []
    if len(risk) >= 4 and risk[-1]["shortfall_inr"] and risk[-4]["shortfall_inr"]:
        a, b = risk[-4]["shortfall_inr"], risk[-1]["shortfall_inr"]
        if a > 0 and b > a * 1.25:
            alerts.append({"level": "amber", "fund": "Book", "text": f"Risk is rising: a bad month would now earn {inr(b)} less than a normal month, up from {inr(a)} three months ago."})
    return {"_scorecard": {f["code"]: card(f).get("rows", {}) for f in funds}, "heatmap": v2.heatmap(store, asof), "earning_power": earn, "rising_risk": risk,
            "scorecard_weights": {"1-year return": 15, "3-month return": 10, "Consistency": 25,
                                  "Worst month": 12.5, "Max drawdown": 12.5, "Risk-adjusted return": 25}}


AUM_CSV = DATA / "aum.csv"


def collect_aum(meta):
    """Arbitrage-category quarterly average AUM. All 13 available quarters once, then the latest two."""
    rows = {}
    if AUM_CSV.exists():
        for r in csv.DictReader(AUM_CSV.open(encoding="utf-8")):
            rows[(r["period_end"], r["amc"])] = (r["codes"], float(r["aum_lakh"]))
    full = not meta.get("aum_backfilled")
    pairs = [(fy, p) for fy in (1, 2, 3, 4) for p in (1, 2, 3, 4)] if full else [(1, 1), (1, 2)]
    got = 0
    for fy, p in pairs:
        label, data = S.amfi_aaum(fy, p, quiet=full or (fy, p) == (1, 2))
        pe = v3.quarter_end(label)
        if not pe:
            continue
        for amc, codes, aum in data:
            rows[(pe.isoformat(), amc)] = (" ".join(map(str, sorted(codes))), aum); got += 1
    if got:
        meta["aum_backfilled"] = True
    with AUM_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["period_end", "amc", "codes", "aum_lakh"])
        for (pe, amc), (codes, aum) in sorted(rows.items()):
            w.writerow([pe, amc, codes, aum])


def load_aum():
    if not AUM_CSV.exists():
        return []
    return [(dt.date.fromisoformat(r["period_end"]), r["amc"], {int(c) for c in r["codes"].split()}, float(r["aum_lakh"]))
            for r in csv.DictReader(AUM_CSV.open(encoding="utf-8"))]


def run_v3(holdings, store, funds, alerts, asof, settings, sc):
    cfg = {int(c["scheme_code"]): c for c in holdings["funds"]}
    min_gain = settings.get("switch_min_gain_inr", 25000)
    min_bps = settings.get("switch_min_gain_bps", 10)
    for f in funds:
        rows = sc.get(f["code"], {})
        sw = v3.switch_inputs(store, f, cfg[f["code"]], rows, asof, settings)
        f["switch"] = sw
        f["switch_default"] = v3.default_verdict(sw, 12, max(min_gain, f["mv"] * min_bps / 1e4))
        d = f["switch_default"]
        if d and d.get("status") == "consider":
            alerts.append({"level": "info", "fund": f["name"], "text": "Switch test: " + d["text"]})
    aum = v3.aum_summary(load_aum(), [f["code"] for f in funds if "Arbitrage" in f["category"]])
    for f in funds:
        a = aum["funds"].get(f["code"])
        if not a:
            continue
        f["aum"] = a
        if a["qoq"] is not None and a["qoq"] <= -0.15:
            alerts.append({"level": "red" if a["qoq"] <= -0.30 else "amber", "fund": f["name"],
                           "text": f"AUM fell {abs(a['qoq'])*100:.0f}% last quarter to Rs {a['series'][-1]['aum_cr']:,.0f} crore. Large outflows can hurt an arbitrage fund's returns; check why."})
    for f in funds:
        f["health"] = v3.health(f, alerts)
    return {"aum": {k: aum[k] for k in ("periods", "category", "top") if k in aum}}


def encrypt(payload: bytes, accounts: list) -> dict:
    """Encrypted with a new random key, itself locked to each account's public key."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    key, iv = AESGCM.generate_key(256), secrets.token_bytes(12)
    oaep = padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None)
    b = lambda x: base64.b64encode(x).decode()  # noqa: E731
    lock = lambda a: serialization.load_der_public_key(base64.b64decode(a["pub"])).encrypt(key, oaep)  # noqa: E731
    return {"v": 2, "iv": b(iv), "ct": b(AESGCM(key).encrypt(iv, payload, None)), "keys": {a["id"]: b(lock(a)) for a in accounts}}


# ================================================================= main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plain", action="store_true", help="also write unencrypted site/data.json (local testing only)")
    ap.add_argument("--no-fetch", action="store_true", help="skip downloads; analyse stored data only")
    ap.add_argument("--sample", action="store_true", help="previews only: use holdings.preview.json if there is one, else the fictional holdings.example.json")
    ap.add_argument("--record", action="store_true", help="add to the daily record (the published site only)")
    args = ap.parse_args()

    raw = "" if args.sample else os.environ.get("HOLDINGS_JSON", "").strip()
    sample = args.sample
    if sample:
        holdings = load_json(ROOT / "holdings.preview.json", None) or load_json(ROOT / "holdings.example.json", None)
    else:  # no holdings yet: an empty portfolio, never a made-up one
        holdings = json.loads(raw) if raw else {"portfolio_name": "Treasury portfolio", "settings": {}, "funds": []}
    held = [int(f["scheme_code"]) for f in holdings["funds"]]
    meta = load_json(META_JSON, {})
    ok = lambda name: meta.setdefault("source_ok", {}).__setitem__(name, dt.datetime.now(S.IST).isoformat(timespec="minutes"))  # noqa: E731

    store = NavStore()
    m = load_market()
    news = load_json(NEWS_JSON, [])
    if not args.no_fetch:
        collect_navs(store, held, meta)
        store = NavStore()  # reload from disk so indexes are fresh
        collect_market(m, ok)
        collect_aum(meta)
        try:
            indices.collect(DATA, today_ist(), fundpages.HISTORY_DAYS)
        except Exception as e:  # noqa: BLE001  the page falls back to a stand-in
            S.warn(f"Benchmark indices could not be updated: {e}")
        fresh = S.headlines()
        seen = {h["link"] for h in news} | {h["title"].lower() for h in news}
        for h in fresh:
            if h["link"] not in seen and h["title"].lower() not in seen:
                news.append(h)
                seen |= {h["link"], h["title"].lower()}
        cutoff = (dt.datetime.now(S.IST) - dt.timedelta(days=30)).isoformat()
        news = sorted([h for h in news if h["time"] >= cutoff], key=lambda h: h["time"], reverse=True)
        NEWS_JSON.write_text(json.dumps(news, indent=1, ensure_ascii=False), encoding="utf-8")
        meta["last_fetch"] = dt.datetime.now(S.IST).isoformat(timespec="minutes")
        META_JSON.write_text(json.dumps(meta, indent=1), encoding="utf-8")

    # Sold funds stay in the ledgers for past performance; the other pages see only current holdings.
    all_holdings = holdings
    holdings, ledgers = dashboard.split_holdings(all_holdings, store)

    asof, funds, book, alerts = analyse(holdings, store, m)
    mkt = market_snapshot(m, asof)
    settings = holdings.get("settings", {})
    arb = arbitrage_vs_liquid(store, m, settings, asof)
    events = window_events(load_json(ROOT / "events.json", []), asof)
    explorer, arb["series"] = chart_data(holdings, store, funds, book, asof, settings)
    all_events = load_json(ROOT / "events.json", [])
    v2_out = run_v2(holdings, store, m, funds, book, alerts, asof, mkt, settings, news, all_events, explorer)
    v3_out = run_v3(holdings, store, funds, alerts, asof, settings, v2_out.pop("_scorecard"))
    peers = lambda c: [p for p in peers_of(store, c) if p != c] if c in store.schemes else []  # noqa: E731
    dash = dashboard.build(store, ledgers, all_holdings, m, alerts, peers, today_ist(), meta.get("source_ok"))
    pages = fundpages.build(store, fundpages.load_history(store, DATA), ledgers, all_holdings, m, funds, peers, today_ist(), dash)
    recorded = None
    if args.record and not sample and any(l.txs for l in ledgers.values()):
        try:  # a problem here must not stop the site; the workflow's last step reports it
            print(f"Daily record: {record.add(all_holdings.get('record_key'), dash, pages, ledgers, today_ist())} added")
            recorded = True
        except record.RecordError as e:
            S.warn(f"Daily record not saved: {e}")
            recorded = False
    # Only what the two pages read. The peer explorer, market, risk, news and alert results are still worked out above.
    payload = {
        "dashboard": dash, "fund_pages": pages,
        "generated": dt.datetime.now(S.IST).isoformat(timespec="minutes"),
        "asof": asof.isoformat(), "sample": sample, "sample_note": holdings.get("preview_note") if sample else None, "note": holdings.get("note"), "helper": holdings.get("market_helper"),
    }
    body = json.dumps(payload, default=str, separators=(",", ":")).encode()
    SITE.mkdir(exist_ok=True)
    if args.plain:
        (SITE / "data.json").write_text(json.dumps(payload, default=str, indent=1), encoding="utf-8")
    accounts = load_json(SITE / "accounts.json", [])
    if accounts:
        (SITE / "data.enc").write_text(json.dumps(encrypt(body, accounts)), encoding="utf-8")
    elif not args.plain:
        sys.exit("site/accounts.json has no accounts; refusing to publish unencrypted data.")
    (SITE / "status.json").write_text(json.dumps({"generated": payload["generated"], "asof": payload["asof"],
                                                  "warnings": len(S.WARNINGS), "recorded": recorded}), encoding="utf-8")
    print(f"Built for {asof}: {len(funds)} funds, {len(alerts)} alerts, {len(S.WARNINGS)} warnings")


if __name__ == "__main__":
    main()
