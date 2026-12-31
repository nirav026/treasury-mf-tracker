# Daily portfolio record

`data/daily-record.jsonl` keeps what the site showed for each NAV day. The site itself recalculates past
figures on every build; this file is only ever added to.

| Entry | When it is added |
|---|---|
| `first` | The first time a NAV day is published: value, capital, gains, each fund's units, NAV and value, the transactions behind them, status and market figures |
| `late` | A day no build published, filled in afterwards: value, capital and gain only |
| `correction` | A recorded day whose figures are now different: old and new figures, and whether investments or prices changed. The earlier entry stays |

The record starts on the day it was switched on; earlier days are not filled in.

## Privacy

- Every entry is encrypted (AES-256-GCM) with `"record_key"` from the holdings file, which is in the `HOLDINGS_JSON` secret. It is unrelated to sign-in passwords.
- Entries are padded to equal lengths. Dates and amounts are not readable; the time of each commit is.
- Each entry holds the hash of the line before it, so changing, removing or reordering lines inside the file is found. Removing the newest lines shows only in the Git history.

**Keep `record_key` when editing the holdings file, and keep a private copy of that file.** Without the key the record cannot be read.
To make a key: `python -c "import secrets,base64;print(base64.b64encode(secrets.token_bytes(32)).decode())"`

## Reading it

```
python tracker/record.py                               # check it and list it
python tracker/record.py --csv .secrets/record.csv     # as a spreadsheet; keep it private
```

The workflow's last step checks the record after each build and fails the run if the day was not saved.
