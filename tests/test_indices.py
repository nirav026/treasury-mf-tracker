"""Official benchmark values and how the Funds page uses them."""
import datetime as dt
import math
import unittest

from test_funds import PEERS, Base, flat
import indices as I

D = dt.timedelta
END = dt.date(2026, 12, 22)
NAME = "CRISIL Money Market A-I Index"


def level(d):
    n = (d - dt.date(2025, 1, 1)).days
    return 1000 * math.exp(0.00018 * n + 0.0004 * math.sin(n / 9))


def rows(d, wrong=False):
    r = {"benchmark": "crisil  money market A-I index", "navDate": f"{d:%d-%b-%Y}"}
    for key, n, m in I.PERIODS:
        ref = I.months_back(d, m) if m else d - D(days=n)
        g = level(d) / level(ref) - 1
        r[key] = g * 100 if m == 12 else g * 36500 / (d - ref).days
    if wrong:
        r["return7DaysBenchmark"] += 3
    return r


class Values(unittest.TestCase):
    def days(self, n=300):
        return [d for i in range(n) if (d := END - D(days=i)).weekday() < 5]

    def check(self, got):
        for d in got:
            self.assertAlmostEqual(got[d] / got[END] / (level(d) / level(END)), 1, places=5)

    def test_values_are_rebuilt_from_returns(self):
        seen = {d: I.read_amfi([rows(d)], d)[NAME] for d in self.days()}
        got, bad = I.chain({}, seen)
        self.assertEqual((len(got), bad), (len(seen), []))
        self.check(got)

    def test_wrong_figures_do_not_shift_values(self):
        seen = {d: I.read_amfi([rows(d, wrong=d == END - D(days=40))], d)[NAME] for d in self.days()}
        self.check(I.chain({}, seen)[0])

    def test_most_common_figure_wins(self):
        self.assertEqual(I.read_amfi([rows(END), rows(END, True), rows(END)], END), I.read_amfi([rows(END)], END))

    def test_update_continues_from_stored_values(self):
        seen = {d: I.read_amfi([rows(d)], d)[NAME] for d in self.days()}
        full = I.chain({}, seen)[0]
        cut = END - D(days=10)
        got = I.chain({d: x for d, x in full.items() if d < cut}, {d: g for d, g in seen.items() if d >= cut})[0]
        for d in full:
            self.assertAlmostEqual(got[d] / full[d], 1, places=7)

    def test_months_back(self):
        self.assertEqual(I.months_back(dt.date(2026, 3, 31), 1), dt.date(2026, 2, 28))
        self.assertEqual(I.months_back(dt.date(2027, 1, 15), 1), dt.date(2026, 12, 15))
        self.assertEqual(I.months_back(dt.date(2026, 12, 31), 12), dt.date(2025, 12, 31))


class OnThePage(Base):
    def go(self, index):
        import funds as F
        real = F.History.__init__

        def init(self, store, archive=(), schemes=None, bench=None):
            real(self, store, archive, schemes, {**(bench or {}), NAME: index})
        F.History.__init__ = init
        try:
            return self.page({1: flat(0.0002), **PEERS}, bench=flat(0.0003), cfg={"benchmark": NAME})[0]
        finally:
            F.History.__init__ = real

    def test_official_benchmark_is_used_before_the_stand_in(self):
        o = self.go(flat(0.0001))
        self.assertEqual((o["ref"]["kind"], o["ref"]["name"]), ("official", NAME))
        self.assertLess(o["compare"]["1M"]["ref"]["r"][-1], o["compare"]["1M"]["ours"]["r"][-1])

    def test_one_day_late(self):
        x = flat(0.0001); del x[max(x)]
        c = self.go(x)["compare"]
        self.assertIsNone(c["1D"]["ref"])
        r = c["1M"]["ref"]
        self.assertEqual(r["at"], len(c["1M"]["days"]) - 2)
        self.assertIsNone(r["r"][-1])

    def test_old_values_fall_back_to_the_stand_in(self):
        x = {d: v for d, v in flat(0.0001).items() if d < max(flat(0.0001)) - D(days=9)}
        self.assertEqual(self.go(x)["ref"]["kind"], "benchmark")


if __name__ == "__main__":
    unittest.main()
