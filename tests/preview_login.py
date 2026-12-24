"""Try the Google sign-in page without Google.   python tests/preview_login.py

Serves site/ on http://localhost:8766 with a pretend Google window and a
pretend Firestore that follows the email list in firestore.rules. Only
http://localhost can reach it, and it is never part of the published site.
"""
import base64
import http.server
import json
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tracker"))
KEY = secrets.token_urlsafe(24)  # made up on each start

APP = "export const initializeApp = c => c;"
AUTH = """
const K = "pretend-user", wrap = u => u && ({ ...u, getIdToken: async () => btoa(JSON.stringify(u)) });
export class GoogleAuthProvider { setCustomParameters() {} }
export const getAuth = () => ({ currentUser: wrap(JSON.parse(localStorage.getItem(K))), authStateReady: async () => {} });
export const signOut = async a => { localStorage.removeItem(K); a.currentUser = null; };
export const signInWithPopup = (a) => new Promise((ok, no) => {
  const w = open("/pretend-google", "g", "width=420,height=480");
  if (!w) return no({ code: "auth/popup-blocked" });
  const done = e => { if (e.source !== w || e.origin !== location.origin) return; clearInterval(t); removeEventListener("message", done);
    localStorage.setItem(K, JSON.stringify(e.data)); a.currentUser = wrap(e.data); ok(); };
  const t = setInterval(() => { if (w.closed) { clearInterval(t); removeEventListener("message", done); no({ code: "auth/popup-closed-by-user" }); } }, 300);
  addEventListener("message", done);
});
"""


def allowed():
    p = ROOT / "firestore.rules"
    text = (p if p.exists() else ROOT / "firestore.rules.example").read_text(encoding="utf-8")
    return re.findall(r"'([^']+@[^']+)'", text)


def window():
    rows = "".join(f"<button>{e}</button>" for e in allowed() + ["someone.else@gmail.com"])
    return ("<!doctype html><meta name=viewport content='width=device-width'><title>Pretend Google</title><style>body{font:15px system-ui;padding:24px}"
            "button{display:block;width:100%;padding:12px;margin:8px 0;text-align:left;font:inherit;background:#fff;border:1px solid #ccc;border-radius:8px;cursor:pointer}</style>"
            f"<h3>Pretend Google window</h3><p>For testing only. Pick who is signing in.</p>{rows}"
            "<script>document.querySelectorAll('button').forEach(b=>b.onclick=()=>{opener.postMessage({email:b.textContent},location.origin);close()})</script>")


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(ROOT / "site"), **k)

    def out(self, body, kind="text/javascript", code=200):
        body = body.encode()
        self.send_response(code); self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store"); super().end_headers()

    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0]
        if path == "/auth-config.js":
            return self.out('window.AUTH = { projectId: "pretend", sdk: "/pretend-sdk/", store: "/pretend-store/" };')
        if path == "/pretend-sdk/firebase-app.js":
            return self.out(APP)
        if path == "/pretend-sdk/firebase-auth.js":
            return self.out(AUTH)
        if path == "/pretend-google":
            return self.out(window(), "text/html")
        if path.startswith("/pretend-store/"):
            try:
                who = json.loads(base64.b64decode(self.headers["Authorization"].split()[1]))["email"]
            except Exception:  # noqa: BLE001
                return self.out("{}", "application/json", 401)
            if who.lower() not in allowed():
                return self.out("{}", "application/json", 403)
            return self.out(json.dumps({"fields": {"key": {"stringValue": KEY}}}), "application/json")
        if path == "/data.enc":  # the preview data, really encrypted, so opening it needs the key
            import build
            return self.out(json.dumps(build.encrypt((ROOT / "site/data.json").read_bytes(), KEY)), "application/json")
        if path == "/data.json":
            return self.send_error(404)
        return super().do_GET()


if __name__ == "__main__":
    print("http://localhost:8766")
    http.server.ThreadingHTTPServer(("127.0.0.1", 8766), Handler).serve_forever()
