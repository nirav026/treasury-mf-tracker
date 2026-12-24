# Sign-in

People sign in with their work email and a password. No outside service is involved.

## How it works

- Each person has a key pair. `site/accounts.json` holds the public half, and the private half locked with their email and password (PBKDF2-SHA256, 1,000,000 rounds, AES-256-GCM). It contains no emails or passwords.
- Every build encrypts the data with a new random key and locks that key to each public key (RSA-OAEP, 3072 bits).
- "Keep me signed in" stores a key in the browser that cannot be copied out of it. The password is never stored.

## Managing accounts

| To | Run |
|---|---|
| Add someone, or reset a forgotten password | `python tools/accounts.py add name@company.com` |
| Remove someone | `python tools/accounts.py remove name@company.com` |
| Apply a password change | `python tools/accounts.py apply CODE` |
| See who has an account | `python tools/accounts.py list` |

Then commit `site/accounts.json` and push. It takes effect when the build finishes. Starting passwords are written to `.secrets/starting-passwords.txt`; send each one privately.

## Changing a password

Account icon > Change password. The site has no server to save it on, so it produces a code to send to the person who runs the site. The code does not reveal the password. Before applying one, make sure it really came from that person. The old password works until then.

## Limits

- `accounts.json` and `data.enc` are public files, so passwords face unlimited guessing. Never use short, shared or predictable ones.
- Someone removed can no longer open new data, but may have kept what they already saw. A password that was changed still opens data files published before the change.
- `status.json` (data date and update time) is public. It has no portfolio figures.
