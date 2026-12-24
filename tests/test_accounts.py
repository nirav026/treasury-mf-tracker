"""Accounts and the encrypted data file."""
import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tracker"), str(ROOT / "tools")]
import accounts as A  # noqa: E402
import build as B  # noqa: E402
from cryptography.exceptions import InvalidTag  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import padding  # noqa: E402
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC  # noqa: E402

un = base64.b64decode


def private(a, email, password):
    k = PBKDF2HMAC(hashes.SHA256(), 32, un(a["salt"]), a["iter"]).derive(f"{email}\n{password}".encode())
    return serialization.load_der_private_key(AESGCM(k).decrypt(un(a["iv"]), un(a["priv"]), None), None)


def open_file(enc, a, key):
    k = key.decrypt(un(enc["keys"][a["id"]]), padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None))
    return AESGCM(k).decrypt(un(enc["iv"]), un(enc["ct"]), None)


class Accounts(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); d = Path(self.dir.name)
        self.was = A.ROOT, A.ACCOUNTS, A.SECRETS, A.WHO, A.STARTING
        A.ROOT, A.ACCOUNTS, A.SECRETS = d, d / "accounts.json", d / ".secrets"
        A.WHO, A.STARTING = A.SECRETS / "accounts.json", A.SECRETS / "starting-passwords.txt"

    def tearDown(self):
        A.ROOT, A.ACCOUNTS, A.SECRETS, A.WHO, A.STARTING = self.was
        self.dir.cleanup()

    def saved(self):
        return json.loads(A.ACCOUNTS.read_text())

    def test_each_person_opens_the_data_with_their_own_password_only(self):
        A.main(["add", "A@example.com"]); A.main(["add", "b@example.com"])
        a, b = self.saved()
        pw = dict(x.split() for x in A.STARTING.read_text().splitlines())
        enc = B.encrypt(b"figures", [a, b])
        for acc, email in ((a, "a@example.com"), (b, "b@example.com")):
            self.assertEqual(open_file(enc, acc, private(acc, email, pw[email])), b"figures")
        with self.assertRaises(InvalidTag):
            private(a, "a@example.com", pw["b@example.com"])
        self.assertNotIn("example.com", A.ACCOUNTS.read_text())
        self.assertNotIn("figures", json.dumps(enc))

    def test_remove_reset_and_change(self):
        A.main(["add", "a@example.com"]); A.main(["add", "b@example.com"])
        a, b = self.saved()
        A.main(["remove", "a@example.com"])
        self.assertEqual(self.saved(), [b])
        self.assertNotIn(a["id"], B.encrypt(b"x", self.saved())["keys"])
        new = A.make(b["id"], "b@example.com", "a new long password")
        A.main(["apply", base64.b64encode(json.dumps(new).encode()).decode()])
        self.assertEqual(self.saved(), [new])
        A.main(["add", "b@example.com"])  # a reset replaces the account
        self.assertEqual(len(self.saved()), 1)

    def test_bad_codes_are_refused(self):
        A.main(["add", "a@example.com"]); a = self.saved()[0]
        code = lambda x: base64.b64encode(json.dumps(x).encode()).decode()  # noqa: E731
        for bad in ("nonsense", code({**a, "iter": 1}), code({**a, "id": "0" * 12}), code({**a, "pub": "AAAA"}), code(a)[:-40]):
            with self.assertRaises(SystemExit):
                A.main(["apply", bad])
        self.assertEqual(self.saved(), [a])


if __name__ == "__main__":
    unittest.main()
