"""The daily record is only added to, private, and shows any tampering. Fictional figures."""
import base64
import datetime as dt
import pathlib
import sys
import tempfile
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tracker"))
import record as R  # noqa: E402

KEY, OTHER = (base64.b64encode(bytes([i]) * 32).decode() for i in (1, 2))
DAY = dt.date(2026, 3, 10)


def dash(*series):
    return {"asof": series[-1][0], "series": [list(s) for s in series], "status": {"label": "No action required"}, "market": [],
            "periods": {"1D": None, "ALL": {"gain": 5.0, "ret": 0.1, "fd": [1, 4]}},
            "funds": [{"code": 1, "name": "Fictional Fund", "value": 105.0, "capital": 100.0, "flags": [], "periods": {"1D": None, "ALL": {"gain": 5.0}}}]}


def ledger(amount=100.0):
    return {1: NS(txs=[{"date": dt.date(2026, 3, 2), "type": "buy", "units": 10.0, "amount": amount}])}


A, B, C = ("2026-03-02", 100, 100, 0), ("2026-03-03", 102, 100, 2), ("2026-03-04", 105, 100, 5)


class Record(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.p = pathlib.Path(t.name) / "r.jsonl"

    def add(self, d, l=None, key=KEY):
        return R.add(key, d, [{"code": 1, "units": 10.0, "nav": 10.5, "nav_date": d["asof"]}], l or ledger(), DAY, self.p)

    def kinds(self):
        return [(e["kind"], e["date"], e["figures"]) for e in R.read(KEY, self.p)[0]]

    def test_one_entry_a_day_and_nothing_on_a_rerun(self):
        self.assertEqual([self.add(dash(A)), self.add(dash(A)), self.add(dash(A, B))], [1, 0, 1])
        self.assertEqual(self.kinds(), [("first", A[0], [100, 100, 0]), ("first", B[0], [102, 100, 2])])
        e = R.read(KEY, self.p)[0][0]
        self.assertEqual(e["full"]["funds"][0]["units"], 10.0)
        self.assertEqual(e["full"]["transactions"], [[1, "2026-03-02", "buy", 10.0, 100.0]])

    def test_missed_day_is_marked_late(self):
        self.add(dash(A)); self.add(dash(A, B, C))
        self.assertEqual([k[:2] for k in self.kinds()], [("first", A[0]), ("late", B[0]), ("first", C[0])])

    def test_days_before_the_record_began_are_not_filled(self):
        self.add(dash(A, B)); self.add(dash(A, B, C))
        self.assertEqual([k[1] for k in self.kinds()], [B[0], C[0]])

    def test_correction_keeps_the_old_line(self):
        self.add(dash(A, B)); before = self.p.read_text()
        self.add(dash(A, ("2026-03-03", 101, 100, 1)))
        self.assertTrue(self.p.read_text().startswith(before))
        e = R.read(KEY, self.p)[0][-1]
        self.assertEqual((e["kind"], e["was"], e["figures"], e["why"]), ("correction", [102, 100, 2], [101, 100, 1], "prices changed"))
        self.assertEqual(self.add(dash(A, ("2026-03-03", 101, 100, 1))), 0)

    def test_changed_investment_is_the_reason_and_is_kept(self):
        self.add(dash(A, B))
        self.add(dash(("2026-03-03", 204, 200, 4)), ledger(200.0))
        e = R.read(KEY, self.p)[0][-1]
        self.assertEqual((e["why"], e["full"]["transactions"][0][-1]), ("investments changed", 200.0))

    def test_day_no_longer_held_is_a_correction_once(self):
        self.add(dash(A)); self.add(dash(A, B)); self.add(dash(B, C))
        self.assertIn(("correction", A[0], None), self.kinds())
        self.assertEqual(self.add(dash(B, C)), 0)

    def test_file_shows_nothing_and_lengths_match(self):
        self.add(dash(A)); self.add(dash(A, B, C))
        t = self.p.read_text()
        self.assertNotIn("Fictional", t)
        self.assertEqual(len({len(x) for x in t.split()}), 1)

    def test_tampering_and_wrong_key_are_found(self):
        self.add(dash(A)); self.add(dash(A, B)); self.add(dash(A, B, C))
        good = self.p.read_text(); L = good.split()
        for bad in ([L[0], L[2]], [L[1], L[0], L[2]], [L[0], L[1][:60] + ("A" if L[1][60] != "A" else "B") + L[1][61:], L[2]]):
            self.p.write_text("\n".join(bad) + "\n")
            with self.assertRaises(R.RecordError):
                R.read(KEY, self.p)
        self.p.write_text(good, newline="\r\n")  # Windows line endings are harmless
        self.assertEqual(len(R.read(KEY, self.p)[0]), 3)
        for k in (OTHER, None, "short"):
            with self.assertRaises(R.RecordError):
                self.add(dash(A, B, C, ("2026-03-05", 1, 1, 0)), key=k)
        self.assertEqual(len(R.read(KEY, self.p)[0]), 3)  # nothing was added


if __name__ == "__main__":
    unittest.main()
