# Market helper

Browsers may not read Yahoo Finance or RBI directly, so the reload button asks a small Cloudflare Worker
(`helper/market.mjs`) for USD/INR, Brent and TREPS. It handles no portfolio data and
answers only the addresses in `SITES`. An answer is reused for 60 seconds.

- Fund and portfolio figures still come from the scheduled build.
- If the helper or a source fails, the saved figures stay and the page says so.
- G-Sec yields stay on the scheduled build: TradingEconomics shows Workers a robot check, which must not be bypassed.
- TREPS changes once a day, when RBI publishes it.

## Setting it up

1. In Cloudflare: Workers & Pages > Create > Hello World, then Edit code.
2. Paste `helper/market.mjs` without the word `export` in front of its functions (keep `export default`), and deploy.
3. Put the Worker's address in the holdings file as `"market_helper"` and set the `HOLDINGS_JSON` secret again.
   It is published only inside the encrypted data.

## Starting the builds on time

GitHub's own schedule often starts hours late, so the Worker starts the build every 4 hours: 03:45, 07:45, 11:45,
15:45, 19:45 and 23:45 IST. The GitHub schedule is a backup and does nothing if the site was updated in the past 2 hours.

1. Worker > Settings > Trigger events: add the cron `15 2-22/4 * * *` (UTC).
2. On GitHub, create a fine-grained token for this repository only, with Actions: Read and write and nothing else.
3. Worker > Settings > Runtime variables and secrets: add it as a **Secret** named `GITHUB_KEY`. Never put it in a file.

When the token expires the build falls back to GitHub's late schedule. Replace the secret with a new token.
A failed start shows as an error under the Worker's Observability tab.

If the site moves to a new address, add it to `SITES` and deploy again.
