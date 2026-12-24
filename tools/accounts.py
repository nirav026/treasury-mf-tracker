"""Who can sign in.

    python tools/accounts.py add name@company.com      new account, or a reset
    python tools/accounts.py remove name@company.com
    python tools/accounts.py apply CODE                a password change someone sent
    python tools/accounts.py list

Then commit site/accounts.json and push: the build that follows makes it live.
Starting passwords are written to .secrets/starting-passwords.txt and never
printed. .secrets/ (git-ignored) also says which account is whose.
"""
import base64
import binascii
import json
import re
import secrets
import sys
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

ROOT = Path(__file__).resolve().parents[1]
ACCOUNTS, SECRETS = ROOT / "site" / "accounts.json", ROOT / ".secrets"
WHO, STARTING = SECRETS / "accounts.json", SECRETS / "starting-passwords.txt"
ITER = 1_000_000
LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"  # none that look alike
FIELDS = {"id", "pub", "salt", "iv", "iter", "priv"}


def b64(x):
    return base64.b64encode(x).decode()


def starting_password():
    return "-".join("".join(secrets.choice(LETTERS) for _ in range(5)) for _ in range(4))


def make(uid, email, password):
    pair = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    salt, iv = secrets.token_bytes(16), secrets.token_bytes(12)
    key = PBKDF2HMAC(hashes.SHA256(), 32, salt, ITER).derive(f"{email.strip().lower()}\n{password}".encode())
    der = pair.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    pub = pair.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return {"id": uid, "pub": b64(pub), "salt": b64(salt), "iv": b64(iv), "iter": ITER, "priv": b64(AESGCM(key).encrypt(iv, der, None))}


def read_code(code):
    """A password change from the site, checked before it is used."""
    try:
        a = json.loads(base64.b64decode("".join(code.split()), validate=True))
        assert set(a) == FIELDS and re.fullmatch(r"[0-9a-f]{12}", a["id"]) and a["iter"] >= ITER
        assert len(base64.b64decode(a["salt"])) == 16 and len(base64.b64decode(a["iv"])) == 12 and base64.b64decode(a["priv"])
        assert serialization.load_der_public_key(base64.b64decode(a["pub"])).key_size >= 3072
    except (AssertionError, ValueError, TypeError, AttributeError, KeyError, binascii.Error):
        sys.exit("That is not a complete code from the site.")
    return a


def load(p, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def main(args):
    if not args or args[0] not in ("add", "remove", "apply", "list"):
        sys.exit(__doc__)
    accounts, who = load(ACCOUNTS, []), load(WHO, {})
    cmd, what = args[0], (args[1] if len(args) > 1 else "")
    if cmd == "list":
        print("\n".join(who.get(a["id"], "unknown") for a in accounts) or "No accounts"); return
    if not what:
        sys.exit(__doc__)
    if cmd == "apply":
        new = read_code(what)
        if new["id"] not in {a["id"] for a in accounts}:
            sys.exit("That code belongs to no current account.")
        accounts = [new if a["id"] == new["id"] else a for a in accounts]
        print(f"New password set for {who.get(new['id'], 'an unknown account')}. Make sure the code came from them.")
    else:
        email = what.strip().lower()
        old = {i for i, e in who.items() if e == email}
        if cmd == "remove" and not old:
            sys.exit(f"{email} has no account.")
        accounts = [a for a in accounts if a["id"] not in old]
        who = {i: e for i, e in who.items() if i not in old}
        SECRETS.mkdir(exist_ok=True)
        if cmd == "add":
            uid, password = secrets.token_hex(6), starting_password()
            accounts.append(make(uid, email, password)); who[uid] = email
            with STARTING.open("a", encoding="utf-8") as f:
                f.write(f"{email}   {password}\n")
            print(f"Added {email}. Starting password is in {STARTING.relative_to(ROOT)}")
        else:
            print(f"Removed {email}")
        WHO.write_text(json.dumps(who, indent=1), encoding="utf-8")
    ACCOUNTS.write_text(json.dumps(accounts, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
