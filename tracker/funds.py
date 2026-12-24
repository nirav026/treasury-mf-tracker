"""Figures for the Funds page: one fund at a time.
Definitions, sources and limits: docs/funds-calculations.md

Two kinds of return, never mixed:
  Our investment   rupees gained on our money on our dates (from dashboard.py)
  The fund         change in NAV, whether or not we held it
The benchmark and similar funds are measured the same way as whichever of the
two they are shown against.
"""

import bisect
import csv
import datetime as dt
import math
import re
import statistics

import dashboard as DB
import indices

D = dt.timedelta
HISTORY_DAYS = 1100          # three years of NAVs for risk and the benchmark check
MIN_PEERS = 5
MIN_RISK_DAYS = 180
MIN_ROLLS = 60
MIN_FUTURES_DAYS = 10
MAX_LAG = 7                  # days the official benchmark may trail our fund's price

# Used only when a fund's official benchmark (tracker/indices.py) has no values:
# an index fund or ETF that tracks a similar index stands in for it. fit 'close' counts in the assessment;
# 'loose' is shown but not counted.
PROXIES = {
    "Overnight Fund": (152327, "Nifty 1D Rate Index", "Zerodha CASE Nifty 1D Rate Liquid ETF", "close",
                       "Tracks the overnight lending rate, as overnight funds do."),
    "Liquid Fund": (153179, "CRISIL-IBX Financial Services 3-6 Months Debt Index", "Aditya Birla Sun Life 3 to 6 Months Debt Index Fund", "loose",
                    "Holds paper of 3 to 6 months, a little longer than a liquid fund, so it is a slightly tougher comparison."),
    "Ultra Short Duration Fund": (153179, "CRISIL-IBX Financial Services 3-6 Months Debt Index", "Aditya Birla Sun Life 3 to 6 Months Debt Index Fund", "close",
                                  "Holds paper of similar length to an ultra short duration fund."),
    "Money Market Fund": (153179, "CRISIL-IBX Financial Services 3-6 Months Debt Index", "Aditya Birla Sun Life 3 to 6 Months Debt Index Fund", "close",
                          "Holds paper of similar length to a money market fund."),
    "Low Duration Fund": (153443, "CRISIL-IBX Financial Services 9-12 Months Debt Index", "Aditya Birla Sun Life 9-12 Months Debt Index Fund", "close",
                          "Holds paper of similar length to a low duration fund."),
    "Short Duration Fund": (151365, "CRISIL IBX 50:50 Gilt Plus SDL Short Duration Index", "Edelweiss 50:50 Gilt Plus SDL Short Duration Index Fund", "loose",
                            "Holds government bonds only, while the fund also holds company bonds."),
    "Banking and PSU Fund": (147849, "Nifty BHARAT Bond Index - April 2030", "BHARAT Bond ETF - April 2030", "loose",
                             "Holds public-sector bonds that all mature in April 2030, so its sensitivity to interest rates falls each year."),
}
PROXY_CODES = {p[0] for p in PROXIES.values()}
CASH_LIKE = ("Overnight", "Liquid", "Money Market", "Ultra Short")
# When redemption money usually arrives. SEBI's limit is three working days.
SETTLEMENT = (("Overnight", "Next working day"), ("Liquid", "Next working day"), ("", "Usually 2 working days"))


# ============================================================ history
class History:
    """Daily NAVs for the funds tracked, their category and the stand-in
    benchmarks. Kept apart from the main store so older data changes nothing
    on the other pages."""

    def __init__(self, store, archive=(), schemes=None, bench=None):
        self.schemes = {**(schemes or {}), **store.schemes}
        self.series = {c: dict(s) for c, s in store.series.items()}
        for c, d, v in archive:
            self.series.setdefault(c, {}).setdefault(d, v)
        for c, s in (bench or {}).items():
            self.series.setdefault(c, {}).update(s)
        self.store = store
        self._i = {}

    def days(self, c):
        if c not in self._i:
            s = self.series.get(c, {})
            ds = sorted(s)
            self._i[c] = (ds, [s[d] for d in ds])
        return self._i[c]

    def at(self, c, d):
        """NAV on d. Between two published NAVs no more than 6 days apart
        (weekends, holidays) the growth is spread evenly over the days, so
        funds with different holidays can be compared over equal periods.
        Never extended past the last NAV."""
        ds, vs = self.days(c)
        i = bisect.bisect_left(ds, d)
        if i < len(ds) and ds[i] == d:
            return vs[i]
        if i == 0 or i == len(ds) or (ds[i] - ds[i - 1]).days > 6:
            return None
        return vs[i - 1] * (vs[i] / vs[i - 1]) ** ((d - ds[i - 1]).days / (ds[i] - ds[i - 1]).days)

    def grow(self, c, s, e):
        a, b = self.at(c, s), self.at(c, e)
        return b / a if a and b else None

    def peers(self, c):
        """Every fund ever in the category with the same plan type, closed ones included."""
        me = self.schemes[c]
        live = [p for p, x in self.schemes.items() if x["cat"] == me["cat"] and x["direct"] == me["direct"]
                and p != c and (p not in self.store.schemes or self.store.peer_ok(p))]
        return live


def load_history(store, data):
    """Older NAVs and stand-in benchmarks from data/*.csv."""
    arch, sch, bench = [], {}, {}
    for r in _read(data / "nav_archive.csv"):
        arch.append((int(r["code"]), dt.date.fromisoformat(r["date"]), float(r["nav"])))
    for r in _read(data / "schemes_archive.csv"):
        r["code"] = int(r["code"]); r["direct"] = r["direct"] == "1"
        sch[r["code"]] = r
    for r in _read(data / "benchmarks.csv"):
        bench.setdefault(int(r["code"]), {})[dt.date.fromisoformat(r["date"])] = float(r["nav"])
    bench.update(indices.load(data))  # official indices, by name
    return History(store, arch, sch, bench)


def _read(p):
    if not p.exists():
        return []
    with p.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def median(xs, least=MIN_PEERS):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if len(xs) >= least else None


class Reference:
    """What our fund is drawn against: its official benchmark, else a stand-in,
    else the middle fund of the category."""

    def __init__(self, h, code, peers, official=None):
        self.h, self.peers = h, peers
        cat = h.schemes[code]["cat"].split(" - ")[-1]
        self.proxy = PROXIES.get(cat)
        mine = h.days(code)[0]
        key = next((n for n in h.series if isinstance(n, str) and n.lower() == (official or "").strip().lower()), None)
        if key and mine and h.days(key)[0] and (mine[-1] - h.days(key)[0][-1]).days <= MAX_LAG:
            self.kind, self.code = "official", key
        elif self.proxy and h.days(self.proxy[0])[0]:
            self.kind, self.code = "benchmark", self.proxy[0]
        else:
            self.kind, self.code = "median", None
        self.first = h.days(self.code)[0][0] if self.code else None
        self._m = {}

    def grow(self, s, e):
        if self.code:
            return self.h.grow(self.code, s, e)
        if (s, e) not in self._m:
            self._m[(s, e)] = median([self.h.grow(p, s, e) for p in self.peers])
        return self._m[(s, e)]

    def has(self, d):
        return self.kind == "median" or d in self.h.series[self.code]

    def info(self, official):
        if self.kind == "official":
            return {"kind": "official", "name": self.code, "fit": "official", "official": self.code, "since": self.first.isoformat()}
        if self.kind == "benchmark":
            _, index, fund, fit, why = self.proxy
            return {"kind": "benchmark", "name": index, "via": fund, "fit": fit, "why": why, "official": official,
                    "since": self.first.isoformat()}
        return {"kind": "median", "name": "Middle fund in the category", "fit": None, "official": official,
                "why": "No freely available benchmark matches this category, so the middle fund of the category is shown instead."}


# =========================================================== one fund
def fund_page(pf, h, f, cfg, m, total, decisions, today):
    c = f["code"]
    led = pf.led[c]
    now = led.at(pf.asof)
    peers = h.peers(c)
    ref = Reference(h, c, peers, cfg.get("benchmark"))
    e = last_common_day(h, c, peers, pf.asof)
    first = next(t["date"] for t in led.txs)
    out = {"code": c, "name": f["name"], "amfi_name": f["amfi_name"], "category": f["category"], "plan": f["plan"], "option": "Growth",
           "value": pf.value(pf.asof, [c]), "capital": now["cost"], "share": pf.value(pf.asof, [c]) / total if total else None,
           "units": now["units"], "avg_nav": now["cost"] / now["units"], "nav": f["nav"], "nav_date": f["nav_date"],
           "first": first.isoformat(), "asof": e.isoformat(), "stale": c in pf.stale or (today - e).days > DB.STALE_NAV_DAYS,
           "ref": ref.info(cfg.get("benchmark")), "periods": {}, "compare": {}}
    for p in DB.PERIODS:
        out["periods"][p] = x = our_period(pf, c, p)
        out["compare"][p] = compare(pf, h, ref, c, peers, p, x, e) if x else None
    out["ranks"] = monthly_ranks(h, c, peers, e)
    out["risk"] = risk(h, ref, c, peers, e, out["value"])
    out["beat90"] = beat90(h, ref, c, e)
    out["facts"] = facts(f, cfg, m)
    out["realised"] = now["realised"]
    out["assessment"] = assess(out, f, cfg, decisions)
    return out


def last_common_day(h, c, peers, asof):
    """Latest NAV day of the fund by which most similar funds have published too."""
    ds = [d for d in h.days(c)[0] if d <= asof]
    recent = [p for p in peers if h.days(p)[0] and h.days(p)[0][-1] >= ds[-1] - D(days=10)]
    for d in reversed(ds[-6:]):
        if not recent or sum(h.at(p, d) is not None for p in recent) >= 0.8 * len(recent):
            return d
    return ds[-1]


def our_period(pf, c, p):
    """Our money over the period."""
    s, e = pf.start_of(p), pf.asof
    r = pf.measure(s, e, [c]) if s else None
    if not r or not r["from"]:
        return None
    return {"gain": r["gain"], "ret": r["ret"], "from": r["from"].isoformat(), "to": e.isoformat(), "partial": r["from"] > s and p != "ALL"}


# ================================================= the performance chart
TOP_PEERS = 3
MIN_COVER = 0.8   # share of the chart's dates a similar fund must have a price on


def compare(pf, h, ref, c, peers, p, x, e):
    """Our fund, its benchmark and the best similar funds over one period.
    r: return since the first day, from prices alone.
    Points are drawn only on days with a published price."""
    s0 = pf.start_of(p)
    s = min(DB.nav_day(pf.store, c, dt.date.fromisoformat(x["from"]), "buy"), e) if x["partial"] or p == "ALL" else s0
    mine = h.series[c]
    if s >= e or s not in mine or e not in mine:
        return None
    days = [s] + [d for d in pf.dates if s < d <= e and d in mine and pf.led[c].at(d)["units"] > 0]
    if days[-1] != e:
        return None
    line = lambda q: [_r(h.series[q][d] / h.series[q][s] - 1) if d in h.series[q] else None for d in days]  # noqa: E731
    out = {"days": [d.isoformat() for d in days], "ours": {"r": line(c)},
           "ref": None, "peers": [], "count": 0, "left_out": 0}
    g = [ref.grow(s, d) if ref.has(d) else None for d in days]
    last = max((i for i, a in enumerate(g) if a), default=0)
    if last and (e - days[last]).days <= MAX_LAG:  # benchmarks can be published a day or two after prices
        out["ref"] = {"r": [_r(a - 1) if a else None for a in g], "at": last}
    ok = []
    for q in peers:
        z = h.series.get(q, {})
        if not any(d in z for d in (e, e - D(days=1), e - D(days=2), e - D(days=3))):
            continue  # closed
        if s in z and e in z and sum(d in z for d in days) >= MIN_COVER * len(days):
            ok.append((z[e] / z[s] - 1, q))
        else:
            out["left_out"] += 1
    out["count"] = len(ok)
    for _, q in sorted(ok, key=lambda a: (-a[0], a[1]))[:TOP_PEERS]:  # the same funds for the whole chart
        out["peers"].append({"name": short(h.schemes[q]["name"]), "r": line(q)})
    return out


def _r(x, n=7):
    return None if x is None else round(x, n)


# ============================================================== peers
def short(name):
    """AMFI scheme name without the plan and option wording."""
    n = re.sub(r"\(.*?\)", "", name)
    n = re.sub(r"\s*-?\s*\b(direct|regular)\b.*$", "", n, flags=re.I)
    return re.sub(r"\s*-\s*(growth.*)?$", "", n, flags=re.I).strip() or name


def quartile(rank, n):
    return 4 * (rank - 1) // n + 1


def month_ends(e, n):
    out, d = [], e.replace(day=1)
    while len(out) < n:
        d -= D(days=1)
        out.append(d)
        d = d.replace(day=1)
    return out[::-1]


def monthly_ranks(h, c, peers, e, months=24):
    """Rank among the funds that existed at the time, for each full calendar month."""
    ends, out = month_ends(e, months + 1), []
    for a, b in zip(ends, ends[1:]):
        g = h.grow(c, a, b)
        rows = [(q, x) for q in peers if (x := h.grow(q, a, b))]
        if not g or len(rows) < MIN_PEERS:
            out.append({"month": b.isoformat(), "q": None})
            continue
        rank = 1 + sum(x > g for _, x in rows)
        out.append({"month": b.isoformat(), "q": quartile(rank, len(rows) + 1), "rank": rank, "count": len(rows) + 1, "ret": _r(g - 1)})
    return out


# ============================================================= history
def drawdown(ds, vs):
    """Deepest fall from an earlier peak: size, dates and days to recover."""
    peak, pd_, worst = vs[0], ds[0], (0.0, None, None)
    for d, v in zip(ds, vs):
        if v >= peak:
            peak, pd_ = v, d
        elif v / peak - 1 < worst[0]:
            worst = (v / peak - 1, pd_, d)
    size, start, low = worst
    rec = None
    if low:
        top = vs[ds.index(start)]
        rec = next((d for d, v in zip(ds, vs) if d > low and v >= top), None)
    return {"size": size, "peak": start, "low": low, "recovered": rec, "now": vs[-1] / max(vs) - 1}


def windows(h, c, s, e, n):
    """Returns over every n-day window ending on a NAV day in [s, e]."""
    out = []
    for d in h.days(c)[0]:
        if s + D(days=n) <= d <= e:
            g = h.grow(c, d - D(days=n), d)
            if g:
                out.append((d, g - 1))
    return out


def volatility(ds, vs):
    xs = [(vs[i] / vs[i - 1] - 1) / math.sqrt((ds[i] - ds[i - 1]).days) for i in range(1, len(ds))]
    return statistics.pstdev(xs) * math.sqrt(365) if len(xs) >= MIN_ROLLS else None


def risk_of(h, c, s, e):
    ds, vs = h.days(c)
    i, j = bisect.bisect_left(ds, s), bisect.bisect_right(ds, e)
    ds, vs = ds[i:j], vs[i:j]
    if len(ds) < MIN_ROLLS or (ds[0] - s).days > 7 or (e - ds[-1]).days > 7:
        return None
    w, mth = windows(h, c, s, e, 7), windows(h, c, s, e, 30)
    day = min(((ds[k], vs[k] / vs[k - 1] - 1) for k in range(1, len(ds))), key=lambda x: x[1])
    low = lambda xs: min(xs, key=lambda x: x[1]) if len(xs) >= MIN_ROLLS else None  # noqa: E731
    return {"dd": drawdown(ds, vs), "day": day, "week": low(w), "month": low(mth), "vol": volatility(ds, vs),
            "neg": sum(x[1] < 0 for x in w) / len(w) if len(w) >= MIN_ROLLS else None}


def risk(h, ref, c, peers, e, value):
    ds = [d for d in h.days(c)[0] if e - D(days=HISTORY_DAYS) <= d <= e]
    if (e - ds[0]).days < MIN_RISK_DAYS:
        return {"enough": False, "from": ds[0].isoformat(), "to": e.isoformat()}
    me = risk_of(h, c, ds[0], e)
    if not me:
        return {"enough": False, "from": ds[0].isoformat(), "to": e.isoformat()}
    dd = me["dd"]
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    out = {"enough": True, "from": ds[0].isoformat(), "to": e.isoformat(), "maxdd": dd["size"], "peak": iso(dd["peak"]), "low": iso(dd["low"]),
           "recovered": iso(dd["recovered"]), "days": (dd["recovered"] - dd["peak"]).days if dd["recovered"] else None,
           "now": dd["now"], "inr": dd["size"] * value, "vol": me["vol"], "neg": me["neg"],
           **{k: {"date": me[k][0].isoformat(), "ret": me[k][1]} if me[k] else None for k in ("day", "week", "month")}}
    # like for like: everyone over the dates that the benchmark also covers
    s = max(ds[0], ref.first) if ref.first else ds[0]
    if (e - s).days >= MIN_RISK_DAYS:
        pick = lambda r: r and {"maxdd": r["dd"]["size"], "month": r["month"][1] if r["month"] else None, "neg": r["neg"], "vol": r["vol"]}  # noqa: E731
        mine, ps = pick(risk_of(h, c, s, e)), [x for q in peers if (x := pick(risk_of(h, q, s, e)))]
        out["compare"] = {"from": s.isoformat(), "fund": mine, "peers": len(ps),
                          "bench": pick(risk_of(h, ref.code, s, e)) if ref.code else None,
                          "median": {k: median([x[k] for x in ps]) for k in ("maxdd", "month", "neg", "vol")} if len(ps) >= MIN_PEERS else None}
    return out


def beat90(h, ref, c, e):
    """Share of all 90-day windows in which the fund beat its reference."""
    ds, won = [d for d in h.days(c)[0] if e - D(days=HISTORY_DAYS) <= d <= e], []
    for d in ds:
        s = d - D(days=90)
        if s >= ds[0] and (g := h.grow(c, s, d)) and (b := ref.grow(s, d)):
            won.append(_r(g, 6) > _r(b, 6))
    return sum(won) / len(won) if len(won) >= MIN_ROLLS else None


# ============================================================== facts
def facts(f, cfg, m):
    arb = "Arbitrage" in f["category"]
    hist = sorted(cfg.get("history", []), key=lambda x: x["date"])
    if cfg.get("factsheet_date") and not any(x["date"] == cfg["factsheet_date"] for x in hist):
        hist = hist + [{"date": cfg["factsheet_date"], **{k: cfg.get(k) for k in ("ytm_pct", "mod_duration_yrs", "avg_maturity_yrs", "expense_ratio_pct")}}]
    load = (f.get("switch") or {}).get("load") or {"tiers": [], "source": ""}
    out = {"arbitrage": arb, "sheet": cfg.get("factsheet_date"), "ytm": cfg.get("ytm_pct"), "duration": cfg.get("mod_duration_yrs"),
           "maturity": cfg.get("avg_maturity_yrs"), "expense": cfg.get("expense_ratio_pct"), "load": load,
           "settlement": next(t for k, t in SETTLEMENT if k in f["category"]), "history": hist}
    if arb:
        a = f.get("aum")
        out["aum"] = {"series": [[x["period"], x["aum_cr"]] for x in a["series"]], "qoq": a["qoq"], "yoy": a["yoy"], "rank": a["rank"], "count": a["count"]} if a else None
        left = m.get("fut_days", {})  # a yearly rate means little in a contract's last days
        s = {d: v for d, v in m.get("fut_ann_premium_pct", {}).items() if float(left.get(d, 0)) >= MIN_FUTURES_DAYS}
        d = max(s) if s else None
        t = m.get("treps", {})
        td = max(t) if t else None
        out["spread"] = {"date": d.isoformat(), "premium": float(s[d]), "treps": float(t[td]) if td else None} if d else None
    return out


# ========================================================= assessment
def assess(o, f, cfg, decisions):
    """Transparent rules. Each check is ok, watch or concern, with its reason.
    Never proposes an exit: only a decision recorded by a person does."""
    checks, na = [], []
    add = lambda k, s, t: checks.append({"name": k, "state": s, "text": t})  # noqa: E731
    pct = lambda x: f"{abs(x) * 100:.2f}%"  # noqa: E731
    r3 = [x for x in o["ranks"] if x["q"]][-12:]

    if len(r3) >= 6:
        low, top = sum(x["q"] == 4 for x in r3), sum(x["q"] <= 2 for x in r3)
        t = f"In the bottom quarter of similar funds in {low} of the last {len(r3)} months"
        if low >= len(r3) / 2:
            add("Peer ranking", "concern", t)
        elif low >= len(r3) / 3:
            add("Peer ranking", "watch", t)
        else:
            add("Peer ranking", "ok", f"In the top half of similar funds in {top} of the last {len(r3)} months" if top >= len(r3) / 2 else
                "Around the middle of similar funds" if not low else f"In the bottom quarter of similar funds in only {low} of the last {len(r3)} months")
    else:
        na.append("Peer ranking: fewer than 6 full months to compare")

    if o["ref"]["fit"] in ("official", "close") and (x := o["beat90"]) is not None:
        t = f"Beat its benchmark in {x * 100:.0f}% of 90-day periods"
        add("Benchmark", "watch" if x < 0.25 else "ok" if x >= 0.5 else "info", t)
    else:
        na.append("Benchmark: no close match available, so it is shown but not counted")

    k = (o["risk"] or {}).get("compare") or {}
    a, b = k.get("fund"), k.get("median")
    cash = any(x in o["category"] for x in CASH_LIKE)
    if a and b and b["maxdd"] is not None:
        gap = a["maxdd"] - b["maxdd"]
        if gap < -0.0025 and a["maxdd"] < 1.5 * b["maxdd"]:
            add("Downside", "watch", f"Deepest fall of {pct(a['maxdd'])}, against {pct(b['maxdd'])} for the middle fund")
        elif cash and a["neg"] and a["neg"] > max(0.02, 2 * (b["neg"] or 0)):
            add("Downside", "watch", f"Lost money in {a['neg'] * 100:.0f}% of weeks, unusual for this type of fund")
        else:
            add("Downside", "ok", f"Deepest fall of {pct(a['maxdd'])}, in line with similar funds" if a["maxdd"] <= -0.00005 else "No meaningful fall in value in the history on file")
    else:
        na.append("Downside: not enough history")

    drift = [re.sub(r"(\d{4})-(\d\d)-(\d\d)", lambda x: f"{int(x[3])} {dt.date(int(x[1]), int(x[2]), int(x[3])):%b %Y}", t).rstrip(".")
             for t in (f.get("drift") or {}).get("flags") or []]
    if (f.get("drift") or {}).get("duration") or "Arbitrage" in o["category"]:
        add("Fund character", "watch" if drift else "ok", drift[0] if drift else "No material change in how the fund invests")
    else:
        na.append("Fund character: awaiting factsheets")
    if o["facts"]["arbitrage"] and o["facts"].get("aum") and o["facts"]["aum"]["qoq"] is not None:
        q = o["facts"]["aum"]["qoq"]
        add("Fund size", "watch" if q <= -0.15 else "ok", f"Fund size {'fell' if q < 0 else 'grew'} {abs(q) * 100:.0f}% last quarter")
    for g in f.get("dash_flags", []):  # the same notes the Dashboard marks with *
        if not (drift and "interest-rate" in g["text"].lower()):  # already listed
            add("Recent alert", "concern" if g["level"] == "red" else "watch", g["text"])
    na.append("Fit with our objective and cash needs: these are not recorded yet, so a person must judge them")

    red = any(g["level"] == "red" for g in f.get("dash_flags", []))
    concern, watch = sum(c["state"] == "concern" for c in checks), sum(c["state"] == "watch" for c in checks)
    if o["stale"] or not any(c["name"] in ("Peer ranking", "Downside") for c in checks):
        state, label = "unknown", "Not assessed"
        why = "The fund's NAV is out of date" if o["stale"] else "Not enough history to assess this fund"
    elif red or concern >= 2 or (concern and watch >= 2):
        state, label, why = "review", "Review", None
    elif concern or watch:
        state, label, why = "watch", "Watch", None
    else:
        state, label, why = "keep", "Keep", None
    order = {"concern": 0, "watch": 1, "ok": 2, "info": 3}
    checks.sort(key=lambda c: order[c["state"]])
    good, bad = [c["text"] for c in checks if c["state"] == "ok"], [c["text"] for c in checks if c["state"] in ("watch", "concern")]
    reasons = good[:3] if state == "keep" else bad[:3] if state in ("watch", "review") else []
    if state == "watch" and len(reasons) < 3:
        reasons += [f"On the plus side: {t[0].lower() + t[1:]}" for t in good[:3 - len(reasons)]]
    dur = o["facts"]["duration"] or 0
    point = ("A rise in bond yields would lower the fund's value for a time" if dur >= 1 else
             "Returns depend on the futures premium, which can shrink" if o["facts"]["arbitrage"] else
             "Returns will follow short-term interest rates down if they fall")
    sw = f.get("switch_default") or {}
    manual = next((d for d in decisions if str(d.get("scheme_code")) == str(o["code"])), None)
    out = {"state": state, "label": label, "why": why, "reasons": reasons, "watchpoint": point, "date": o["asof"], "checks": checks,
           "not_checked": na, "switch": sw.get("text") if sw.get("status") == "consider" else None, "manual": None}
    if manual:
        out["manual"] = {k: manual.get(k) for k in ("title", "status", "type", "due", "date", "by", "note", "amount_inr")}
        if str(manual.get("type", "")).lower() == "exit" and str(manual.get("status", "pending")).lower() == "pending":
            out.update(state="exit", label="Exit proposed")
    return out


def build(store, h, ledgers, holdings_all, m, funds, peers_of, today, dash):
    pf = DB.Portfolio(store, ledgers, today)
    if not pf.asof:
        return []
    cfgs = {int(x["scheme_code"]): x for x in holdings_all.get("funds", [])}
    pf.led = {c: l for c, l in pf.led.items() if c not in pf.no_nav}
    flags = {x["code"]: x["flags"] for x in dash["funds"]}
    by = {f["code"]: f for f in funds}
    return [fund_page(pf, h, {**by[x["code"]], "dash_flags": flags[x["code"]]}, cfgs[x["code"]], m, dash["value"],
                      holdings_all.get("decisions", []), today) for x in dash["funds"] if x["code"] in by]
