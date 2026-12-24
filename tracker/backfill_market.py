"""One-off: fill in market history the daily job cannot reach back to.

  python tracker/backfill_market.py                     # USD/INR and Brent, 2 years
  python tracker/backfill_market.py --rbi 63760 64240   # TREPS and call, by RBI release number

Only public market data is written (data/market.csv). Safe to run again.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build as B  # noqa: E402
import sources as S  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rbi", nargs=2, type=int, metavar=("FIRST", "LAST"))
    a = ap.parse_args()
    if a.rbi:
        got = S.rbi_money_market_archive(*a.rbi)
    else:
        got = {}
        for sym, key, label in B.YAHOO_SERIES:
            for d, v in S.yahoo_closes(sym, label, "2y").items():
                got.setdefault(d, {})[key] = v
    m = B.load_market()
    for d, vals in got.items():
        for k, v in vals.items():
            m.setdefault(k, {}).setdefault(d, v)
    B.save_market(m)
    print(f"{len(got)} days read" + (f", {min(got)} to {max(got)}" if got else ""))
