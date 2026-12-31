"""Run: python -m unittest discover tests"""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tracker"))
import build as B  # noqa: E402
import dashboard as DB  # noqa: E402
import sources as S  # noqa: E402

DAY = dt.timedelta(days=1)
T0, T1 = dt.date(2026, 3, 2), dt.date(2026, 12, 22)


def make_store(navs):
    st = B.NavStore.__new__(B.NavStore)
    st.series, st.schemes = navs, {c: {"cat": "Debt", "direct": True, "name": str(c), "plan": "", "option": "Growth"} for c in navs}
    return st


def line(a, b, start=T0, end=T1, daily=False):
    """NAV rising evenly from a to b, on weekdays (or every day)."""
    n = (end - start).days
    return {start + DAY * i: a + (b - a) * i / n for i in range(n + 1) if daily or (start + DAY * i).weekday() < 5}


def tx(store, c, d, kind, units):
    d = dt.date.fromisoformat(d)
    return {"date": d.isoformat(), "type": kind, "units": units, "amount_inr": units * store.on(c, d)[1]}


def run(store, funds, today=T1 + DAY, m=None, alerts=(), peers=lambda c: [], **extra):
    h = {"funds": funds, **extra}
    act, led = DB.split_holdings(h, store)
    return DB.build(store, led, h, m or {}, list(alerts), peers, today), act


class Calculations(unittest.TestCase):
    def setUp(self):
        self.st = make_store({1: line(100, 110), 2: line(1000, 1040, daily=True), 3: line(50, 45)})

    def fund(self, c, *txs):
        return {"scheme_code": c, "label": f"F{c}", "transactions": [tx(self.st, c, *t) for t in txs]}

    def assertReconciles(self, d):
        for p, x in d["periods"].items():
            if x:
                self.assertAlmostEqual(sum(f["periods"][p]["gain"] for f in d["funds"]) + x["closed_gain"], x["gain"], places=4)
        self.assertAlmostEqual(sum(f["value"] for f in d["funds"]), d["value"], places=4)
        self.assertAlmostEqual(sum(f["capital"] for f in d["funds"]), d["capital"], places=4)

    def test_single_purchase_return_is_gain_over_cost(self):
        d, _ = run(self.st, [self.fund(1, ("2026-06-01", "buy", 1000))])
        x = d["periods"]["ALL"]
        self.assertAlmostEqual(x["ret"], x["gain"] / d["capital"], places=9)
        self.assertAlmostEqual(d["value"], 110000, places=4)
        self.assertReconciles(d)

    def amount_fund(self, c, *txs):
        return {"scheme_code": c, "label": f"F{c}", "transactions": [dict(zip(("date", "type", "amount_inr", "units"), t)) for t in txs]}

    def test_units_from_date_and_amount(self):
        d, act = run(self.st, [self.amount_fund(1, ("2026-06-01", "buy", 100000))])
        units = 100000 * 0.99995 / self.st.series[1][dt.date(2026, 6, 1)]
        self.assertAlmostEqual(act["funds"][0]["units"], units, places=6)
        self.assertAlmostEqual(d["periods"]["ALL"]["gain"], units * 110 - 100000, places=4)
        self.assertReconciles(d)

    def test_weekend_purchase_uses_next_nav(self):
        _, act = run(self.st, [self.amount_fund(1, ("2026-06-06", "buy", 100000))])  # a Saturday
        self.assertAlmostEqual(act["funds"][0]["units"], 99995 / self.st.series[1][dt.date(2026, 6, 8)], places=6)

    def test_liquid_fund_gets_previous_day_nav(self):
        self.st.schemes[2]["cat"] = "Debt Scheme - Liquid Fund"
        _, act = run(self.st, [self.amount_fund(2, ("2026-06-08", "buy", 100000))])
        self.assertAlmostEqual(act["funds"][0]["units"], 99995 / self.st.series[2][dt.date(2026, 6, 7)], places=6)
        self.assertEqual(DB.applicable_nav(self.st, 2, dt.date(2026, 6, 5), "sell")[1], self.st.series[2][dt.date(2026, 6, 7)])

    def test_redeem_all_and_unpublished_nav(self):
        d, act = run(self.st, [self.amount_fund(1, ("2026-06-01", "buy", 100000), ("2026-09-01", "sell", None, "all"))])
        self.assertEqual(act["funds"], []); self.assertEqual(d["value"], 0); self.assertGreater(d["realised"], 0)
        d, _ = run(self.st, [self.amount_fund(1, ("2026-06-01", "buy", 100000), ("2026-12-23", "buy", 100000))])
        self.assertAlmostEqual(d["contributed"], 100000)
        self.assertTrue(any("once its NAV is published" in i for i in d["issues"]))

    def test_purchase_is_not_a_gain(self):
        a, _ = run(self.st, [self.fund(1, ("2026-06-01", "buy", 1000))])
        b, _ = run(self.st, [self.fund(1, ("2026-06-01", "buy", 1000), ("2026-12-22", "buy", 5000))])
        for p in DB.PERIODS:
            self.assertAlmostEqual(a["periods"][p]["gain"], b["periods"][p]["gain"], places=4)
        self.assertGreater(b["value"], a["value"] * 5)

    def test_partial_redemption_fifo(self):
        f = self.fund(1, ("2026-04-01", "buy", 100), ("2026-08-03", "buy", 100), ("2026-10-01", "sell", 150))
        d, act = run(self.st, [f]); t = f["transactions"]
        self.assertAlmostEqual(d["capital"], t[1]["amount_inr"] / 2, places=4)  # half of the second lot is left
        self.assertAlmostEqual(d["realised"], t[2]["amount_inr"] - t[0]["amount_inr"] - t[1]["amount_inr"] / 2, places=4)
        unreal = d["value"] - d["capital"]
        self.assertAlmostEqual(d["periods"]["ALL"]["gain"], d["realised"] + unreal, places=4)
        self.assertEqual(act["funds"][0]["units"], 50)
        self.assertEqual([l["units"] for l in act["funds"][0]["lots"]], [50])
        self.assertReconciles(d)

    def test_full_redemption_one_of_two(self):
        d, act = run(self.st, [self.fund(1, ("2026-04-01", "buy", 100)), self.fund(3, ("2026-04-01", "buy", 100), ("2026-12-01", "sell", 100))])
        self.assertEqual([f["name"] for f in d["funds"]], ["F1"])
        self.assertEqual(len(act["funds"]), 1)
        self.assertLess(d["periods"]["ALL"]["closed_gain"], 0)
        self.assertEqual(d["periods"]["1W"]["closed_gain"], 0)
        self.assertReconciles(d)

    def test_everything_redeemed_keeps_history(self):
        d, act = run(self.st, [self.fund(1, ("2026-04-01", "buy", 100), ("2026-12-01", "sell", 100))])
        self.assertEqual((d["value"], d["capital"], d["funds"], act["funds"]), (0, 0, [], []))
        self.assertGreater(d["periods"]["ALL"]["gain"], 0)
        self.assertEqual(d["status"]["state"], "none")
        self.assertEqual(d["series"][-1][1], 0)

    def test_redeem_then_reinvest(self):
        d, _ = run(self.st, [self.fund(1, ("2026-04-01", "buy", 100), ("2026-06-01", "sell", 100), ("2026-11-02", "buy", 200))])
        self.assertEqual(d["value"], 200 * 110)
        self.assertReconciles(d)
        zeros = [p for p in d["series"] if p[1] == 0]
        self.assertEqual(len(zeros), 1)

    def test_fixed_deposit_comparison(self):
        f = self.fund(1, ("2026-06-01", "buy", 1000), ("2026-09-01", "buy", 500), ("2026-11-02", "sell", 300))
        d, _ = run(self.st, [f], fd_rate=6.6)
        for p in d["periods"].values():
            self.assertEqual(len(p["fd"]), len([r for r in d["series"] if p["from"] <= r[0] <= p["to"]]))
            self.assertEqual(p["fd"][0], 0)
        self.assertNotIn("fd", run(self.st, [f])[0]["periods"]["ALL"])
        a = dt.date(2026, 1, 1)
        self.assertEqual(DB.fd_gains(6.6, a, 1e6, {}, [a, a + DAY * 365]), [0, round(1e6 * (1.0165 ** 4 - 1))])
        # money added counts from its own day; money taken out stops earning
        q = a + DAY * 100
        both = DB.fd_gains(6.6, a, 1e6, {q: -1e6}, [q, a + DAY * 365])
        self.assertLess(abs(both[1] - DB.fd_gains(6.6, a, 1e6, {}, [a + DAY * 365])[0] + DB.fd_gains(6.6, q, 1e6, {}, [a + DAY * 365])[0]), 2)
        self.assertEqual(DB.fd_gains(6.6, a, 0, {q: 1e6}, [q - DAY, q]), [0, 0])

    def test_empty_portfolio(self):
        d, _ = run(self.st, [])
        self.assertEqual((d["value"], d["funds"], d["periods"], d["status"]["state"]), (0, [], {}, "none"))
        self.assertEqual(len(d["market"]), 8)

    def test_fytd_starts_31_march_and_one_day_uses_previous_valuation(self):
        d, _ = run(self.st, [self.fund(1, ("2026-03-02", "buy", 100))])
        self.assertEqual(d["periods"]["FYTD"]["from"], "2026-03-31")
        self.assertEqual(d["periods"]["1D"]["from"], "2026-12-21")
        self.assertAlmostEqual(d["periods"]["FYTD"]["gain"], 100 * (110 - self.st.on(1, dt.date(2026, 3, 31))[1]), places=4)

    def test_new_fund_history_starts_at_purchase(self):
        d, _ = run(self.st, [self.fund(1, ("2026-03-02", "buy", 100)), self.fund(2, ("2026-12-10", "buy", 10))])
        f = next(x for x in d["funds"] if x["name"] == "F2")["periods"]["1M"]
        self.assertTrue(f["partial"]); self.assertEqual(f["from"], "2026-12-10")
        self.assertReconciles(d)

    def test_weekend_navs_do_not_skew_dates(self):
        st = make_store({1: line(100, 110, end=dt.date(2026, 12, 20)), 2: line(1000, 1040, end=dt.date(2026, 12, 20), daily=True)})
        self.st = st
        d, _ = run(st, [self.fund(1, ("2026-04-01", "buy", 1)), self.fund(2, ("2026-04-01", "buy", 1))], today=dt.date(2026, 12, 21))
        self.assertEqual(d["asof"], "2026-12-18")  # Friday, not the liquid fund's Sunday NAV

    def test_stale_and_missing_nav(self):
        old = {k: v for k, v in line(100, 110).items() if k < dt.date(2026, 12, 1)}
        self.st = make_store({1: line(100, 110), 2: old})
        d, _ = run(self.st, [self.fund(1, ("2026-04-01", "buy", 1)), self.fund(2, ("2026-04-01", "buy", 1))])
        self.assertEqual((d["status"]["state"], d["asof"]), ("unknown", "2026-12-22"))
        d, _ = run(self.st, [self.fund(1, ("2026-04-01", "buy", 1)), {"scheme_code": 9, "label": "X", "transactions": [{"date": "2026-04-01", "type": "buy", "units": 1, "amount_inr": 5}]}])
        self.assertEqual(d["status"]["state"], "unknown"); self.assertEqual(len(d["funds"]), 1)
        d, _ = run(self.st, [self.fund(1, ("2026-04-01", "buy", 1))], today=dt.date(2027, 1, 5))
        self.assertEqual(d["status"]["state"], "unknown")

    def test_bad_entries_are_flagged(self):
        f = self.fund(1, ("2026-04-01", "buy", 100)); f["transactions"][0]["amount_inr"] *= 1.1
        self.assertIn("does not match", run(self.st, [f])[0]["issues"][0])
        d, _ = run(self.st, [self.fund(1, ("2026-04-01", "buy", 100), ("2026-05-01", "sell", 500))])
        self.assertIn("larger than the units held", d["issues"][0])

    def test_old_holdings_format_still_works(self):
        n = self.st.on(1, dt.date(2026, 6, 1))[1]
        d, act = run(self.st, [{"scheme_code": 1, "label": "F1", "units": 10, "cost_inr": 10 * n, "purchase_date": "2026-06-01"}])
        self.assertAlmostEqual(d["value"], 1100, places=4); self.assertNotIn("lots", act["funds"][0]); self.assertEqual(d["issues"], [])

    def test_purchase_dated_after_latest_nav(self):
        f = self.fund(1, ("2026-04-01", "buy", 1)); f["transactions"].append({"date": "2026-12-23", "type": "buy", "units": 9, "amount_inr": 990})
        d, _ = run(self.st, [f])
        self.assertAlmostEqual(d["value"], 110, places=4); self.assertIn("will count once", d["issues"][0])

    def test_flags_sit_on_their_fund(self):
        al = [{"level": "amber", "fund": "F1", "text": "Below the category median 5 weeks in a row."},
              {"level": "info", "fund": "F2", "text": "weeks in a row"}]
        d, _ = run(self.st, [self.fund(1, ("2026-06-01", "buy", 10)), self.fund(2, ("2026-06-01", "buy", 10))], alerts=al)
        fl = {f["name"]: [x["text"] for x in f["flags"]] for f in d["funds"]}
        self.assertEqual(fl, {"F1": ["Earned less than similar funds 5 weeks in a row"], "F2": []})
        self.assertIsNone(d["status"]["reason"])

    def test_status_order(self):
        f = [self.fund(1, ("2026-04-01", "buy", 1))]; dec = [{"title": "Approve", "amount_inr": 5e6, "due": "2026-12-26"}]
        red, amb = {"level": "red", "fund": "F1", "text": "x"}, {"level": "amber", "fund": "F1", "text": "Below the category median 5 weeks in a row."}
        noise = {"level": "amber", "fund": "F1", "text": "Bottom quartile in its category over 1 month"}
        st = lambda **k: run(self.st, f, **k)[0]["status"]["state"]  # noqa: E731
        self.assertEqual([st(), st(alerts=[noise]), st(alerts=[amb]), st(alerts=[amb], decisions=dec), st(alerts=[red], decisions=dec)],
                         ["ok", "ok", "watch", "decision", "review"])

    def test_peer_gain_equals_own_gain_when_peers_are_identical(self):
        self.st.series.update({11: self.st.series[1], 12: self.st.series[1], 13: self.st.series[1]})
        d, _ = run(self.st, [self.fund(1, ("2026-04-01", "buy", 1e6), ("2026-08-03", "buy", 1e6), ("2026-10-01", "sell", 5e5))], peers=lambda c: [11, 12, 13])
        self.assertTrue(d["periods"]["FYTD"]["explain"].startswith("In line with similar funds"))


class Market(unittest.TestCase):
    def test_changes(self):
        d = dt.date(2026, 12, 22)
        m = {"treps": {d: "6.02", d - DAY: 5.94, d - DAY * 7: 6.08}, "te_y2": {d: 6.83}, "te_y2_d": {d: -0.118}, "te_y2_m": {d: -0.019},
             "usdinr": {d: 92.0, d - DAY * 4: 91.0}, "brent": {d: 90.0, d - DAY * 9: 80.0}}
        r = {x["key"]: x for x in DB.market_rows(m, d)}
        self.assertEqual(r["treps"]["changes"]["1D"]["chg"], 8.0)
        self.assertEqual(set(r["treps"]["changes"]), {"1D"})
        self.assertEqual(r["te_y2"]["changes"]["1D"], {"chg": -11.8, "basis": "published"})
        self.assertEqual(r["usdinr"]["changes"]["1D"]["chg"], 1.1)  # over a long weekend
        self.assertEqual(r["usdinr"]["changes"]["1D"]["was"], 91.0)
        self.assertNotIn("was", r["treps"]["changes"]["1D"])
        self.assertIsNone(r["brent"]["changes"]["1D"])  # the reading before is too old
        self.assertIsNone(r["te_y3"]["value"])
        self.assertEqual(r["treps"]["month"], [["2026-12-15", 6.08], ["2026-12-21", 5.94], ["2026-12-22", 6.02]])
        self.assertEqual(r["te_y2"]["month_ago"], 6.849)  # 6.83 now, down 0.019 over the month
        self.assertNotIn("month_ago", r["treps"])
        self.assertTrue(DB.market_rows(m, d + DAY * 9)[0]["stale"])

    def test_month_ago_uses_our_reading(self):
        d = dt.date(2026, 12, 30)
        m = {"te_y2": {d - DAY * 33: 6.91, d - DAY * 30: 6.9, d: 6.84}, "te_y2_m": {d: -0.09}}
        r = {x["key"]: x for x in DB.market_rows(m, d)}
        self.assertEqual(r["te_y2"]["month_ago"], 6.9)  # not the 6.93 the published change gives
        self.assertEqual([DB.month_back(x) for x in (dt.date(2027, 3, 31), dt.date(2027, 1, 15), dt.date(2026, 12, 31))],
                         [dt.date(2027, 2, 28), dt.date(2026, 12, 15), dt.date(2026, 11, 30)])

    def test_repo_rate_steps(self):
        d = dt.date(2026, 12, 4)
        s = {d - DAY * 30: 5.5, d: "6.0", d + DAY: 6.0, d + DAY * 9: 6.25}
        self.assertEqual(DB.steps(s, d - DAY * 5, d + DAY * 3), [["2026-11-29", 5.5], ["2026-12-04", 6.0]])
        self.assertEqual(DB.steps(s, d, d), [["2026-12-04", 6.0]])
        self.assertEqual(DB.steps({d: 6.0}, d - DAY, d), [["2026-12-04", 6.0]])  # nothing is assumed before the first reading

    def test_yield_curve(self):
        d = dt.date(2026, 12, 24)
        m = {}
        for n, v, day, mon in ((2, 6.82, -0.079, -0.063), (3, 6.96, -0.005, 0.076), (5, 7.14, 0.003, 0.073), (10, 7.25, -0.002, 0.075)):
            m.update({f"te_y{n}": {d: v}, f"te_y{n}_d": {d: day}, f"te_y{n}_m": {d: mon}})
        rows = DB.market_rows(m, d)
        self.assertEqual([r["key"] for r in rows][4:6], ["te_y10", "curve"])
        r = rows[5]
        self.assertEqual((r["value"], r["changes"]["1D"]["chg"]), (43.0, 7.7))
        self.assertEqual(r["curve"], [[2, 6.82, 6.883], [3, 6.96, 6.884], [5, 7.14, 7.067], [10, 7.25, 7.175]])
        m["te_y3"] = {}
        self.assertNotIn("curve", DB.market_rows(m, d)[5])
        m["te_y2"] = {d - DAY: 6.8}  # different days are not compared
        self.assertIsNone(DB.market_rows(m, d)[5]["value"])

    def test_evening_oil_price_belongs_to_the_next_session(self):
        at = lambda day, h: dt.datetime(2026, 12, day, h, 5)  # noqa: E731
        self.assertEqual(S.trading_day(at(23, 23), True), dt.date(2026, 12, 24))
        self.assertEqual(S.trading_day(at(23, 17), True), dt.date(2026, 12, 23))
        self.assertEqual(S.trading_day(at(23, 0), True), dt.date(2026, 12, 23))
        self.assertEqual(S.trading_day(at(20, 19), True), dt.date(2026, 12, 21))  # Sunday evening
        self.assertEqual(S.trading_day(at(23, 23), False), dt.date(2026, 12, 23))  # currencies

    def test_empty_bar_uses_the_latest_price_of_that_day_only(self):
        ts = lambda d, h: int(dt.datetime(2026, 12, d, h, tzinfo=dt.timezone.utc).timestamp())
        r = {"meta": {"gmtoffset": -18000, "regularMarketTime": ts(24, 14), "regularMarketPrice": 87.59},
             "timestamp": [ts(22, 5), ts(23, 5), ts(24, 14)],
             "indicators": {"quote": [{"close": [None, 90.65, None]}]}}
        self.assertEqual(S.parse_yahoo(r, True), {dt.date(2026, 12, 23): 90.65, dt.date(2026, 12, 24): 87.59})

    PAGE = ('<table><tr><th>Bonds</th><th>Yield</th><th></th><th>Day</th><th>Month</th><th>Year</th><th>Date</th></tr>'
            + "".join(f'<tr data-symbol="{s}"><td>x</td><td id="p">6.83 </td><td></td><td>-0.118%</td><td>0.070%</td><td>1.016%</td><td>Dec/31 </td></tr>' for s in S.TE_TENORS) + '</table>')

    def test_te_parser(self):
        r = S.parse_te_yields(self.PAGE, dt.date(2027, 1, 1))
        self.assertEqual(set(r), set(S.TE_TENORS.values()))
        self.assertEqual(r["te_y2"], {"date": dt.date(2026, 12, 31), "value": 6.83, "d": -0.118, "m": 0.07, "y": 1.016})
        with self.assertRaises(ValueError):  # refuse to guess if the columns move
            S.parse_te_yields(self.PAGE.replace("<th>Day</th>", "<th>Week</th>"), dt.date(2027, 1, 1))


if __name__ == "__main__":
    unittest.main()
