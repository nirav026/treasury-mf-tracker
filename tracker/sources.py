"""Fetchers for each data source. Every fetcher fails softly: it returns
None or an empty list and records a warning, so one broken source never
stops the daily build."""

import csv
import datetime as dt
import html
import io
import json
import re
import time
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
WARNINGS: list[str] = []


def warn(msg: str) -> None:
    print("WARNING:", msg)
    WARNINGS.append(msg)


def get(url: str, timeout: int = 90, tries: int = 3, headers: dict | None = None) -> bytes:
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"{url}: {last}")


def text_of(html_bytes: bytes) -> str:
    t = re.sub(r"<[^>]+>", " ", html_bytes.decode("utf-8", "ignore"))
    return html.unescape(re.sub(r"\s+", " ", t))


# --------------------------------------------------------------------- AMFI
AMFI_NAVALL = "https://portal.amfiindia.com/spages/NAVAll.txt"
AMFI_HIST = ("https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx"
             "?tp=1&frmdt={f}&todt={t}")


def _amfi_date(s: str) -> dt.date | None:
    try:
        return dt.datetime.strptime(s.strip(), "%d-%b-%Y").date()
    except ValueError:
        return None


# AMFI still files many live schemes under pre-2018 category names. Map
# them to the SEBI category so peer groups are complete.
OLD_TO_SEBI = {
    "Short Term Fund": "Short Duration Fund",
    "Ultra Short Term Fund": "Ultra Short Duration Fund",
    "Ultra Short to Short Term Fund": "Low Duration Fund",
    "Medium Term Fund": "Medium Duration Fund",
    "Medium to Long Term Fund": "Medium to Long Duration Fund",
    "Long Term Fund": "Long Duration Fund",
    "Dynamic Term Fund": "Dynamic Bond",
    "Banking and PSU Debt Fund": "Banking and PSU Fund",
    "Floating Interest Rates Fund": "Floater Fund",
    "10-year Constant Maturity Gilt Fund": "Gilt Fund with 10 year Constant Duration",
}


def canon_cat(header: str) -> str:
    h = re.sub(r"\s+", " ", header).strip()
    if " - " not in h:
        return h
    group, name = h.split(" - ", 1)
    name = name.strip()
    if "Debt" in group or "Income" in group:
        return "Debt Scheme - " + OLD_TO_SEBI.get(name, name)
    if "Hybrid" in group:
        return "Hybrid Scheme - " + name
    if "Equity" in group:
        return "Equity Scheme - " + name
    return h


def parse_amfi(text: str):
    """Yield dicts from either the NAVAll file or the history report.
    The category comes from the 'Open Ended Schemes(...)' header lines."""
    cat = None
    amc = ""
    cols = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("Scheme Code;"):
            cols = [c.strip().lower() for c in line.split(";")]
            continue
        m = re.match(r"^(Open Ended Schemes|Close Ended Schemes|Interval Fund Schemes)\s*\((.*)\)\s*$", line)
        if m:
            cat = canon_cat(m.group(2))
            continue
        parts = line.split(";")
        if len(parts) == 1 and "Mutual Fund" in line:
            amc = line  # AMC name line, e.g. "HDFC Mutual Fund"
            continue
        if cols is None or len(parts) != len(cols) or not parts[0].strip().isdigit():
            continue
        row = dict(zip(cols, parts))
        try:
            nav = float(row.get("net asset value", ""))
        except ValueError:
            continue
        d = _amfi_date(row.get("date", ""))
        if not d or nav <= 0:
            continue
        yield {
            "code": int(parts[0]),
            "name": row.get("scheme name", "").strip(),
            "plan": row.get("plan", "").strip(),
            "option": row.get("option", "").strip(),
            "nav": nav,
            "date": d,
            "cat": cat or "",
            "amc": amc,
        }


def amfi_latest():
    try:
        return list(parse_amfi(get(AMFI_NAVALL).decode("utf-8", "ignore")))
    except Exception as e:  # noqa: BLE001
        warn(f"AMFI daily NAV file failed: {e}")
        return []


def amfi_history(start: dt.date, end: dt.date):
    url = AMFI_HIST.format(f=start.strftime("%d-%b-%Y"), t=end.strftime("%d-%b-%Y"))
    try:
        return list(parse_amfi(get(url, timeout=180).decode("utf-8", "ignore")))
    except Exception as e:  # noqa: BLE001
        warn(f"AMFI NAV history {start}..{end} failed: {e}")
        return []


# -------------------------------------------------------------- 10Y G-sec
def gsec_10y():
    """India 10-year benchmark yield from CNBC's public quote feed
    (unofficial; FBIL's free data runs about a week behind)."""
    url = ("https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
           "?symbols=IN10Y&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json")
    try:
        q = json.loads(get(url))["FormattedQuoteResult"]["FormattedQuote"][0]
        val = float(str(q["last"]).rstrip("%"))
        when = dt.datetime.fromisoformat(q["last_time"][:19]).date()
        return {"date": when, "value": val}
    except Exception as e:  # noqa: BLE001
        warn(f"10-year G-sec yield (CNBC) failed: {e}")
        return None


# ------------------------------------------- G-sec yields (TradingEconomics)
TE_URL = "https://tradingeconomics.com/india/government-bond-yield"
TE_TENORS = {"GIND1Y:IND": "te_y1", "GIND2Y:IND": "te_y2", "GIND3Y:IND": "te_y3", "GIND5Y:IND": "te_y5", "GIND10YR:IND": "te_y10"}


def parse_te_yields(page: str, today: dt.date):
    """{series: {"date", "value", "d", "m", "y"}} from the page's bond table.
    d, m and y are the changes TradingEconomics publishes over a day, a month
    and a year, in percentage points."""
    out = {}
    head = re.search(r"<th>\s*Bonds\s*</th>(.*?)</tr>", page, re.S)
    cols = re.findall(r">\s*(Yield|Day|Month|Year|Date)\s*<", head.group(1)) if head else []
    if cols != ["Yield", "Day", "Month", "Year", "Date"]:
        raise ValueError("bond table layout changed")
    for sym, key in TE_TENORS.items():
        row = re.search(r'<tr[^>]*data-symbol="' + re.escape(sym) + r'"[^>]*>(.*?)</tr>', page[head.end():], re.S)
        if not row:
            continue
        cells = [text_of(c.encode()).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row.group(1), re.S)]
        val, (d, m, y) = float(cells[1]), (float(c.rstrip("%")) for c in cells[3:6])
        when = dt.datetime.strptime(f"{cells[6]}/{today.year}", "%b/%d/%Y").date()
        if when > today + dt.timedelta(days=1):  # a December date read in January
            when = when.replace(year=when.year - 1)
        if not 0 < val < 25:
            raise ValueError(f"implausible yield {val} for {key}")
        out[key] = {"date": when, "value": val, "d": d, "m": m, "y": y}
    return out


def gsec_yields(today: dt.date):
    try:
        out = parse_te_yields(get(TE_URL).decode("utf-8", "ignore"), today)
    except Exception as e:  # noqa: BLE001
        warn(f"G-sec yields (TradingEconomics) failed: {e}")
        return {}
    missing = set(TE_TENORS.values()) - set(out)
    if missing:
        warn(f"G-sec yields (TradingEconomics) missing: {sorted(missing)}")
    return out


# ---------------------------------------------- USD/INR and Brent (Yahoo)
def trading_day(t: dt.datetime, future: bool) -> dt.date:
    """The day a price belongs to, from its exchange-local time. Futures open
    their next session at 18:00, so an evening price is the next weekday's."""
    d = t.date()
    if future and t.hour >= 18:
        d += dt.timedelta(days=1)
        while d.weekday() > 4:
            d += dt.timedelta(days=1)
    return d


def parse_yahoo(r: dict, future: bool) -> dict:
    """{date: close}. Yahoo sometimes leaves today's bar empty while trading;
    the latest price is then only in meta."""
    m = r["meta"]

    def day(t):
        at = dt.datetime.fromtimestamp(t, dt.timezone.utc) + dt.timedelta(seconds=m.get("gmtoffset", 0))
        return trading_day(at, future)

    last = day(m["regularMarketTime"]) if m.get("regularMarketTime") else None
    out = {}
    for t, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"]):
        if c is None and day(t) == last:
            c = m.get("regularMarketPrice")
        if c is not None:
            out[day(t)] = round(c, 4)
    return out


def yahoo_closes(symbol: str, label: str, rng: str = "1mo"):
    """{date: daily close} from Yahoo Finance's chart feed (unofficial), the
    source the USD/INR tracker already uses. The latest day can be intraday;
    the next run replaces it with the close."""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(symbol)
           + f"?range={rng}&interval=1d")
    try:
        return parse_yahoo(json.loads(get(url))["chart"]["result"][0], symbol.endswith("=F"))
    except Exception as e:  # noqa: BLE001
        warn(f"{label} (Yahoo Finance) failed: {e}")
        return {}


# ---------------------------------------------------------- FBIL T-bills
def fbil_tbills():
    """FBIL T-bill benchmark rates. Returns {date: {tenor: rate}} for the
    dates FBIL shows publicly (it lags a few days)."""
    try:
        rows = json.loads(get("https://www.fbil.org.in/wasdm/tbill/fetch?authenticated=false"))
    except Exception as e:  # noqa: BLE001
        warn(f"FBIL T-bill rates failed: {e}")
        return {}
    out: dict = {}
    keep = {"3 Months": "tbill_3m", "6 Months": "tbill_6m", "12 Months": "tbill_12m"}
    for r in rows:
        if r.get("tenorName") in keep:
            d = dt.date.fromisoformat(r["processRunDate"][:10])
            out.setdefault(d, {})[keep[r["tenorName"]]] = float(r["rate"])
    return out


# ------------------------------------------------------------- RBI TREPS
def _overnight_rates(t: str) -> dict:
    seg = t[max(0, t.find("Overnight Segment")):]
    call = re.search(r"Call Money\W+([\d,]+\.\d+)\s+(\d+\.\d+)", seg)
    treps = re.search(r"Triparty Repo\W+([\d,]+\.\d+)\s+(\d+\.\d+)", seg)
    if not treps:
        return {}
    out = {"treps": float(treps.group(2))}
    if call:
        out["call"] = float(call.group(2))
    return out


def rbi_money_market_archive(first: int, last: int, workers: int = 4):
    """Older daily releases, read by RBI press release number (backfill only).
    These addresses stopped working when RBI replaced its site on 1 Jan 2027."""
    def one(n):
        try:
            t = text_of(get(f"https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid={n}", timeout=30, tries=2))
            m = re.search(r"Money Market Operations as on ([A-Z][a-z]+ \d{1,2}, \d{4})", t)
            return (dt.datetime.strptime(m.group(1), "%B %d, %Y").date(), _overnight_rates(t)) if m else None
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(workers) as ex:
        return {d: r for d, r in filter(None, ex.map(one, range(first, last + 1))) if r}


# Searched by name: the plain list shows 10 releases, and the day's later ones push this one off it.
RBI_LIST = "https://www.rbi.org.in/press-releases?q=money%20market%20operations"
MONTHS = ("january february march april may june july august september october november december").split()


def parse_rbi_list(page: str) -> dict:
    """{date: address} of the 'Money Market Operations' releases on RBI's press
    release page (the site RBI opened on 1 Jan 2027; its old feed is gone)."""
    out = {}
    for path, mon, d, y in re.findall(r'href="(/press-releases/money-market-operations-(?:as-on-|as-)?([a-z]+)-(\d{1,2})-(\d{4})-\d+)"', page):
        if mon in MONTHS:
            out[dt.date(int(y), MONTHS.index(mon) + 1, int(d))] = "https://www.rbi.org.in" + path
    return out


def rbi_money_market():
    """Overnight TREPS and call money weighted average rates from RBI's
    daily 'Money Market Operations' press releases."""
    out = {}
    try:
        days = parse_rbi_list(get(RBI_LIST).decode("utf-8", "ignore"))
        if not days:
            raise ValueError("no money market release on the page")
    except Exception as e:  # noqa: BLE001
        warn(f"RBI press release list failed: {e}")
        return out
    for d in sorted(days)[-5:]:
        try:
            rates = _overnight_rates(text_of(get(days[d])))
            if rates:  # weekend and holiday releases have none
                out[d] = rates
        except Exception as e:  # noqa: BLE001
            warn(f"RBI money market release of {d} failed: {e}")
    if not out:
        warn("RBI money market releases have no overnight rate")
    return out


def rbi_policy_rates():
    try:
        t = text_of(get("https://www.rbi.org.in/"))
        m = re.search(r"Policy Repo Rate\s*:?\s*(\d+\.\d+)\s*%", t)
        if not m:
            raise ValueError("not found on RBI's home page")
        return float(m.group(1))
    except Exception as e:  # noqa: BLE001
        warn(f"RBI repo rate failed: {e}")
        return None


# ------------------------------------------------ NSE near-month futures
def nifty_futures(today: dt.date):
    """Near-month Nifty futures close, spot and premium from the NSE F&O
    bhavcopy of the latest trading day in the past week."""
    for back in range(0, 8):
        d = today - dt.timedelta(days=back)
        if d.weekday() >= 5:
            continue
        url = ("https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_"
               f"{d:%Y%m%d}_F_0000.csv.zip")
        try:
            raw = get(url, tries=1, timeout=60)
        except Exception:  # noqa: BLE001
            continue
        try:
            z = zipfile.ZipFile(io.BytesIO(raw))
            rows = csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), encoding="utf-8"))
            futs = [r for r in rows if r["TckrSymb"] == "NIFTY" and r["FinInstrmTp"] == "IDF"]
            futs.sort(key=lambda r: r["XpryDt"])
            near = futs[0]
            expiry = dt.date.fromisoformat(near["XpryDt"])
            fut, spot = float(near["ClsPric"]), float(near["UndrlygPric"])
            days = max((expiry - d).days, 1)
            prem = (fut / spot - 1) * 100
            return {"date": d, "nifty_spot": spot, "nifty_fut": fut, "fut_days": days,
                    "fut_expiry": expiry.isoformat(), "fut_premium_pct": prem,
                    "fut_ann_premium_pct": prem * 365 / days}
        except Exception as e:  # noqa: BLE001
            warn(f"NSE F&O bhavcopy {d} could not be read: {e}")
            return None
    warn("NSE F&O bhavcopy not found for the past week")
    return None


# -------------------------------------------------------------- Headlines
NEWS_QUERIES = [
    "RBI repo rate", "India bond yields", "India government bond auction", "India CPI inflation",
    "RBI liquidity banking system", "debt mutual fund India", "SEBI mutual fund",
    "arbitrage fund India mutual fund",
]
TAGS = [
    ("RBI", r"\bRBI\b|Reserve Bank|MPC|monetary policy|repo rate|Malhotra"),
    ("Rates", r"yield|bond|G-sec|gilt|treasury|T-bill|OMO|auction"),
    ("Liquidity", r"liquidity|TREPS|call money|VRRR|VRR|cash"),
    ("Inflation", r"inflation|CPI|WPI|prices"),
    ("FX", r"rupee|dollar|forex|USD/INR|FPI|FII"),
    ("Equity", r"Sensex|Nifty|stocks|equit"),
    ("AMC / fund", r"mutual fund|AMC|SEBI|AMFI|NAV|debt fund|arbitrage"),
    ("Global", r"\bFed\b|FOMC|US Treasury|Powell|crude|Brent|oil"),
]


def headlines():
    out = []
    for q in NEWS_QUERIES:
        url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:3d")
               + "&hl=en-IN&gl=IN&ceid=IN:en")
        try:
            rss = get(url, tries=2).decode("utf-8", "ignore")
        except Exception as e:  # noqa: BLE001
            warn(f"Headlines for '{q}' failed: {e}")
            continue
        for item in re.findall(r"<item>(.*?)</item>", rss, re.S)[:12]:
            def f(tag):
                m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", item, re.S)
                return html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1))).strip() if m else ""
            title, link, src = f("title"), f("link"), f("source")
            try:
                when = parsedate_to_datetime(f("pubDate")).astimezone(IST)
            except Exception:  # noqa: BLE001
                continue
            if src and title.endswith(" - " + src):
                title = title[: -len(src) - 3]
            tags = [name for name, rx in TAGS if re.search(rx, title, re.I)]
            if not tags:
                continue  # drop off-topic results
            out.append({"time": when.isoformat(timespec="minutes"), "title": title,
                        "source": src, "link": link, "tags": tags, "query": q})
    return out


# ------------------------------------------------------------ AMFI average AUM
AAUM_URL = "https://www.amfiindia.com/api/average-aum-schemewise?strType=Categorywise&fyId={fy}&periodId={p}&MF_ID=0"


def amfi_aaum(fy_id: int, period_id: int, category: str = "Arbitrage", quiet: bool = False):
    """Quarterly average AUM by scheme (Rs lakh) for one category.
    fy_id 1 = current financial year; period_id 1 = its latest quarter.
    Returns (period label, [(amc, {scheme codes}, total aum lakh)])."""
    try:
        d = json.loads(get(AAUM_URL.format(fy=fy_id, p=period_id), timeout=60, tries=1 if quiet else 3))
    except Exception as e:  # noqa: BLE001
        if quiet:  # probing for quarters that may not exist yet
            return None, []
        warn(f"AMFI AUM ({fy_id}/{period_id}) unavailable: {e}")
        return None, []
    out = []
    for g in d.get("data") or []:
        if category not in (g.get("SchemeCat_Desc") or ""):
            continue
        tot = (g.get("totalAUM") or {}).get("ExcludingFundOfFundsDomesticButIncludingFundOfFundsOverseas") or 0
        codes = {int(s["AMFI_Code"]) for s in g.get("schemes") or [] if s.get("AMFI_Code")}
        if tot:
            out.append((g.get("Mfname", ""), codes, float(tot)))
    return d.get("selectedPeriod"), out
