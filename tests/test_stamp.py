"""Every script and style of the published page carries the page's version."""
import json
import pathlib
import re
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tracker"))
import stamp as T  # noqa: E402


class Stamp(unittest.TestCase):
    def copy(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        for f in ROOT.glob("site/*.*"):
            if f.suffix in (".html", ".js", ".css"):
                shutil.copy(f, t.name)
        return pathlib.Path(t.name)

    def test_stamp(self):
        a, b = self.copy(), self.copy()
        v = T.stamp(a); html = (a / "index.html").read_text(encoding="utf-8")
        self.assertEqual(json.loads((a / "version.json").read_text())["v"], v)
        self.assertIn(f'<meta name="version" content="{v}">', html)
        self.assertEqual(set(re.findall(r'(?:src|href)="[\w-]+\.(?:js|css)([^"]*)"', html)), {f"?v={v}"})
        (b / "dashboard.js").write_text("changed")
        self.assertNotEqual(T.stamp(b), v)
        with self.assertRaises(SystemExit):
            T.stamp(a)


if __name__ == "__main__":
    unittest.main()
