"""RBI's new pages, and yields the source finishes after midnight."""
import datetime as dt
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tracker"))
import build as B  # noqa: E402
import sources as S  # noqa: E402

D31, J1 = dt.date(2026, 12, 31), dt.date(2027, 1, 1)


class Sources(unittest.TestCase):
    def test_rbi_list(self):
        p = '<a href="/press-releases/money-market-operations-december-31-2026-645759">x</a><a href="/press-releases/money-supply-645700">y</a>'
        self.assertEqual(S.parse_rbi_list(p), {D31: "https://www.rbi.org.in/press-releases/money-market-operations-december-31-2026-645759"})

    def test_overnight_rates_in_both_layouts(self):
        new = "A. \xa0 Overnight Segment (I+II) \xa0 5,87,984.21 6.24 5.00-8.40 I. Call Money\xa0 \xa0 11,132.58 6.27 5.10-6.50 II. Triparty Repo \xa0 4,16,613.85 6.23 6.10-6.60 B. Term Segment III. Triparty Repo 10,825.00 6.26 6.00"
        old = "A. Overnight Segment Call Money 11,132.58 6.27 5.10 Triparty Repo 4,16,613.85 6.23 6.10"
        for t in (new, old):
            self.assertEqual(S._overnight_rates(t), {"treps": 6.23, "call": 6.27})
        self.assertEqual(S._overnight_rates("Page not found"), {})

    def test_settle(self):
        m = {"k": {D31: "6.87"}, "k_d": {D31: "0.029"}}
        B.settle(m, "k", {"date": J1, "value": 6.97, "d": 0.029}); self.assertEqual(m["k"][D31], "6.87")  # change carried over
        B.settle(m, "k", {"date": J1, "value": 6.90, "d": 0.031}); self.assertEqual(m["k"][D31], "6.87")  # only rounding
        B.settle(m, "k", {"date": J1, "value": 6.97, "d": 0.197}); self.assertEqual((m["k"][D31], m["k_d"][D31]), (6.773, -0.068))
        B.settle(m, "k", {"date": J1, "value": 6.97, "d": 0.197}); self.assertEqual(m["k_d"][D31], -0.068)  # once only
        B.settle(m, "none", {"date": J1, "value": 6.97, "d": 0.197}); self.assertNotIn("none", m)


if __name__ == "__main__":
    unittest.main()
