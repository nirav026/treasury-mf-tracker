"""Run: python -m unittest discover tests"""
import datetime as dt
import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dashboard import DAY, T0, T1, make_store  # noqa: E402
import dashboard as DB  # noqa: E402
import funds as F  # noqa: E402

E = T1


def flat(rate, start=T0, end=T1, daily=False):
    """NAV compounding at a fixed daily rate."""
    days = [start + DAY * i for i in range((end - start).days + 1)]
    return {d: 100 * (1 + rate) ** (d - start).days for d in days if daily or d.weekday() < 5}


class Base(unittest.TestCase):
    def page(self, navs, cat="Debt Scheme - Money Market Fund", txs=(("2026-06-01", "buy", 1e7),), bench=None, cfg=None, m=None, decisions=(), extra=None):
        st = make_store(navs)
        st.peer_ok = lambda c: True
        for s in st.schemes.values():
            s["cat"] = cat
        h = F.History(st, bench={F.PROXIES["Money Market Fund"][0]: bench} if bench else None, **(extra or {}))
        conf = {"scheme_code": 1, "label": "Mine", "transactions": [dict(zip(("date", "type", "amount_inr", "units"), t)) for t in txs], **(cfg or {})}
        hold = {"funds": [conf], "decisions": list(decisions)}
        _, led = DB.split_holdings({"funds": [dict(conf)]}, st)
        peers = lambda c: [p for p in st.schemes if p != c]  # noqa: E731
        dash = DB.build(st, dict(led), hold, m or {}, [], peers, T1 + DAY)
        f = {"code": 1, "name": "Mine", "amfi_name": "Mine", "category": cat.split(" - ")[1], "plan": "Direct", "nav": 1, "nav_date": E.isoformat()}
        pages = F.build(st, h, led, hold, m or {}, [f], peers, T1 + DAY, dash)
        return pages[0] if pages else None, dash, h


PEERS = {i: flat(0.0002 + i * 1e-6) for i in range(2, 12)}


class Chart(Base):
    TXS = (("2026-06-01", "buy", 1e7), ("2026-08-10", "buy", 5e6), ("2026-10-05", "sell", 4e6), ("2026-12-10", "buy", 9e6))

    def test_same_prices_give_the_same_lines(self):
        for cat, daily in (("", False), ("Debt Scheme - Liquid Fund", True)):
            n = flat(0.0002, daily=daily)
            o, dash, _ = self.page({1: n, **{i: n for i in range(2, 9)}}, txs=self.TXS, bench=n, **({"cat": cat} if cat else {}))
            for p, x in o["compare"].items():
                self.assertEqual(x["ours"]["r"][0], 0)
                for q in (x["ref"], *x["peers"]):
                    self.assertEqual(x["ours"]["r"], q["r"], msg=p)
                self.assertAlmostEqual(o["periods"][p]["gain"], dash["funds"][0]["periods"][p]["gain"], places=6)

    def test_deposits_do_not_change_returns_or_the_choice_of_peers(self):
        a, _, _ = self.page({1: flat(0.0002), **PEERS})
        b, _, _ = self.page({1: flat(0.0002), **PEERS}, txs=(("2026-06-01", "buy", 1e7), ("2026-12-10", "buy", 9e7)))
        x, y = a["compare"]["1M"], b["compare"]["1M"]
        self.assertEqual(x["ours"]["r"], y["ours"]["r"])
        self.assertEqual([(q["name"], q["r"]) for q in x["peers"]], [(q["name"], q["r"]) for q in y["peers"]])

    def test_best_three_exclude_our_fund(self):
        o, _, _ = self.page({1: flat(0.001), **PEERS})
        x = o["compare"]["1M"]
        self.assertEqual([q["name"] for q in x["peers"]], ["11", "10", "9"])
        self.assertEqual(x["count"], 10)

    def test_best_three_change_with_the_period(self):
        late = {d: v * (1.004 if d > dt.date(2026, 12, 16) else 1) for d, v in flat(0.0001).items()}
        o, _, _ = self.page({1: flat(0.0002), **PEERS, 20: late})
        self.assertEqual(o["compare"]["1W"]["peers"][0]["name"], "20")
        self.assertNotIn("20", [q["name"] for q in o["compare"]["ALL"]["peers"]])

    def test_young_patchy_and_closed_funds_are_not_chosen(self):
        young = flat(0.002, start=dt.date(2026, 12, 1))
        patchy = {d: v for i, (d, v) in enumerate(flat(0.002).items()) if i % 3 == 0 or d == E or d < dt.date(2026, 11, 24)}
        closed = {d: v for d, v in flat(0.002).items() if d < dt.date(2026, 12, 10)}
        o, _, _ = self.page({1: flat(0.0002), **PEERS, 20: young, 21: patchy, 22: closed})
        x = o["compare"]["1M"]
        self.assertEqual([q["name"] for q in x["peers"]], ["11", "10", "9"])
        self.assertEqual(x["left_out"], 2)

    def test_missing_prices_are_gaps_not_guesses(self):
        gone = dt.date(2026, 12, 9)
        hole = {d: v for d, v in flat(0.002).items() if d != gone}
        o, _, _ = self.page({1: flat(0.0002), **PEERS, 20: hole}, bench={d: v for d, v in flat(0.0002).items() if d != gone})
        x = o["compare"]["1M"]; i = x["days"].index(gone.isoformat())
        for q in (x["peers"][0], x["ref"]):
            self.assertIsNone(q["r"][i]); self.assertIsNotNone(q["r"][i + 1])

    def test_few_or_no_peers(self):
        o, _, _ = self.page({1: flat(0.0002), 2: flat(0.0002)})
        self.assertEqual(len(o["compare"]["1M"]["peers"]), 1)
        o, _, _ = self.page({1: flat(0.0002)})
        self.assertEqual(o["compare"]["1M"]["peers"], [])
        self.assertIsNone(o["compare"]["1M"]["ref"])

    def test_bought_part_way_starts_at_our_purchase(self):
        o, _, _ = self.page({1: flat(0.0002), **PEERS}, txs=(("2026-12-10", "buy", 1e7),))
        for p in ("1M", "FYTD", "ALL"):
            self.assertEqual(o["compare"][p]["days"][0], "2026-12-10")


class History(Base):
    def test_growth_between_navs_is_even_and_never_extended(self):
        st = make_store({1: {dt.date(2026, 6, 5): 100.0, dt.date(2026, 6, 8): 103.0}})
        h = F.History(st)
        self.assertAlmostEqual(h.at(1, dt.date(2026, 6, 6)), 100 * 1.03 ** (1 / 3))
        self.assertIsNone(h.at(1, dt.date(2026, 6, 9)))
        self.assertIsNone(h.at(1, dt.date(2026, 6, 4)))

    def test_drawdown(self):
        ds = [T0 + DAY * i for i in range(7)]
        x = F.drawdown(ds, [100, 110, 99, 104, 110, 120, 114])
        self.assertAlmostEqual(x["size"], -0.1)
        self.assertEqual((x["peak"], x["low"], x["recovered"]), (ds[1], ds[2], ds[4]))
        self.assertAlmostEqual(x["now"], -0.05)

    def test_share_of_90_day_windows_ahead_of_the_benchmark(self):
        for ours, expect in ((0.0002, 1), (0.00005, 0)):
            o, _, _ = self.page({1: flat(ours), **PEERS}, bench=flat(0.0001))
            self.assertEqual(o["beat90"], expect)
        o, _, _ = self.page({1: flat(0.0002, start=dt.date(2026, 9, 1)), **PEERS}, txs=(("2026-11-10", "buy", 1e7),), bench=flat(0.0001))
        self.assertIsNone(o["beat90"])

    def test_short_history_shows_no_risk_figures(self):
        o, _, _ = self.page({1: flat(0.0002, start=dt.date(2026, 11, 2)), **PEERS}, txs=(("2026-11-10", "buy", 1e7),))
        self.assertFalse(o["risk"]["enough"])
        self.assertEqual(o["assessment"]["state"], "unknown")


class Peers(Base):
    def test_closed_fund_still_ranked_in_past_months(self):
        dead = {d: v for d, v in flat(0.0009).items() if d < dt.date(2026, 7, 15)}
        o, _, _ = self.page({1: flat(0.0009 - 1e-5), **PEERS, 20: dead})
        m = {x["month"]: x for x in o["ranks"] if x["q"]}
        self.assertEqual(m["2026-06-30"]["rank"], 2)
        self.assertEqual(m["2026-08-31"]["rank"], 1)


class Verdict(Base):
    CFG = {"ytm_pct": 7.0, "expense_ratio_pct": 0.2, "mod_duration_yrs": 0.4, "factsheet_date": "2026-11-30"}

    def test_arbitrage_is_compared_with_the_middle_fund(self):
        o, _, _ = self.page({1: flat(0.0002), **PEERS}, cat="Hybrid Scheme - Arbitrage Fund", cfg=self.CFG)
        self.assertEqual(o["ref"]["kind"], "median")
        self.assertTrue(o["facts"]["arbitrage"])

    def test_good_fund_is_keep_and_weak_fund_is_not(self):
        o, _, _ = self.page({1: flat(0.0003), **PEERS}, cfg=self.CFG)
        self.assertEqual(o["assessment"]["state"], "keep")
        o, _, _ = self.page({1: flat(0.0001), **PEERS}, cfg=self.CFG)
        self.assertEqual(o["assessment"]["state"], "watch")

    def test_exit_only_when_a_person_proposes_it(self):
        o, _, _ = self.page({1: flat(0.0001), **PEERS})
        self.assertNotEqual(o["assessment"]["state"], "exit")
        o, _, _ = self.page({1: flat(0.0003), **PEERS}, decisions=[{"scheme_code": 1, "type": "exit", "title": "Move to X", "status": "pending"}])
        self.assertEqual(o["assessment"]["state"], "exit")

    def test_futures_premium_ignores_the_last_days_of_a_contract(self):
        d1, d2 = dt.date(2026, 12, 18), dt.date(2026, 12, 23)
        m = {"fut_ann_premium_pct": {d1: 7.0, d2: -5.7}, "fut_days": {d1: 11, d2: 6}}
        self.assertEqual(F.facts({"category": "Arbitrage Fund"}, {}, m)["spread"]["premium"], 7.0)

    def test_no_holdings(self):
        o, _, _ = self.page({1: flat(0.0002), **PEERS}, txs=(("2026-06-01", "buy", 1e7), ("2026-09-01", "sell", None, "all")))
        self.assertIsNone(o)


if __name__ == "__main__":
    unittest.main()
