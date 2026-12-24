"""Daily values of the funds' official benchmark indices.

NSE    Its daily index file gives the closing value.
AMFI   Its fund performance page gives each benchmark's unrounded returns over
       six periods. Together they fix the daily value, and each checks the
       others. The level is arbitrary (starts at 1000); only growth is used.

The values are index owners' data, so data/index_levels.csv is git-ignored. In
GitHub Actions it is kept in the build cache and downloaded again if lost.
"""

import collections
import csv
import datetime as dt
import json
import math
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import sources as S

D = dt.timedelta
FILE = "index_levels.csv"
AMFI = "https://www.amfiindia.com/gateway/pollingsebi/api/amfi/fundperformance"
AMFI_PAGE = "https://www.amfiindia.com/polling/amfi/fund-performance"
NSE = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{:%d%m%Y}.csv"
# Collected whatever is held. AMFI: its category number. NSE: the name in its file.
AMFI_INDICES = {
    "CRISIL Money Market A-I Index": 17, "NIFTY Money Market Index A-I": 17,
    "CRISIL Ultra Short Duration Debt A-I Index": 19, "NIFTY Ultra Short Duration Debt Index A-I": 19,
    "CRISIL Liquid Debt A-I Index": 20, "NIFTY Liquid Index A-I": 20,
}
NSE_INDICES = {"NIFTY 50 Arbitrage Index": "Nifty 50 Arbitrage", "NIFTY 1D Rate Index": "Nifty 1D Rate Index"}
RECHECK = 10       # days looked at again on every run, as AMFI publishes late
AGREE = 2e-5       # two published returns must agree this closely on a value, else the day is left out
PERIODS = (("return7DaysBenchmark", 7, 0), ("return15DaysBenchmark", 15, 0), ("return1MonthBenchmark", 0, 1),
           ("return3MonthBenchmark", 0, 3), ("return6MonthBenchmark", 0, 6), ("return1YearBenchmark", 0, 12))
WORKERS = 4


def load(data):
    out = {}
    p = data / FILE
    if p.exists():
        with p.open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                out.setdefault(r["index"], {})[dt.date.fromisoformat(r["date"])] = float(r["value"])
    return out


def save(data, levels):
    with (data / FILE).open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["date", "index", "value"])
        w.writerows([d.isoformat(), n, round(v, 6)] for n in sorted(levels) for d, v in sorted(levels[n].items()))


def _fetch(req):
    """Body, None if the page does not exist (a holiday). Raises after three tries."""
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except Exception as e:  # noqa: BLE001
            err = e
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(str(err))


def months_back(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 - n, 12)
    return min(dt.date(y, m + 1, 1) + D(days=d.day - 1), (dt.date(y + (m == 11), (m + 1) % 12 + 1, 1) - D(days=1)))


def amfi_day(sub, d):
    """{index: {earlier day: log growth since}} on one day."""
    body = json.dumps({"maturityType": 1, "category": 2, "subCategory": sub, "mfid": 0, "reportDate": f"{d:%d-%b-%Y}"}).encode()
    raw = _fetch(urllib.request.Request(AMFI, data=body, headers={"User-Agent": S.UA, "Content-Type": "application/json", "Referer": AMFI_PAGE}))
    return read_amfi((json.loads(raw).get("data") or []) if raw else [], d)


def read_amfi(rows, d):
    """Funds sharing an index sometimes report a different figure for it; the
    most common one is used. Under a year the figures are simple yearly rates."""
    out = {}
    for name in AMFI_INDICES:
        mine = [r for r in rows if " ".join((r.get("benchmark") or "").split()).lower() == name.lower() and r.get("navDate") == f"{d:%d-%b-%Y}"]
        for key, n, m in PERIODS:
            xs = [r[key] for r in mine if r.get(key) is not None]
            if xs:
                top = collections.Counter(round(x, 4) for x in xs).most_common(1)[0][0]
                x = next(x for x in xs if round(x, 4) == top) / 100
                ref = months_back(d, m) if m else d - D(days=n)
                out.setdefault(name, {})[ref] = math.log(1 + x * (1 if m == 12 else (d - ref).days / 365))
    return out


def nse_day(d):
    raw = _fetch(urllib.request.Request(NSE.format(d), headers={"User-Agent": S.UA}))
    if not raw:
        return {}
    rows = {r["Index Name"].strip().lower(): r["Closing Index Value"] for r in csv.DictReader(raw.decode("utf-8", "ignore").splitlines())}
    out = {}
    for name, key in NSE_INDICES.items():
        try:
            out[name] = float(rows[key.lower()])
        except (KeyError, ValueError):
            pass
    return out


def chain(known, seen):
    """Values on the days in seen, given those already known. Each day settles
    on the middle of what all its published returns imply."""
    links = collections.defaultdict(list)
    for d, g in seen.items():
        for ref, x in g.items():
            links[d].append((ref, x)); links[ref].append((d, -x))
    v = {d: math.log(x) for d, x in known.items()} or ({max(seen): math.log(1000)} if seen else {})
    fixed, todo = set(known), collections.deque(sorted(v, reverse=True))
    while todo:
        a = todo.popleft()
        for b, x in links[a]:
            if b not in v:
                v[b] = v[a] - x; todo.append(b)
    free = sorted(d for d in v if d not in fixed and links[d])
    for _ in range(200):
        move = 0
        for d in free:
            new = statistics.median(v[r] + x for r, x in links[d])
            move = max(move, abs(new - v[d])); v[d] = new
        if move < 1e-9:
            break
    good = {d for d in seen if d in v and sum(abs(v[r] + x - v[d]) < AGREE for r, x in links[d]) >= 2}
    return {**known, **{d: math.exp(v[d]) for d in good if d not in fixed}}, sorted(set(seen) - good)


def collect(data, today, history_days):
    """Bring the stored values up to date. Returns {index: values}."""
    levels = load(data)
    first = today - D(days=history_days)

    def days(names):
        have = [max(levels[n]) for n in names if levels.get(n)]
        start = max(first, min(have) - D(days=RECHECK)) if len(have) == len(names) else first
        return [start + D(days=i) for i in range((today - start).days + 1) if (start + D(days=i)).weekday() < 5]

    jobs = [("nse", None, d) for d in days(list(NSE_INDICES))]
    for sub in sorted(set(AMFI_INDICES.values())):
        jobs += [("amfi", sub, d) for d in days([n for n, s in AMFI_INDICES.items() if s == sub])]

    def one(j):
        try:
            return nse_day(j[2]) if j[0] == "nse" else amfi_day(j[1], j[2])
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(WORKERS) as ex:
        got = list(zip(jobs, ex.map(one, jobs)))
    for src, sub in sorted({j[:2] for j in jobs}, key=str):
        part = [(j[2], r) for j, r in got if j[:2] == (src, sub)]
        failed = sum(r is None for _, r in part)
        if failed > 0.05 * len(part):
            S.warn(f"Benchmark indices ({src} {sub or ''}): {failed} of {len(part)} days could not be read; tried again next time")
            continue
        for name in (NSE_INDICES if src == "nse" else [n for n, s in AMFI_INDICES.items() if s == sub]):
            seen = {d: r[name] for d, r in part if r and name in r}
            if src == "nse":
                levels.setdefault(name, {}).update(seen)
            else:
                since = min((j[2] for j in jobs if j[:2] == (src, sub)))  # recent days are worked out afresh
                levels[name], bad = chain({d: x for d, x in levels.get(name, {}).items() if d < since}, seen)
                if bad:
                    print(f"{name}: {len(bad)} days left out, figures disagree")
    levels = {n: {d: x for d, x in s.items() if d >= first} for n, s in levels.items() if s}
    save(data, levels)
    return levels
