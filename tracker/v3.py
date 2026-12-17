"""V3 analytics from the Analytics Roadmap.

D1  Switch test: net gain at a chosen horizon from moving a holding to a
    better-scoring peer, after exit load and tax, lot by lot. The dashboard
    recomputes it live; this module supplies the inputs and a default verdict.
C5  Health score: one red / amber / green status per fund from every check,
    with the reasons.
C3  AUM tracking, arbitrage funds only: quarterly average AUM from AMFI.
"""

import datetime as dt
import re

import v2

D = dt.timedelta

# Typical exit loads when the holdings file gives none (percent of value).
# Liquid: SEBI's graded load for the first 6 days. Arbitrage: commonly 0.25% within 30 days.
LIQUID_LOAD = [(1, 0.0070), (2, 0.0065), (3, 0.0060), (4, 0.0055), (5, 0.0050), (6, 0.0045)]


def default_load(category):
    if "Liquid" in category:
        return {"tiers": [{"max_days": d, "pct": p} for d, p in LIQUID_LOAD], "source": "SEBI graded load for liquid funds"}
    if "Arbitrage" in category:
        return {"tiers": [{"max_days": 30, "pct": 0.25}], "source": "typical arbitrage load (check the scheme's KIM)"}
    return {"tiers": [], "source": "usually nil for this category (check the scheme's KIM)"}


def load_from_cfg(cfg, category):
    el = cfg.get("exit_load")
    if el is None:
        return default_load(category)
    if isinstance(el, dict):  # {"days": 30, "pct": 0.25}
        el = [{"max_days": el["days"], "pct": el["pct"]}] if el.get("days") else []
    return {"tiers": el, "source": "holdings file"}


def lots_of(cfg, nav, asof):
    """Purchase lots: 'lots' list if given, else one lot from units, cost and purchase_date."""
    raw = cfg.get("lots") or [{"date": cfg.get("purchase_date"), "units": cfg["units"], "cost_inr": cfg.get("cost_inr")}]
    out = []
    for l in raw:
        d = dt.date.fromisoformat(l["date"]) if l.get("date") else None
        units = float(l["units"])
        out.append({"date": l.get("date"), "units": units, "value": units * nav,
                    "cost": float(l["cost_inr"]) if l.get("cost_inr") is not None else units * nav,
                    "age_days": (asof - d).days if d else 9999})
    return out


def tax_rule(category, settings):
    if "Arbitrage" in category:  # equity-oriented: short term under 12 months
        return {"kind": "equity", "stcg": settings.get("arbitrage_stcg_pct", 22.88) / 100,
                "ltcg": settings.get("arbitrage_ltcg_pct", 14.3) / 100, "lt_days": 365}
    return {"kind": "debt", "rate": settings.get("debt_tax_pct", 25.17) / 100}


def tax_rate(rule, age_days):
    if rule["kind"] == "debt":
        return rule["rate"]
    return rule["ltcg"] if age_days >= rule["lt_days"] else rule["stcg"]


def load_pct(load, age_days):
    for t in sorted(load["tiers"], key=lambda t: t["max_days"]):
        if age_days < t["max_days"]:
            return t["pct"] / 100
    return 0.0


def evaluate(lots, load, rule, r_f, r_t, months):
    """Mirror of the dashboard's calculation. Returns the after-tax wealth
    difference at the horizon between switching now and staying."""
    h = months / 12
    days = round(months * 365 / 12)

    def term(v, basis, age_end, r):
        end = v * (1 + r) ** h
        return end - tax_rate(rule, age_end) * max(0.0, end - basis)

    stay = sum(term(l["value"], l["cost"], l["age_days"] + days, r_f) for l in lots)
    ideal = sum(term(l["value"], l["cost"], l["age_days"] + days, r_t) for l in lots)
    load_amt = sum(l["value"] * load_pct(load, l["age_days"]) for l in lots)
    tax_now = sum(tax_rate(rule, l["age_days"]) * max(0.0, l["value"] * (1 - load_pct(load, l["age_days"])) - l["cost"]) for l in lots)
    v_new = sum(l["value"] for l in lots) - load_amt - tax_now
    switch = term(v_new, v_new, days, r_t)
    load_eff = -load_amt * (1 + r_t) ** h * (1 - tax_rate(rule, days))
    return {"stay": stay, "switch": switch, "net": switch - stay, "edge": ideal - stay,
            "load_effect": load_eff, "tax_effect": switch - ideal - load_eff, "load_now": load_amt, "tax_now": tax_now}


def switch_inputs(store, f, cfg, scorecard_rows, asof, settings):
    code = f["code"]
    nav_d = dt.date.fromisoformat(f["nav_date"])
    rets = {}
    for c in [code] + list(scorecard_rows):
        r1 = v2.period_ret(store, c, nav_d - D(days=365), nav_d, gap_start=10)
        r6 = v2.period_ret(store, c, nav_d - D(days=182), nav_d)
        rets[c] = {"r1y": r1, "r6m": ((1 + r6) ** (365 / 182) - 1) if r6 is not None else None}
    own = rets[code]
    own_score = (scorecard_rows.get(code) or {}).get("score")
    cands = []
    for c, row in scorecard_rows.items():
        if c == code or row.get("score") is None or rets[c]["r1y"] is None or rets[c]["r6m"] is None:
            continue
        if own_score is not None and row["score"] <= own_score:
            continue
        # how often the candidate beat this fund over rolling 1-month windows in the past year
        wins = tot = 0
        e = nav_d
        while e - D(days=30) >= nav_d - D(days=365):
            a = v2.period_ret(store, c, e - D(days=30), e)
            b = v2.period_ret(store, code, e - D(days=30), e)
            if a is not None and b is not None:
                tot += 1; wins += a > b
            e -= D(days=7)
        cands.append({"code": c, "name": store.schemes[c]["name"], "score": row["score"], "score_rank": row.get("score_rank"),
                      "r1y": rets[c]["r1y"], "r6m": rets[c]["r6m"], "beat_share": wins / tot if tot else None})
    cands.sort(key=lambda x: -x["score"])
    lots = lots_of(cfg, f["nav"], nav_d)
    load = load_from_cfg(cfg, f["category"])
    rule = tax_rule(f["category"], settings)
    return {"own": own, "own_score": own_score, "candidates": cands[:5], "lots": lots, "load": load, "tax": rule,
            "load_ends": next((str(dt.date.fromisoformat(l["date"]) + D(days=max((t["max_days"] for t in load["tiers"]), default=0)))
                               for l in lots if l["date"] and load_pct(load, l["age_days"]) > 0), None)}


def default_verdict(sw, months=12, min_gain=25000):
    """Conservative case for each candidate: expected edge = the smaller of the 1-year and 6-month gaps."""
    best = None
    own = sw["own"]
    if own["r1y"] is None or own["r6m"] is None:
        return None
    for c in sw["candidates"]:
        edge = min(c["r1y"] - own["r1y"], c["r6m"] - own["r6m"])
        res = evaluate(sw["lots"], sw["load"], sw["tax"], own["r1y"], own["r1y"] + edge, months)
        res.update({"code": c["code"], "name": c["name"], "edge": edge, "beat_share": c["beat_share"], "edge_value": res["edge"]})
        if best is None or res["net"] > best["net"]:
            best = res
    if best is None:
        return {"status": "stay", "text": "No peer scores higher than this fund."}
    reliable = best["beat_share"] is not None and best["beat_share"] >= 0.6
    best["threshold"] = min_gain
    if best["net"] >= min_gain and reliable:
        best["status"] = "consider"
        best["text"] = (f"Switching to {best['name']} would leave about Rs {best['net']/1e5:.2f} lakh more after 12 months, after exit load "
                        f"and tax (conservative case). It beat this fund in {best['beat_share']*100:.0f}% of 1-month windows over the past year.")
    elif best["net"] > 0 and not reliable:
        best["status"] = "stay"
        best["text"] = f"{best['name']} looks better on paper, but it beat this fund in only {(best['beat_share'] or 0)*100:.0f}% of 1-month windows, so the edge may not last."
    else:
        best["status"] = "stay"
        best["text"] = (f"Best case {best['name']}: {'+' if best['net'] >= 0 else '-'}Rs {abs(best['net'])/1e5:.2f} lakh after 12 months, after exit load and tax "
                        f"(conservative case), below the Rs {min_gain/1e5:.2f} lakh bar for a switch.")
    return best


# ================================================================== C3
QUARTER_END = {"March": (3, 31), "June": (6, 30), "September": (9, 30), "December": (12, 31)}


def quarter_end(label):
    m = re.search(r"-\s*(\w+)\s+(\d{4})", label or "")
    if not m or m.group(1) not in QUARTER_END:
        return None
    mo, d = QUARTER_END[m.group(1)]
    return dt.date(int(m.group(2)), mo, d)


def aum_summary(aum_rows, held_codes):
    """aum_rows: [(period_end, amc, codes(set), aum_lakh)] for the arbitrage category."""
    by_period = {}
    for pe, amc, codes, aum in aum_rows:
        by_period.setdefault(pe, []).append((amc, codes, aum))
    periods = sorted(by_period)
    if not periods:
        return {"periods": [], "funds": {}, "category": []}
    cat = [{"period": p.isoformat(), "total_cr": sum(a for _, _, a in by_period[p]) / 100} for p in periods]
    latest = periods[-1]
    ranking = sorted(by_period[latest], key=lambda x: -x[2])
    funds = {}
    for code in held_codes:
        series = []
        for p in periods:
            hit = next(((amc, a) for amc, codes, a in by_period[p] if code in codes), None)
            if hit:
                series.append({"period": p.isoformat(), "amc": hit[0], "aum_cr": hit[1] / 100,
                               "share": hit[1] / sum(a for _, _, a in by_period[p])})
        if not series:
            continue
        rank = next((i + 1 for i, (_, codes, _) in enumerate(ranking) if code in codes), None)
        qoq = series[-1]["aum_cr"] / series[-2]["aum_cr"] - 1 if len(series) >= 2 and series[-2]["aum_cr"] else None
        yoy = series[-1]["aum_cr"] / series[-5]["aum_cr"] - 1 if len(series) >= 5 and series[-5]["aum_cr"] else None
        funds[code] = {"series": series, "rank": rank, "count": len(ranking), "qoq": qoq, "yoy": yoy}
    top = [{"amc": v2.brand(amc), "aum_cr": a / 100, "codes": sorted(codes)} for amc, codes, a in ranking[:15]]
    return {"periods": [p.isoformat() for p in periods], "funds": funds, "category": cat, "top": top}


# ================================================================== C5
CHECKS = [("nav", "NAV behaviour"), ("peers", "Return vs peers"), ("quartile", "Quartile trend"),
          ("scorecard", "Peer scorecard"), ("drift", "Style drift"), ("earning", "Earning power"),
          ("aum", "AUM (arbitrage)"), ("switch", "Switch test"), ("data", "Data freshness")]
ALERT_MAP = [(r"^NAV fell", "nav"), (r"^Unusual day", "nav"), (r"^1-month return", "peers"),
             (r"^Bottom quartile in its category", "peers"), (r"^Below the category median", "peers"),
             (r"^NAV not updated", "data"), (r"^YTM and duration are from", "data"), (r"^Style drift", "drift"),
             (r"^Net yield", "earning"), (r"^AUM", "aum"), (r"^Switch", "switch")]
RANK = {"ok": 0, "info": 0, "na": 0, "amber": 1, "red": 2}


def health(f, alerts):
    checks = {k: {"key": k, "name": n, "status": "ok", "detail": []} for k, n in CHECKS}
    if "Arbitrage" not in f["category"]:
        checks["aum"]["status"] = "na"; checks["aum"]["detail"] = ["Tracked for arbitrage funds only."]
    if "Arbitrage" in f["category"] or "Overnight" in f["category"]:
        checks["earning"]["detail"] = ["Compared with TREPS for information."]
    for a in alerts:
        if a["fund"] != f["name"]:
            continue
        key = next((k for pat, k in ALERT_MAP if re.search(pat, a["text"])), None)
        if not key:
            continue
        c = checks[key]
        if key == "switch":  # its own verdict text is added below
            continue
        lvl = "amber" if a["level"] == "info" and key in ("earning", "switch") else a["level"]
        if lvl == "info":
            c["detail"].append(a["text"]); continue
        if RANK[lvl] > RANK[c["status"]]:
            c["status"] = lvl
        c["detail"].append(a["text"])
    sc = f.get("scorecard")
    if sc and sc.get("score") is not None:
        n = f.get("scorecard_count") or 0
        bottom = n and sc["score_rank"] > n * 0.75
        checks["scorecard"]["status"] = "amber" if bottom else "ok"
        checks["scorecard"]["detail"].insert(0, f"Score {sc['score']}/100, rank {sc['score_rank']} of {n}.")
    else:
        checks["scorecard"]["status"] = "na"; checks["scorecard"]["detail"] = ["Needs a year of history."]
    q = [w.get("3M") for w in f.get("quartiles", []) if w.get("3M")]
    if len(q) >= 14:
        now, then = q[-1]["q"], q[-14]["q"]
        stuck = all(w["q"] == 4 for w in q[-5:])
        if stuck:
            checks["quartile"]["detail"].append("Bottom quartile on 3-month return for at least 5 weeks running.")
        else:
            checks["quartile"]["detail"].append(f"3-month return: quartile {now} now, quartile {then} 13 weeks ago.")
        if now - then >= 2 or stuck:
            checks["quartile"]["status"] = "amber"
    sw = f.get("switch_default")
    if sw and sw.get("text"):
        checks["switch"]["detail"].insert(0, sw["text"])
        if sw.get("status") == "consider":
            checks["switch"]["status"] = "amber"
    if not checks["peers"]["detail"] and f["peers"].get("1M"):
        p = f["peers"]["1M"]
        checks["peers"]["detail"].append(f"1-month rank {p['rank']} of {p['count']}.")
    for c in checks.values():
        if not c["detail"]:
            c["detail"].append("Nothing unusual.")
    worst = max(checks.values(), key=lambda c: RANK[c["status"]])["status"]
    status = {"red": "red", "amber": "amber"}.get(worst, "ok")
    reasons = [c["name"] for c in checks.values() if c["status"] == status and status != "ok"]
    return {"status": status, "reasons": reasons, "checks": list(checks.values())}
