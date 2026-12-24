"""A planned fund with no purchases must not appear as a holding."""
import datetime as dt
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tracker"))
import build as B  # noqa: E402
import dashboard as DB  # noqa: E402


class Store:
    def sorted(self, code):
        return ([dt.date(2026, 1, 1)], [10.0])


class Planned(unittest.TestCase):
    def test_no_purchases_is_not_held(self):
        held, _ = DB.split_holdings({"funds": [{"scheme_code": 1, "label": "Planned", "transactions": []}]}, Store())
        self.assertEqual(held["funds"], [])

    def test_closed_scheme_with_old_nav_is_ignored(self):
        st = B.NavStore()
        before = min(min(s) for s in st.series.values() if s)
        row = {"code": -1, "name": "Closed Fund", "plan": "Direct Plan", "option": "Growth", "nav": 10.0,
               "date": dt.date(2019, 5, 10), "cat": "X"}
        st.add([row], {"X"})
        self.assertNotIn(-1, st.series)
        self.assertEqual(min(min(s) for s in st.series.values() if s), before)

    def test_archive_keeps_both_plans_apart(self):
        row = lambda c, plan: {"code": c, "name": "Fund A", "plan": plan, "option": "Growth", "nav": 10.0,  # noqa: E731
                               "date": dt.date(2024, 5, 10), "cat": "X"}
        navs, names = {}, {}
        B.archive_rows([row(1, "Direct Plan"), row(2, "Regular Plan")], ["X"], navs, names)
        self.assertEqual({c: n["direct"] for c, n in names.items()}, {1: "1", 2: "0"})

    def test_regular_funds_are_scored_against_regular_funds(self):
        st, end = B.NavStore(), dt.date(2026, 12, 23)
        reg = B.v2.scorecard(st, end, 0.055, direct=False)
        for card in reg.values():
            self.assertTrue(all(not st.schemes[c]["direct"] for c in card["rows"]))
        self.assertTrue(reg)

    def test_every_peer_is_the_same_plan_and_growth(self):
        st = B.NavStore()
        for code, sc in st.schemes.items():
            if sc["direct"] or not st.peer_ok(code):
                continue
            for q in B.peers_of(st, code):
                p = st.schemes[q]
                self.assertIn("regular", (p["plan"] + p["name"]).lower(), p)
                self.assertTrue(B.is_growth(p), p)


if __name__ == "__main__":
    unittest.main()
