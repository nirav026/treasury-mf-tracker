"""Marks the published page with a version, so browsers never mix it with an older copy.

Run by the workflow just before publishing. The version is a hash of the page's
own files, so it changes only when they do. site/index.html is changed in place:
do not commit the result. The page compares its version with version.json when it
opens and when Reload is pressed (Fresh in site/index.html).
"""
import hashlib
import json
import re
import sys
from pathlib import Path


def stamp(site):
    page = site / "index.html"
    html = page.read_text(encoding="utf-8")
    files = re.findall(r'(?:src|href)="([\w-]+\.(?:js|css))"', html)
    v = hashlib.sha256(b"".join(p.read_bytes() for p in [page, *(site / f for f in files)])).hexdigest()[:12]
    html, n = re.subn(r'<meta name="version" content="dev">', f'<meta name="version" content="{v}">', html)
    if n != 1 or not files:
        raise SystemExit("index.html has no version tag, or was already stamped")
    for f in files:
        html = html.replace(f'"{f}"', f'"{f}?v={v}"')
    page.write_text(html, encoding="utf-8", newline="\n")
    (site / "version.json").write_text(json.dumps({"v": v}), encoding="utf-8")
    return v


if __name__ == "__main__":
    print("Page version", stamp(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "site"))
