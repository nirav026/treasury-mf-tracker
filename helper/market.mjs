/* Market helper: a Cloudflare Worker that reads USD/INR, Brent and TREPS when
   someone presses reload on the dashboard, and starts the build every 4 hours.
   It handles no portfolio data. Its one key, GITHUB_KEY, is a Worker secret that
   can only start this repository's workflows. Same sources and rules as tracker/sources.py. G-Sec yields
   are not here: TradingEconomics turns away automated requests from Workers.
   See docs/market-helper.md */
const SITES = ["https://nirav026.github.io", "https://treasury.blurgs.com", "http://localhost:8765"];
const KEEP = 60;  // seconds an answer is reused, so the sources are not asked too often
const UA = { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36" };
const DAY = 864e5, iso = t => new Date(t).toISOString().slice(0, 10), round = (x, n) => +x.toFixed(n);
const text = h => h.replace(/<(script|style)[\s\S]*?<\/\1>/gi, " ").replace(/<[^>]+>/g, " ").replace(/&nbsp;|&#160;/g, " ").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();

async function get(url) {
  const r = await fetch(url, { headers: UA, signal: AbortSignal.timeout(10000) });
  if (r.status !== 200) throw new Error(`${new URL(url).hostname} answered ${r.status}`);
  return r.text();
}

/* The day a price belongs to: futures open their next session at 18:00 local. */
export function tradingDay(local, future) {
  const d = new Date(local);
  let t = Math.floor(local / DAY) * DAY;
  if (future && d.getUTCHours() >= 18) do t += DAY; while ([0, 6].includes(new Date(t).getUTCDay()));
  return iso(t);
}

export function yahoo(body, future) {
  const r = JSON.parse(body).chart.result[0], by = {};
  const m = r.meta, day = t => tradingDay((t + (m.gmtoffset || 0)) * 1000, future);
  // Yahoo sometimes leaves today's bar empty while trading; the latest price is then only in meta.
  r.timestamp.forEach((t, i) => { const c = r.indicators.quote[0].close[i] ?? (m.regularMarketTime && day(m.regularMarketTime) === day(t) ? m.regularMarketPrice : null); if (c != null) by[day(t)] = round(c, 4); });
  const ds = Object.keys(by).sort(), e = ds.at(-1), s = ds.at(-2);
  const near = s && Date.parse(e) - Date.parse(s) <= 5 * DAY;
  return { value: by[e], date: e, change: near ? { chg: round((by[e] / by[s] - 1) * 100, 2), from: s, basis: "readings" } : null };
}

export function treps(page) {
  const t = text(page), m = t.slice(Math.max(0, t.indexOf("Overnight Segment"))).match(/Triparty Repo[^\w]+([\d,]+\.\d+)\s+(\d+\.\d+)/);
  return m ? +m[2] : null;
}

const MONTHS = "january february march april may june july august september october november december".split(" ");
/* {date: address} of the money market releases on RBI's press release page. */
export function releases(page) {
  const days = {};
  for (const [, path, mon, d, y] of page.matchAll(/href="(\/press-releases\/money-market-operations-(?:as-on-|as-)?([a-z]+)-(\d{1,2})-(\d{4})-\d+)"/g))
    if (MONTHS.includes(mon)) days[iso(Date.UTC(+y, MONTHS.indexOf(mon), +d))] = "https://www.rbi.org.in" + path;
  return days;
}

async function rbi() {
  const days = releases(await get("https://www.rbi.org.in/press-releases?q=money%20market%20operations")), newest = Object.keys(days).sort().reverse();
  for (const d of newest.slice(0, 4)) {  // weekend and holiday releases have no rate
    const value = treps(await get(days[d]));
    if (value != null) return { value, date: d };  // the page works out the change from the reading it holds
  }
  return null;
}

export async function collect(now = Date.now()) {
  const q = s => `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(s)}?range=1mo&interval=1d`;
  const jobs = { usdinr: get(q("USDINR=X")).then(b => yahoo(b, false)), brent: get(q("BZ=F")).then(b => yahoo(b, true)), treps: rbi() };
  const out = { at: new Date(now).toISOString(), rows: {}, failed: [] };
  await Promise.all(Object.entries(jobs).map(([k, p]) => p.then(v => { if (v) out.rows[k] = v; else out.failed.push(k); }, e => { out.failed.push(k); console.log(k, e.message); })));
  return out;
}

export default {
  async fetch(req, env, ctx) {
    const origin = req.headers.get("Origin"), ok = SITES.includes(origin);
    const h = { "Content-Type": "application/json", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", Vary: "Origin", ...(ok ? { "Access-Control-Allow-Origin": origin } : {}) };
    if (req.method !== "GET") return new Response("{}", { status: 405, headers: h });
    if (!ok) return new Response("{}", { status: 403, headers: h });
    const key = new Request("https://cache.local/market"), hit = await caches.default.match(key);
    if (hit) return new Response(await hit.text(), { headers: h });
    const out = await collect(), body = JSON.stringify(out);
    if (!out.failed.length) ctx.waitUntil(caches.default.put(key, new Response(body, { headers: { "Cache-Control": `max-age=${KEEP}` } })));
    return new Response(body, { headers: h });
  },
  /* Cron trigger "15 2-22/4 * * *": every 4 hours, 23:45 IST among them. GitHub's own schedule often starts hours late. */
  async scheduled(event, env) {
    let why = "";
    for (let i = 0; i < 3; i++) {
      if (i) await new Promise(r => setTimeout(r, 5000));
      try {
        const r = await fetch("https://api.github.com/repos/nirav026/treasury-mf-tracker/actions/workflows/build.yml/dispatches", {
          method: "POST", body: '{"ref":"main"}', signal: AbortSignal.timeout(10000),
          headers: { Authorization: `Bearer ${env.GITHUB_KEY}`, Accept: "application/vnd.github+json", "User-Agent": "market-figures" },
        });
        if (r.ok) return console.log("update started");
        why = `GitHub answered ${r.status}`;
      } catch (e) { why = e.message; }
    }
    throw new Error(`update not started: ${why}`);
  },
};
