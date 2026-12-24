# Market helper

Browsers may not read Yahoo Finance or RBI directly, so the reload button asks a small Cloudflare Worker
(`helper/market.mjs`) for USD/INR, Brent and TREPS. It handles no portfolio data, needs no
keys and answers only the addresses in `SITES`. An answer is reused for 60 seconds.

- Fund and portfolio figures still come from the scheduled build.
- If the helper or a source fails, the saved figures stay and the page says so.
- G-Sec yields stay on the scheduled build: TradingEconomics shows Workers a robot check, which must not be bypassed.
- TREPS changes once a day, when RBI publishes it.

## Setting it up

1. In Cloudflare: Workers & Pages > Create > Hello World, then Edit code.
2. Paste `helper/market.mjs` without the word `export` in front of its functions (keep `export default`), and deploy.
3. Put the Worker's address in the holdings file as `"market_helper"` and set the `HOLDINGS_JSON` secret again.
   It is published only inside the encrypted data.

If the site moves to a new address, add it to `SITES` and deploy again.
