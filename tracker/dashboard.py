"""Figures for the main Dashboard page. Definitions: docs/dashboard-calculations.md

Ledger      Every purchase and redemption, per fund, from the holdings file.
            Date and amount are enough: units are worked out from the NAV.
Value       Units held that day x that day's NAV.
Capital     Cost of the units still held, first in first out (FIFO).
Gain        End value - start value - money added + money taken out. So
            purchases and redemptions never count as gain or loss, and fund
            gains always add up to the portfolio gain.
Return      Gain / average capital at work on the days money was invested
            (Modified Dietz). Not annualised. Before tax.
"""

import bisect
import datetime as dt
import re
import statistics

D = dt.timedelta
PERIODS = ("1D", "1W", "1M", "FYTD", "ALL")
STALE_NAV_DAYS = 5      # a fund this far behind the others is carried forward and flagged
MAX_NAV_GAP = 7         # never value a holding on a NAV older than this
PRICE_TOLERANCE = 0.015  # transaction price vs that day's NAV (allows for exit load and stamp duty)
BUY = {"buy", "purchase", "switch_in"}
STAMP_DUTY = 0.00005     # 0.005%, taken from every purchase before units are allotted
SELL = {"sell", "redeem", "redemption", "switch_out"}


ALL_UNITS = float("inf")


# ============================================================ ledger
def applicable_nav(store, code, d, kind):
    """(allotment date, NAV) for a transaction made on d, by SEBI's rules for
    orders placed before the cut-off time. None if not published yet.

    Most funds: that day's closing NAV, or the next one if d is a holiday.
    Liquid and overnight funds: purchases get the previous day's NAV;
    redemptions get the NAV of the day before the next business day."""
    if store is None or code not in store.series:
        return None
    while d.weekday() > 4:
        d += D(days=1)
    cat = (store.schemes.get(code, {}).get("cat") or "").lower()
    if "liquid" in cat or "overnight" in cat:
        want = nav_day(store, code, d, kind)
        p = store.on(code, want, max_gap=4)
        return (d, p[1]) if p and store.latest(code)[0] >= want else None
    for i in range(MAX_NAV_GAP + 1):
        n = store.series[code].get(d + D(days=i))
        if n:
            return d + D(days=i), n
    return None


def nav_day(store, code, d, kind):
    """The day whose closing NAV prices a transaction allotted on d."""
    cat = (store.schemes.get(code, {}).get("cat") or "").lower()
    if "liquid" not in cat and "overnight" not in cat:
        return d
    if kind == "buy":
        return d - D(days=1)
    n = d + D(days=1)
    while n.weekday() > 4:
        n += D(days=1)
    return n - D(days=1)


class Ledger:
    """One fund's transactions, as running totals after each one."""

    def __init__(self, code, label, txs, dated=True):
        self.code, self.label, self.dated = code, label, dated
        self.issues = []
        order = {"buy": 0, "sell": 1}
        self.txs = sorted(txs, key=lambda t: (t["date"], order[t["type"]]))
        lots, units, bought, sold, realised = [], 0.0, 0.0, 0.0, 0.0
        self.dates, self.state = [], []
        for t in self.txs:
            if t["type"] == "buy":
                lots.append([t["date"], t["units"], t["amount"]])
                units += t["units"]; bought += t["amount"]
                t["gain"] = None
            else:
                if t["units"] == ALL_UNITS:
                    t["units"] = units
                    t["amount"] = t["amount"] or units * t["nav"]
                left = t["units"]
                if left > units * (1 + 1e-9) + 1e-6:
                    self.issues.append(f"{label}: redemption on {t['date']:%d %b %Y} is larger than the units held")
                    left = units
                units -= left; sold += t["amount"]; before = realised
                while left > 1e-9 and lots:
                    lot = lots[0]
                    take = min(left, lot[1]); cost = lot[2] * take / lot[1]
                    lot[1] -= take; lot[2] -= cost; left -= take; realised -= cost
                    if lot[1] <= 1e-9:
                        lots.pop(0)
                realised += t["amount"]; t["gain"] = realised - before
            if units < 1e-6:
                units, lots = 0.0, []
            snap = {"units": units, "cost": sum(l[2] for l in lots), "bought": bought, "sold": sold,
                    "realised": realised, "lots": [tuple(l) for l in lots]}
            if self.dates and self.dates[-1] == t["date"]:
                self.state[-1] = snap
            else:
                self.dates.append(t["date"]); self.state.append(snap)

    EMPTY = {"units": 0.0, "cost": 0.0, "bought": 0.0, "sold": 0.0, "realised": 0.0, "lots": []}

    def at(self, d):
        i = bisect.bisect_right(self.dates, d) - 1
        return self.state[i] if i >= 0 else self.EMPTY

    def flows(self, start, end):
        """Net money put in on each date in (start, end]."""
        out = {}
        for t in self.txs:
            if start < t["date"] <= end:
                out[t["date"]] = out.get(t["date"], 0.0) + (t["amount"] if t["type"] == "buy" else -t["amount"])
        return out


def read_ledger(cfg, first_nav=None, store=None):
    """Transactions from one fund entry: 'transactions', else 'lots', else a
    single purchase from units, cost_inr and purchase_date. Without units they
    are worked out from the amount and the NAV; units given are used as they are."""
    code, label = int(cfg["scheme_code"]), cfg.get("label") or str(cfg["scheme_code"])
    raw, dated = cfg.get("transactions"), True
    if raw is None:
        raw = _as_tx(cfg)
    txs, issues, waiting = [], [], []
    for t in raw:
        kind = str(t.get("type", "buy")).lower().replace(" ", "_")
        kind = "buy" if kind in BUY else "sell" if kind in SELL else None
        units, amount, nav = t.get("units"), t.get("amount_inr"), None
        sell_all = kind == "sell" and str(units).lower() == "all"
        if kind and t.get("date") and (sell_all or (not units and amount and float(amount) > 0)):
            d = dt.date.fromisoformat(t["date"])
            got = applicable_nav(store, code, d, kind)
            if got is None:
                waiting.append(f"{label}: the {'purchase' if kind == 'buy' else 'redemption'} on {d.day} {d:%b} will count once its NAV is published")
                continue
            t = {**t, "date": got[0].isoformat()}
            nav = got[1]
            units = ALL_UNITS if sell_all else float(amount) * (1 - STAMP_DUTY if kind == "buy" else 1) / nav
            amount = amount or 0
        units = float(units or 0)
        if kind is None or units <= 0 or amount is None or float(amount) < 0:
            issues.append(f"{label}: a transaction is incomplete and was left out")
            continue
        date = dt.date.fromisoformat(t["date"]) if t.get("date") else first_nav
        if not t.get("date"):
            dated = False
        if date is None:
            issues.append(f"{label}: no purchase date and no NAV history")
            continue
        txs.append({"date": date, "type": kind, "units": units, "amount": float(amount), "nav": nav})
    led = Ledger(code, label, txs, dated)
    led.issues = issues + led.issues
    led.waiting = waiting
    if not dated:
        led.issues.append(f"{label}: purchase date missing, so longer periods are approximate")
    return led


def split_holdings(holdings, store=None):
    """(holdings with active funds only, ledgers for every fund).

    The other pages expect units, cost and lots for funds held today, so
    those are worked out from the transactions and sold funds are dropped."""
    merged = {}
    for cfg in holdings.get("funds", []):
        code = int(cfg["scheme_code"])
        if code in merged:  # same fund entered twice: combine the transactions
            a, b = merged[code], cfg
            for x in (a, b):
                if x.get("transactions") is None:
                    x["transactions"] = _as_tx(x)
            a["transactions"] = a["transactions"] + b["transactions"]
        else:
            merged[code] = dict(cfg)
    active, ledgers = [], {}
    for code, cfg in merged.items():
        first = store.sorted(code)[0][0] if store and store.sorted(code)[0] else None
        led = read_ledger(cfg, first, store)
        ledgers[code] = led
        now = led.state[-1] if led.state else Ledger.EMPTY
        if now["units"] <= 0:
            continue
        if cfg.get("transactions") is not None or not cfg.get("units"):
            cfg = {k: v for k, v in cfg.items() if k != "transactions"}
            cfg.update(units=now["units"], cost_inr=now["cost"], purchase_date=now["lots"][0][0].isoformat(),
                       lots=[{"date": d.isoformat(), "units": u, "cost_inr": c} for d, u, c in now["lots"]])
        active.append(cfg)
    return {**holdings, "funds": active}, ledgers


def _as_tx(cfg):
    lots = cfg.get("lots") or [{"date": cfg.get("purchase_date"), "units": cfg.get("units"), "cost_inr": cfg.get("cost_inr", cfg.get("amount_inr"))}]
    return [{"date": l.get("date"), "type": "buy", "units": l.get("units"), "amount_inr": l.get("cost_inr", l.get("amount_inr"))}
            for l in lots if l.get("units") or l.get("cost_inr") or l.get("amount_inr")]


# ========================================================= valuation
class Portfolio:
    def __init__(self, store, ledgers, today):
        self.store, self.today = store, today
        self.led = {c: l for c, l in ledgers.items() if l.txs}
        self.issues = [i for l in ledgers.values() for i in l.issues]
        self.first = min((l.dates[0] for l in self.led.values()), default=None)
        self.stale, self.no_nav = [], []
        for l in self.led.values():  # catches typing mistakes in units or amounts
            for t in l.txs:
                n = store.on(l.code, t["date"], max_gap=4) if l.dated else None
                if n and t["units"] > 0 and abs(t["amount"] / t["units"] / n[1] - 1) > PRICE_TOLERANCE:
                    self.issues.append(f"{l.label}: the {'purchase' if t['type'] == 'buy' else 'redemption'} on "
                                       f"{t['date'].day} {t['date']:%b %Y} does not match that day's NAV; check units and amount")
        self.dates = self._dates()
        self.asof = self.dates[-1] if self.dates else None

    def held(self, d):
        return [c for c, l in self.led.items() if l.at(d)["units"] > 0]

    def _dates(self):
        """Days on which every fund held has published a NAV. Liquid funds
        publish on holidays too; those days are skipped so all funds are
        always compared over the same dates."""
        if not self.led:
            return []
        latest = {c: self.store.latest(c)[0] for c in self.led if self.store.latest(c)}
        now = [c for c, l in self.led.items() if l.state[-1]["units"] > 0]
        self.no_nav = [c for c in now if c not in latest]
        newest = max((latest[c] for c in now if c in latest), default=None)
        self.stale = [c for c in now if c in latest and (newest - latest[c]).days > STALE_NAV_DAYS]
        skip = set(self.stale) | set(self.no_nav)
        days = sorted({d for c in self.led for d in self.store.series.get(c, {}) if d >= self.first - D(days=6)})
        out = []
        for d in days:
            h = [c for c in self.held(d) if c not in self.no_nav]
            if h:
                ok = all(d in self.store.series[c] or (c in skip and d > latest[c]) for c in h if c in self.store.series)
            else:
                ok = d.weekday() < 5
            if ok:
                out.append(d)
        return out

    def nav(self, c, d):
        gap = 10000 if c in self.stale else MAX_NAV_GAP
        p = self.store.on(c, d, max_gap=gap)
        return p[1] if p else None

    def value(self, d, codes=None):
        """Value at close on d; None if any held fund cannot be priced."""
        tot = 0.0
        for c in (codes if codes is not None else self.led):
            u = self.led[c].at(d)["units"]
            if u > 0:
                n = self.nav(c, d)
                if n is None:
                    return None
                tot += u * n
        return tot

    def on_or_before(self, d):
        i = bisect.bisect_right(self.dates, d) - 1
        return self.dates[i] if i >= 0 else None

    # ---------------------------------------------------------- periods
    def start_of(self, label):
        """Date whose closing value the period is measured from. None if the
        NAV history does not reach back far enough."""
        a = self.asof
        if a is None:
            return None
        if label == "ALL":
            return self.first - D(days=1)
        if label == "1D":
            i = len(self.dates) - 2
            return self.dates[i] if i >= 0 else self.first - D(days=1)
        t = {"1W": a - D(days=7), "1M": a - D(days=30), "FYTD": fy_start(a)}[label]
        if t < self.first:
            return self.first - D(days=1)
        s = self.on_or_before(t)
        return s if s and (t - s).days <= MAX_NAV_GAP else None

    def measure(self, s, e, codes=None):
        """Gain and return over (s, e] for some or all funds."""
        codes = list(self.led) if codes is None else codes
        v0, v1 = self.value(s, codes), self.value(e, codes)
        if v0 is None or v1 is None:
            return None
        flows = {}
        for c in codes:
            for d, f in self.led[c].flows(s, e).items():
                flows[d] = flows.get(d, 0.0) + f
        net = sum(flows.values())
        gain = v1 - v0 - net
        cap, avg, first = v0, average_capital(self, codes, s, e, v0, flows), None
        d = s
        while d <= e and first is None:  # first day with money in the fund(s)
            if any(self.led[c].at(d)["units"] > 0 for c in codes):
                first = d
            d += D(days=1)
        return {"gain": gain, "ret": gain / avg if avg and avg > 0 else None, "avg": avg, "start_value": cap,
                "end_value": v1, "net_flow": net, "from": first, "to": e}


def average_capital(pf, codes, s, e, v0, flows):
    """Start value plus net money added, averaged over the days invested."""
    tot, n, cap, d = 0.0, 0, v0, s
    while d < e:
        cap += flows.get(d, 0.0) if d > s else 0.0
        if any(pf.led[c].at(d)["units"] > 0 for c in codes):
            tot += cap; n += 1
        d += D(days=1)
    if n:
        return tot / n
    added = sum(f for f in flows.values() if f > 0)  # bought on the last day itself
    return added or None


def fy_start(d):
    """31 March: the close the Indian financial year is measured from."""
    return dt.date(d.year if d.month >= 4 else d.year - 1, 3, 31)


# ============================================================ charts
def portfolio_series(pf):
    """[date, value, capital invested, gain since inception] per valuation date."""
    out, gone = [], True
    for d in pf.dates:
        st = [l.at(d) for l in pf.led.values()]
        if not any(x["units"] > 0 for x in st):
            if out and not gone:  # one zero point where the last holding was sold
                out.append([d.isoformat(), 0, 0, round(sum(x["sold"] - x["bought"] for x in st))])
            gone = True
            continue
        gone = False
        v = pf.value(d)
        if v is None:
            continue
        out.append([d.isoformat(), round(v), round(sum(x["cost"] for x in st)),
                    round(v + sum(x["sold"] - x["bought"] for x in st))])
    return out


def fd_gains(rate, s, v0, flows, days):
    """What the same money would have earned in a fixed deposit at `rate` % a
    year, compounded quarterly: v0 from date s, and every purchase or redemption
    after s on its own date. One figure per day in `days`, before tax."""
    grow = lambda a, b: (1 + rate / 400) ** (4 * (b - a).days / 365) - 1  # noqa: E731
    return [round(v0 * grow(s, t) + sum(f * grow(d, t) for d, f in flows.items() if s < d <= t)) for t in days]


# ======================================================= explanation
def money(v):
    a = abs(v)
    if a >= 1e7:
        return f"₹{a / 1e7:.2f} Cr"
    if a >= 1e5:
        return f"₹{a / 1e5:.2f} L"
    return f"₹{round(a, -2) if a >= 1000 else round(a):,.0f}"


TENORS = ((2.5, "te_y2", "2-year"), (4.0, "te_y3", "3-year"), (7.0, "te_y5", "5-year"), (99, "te_y10", "10-year"))


def yield_change(m, key, label, s, e, whole):
    """Change in percentage points over (s, e]. From stored readings if there
    are readings close to both dates; else TradingEconomics' own published
    day or month change, when the fund was held for the whole period."""
    obs = m.get(key, {})
    ds = sorted(obs)

    def near(d, back):
        i = bisect.bisect_right(ds, d) - 1
        return ds[i] if i >= 0 and (d - ds[i]).days <= back else None
    a, b = near(s, 3), near(e, 3)
    if a and b and a < b:
        return float(obs[b]) - float(obs[a])
    pub = {"1D": ("_d", 0), "1M": ("_m", 3)}.get(label)
    if pub and whole:
        got = [d for d in m.get(key + pub[0], {}) if abs((d - e).days) <= pub[1]]
        if got:
            return float(m[key + pub[0]][min(got, key=lambda d: abs((d - e).days))])
    return None


def legs(pf, c, s, e):
    """The fund's money over (s, e] as [(day priced, rupees in, rupees put to
    work)], so the same money can be run through another fund. Redemptions are
    negative. Purchases lose stamp duty, as any fund purchase would."""
    v0 = pf.value(s, [c])
    out = [(s, v0, v0)] if v0 else []
    for t in pf.led[c].txs:
        if s < t["date"] <= e:
            d = min(nav_day(pf.store, c, t["date"], t["type"]), e)
            x = t["amount"] if t["type"] == "buy" else -t["amount"]
            out.append((d, x, x * (1 - STAMP_DUTY) if t["type"] == "buy" else x))
    return out


def peer_gain(pf, peers, c, s, e):
    """What the same money, on the same dates, would have gained in the
    category's median fund."""
    def med(d):
        rs = []
        for p in peers:
            a, b = pf.store.on(p, d, max_gap=4), pf.store.on(p, e, max_gap=4)
            if a and b:
                rs.append(b[1] / a[1] - 1)
        return statistics.median(rs) if len(rs) >= 3 else None
    tot, seen = 0.0, {}
    for d, x, w in legs(pf, c, s, e):
        r = seen[d] if d in seen else seen.setdefault(d, med(d))
        if r is None:
            return None
        tot += w * (1 + r) - x
    return tot


def attribute(pf, funds_cfg, m, peers_of, label, s, e, rows):
    """Estimated drivers of the gain. Every part is an estimate and labelled so."""
    interest = rate = gain_i = peer = peer_base = 0.0
    rate_known, tenor, gaps, no_ytm = True, None, [], False
    for r in rows:
        c = r["code"]; cfg = funds_cfg.get(c, {})
        if r["gain"] is None:
            continue
        dur, ytm = float(cfg.get("mod_duration_yrs") or 0), cfg.get("ytm_pct")
        first = max(s, dt.date.fromisoformat(r["from"]))
        days = (e - first).days
        if ytm is not None and r["avg"]:
            interest += r["avg"] * (ytm - (cfg.get("expense_ratio_pct") or 0)) / 100 * days / 365
            gain_i += r["gain"]
            if dur >= 1:
                key, name = next((k, n) for lim, k, n in TENORS if dur < lim)
                dy = yield_change(m, key, label, first, e, first == s)
                if dy is None:
                    rate_known = False
                else:
                    x = -dur * dy / 100 * r["avg"]
                    rate += x
                    if tenor is None or abs(x) > tenor[0]:
                        tenor = (abs(x), name, dy)
        elif ytm is None and "arbitrage" not in (pf.store.schemes.get(c, {}).get("cat") or "").lower():
            no_ytm = True
        pg = peer_gain(pf, peers_of(c), c, s, e)
        if pg is not None:
            peer += pg; peer_base += r["gain"]; gaps.append((r["gain"] - pg, r["name"]))
    return {"interest": 0.0 if no_ytm else interest, "rate": rate if rate_known else None, "tenor": tenor, "gain_i": gain_i,
            "peer": peer if gaps else None, "peer_gap": peer_base - peer if gaps else None,
            "gaps": sorted(gaps, key=lambda g: -abs(g[0]))}


def explain(label, total, a):
    """One or two sentences, built only from the estimates in attribute()."""
    if total is None:
        return None
    out = []
    if label in ("1D", "1W", "1M") and a["interest"] > 0:
        i, spread = a["interest"], total - a["gain_i"]  # spread: funds with no interest rate, i.e. arbitrage
        floor = max(2000.0, 0.1 * max(i, abs(a["rate"] or 0), abs(spread)))
        parts = [(i, f"estimated interest of {money(i)}")]
        if abs(spread) >= floor:
            parts.append((spread, f"arbitrage {'gains' if spread > 0 else 'losses'} of {money(spread)}"))
        other = a["gain_i"] - i - (a["rate"] or 0)
        if a["rate"] is not None:
            if abs(a["rate"]) >= floor:
                move = "rising" if a["rate"] < 0 else "falling"
                parts.append((a["rate"], f"{move} government bond yields (about {money(a['rate'])})"))
        elif abs(other) >= floor:  # yields not known for these dates: do not name a cause
            parts.append((other, f"bond price {'gains' if other > 0 else 'falls'} of about {money(other)}"))
            other = 0.0
        up, down = [p for p in parts if p[0] > 0], [p for p in parts if p[0] < 0]
        text = " and ".join(p[1] for p in up) if len(up) < 3 else f"{up[0][1]}, {up[1][1]} and {up[2][1]}"
        if down:
            x = -sum(p[0] for p in down) / sum(p[0] for p in up)
            how = "outweighed" if x > 1 else "mostly offset" if x >= 0.5 else "partly offset"
            text += f" {'was' if len(up) == 1 else 'were'} {how} by " + " and ".join(p[1] for p in down)
        else:
            text += " drove the gain"
        out.append(text[0].upper() + text[1:] + ".")
        big = a["gaps"][0] if a["gaps"] else None
        if big and abs(big[0]) >= floor * 1.5:
            out.append(f"{big[1]} {'beat' if big[0] > 0 else 'lagged'} similar funds by about {money(big[0])}.")
        elif abs(other) >= floor * 1.5:
            out.append(f"The actual result was about {money(other)} {'higher' if other > 0 else 'lower'} than these estimates.")
        elif a["peer_gap"] is not None:
            out.append("Funds moved in line with similar funds.")
    elif a["peer"] is not None:
        g = a["peer_gap"]
        if abs(g) < max(2000.0, abs(total) * 0.03):
            out.append(f"In line with similar funds, which would have {'earned' if a['peer'] >= 0 else 'lost'} about {money(a['peer'])} on the same money.")
        else:
            out.append(f"Similar funds would have {'earned' if a['peer'] >= 0 else 'lost'} about {money(a['peer'])} on the same money; "
                       f"ours {'did better' if g > 0 else 'fell short'} by about {money(g)}.")
            big = a["gaps"][0]
            if len(a["gaps"]) > 1 and (big[0] > 0) == (g > 0):
                out.append(f"{big[1]} made the biggest difference.")
    return " ".join(out[:2]) or None


# ============================================================ status
# Only lasting or unusual conditions count; a weak month alone does not. In order of display.
WATCH = (("weeks in a row", "behind similar funds for several weeks"), ("Style drift", "interest-rate risk has changed"),
         ("AUM fell", "fund size fell sharply"), ("Unusual day", "unusual move on the latest day"),
         ("Risk is rising", "the size of a possible bad month has grown"), ("not updated since", "NAV is late"))


def fund_flags(alerts, active):
    """{fund name: [{level, text}]} in plain words, for the fund table. 'Book' is the whole portfolio."""
    out = {}
    for a in alerts:
        if a["level"] == "red" and a["fund"] in active:
            out.setdefault(a["fund"], []).append({"level": "red", "text": a["text"]})
    for pat, plain in WATCH:
        for a in alerts:
            if a["level"] == "amber" and (a["fund"] in active or a["fund"] == "Book") and pat in a["text"]:
                n = re.search(r"(\d+) weeks in a row", a["text"])
                text = f"Earned less than similar funds {n.group(1)} weeks in a row" if n else plain[0].upper() + plain[1:]
                out.setdefault(a["fund"], []).append({"level": "amber", "text": text})
    return out


def status(pf, alerts, decisions):
    """Worst condition wins. Never healthy when the data cannot support it."""
    pend = [d for d in decisions if str(d.get("status", "pending")).lower() == "pending"]
    active = {l.label for l in pf.led.values() if l.state[-1]["units"] > 0}
    red = [a for a in alerts if a["level"] == "red" and a["fund"] in active]
    if red:
        return {"state": "review", "label": "Review required", "reason": f"{red[0]['fund']}: {red[0]['text']}", "fund": red[0]["fund"], "count": len(red)}
    if pend:
        d = sorted(pend, key=lambda x: x.get("due") or "9999")[0]
        bits = [d.get("title") or "Decision needed"]
        if d.get("amount_inr"):
            bits.append(money(float(d["amount_inr"])))
        if d.get("due"):
            x = dt.date.fromisoformat(d["due"])
            bits.append(f"{'overdue since' if x < pf.today else 'by'} {x.day} {x:%b}")
        return {"state": "decision", "label": "Decision pending", "reason": " · ".join(bits), "count": len(pend)}
    if not active:
        return {"state": "none", "label": "No active investments", "reason": None}
    names = {c: l.label for c, l in pf.led.items()}
    bad = [f"no NAV found for {names[c]}" for c in pf.no_nav] + [f"{names[c]} NAV is out of date" for c in pf.stale]
    if pf.asof is None or (pf.today - pf.asof).days > STALE_NAV_DAYS:
        bad.append("NAVs are out of date")
    bad += [i for i in pf.issues]
    if bad:
        return {"state": "unknown", "label": "Status unavailable", "reason": bad[0][0].upper() + bad[0][1:], "count": len(bad)}
    watch = fund_flags(alerts, active)
    if watch:
        # each fund's reason is shown beside the fund; only a whole-portfolio reason belongs here
        book = watch.get("Book")
        return {"state": "watch", "label": "Under observation", "reason": book[0]["text"] if book else None, "count": len(watch)}
    return {"state": "ok", "label": "No action required", "reason": None}


# ============================================================ market
MARKET = (("treps", "Overnight TREPS", "rate", "RBI"), ("te_y2", "India 2Y G-Sec", "rate", "TradingEconomics"),
          ("te_y3", "India 3Y G-Sec", "rate", "TradingEconomics"), ("te_y5", "India 5Y G-Sec", "rate", "TradingEconomics"),
          ("te_y10", "India 10Y G-Sec", "rate", "TradingEconomics"), ("usdinr", "USD/INR", "inr", "Yahoo Finance"),
          ("brent", "Brent crude", "usd", "Yahoo Finance"))
STALE_MARKET_DAYS = 5


def market_rows(m, today):
    """Latest reading and its change from the previous reading: bps for rates,
    % for prices. Always one day, whatever period the page shows."""
    out = []
    for key, name, kind, source in MARKET:
        obs = {d: float(v) for d, v in m.get(key, {}).items()}
        row = {"key": key, "name": name, "kind": kind, "source": source, "value": None, "date": None, "changes": {"1D": None}}
        out.append(row)
        if not obs:
            continue
        ds = sorted(obs); e = ds[-1]
        row.update(value=obs[e], date=e.isoformat(), stale=(today - e).days > STALE_MARKET_DAYS)
        row["month"] = [[x.isoformat(), obs[x]] for x in ds if (e - x).days <= 40]  # for the card's graph
        ago = level_month_ago(m, key, obs, e)
        if ago is not None:
            row["month_ago"] = ago
        if key == "treps" and m.get("repo"):
            row["repo"] = steps(m["repo"], dt.date.fromisoformat(row["month"][0][0]), e)
        got = m.get(key + "_d", {}).get(e)
        if got is not None:  # change as published by the source
            row["changes"]["1D"] = {"chg": round(float(got) * 100, 1), "basis": "published"}
        elif len(ds) > 1 and (e - ds[-2]).days <= 5:
            s = ds[-2]
            c = (obs[e] - obs[s]) * 100 if kind == "rate" else (obs[e] / obs[s] - 1) * 100
            row["changes"]["1D"] = {"chg": round(c, 1 if kind == "rate" else 2), "from": s.isoformat(), "basis": "readings"}
            if kind != "rate":
                row["changes"]["1D"]["was"] = obs[s]  # the page shows the move in rupees or dollars too
    out.insert(1 + [r["key"] for r in out].index("te_y10"), curve_row(m, {r["key"]: r for r in out}))
    return out


def level_month_ago(m, key, obs, e):
    """A G-Sec yield a month before e: our own reading, the one its graph starts
    from, else worked out from the one-month change the source publishes."""
    ago = m.get(key + "_m", {}).get(e)
    if ago is None:
        return None
    then = max((d for d in obs if d <= month_back(e)), default=None)
    return obs[then] if then and (month_back(e) - then).days <= 5 else round(obs[e] - float(ago), 3)


def month_back(d):
    """The same day a month earlier, or that month's last day."""
    y, mo = (d.year, d.month - 1) if d.month > 1 else (d.year - 1, 12)
    return min(dt.date(y, mo, 1) + D(days=d.day - 1), dt.date(d.year, d.month, 1) - D(days=1))


def steps(series, start, end):
    """[[date, rate], ...]: the rate in force on `start`, then each change up to `end`."""
    out = []
    for d in sorted(x for x in series if x <= end):
        v = float(series[d])
        if d <= start:
            out = [[start.isoformat(), v]]
        elif not out or v != out[-1][1]:
            out.append([d.isoformat(), v])
    return out


def curve_row(m, rows):
    """How much more a 10-year G-Sec yields than a 2-year one, in bps, with
    the four yields now and a month ago for its graph."""
    row = {"key": "curve", "name": "10Y–2Y G-Sec gap", "kind": "gap", "source": "TradingEconomics", "value": None, "date": None, "changes": {"1D": None}}
    obs = {y: {d: float(v) for d, v in m.get(f"te_y{y}", {}).items()} for y in (2, 3, 5, 10)}
    both = set(obs[2]) & set(obs[10])  # the source can publish one tenor hours before another
    if not both:
        return row
    e = max(both)
    newest = max(dt.date.fromisoformat(rows[k]["date"]) for k in ("te_y2", "te_y10"))
    if (newest - e).days > STALE_MARKET_DAYS:
        return row
    row.update(value=round((obs[10][e] - obs[2][e]) * 100, 1), date=e.isoformat(), stale=rows["te_y10"]["stale"])
    da, db = m.get("te_y2_d", {}).get(e), m.get("te_y10_d", {}).get(e)
    if da is not None and db is not None:
        row["changes"]["1D"] = {"chg": round((float(db) - float(da)) * 100, 1), "basis": "published"}
    pts = [[y, o[e], ago] for y, o in obs.items() if e in o and (ago := level_month_ago(m, f"te_y{y}", o, e)) is not None]
    if len(pts) == 4:
        row["curve"] = pts
    return row


# ============================================================== build
def build(store, ledgers, holdings_all, m, alerts, peers_of, today, source_ok=None):
    pf = Portfolio(store, ledgers, today)
    cfg = {int(f["scheme_code"]): f for f in holdings_all.get("funds", [])}
    decisions = holdings_all.get("decisions", [])
    e = pf.asof
    out = {"asof": e.isoformat() if e else None, "first": pf.first.isoformat() if pf.first else None,
           "sources": source_ok or {}, "market": market_rows(m, today), "periods": {}, "funds": [],
           "status": status(pf, alerts, decisions), "issues": list(pf.issues), "value": 0, "capital": 0,
           "contributed": 0, "withdrawn": 0, "realised": 0, "series": [], "flows": []}
    out["issues"] += [w for l in ledgers.values() for w in l.waiting]
    out["issues"] += [f"No NAV found for {pf.led[c].label}; it is not included" for c in pf.no_nav]
    out["issues"] += [f"{pf.led[c].label}: latest NAV is from {store.latest(c)[0]:%d %b %Y}" for c in pf.stale]
    if not e:
        return out
    late = [t for l in pf.led.values() for t in l.txs if t["date"] > e]
    if late:
        out["issues"].append(f"{len(late)} transaction{'s' if len(late) > 1 else ''} after {e.day} {e:%b} will count once NAVs are published")
    codes = [c for c in pf.led if c not in pf.no_nav]
    pf.led = {c: pf.led[c] for c in codes}
    st = {c: l.at(e) for c, l in pf.led.items()}
    active = sorted((c for c in codes if st[c]["units"] > 0), key=lambda c: -pf.value(e, [c]))
    out.update(value=pf.value(e), capital=sum(x["cost"] for x in st.values()), contributed=sum(x["bought"] for x in st.values()),
               withdrawn=sum(x["sold"] for x in st.values()), realised=sum(x["realised"] for x in st.values()))
    out["series"] = portfolio_series(pf)
    flags = fund_flags(alerts, {pf.led[c].label for c in active})
    flows = {}
    for l in pf.led.values():
        for d, f in l.flows(dt.date.min, e).items():
            flows[d] = flows.get(d, 0.0) + f
    out["flows"] = [[d.isoformat(), round(f)] for d, f in sorted(flows.items()) if abs(f) >= 1]
    rate = out["fd_rate"] = holdings_all.get("fd_rate")  # % a year, set in the holdings file
    out["funds"] = [{"code": c, "name": pf.led[c].label, "value": pf.value(e, [c]), "capital": st[c]["cost"], "periods": {},
                     "flags": flags.get(pf.led[c].label, [])} for c in active]
    for p in PERIODS:
        s = pf.start_of(p)
        tot = pf.measure(s, e) if s else None
        if not tot:
            out["periods"][p] = None
            for f in out["funds"]:
                f["periods"][p] = None
            continue
        rows, closed = [], 0.0
        for c in codes:
            r = pf.measure(s, e, [c])
            if c in active:
                f = next(x for x in out["funds"] if x["code"] == c)
                f["periods"][p] = {"gain": r["gain"], "ret": r["ret"], "from": r["from"].isoformat(),
                                   "partial": r["from"] > s and p != "ALL"}
            else:
                closed += r["gain"]
            if r["from"]:
                rows.append({"code": c, "name": pf.led[c].label, "gain": r["gain"], "avg": r["avg"], "from": r["from"].isoformat()})
        a = attribute(pf, cfg, m, peers_of, p, s, e, rows) if rows else None
        out["periods"][p] = {"gain": tot["gain"], "ret": tot["ret"], "from": (tot["from"] or s).isoformat(), "to": e.isoformat(),
                             "net_flow": tot["net_flow"], "start_value": tot["start_value"], "closed_gain": closed,
                             "explain": explain(p, tot["gain"], a) if a else None}
        if rate:  # one figure for each day the page draws
            x = out["periods"][p]
            x["fd"] = fd_gains(rate, s, tot["start_value"], flows, [dt.date.fromisoformat(r[0]) for r in out["series"] if x["from"] <= r[0] <= x["to"]])
    return out
