"""Daily portfolio record: what the site showed for each NAV day, kept for good.

data/daily-record.jsonl has one encrypted line per entry and is only ever added
to. The key is "record_key" in the holdings file. Each entry holds the hash of
the line before it, so a changed, removed or reordered line is found.
See docs/daily-record.md

  python tracker/record.py                 check the record and list it
  python tracker/record.py --csv FILE      also write it as a CSV file (private!)
  python tracker/record.py --check         check only; prints no figures
"""

import argparse
import base64
import csv
import datetime as dt
import hashlib
import json
import os
import secrets
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "data" / "daily-record.jsonl"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
BLOCK = 2048      # entries are padded, so their length says nothing about the holdings
START = "0" * 64
KEEP_DAYS = 790   # build.py keeps 800 days of NAVs; older days can no longer be compared


class RecordError(Exception):
    pass


def _key(text):
    try:
        k = base64.b64decode(text or "", validate=True)
    except ValueError:
        k = b""
    if len(k) != 32:
        raise RecordError("record_key is missing from the holdings file or is not valid")
    return k


def _aes(key):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM(key)


def seal(key, n, entry):
    raw = zlib.compress(json.dumps(entry, separators=(",", ":"), ensure_ascii=False).encode(), 9)
    raw = len(raw).to_bytes(4, "big") + raw
    raw += b"\0" * (-len(raw) % BLOCK)
    iv = secrets.token_bytes(12)
    return json.dumps({"n": n, "d": base64.b64encode(iv + _aes(key).encrypt(iv, raw, str(n).encode())).decode()}, separators=(",", ":"))


def read(key_text, path=FILE):
    """(entries, hash of the last line). Stops at the first sign of damage."""
    key, out, prev = _key(key_text), [], START
    for n, line in enumerate(path.read_text(encoding="utf-8").split() if path.exists() else [], 1):
        try:
            x = json.loads(line)
            d = base64.b64decode(x["d"])
            raw = _aes(key).decrypt(d[:12], d[12:], str(n).encode())
            e = json.loads(zlib.decompress(raw[4:4 + int.from_bytes(raw[:4], "big")]))
        except Exception as err:  # noqa: BLE001  wrong key, or an altered line
            raise RecordError(f"entry {n} cannot be opened: the key is wrong or the line was changed") from err
        if x["n"] != n or e["prev"] != prev:
            raise RecordError(f"entry {n} does not follow the one before it")
        out.append(e)
        prev = hashlib.sha256(line.encode()).hexdigest()
    return out, prev


def snapshot(dash, pages, ledgers):
    """The Dashboard's figures on the latest NAV day, with the transactions behind them."""
    units = {p["code"]: p for p in pages}
    funds = [{"code": f["code"], "name": f["name"], "value": round(f["value"], 2), "capital": round(f["capital"], 2),
              **{k: units.get(f["code"], {}).get(k) for k in ("units", "nav", "nav_date")},
              "gain": {p: x and x["gain"] for p, x in f["periods"].items()}, "flags": [g["text"] for g in f["flags"]]} for f in dash["funds"]]
    tx = sorted([c, t["date"].isoformat(), t["type"], round(t["units"], 4), round(t["amount"], 2)] for c, l in ledgers.items() for t in l.txs)
    return {"funds": funds, "transactions": tx, "status": dash["status"]["label"], "fd_rate": dash.get("fd_rate"),
            "periods": {p: x and {"gain": round(x["gain"], 2), "ret": x["ret"], "fd": (x.get("fd") or [None])[-1]} for p, x in dash["periods"].items()},
            "market": [[r["key"], r["value"], r["date"]] for r in dash["market"]]}


def pending(entries, series, asof, today, snap):
    """The entries this build should add.
    first       the latest NAV day, the first time it is published
    late        an earlier day that no build published
    correction  a recorded day whose figures are now different"""
    now = {r[0]: r[1:] for r in series}  # date: value, capital, gain since the first investment
    if asof not in now:
        return []
    last, tx = {}, None
    for e in entries:
        last[e["date"]] = e["figures"]
        tx = e["full"]["transactions"] if e.get("full") else tx
    why = "investments changed" if tx is not None and tx != snap["transactions"] else "prices changed"
    begin, limit, out = min(last, default=asof), (today - dt.timedelta(days=KEEP_DAYS)).isoformat(), []
    for d in sorted(set(now) | set(last)):
        if d < limit:
            continue
        fig = now.get(d)
        if d not in last:
            if d == asof:
                out.append({"kind": "first", "date": d, "figures": fig, "full": snap})
            elif d > begin:
                out.append({"kind": "late", "date": d, "figures": fig})
        elif fig != last[d]:
            out.append({"kind": "correction", "date": d, "figures": fig, "was": last[d], "why": why})
    if out and why == "investments changed" and not any(e.get("full") for e in out):
        out[-1]["full"] = snap  # keep the transactions that caused it
    return out


def add(key_text, dash, pages, ledgers, today, path=FILE):
    """Adds this build's entries. Returns how many were added."""
    if not dash.get("asof") or not dash.get("series"):
        return 0
    entries, prev = read(key_text, path)
    new, key = pending(entries, dash["series"], dash["asof"], today, snapshot(dash, pages, ledgers)), _key(key_text)
    saved = dt.datetime.now(IST).isoformat(timespec="minutes")
    for i, e in enumerate(new, len(entries) + 1):
        line = seal(key, i, {"prev": prev, "saved": saved, **e})
        with path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
        prev = hashlib.sha256(line.encode()).hexdigest()
    return len(new)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", metavar="FILE")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    raw = os.environ.get("HOLDINGS_JSON", "").strip()
    if not raw and (ROOT / "holdings.json").exists():
        raw = (ROOT / "holdings.json").read_text(encoding="utf-8")
    h = json.loads(raw or "{}")
    if not h.get("funds"):
        return print("Daily record: no investments")
    try:
        entries, _ = read(h.get("record_key"))
        status = ROOT / "site" / "status.json"
        if a.check and not (status.exists() and json.loads(status.read_text(encoding="utf-8")).get("recorded")):
            raise RecordError("the last build did not save its entry")
    except RecordError as e:
        sys.exit(f"Daily record: {e}")
    print(f"Daily record: {len(entries)} entries, all intact")
    if a.check:
        return
    rows = [[e["date"], e["kind"], e["saved"], *(e["figures"] or ["", "", ""]), e.get("why", "")] for e in entries]
    head = ["NAV day", "Entry", "Saved (IST)", "Value", "Capital", "Gain since first investment", "Reason"]
    for r in [head] + rows:
        print("  ".join(str(x) for x in r))
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerows([head] + rows)


if __name__ == "__main__":
    main()
