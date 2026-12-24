# Sign-in

People sign in with their Google work account. The data stays encrypted as before. Its key sits in one Firestore document (`access/site`, field `key`) that only the listed emails can read, so a signed-in person who is not on the list gets nothing.

While `site/auth-config.js` is `null`, the page asks for the passphrase instead.

## Set up once (Firebase free plan)

Sign in to https://console.firebase.google.com with a company account, so the project belongs to the company.

1. **Create a project.** Google Analytics is not needed.
2. **Authentication** > Get started > Sign-in method > **Google** > Enable > choose a support email > Save.
3. **Authentication** > Settings > Authorized domains: add `nirav026.github.io`. Add `localhost` too if it is missing (for testing).
4. **Firestore Database** > Create database > production mode. Location: Mumbai (`asia-south1`).
5. **Firestore Database** > Rules: replace everything with the contents of `firestore.rules` (git-ignored; made from `firestore.rules.example`) > Publish.
6. **Firestore Database** > Data > Start collection `access` > document ID `site` > field `key`, type string, value: the dashboard passphrase, with no space or line break at the end.
7. **Project settings** > Your apps > Web app (`</>`) > register it. Copy `apiKey`, `authDomain`, `projectId` and `appId` into `site/auth-config.js`. These four are public by design.

## Changing who has access

Edit the email list in the Firestore rules and publish. It applies the next time a person opens or reloads the page.

After removing someone, also change the passphrase: they could have kept the old key and a copy of the data file. Set the new one in the `DASHBOARD_PASSPHRASE` secret, run the build, and update the `key` field. Until both match, the page says the access key is out of date.

## Try it locally

`python tests/preview_login.py`, then http://localhost:8766. It uses a pretend Google window and follows the email list in `firestore.rules`.

## Limits

- Access is as safe as each person's Google account. Two-step verification is advised.
- People stay signed in on a device until they choose **Sign out**.
- The passphrase still opens the data file for anyone who has it, so keep it private.
- `data.enc` and `status.json` (data date and update time) can still be downloaded by anyone. The first is encrypted; the second has no portfolio figures.
