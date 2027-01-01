"use strict";
/* Main Dashboard. All figures come ready-made from tracker/dashboard.py; this
   file only formats and draws them. Uses the helpers in index.html. */
const Dash = {
  PERIODS: ["1D", "1W", "1M", "FYTD", "ALL"],
  NAMES: { "1D": "Latest day", "1W": "Past week", "1M": "Past month", FYTD: "This financial year", ALL: "Since first investment" },
  SOURCES: [["amfi", "Fund NAVs", "AMFI"], ["tradingeconomics", "G-Sec yields", "TradingEconomics"], ["rbi", "TREPS", "RBI"], ["usdinr", "USD/INR", "Yahoo Finance"], ["brent", "Brent crude", "Yahoo Finance"]],

  /* ------------------------------------------------------- formatting */
  ist(s, year = true) {
    const o = { day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true, timeZone: "Asia/Kolkata" };
    const p = Object.fromEntries(new Intl.DateTimeFormat("en-GB", { ...o, year: "numeric" }).formatToParts(new Date(s)).map(x => [x.type, x.value]));
    return `${p.day} ${p.month.slice(0, 3)}${year ? " " + p.year : ""}, ${p.hour}:${p.minute} ${p.dayPeriod.toUpperCase()} IST`;
  },
  full(v) { return "₹" + inr0.format(Math.round(v)); },
  signed(v) { const r = Math.round(v); return (r > 0 ? "+" : r < 0 ? "−" : "") + "₹" + inr0.format(Math.abs(r)); },
  short(v) { const r = Math.round(v), a = Math.abs(r), s = r > 0 ? "+" : r < 0 ? "−" : ""; return s + (a >= 1e5 ? rsS(a) : "₹" + inr0.format(a)); },
  axis(v, step) {
    const a = Math.abs(v), [u, n] = a >= 1e7 ? [1e7, " Cr"] : a >= 1e5 ? [1e5, " L"] : [1, ""];
    if (u === 1) return "₹" + inr0.format(v);
    let k = 0; while (k < 4 && Math.abs(step / u * 10 ** k - Math.round(step / u * 10 ** k)) > 1e-6) k++;  // enough decimals to show the step exactly
    return "₹" + (v / u).toFixed(k) + n;
  },
  ret(v) { if (nz(v)) return "N/A"; const p = v * 100, d = p !== 0 && Math.abs(p) < 0.01 ? 3 : 2, t = Math.abs(p).toFixed(d); return (+t === 0 ? "" : p > 0 ? "+" : "−") + t + "%"; },
  tone(v) { return nz(v) || Math.round(v) === 0 ? "" : v > 0 ? "up" : "dn"; },
  range(a, b) { const y = a.slice(0, 4) !== b.slice(0, 4); return a === b ? fmtDate(b) : `${fmtDate(a, y)} – ${fmtDate(b)}`; },

  hm(t) { return new Date(t).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit", hour12: true }).toUpperCase(); },
  /* ---------------------------------------------------- data freshness */
  fresh(D) {
    const src = D.dashboard.sources || {}, last = src.amfi || null, times = Object.values(src).map(s => +new Date(s)), newest = Math.max(0, ...times);
    const late = this.SOURCES.filter(([k]) => !src[k] || newest - new Date(src[k]) > 26 * 36e5);
    return { src, last, late, old: !last || Date.now() - new Date(last) > 36 * 36e5 };
  },
  updated(D) {
    const f = this.fresh(D), d = D.dashboard, bad = f.old || f.late.length;
    const obs = { amfi: d.asof, tradingeconomics: (d.market.find(r => r.key === "te_y10") || {}).date, rbi: (d.market.find(r => r.key === "treps") || {}).date,
      usdinr: (d.market.find(r => r.key === "usdinr") || {}).date, brent: (d.market.find(r => r.key === "brent") || {}).date };
    return `<button class="when ${bad ? "late" : ""}" id="when" aria-expanded="false" aria-controls="srcs">${bad ? "⚠ " : ""}<span>Last updated: </span><span>${f.last ? this.ist(f.last) : "not yet"}</span></button>
      <div class="srcs" id="srcs" hidden><b>Data dates</b><table>${this.SOURCES.map(([k, n, s]) => `<tr><td>${n} <span class="mut">· ${s}</span></td><td>${obs[k] ? fmtDate(obs[k], false) : "N/A"}</td></tr>`).join("")}</table>
        ${f.old ? "<p>⚠ The last update is more than a day old.</p>" : f.late.length ? `<p>⚠ Not refreshed in the last update: ${f.late.map(x => x[1]).join(", ")}.</p>` : ""}
        ${d.issues.map(i => `<p>⚠ ${esc(i)}</p>`).join("")}</div>`;
  },
  bindUpdated() {  // the panel is redrawn on reload, so it is looked up each time
    const at = id => document.getElementById(id);
    const set = o => { at("srcs").hidden = !o; at("when").setAttribute("aria-expanded", o); };
    document.addEventListener("click", e => { if (e.target.closest("#when")) set(at("srcs").hidden); else if (!at("srcs").contains(e.target)) set(false); });
    document.addEventListener("pointerdown", e => { if (!e.target.closest(".flag, .plot")) hideTip(); });  // tap elsewhere closes a note
    document.addEventListener("keydown", e => { if (e.key === "Escape" && !at("srcs").hidden) { set(false); at("when").focus(); } });
  },

  /* ------------------------------------------------------------ page */
  ICON: {
    ok: '<path d="M4.5 8.2l2.3 2.3 4.7-4.9"/>', watch: '<circle cx="8" cy="8" r="2"/>', decision: '<path d="M8 4.6V8l2.2 1.6"/>',
    review: '<path d="M8 4.5v4M8 11v.3"/>', unknown: '<path d="M5 8h6"/>', none: '<path d="M5 8h6"/>',
  },
  statusHtml(D) {
    let s = D.dashboard.status;
    if (this.fresh(D).old && !["review", "decision", "none"].includes(s.state)) s = { state: "unknown", label: "Status unavailable", reason: "The last data update is more than a day old" };
    if (s.state === "none") return "";
    const why = s.state === "review" ? "" : s.reason;  // a fund's own reason is in its row
    return `<span class="stat ${s.state}"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="8" cy="8" r="6.6"/>${this.ICON[s.state]}</svg>${esc(s.label)}</span>${why ? `<span class="why">${esc(why)}${s.state !== "watch" && s.count > 1 ? ` (${s.count - 1} more)` : ""}</span>` : ""}`;
  },
  render(el, app) {
    this.app = app; this.el = el;
    const D = app.D, d = D.dashboard, H = app.state.horizon, P = d.periods[H], held = d.funds.length > 0, past = d.series.length > 0, st = this.statusHtml(D);
    const seg = at => `<div class="seg" data-at="${at}" role="radiogroup" aria-label="Time period for the portfolio and funds">${this.PERIODS.map(p => `<button role="radio" data-p="${p}" aria-checked="${p === H}" tabindex="${p === H ? 0 : -1}" title="${this.NAMES[p]}">${p}</button>`).join("")}</div>`;
    el.innerHTML = `<div class="dash"><h1 class="vh">Portfolio dashboard</h1>
      ${App.sampleBar(D)}
      <section class="hero-panel" aria-label="Portfolio overview">
        <div class="hero2"><div>
          <div class="h"><h2>Portfolio value</h2></div>
          <div class="val"><span class="v">${this.full(d.value)}</span>${held ? `<span class="c" title="Cost of the units still held (first in, first out).${d.withdrawn > 0 ? ` Total ever invested: ${rsS(d.contributed)}. Total withdrawn: ${rsS(d.withdrawn)}.` : ""}">Capital invested <b>${rsS(d.capital)}</b></span>` : ""}</div>
          ${past || held ? `<div class="chg" aria-live="polite">${P ? `<span class="${this.tone(P.gain)}">${this.signed(P.gain)}${nz(P.ret) ? "" : ` (${this.ret(P.ret)})`}</span><small>${this.NAMES[H]} · ${this.range(P.from, P.to)} · before tax</small>`
            : `<span class="mut">N/A</span><small>${this.NAMES[H]} · not enough NAV history</small>`}</div>` : ""}
        </div>
        ${seg("top")}</div>
        <div class="chartp">${past ? `
          <div class="cl"><span>Gain or loss, ${this.NAMES[H].toLowerCase()}</span>${P && P.fd && P.fd.length ? `<span class="ks"><span><i class="k" style="background:var(${Math.round(P.gain) < 0 ? "--hi-loss" : "--hi-gain"})"></i>Our funds <b>${this.signed(P.gain)}</b></span><span title="The same money, on the same dates, in a fixed deposit at ${d.fd_rate}% a year, compounded quarterly. Before tax."><i class="k" style="background:var(--yellow)"></i>FD at ${d.fd_rate}% <b>${this.signed(P.fd.at(-1))}</b></span></span>` : ""}</div>
          <div class="plot" id="d-plot"></div>${P && P.explain ? `<p class="expl">${esc(P.explain)}</p>` : ""}`
          : `<div class="nochart"><b>No active investments</b>The chart starts with your first investment.</div>`}</div>
      </section>
      <section class="block" aria-label="Fund performance"><div class="sh"><div class="h"><h2>Fund performance</h2>${st}</div>${held ? seg("funds") : ""}</div><div class="panel sec">${this.funds(d, H)}${held ? '<a class="all" href="#funds">Analyse funds one by one</a>' : ""}</div></section>
      <section class="block mkt" aria-label="Market overview"><div class="sh"><h2>Market overview</h2><small class="mut">Change since previous day</small></div>${this.market(d)}</section></div>`;
    // Both selectors set the same period, so the sections never show figures for different dates.
    el.querySelectorAll(".seg").forEach(g => {
      const pick = p => {
        const top = g.getBoundingClientRect().top, at = g.dataset.at;
        app.state.horizon = p; hideTip(); this.render(el, app);
        const n = el.querySelector(`.seg[data-at="${at}"]`);
        n.querySelector("[aria-checked=true]").focus({ preventScroll: true });
        scrollBy(0, n.getBoundingClientRect().top - top);  // keep the selector under the pointer
      };
      g.querySelectorAll("button").forEach(b => b.onclick = () => pick(b.dataset.p));
      g.onkeydown = e => { const k = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]; if (!k) return; e.preventDefault(); pick(this.PERIODS[(this.PERIODS.indexOf(H) + k + 5) % 5]); };
    });
    this.bindCards(el.querySelector(".mkt"), d);
    el.querySelectorAll("tr[data-code]").forEach(tr => tr.onclick = e => { if (e.ctrlKey || e.metaKey) return; e.preventDefault(); app.go(tr.dataset.code); });
    el.querySelectorAll(".flag").forEach(b => {
      const r = () => { const q = b.getBoundingClientRect(); showTip({ clientX: q.right - 8, clientY: q.bottom - 14 }, `<b>${esc(d.funds[+b.dataset.f].name)}</b>${d.funds[+b.dataset.f].flags.map(g => `<div>${esc(g.text)}</div>`).join("")}`); };
      b.onmouseenter = b.onfocus = r; b.onmouseleave = b.onblur = hideTip;
      b.onclick = e => { e.stopPropagation(); r(); };  // a tap reads the note; the rest of the row opens the fund
      b.onkeydown = e => { if (e.key === "Escape") hideTip(); };
    });
    if (past) this.chart(el.querySelector("#d-plot"), d, H, P);
  },

  funds(d, H) {
    if (!d.funds.length) return `<div class="nochart">${d.series.length ? "All holdings have been redeemed. Past performance is in the chart above." : "Funds will appear here once investments are added."}</div>`;
    const P = d.periods[H], closed = P && Math.abs(P.closed_gain) >= 1 ? P.closed_gain : 0;
    return `<table class="ft"><thead><tr><th scope="col">Fund</th><th scope="col">Value</th><th scope="col">Gain / loss</th><th scope="col">Return</th></tr></thead><tbody>
      ${d.funds.map((f, i) => { const x = f.periods[H];
        return `<tr data-code="${f.code}"><td><a class="n" href="#funds/${f.code}">${esc(f.name)}</a>${(f.flags || []).length ? `<button type="button" class="flag ${f.flags.some(g => g.level === "red") ? "red" : ""}" data-f="${i}" aria-label="Note on ${esc(f.name)}: ${esc(f.flags.map(g => g.text).join(". "))}">*</button>` : ""}${x && x.partial ? `<small>since ${fmtDate(x.from)}</small>` : ""}</td><td>${rsS(f.value)}</td>
          <td>${x ? `<span class="${this.tone(x.gain)}">${this.short(x.gain)}</span>` : '<span class="mut">N/A</span>'}</td><td>${x ? `<span class="${this.tone(x.gain)}">${this.ret(x.ret)}</span>` : '<span class="mut">N/A</span>'}</td></tr>`; }).join("")}
      ${closed ? `<tr><td class="mut">Redeemed funds</td><td class="mut">₹0</td><td><span class="${this.tone(closed)}">${this.short(closed)}</span></td><td></td></tr>` : ""}</tbody></table>`;
  },
  /* Newer market figures from the helper (helper/market.mjs), put into the saved
     ones. Portfolio and fund figures never change here, and G-Sec yields wait for the
     scheduled update. Returns the names that were read. */
  async live(url) {
    const r = await fetch(url, { cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer", signal: AbortSignal.timeout(15000) });
    if (!r.ok) throw new Error("helper " + r.status);
    return r.json();
  },
  merge(d, L) {
    const got = [];
    for (const r of d.market) {
      const x = L.rows[r.key];
      if (!x || typeof x.value !== "number" || !/^\d{4}-\d\d-\d\d$/.test(x.date) || (r.date && x.date < r.date)) continue;
      got.push(r.name);
      let c = x.change;
      if (!c) c = x.date === r.date ? r.changes["1D"] : r.date && pd(x.date) - pd(r.date) <= 5 * 864e5 ? { chg: (x.value - r.value) * 100, from: r.date, basis: "readings" } : null;
      if (c && !c.was && r.kind !== "rate") {  // the helper sends only the %: use the saved reading it was worked out from, if that agrees
        const old = [(r.changes["1D"] || {}).was, r.value].find(p => p && +((x.value / p - 1) * 100).toFixed(2) === c.chg);
        c = { ...c, was: old };
      }
      if (r.month) r.month = [...r.month.filter(p => p[0] < x.date), [x.date, x.value]];
      Object.assign(r, { value: x.value, date: x.date, stale: (Date.now() - pd(x.date)) / 864e5 > 6, changes: { "1D": c && typeof c.chg === "number" ? c : null } });
    }
    if (got.length) d.live = { at: L.at, names: got };
    return got;
  },
  /* Live prices when the page is opened, without pressing Reload. Only the market cards are redrawn. */
  async opened(app) {
    const D = app.D;
    try {
      const L = await this.live(D.helper);
      if (app.D !== D || !this.merge(D.dashboard, L).length) return;  // reloaded meanwhile
      const draw = () => {
        const box = document.querySelector(".mkt");
        if (app.D !== D || !box) return;  // drawn with the new prices when the Dashboard is next shown
        if (box.querySelector(".mpop") || box.contains(document.activeElement)) return setTimeout(draw, 2000);  // a graph is open
        box.querySelector(".cards").outerHTML = this.market(D.dashboard); this.bindCards(box, D.dashboard);
      };
      draw();
    } catch { /* the saved figures stay; Reload says so if it fails too */ }
  },
  level(r, v) { return r.kind === "gap" ? (Math.round(v) < 0 ? "−" : "") + Math.abs(Math.round(v)) + " bps" : r.kind === "rate" ? v.toFixed(2) + "%" : (r.kind === "inr" ? "₹" : "$") + v.toFixed(2); },
  /* One day's move: bps for rates; rupees or dollars, then %, for prices. */
  move(r, c) {
    const rate = r.kind === "rate" || r.kind === "gap", pct = +c.chg.toFixed(2);
    const n = rate ? +c.chg.toFixed(0) : +(r.value - (c.was || r.value / (1 + c.chg / 100))).toFixed(2), x = n || (rate ? 0 : pct);
    const s = x > 0 ? "+" : x < 0 ? "−" : "", arrow = x ? `<i aria-hidden="true">${x > 0 ? "▲" : "▼"}</i> ` : "";
    return arrow + s + (rate ? Math.abs(n) + " bps" : `${r.kind === "inr" ? "₹" : "$"}${Math.abs(n).toFixed(2)} (${pct ? s : ""}${Math.abs(pct).toFixed(2)}%)`);
  },
  market(d) {  // always one day, whatever period is chosen above
    return `<ul class="cards">${d.market.map((r, i) => {
      const c = r.changes["1D"], v = nz(r.value) ? "N/A" : this.level(r, r.value), g = r.curve || this.month(r);
      const t = c ? this.move(r, c) : "N/A";
      const tt = !c ? "No reading for the previous day" : c.from ? `Compared with ${fmtDate(c.from)}` : `Change from the previous day, as published by ${r.source}`;
      return `<li class="card2${g ? " has-g" : ""}"${g ? ` data-m="${i}"` : ""}>${g ? `<button class="hit" aria-expanded="false" aria-label="${esc(r.name)}: past month graph"></button><svg class="gi" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M1.5 12l4-4.5 3 2.5 6-6.5"/></svg>` : ""}<span class="cn">${esc(r.name)}</span><span class="cv">${v}</span><span class="cc ${c ? "" : "mut"}" title="${esc(tt)}">${t}</span>
        <span class="cd ${r.stale ? "stale" : ""}">${r.stale ? "⚠ last reading " : ""}${r.date ? fmtDate(r.date, false) + (d.live && d.live.names.includes(r.name) && r.kind !== "rate" ? ", " + this.hm(d.live.at) : "") + " · " : ""}${esc(r.source)}</span></li>`; }).join("")}</ul>`;
  },

  /* The past month's readings, from the last one on or before the same day a
     month ago. Until enough G-Sec readings are saved, the first point is the
     level a month ago worked out from the source's own one-month change. */
  month(r) {
    const all = r.month || [];
    if (!all.length || nz(r.value)) return null;
    const e = pd(r.date), t = new Date(e.getFullYear(), e.getMonth() - 1, 1);
    t.setDate(Math.min(e.getDate(), new Date(t.getFullYear(), t.getMonth() + 1, 0).getDate()));
    const from = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
    let k = 0; while (k + 1 < all.length && all[k + 1][0] <= from) k++;
    let S = all.slice(k), est = false;
    if (pd(S[0][0]) - t > 5 * 864e5 && !nz(r.month_ago)) { S = [[from, r.month_ago], ...S]; est = true; }
    if (S.length < 2) return null;
    const a = S[0][1], b = S.at(-1)[1], c = { chg: r.kind === "rate" ? (b - a) * 100 : (b / a - 1) * 100, was: a };
    const n = r.kind === "rate" ? Math.round(c.chg) : +(b - a).toFixed(2);
    return { S, est, c, tone: n > 0 ? "up" : n < 0 ? "dn" : "" };
  },

  /* Hover shows a card's graph; a click or tap keeps it open. */
  bindCards(box, d) {
    let li = null, pop = null, kept = false, timer = 0, step = null;
    const later = (f, ms) => { clearTimeout(timer); timer = setTimeout(f, ms); };
    const outside = e => { if (!box.isConnected) return removeEventListener("pointerdown", outside, true); if (!pop.contains(e.target) && !li.contains(e.target)) close(); };
    const close = () => {
      clearTimeout(timer); if (!pop) return;
      pop.remove(); hideTip(); li.classList.remove("open"); li.querySelector(".hit").setAttribute("aria-expanded", "false");
      li = pop = step = null; kept = false; removeEventListener("pointerdown", outside, true);
    };
    const open = c => {
      clearTimeout(timer); if (li === c) return; close();
      const r = d.market[+c.dataset.m]; li = c; c.classList.add("open"); c.querySelector(".hit").setAttribute("aria-expanded", "true");
      pop = document.createElement("div"); pop.className = "mpop"; pop.setAttribute("role", "group"); pop.setAttribute("aria-label", `${r.name}, past month`);
      pop.style.width = Math.min(340, box.clientWidth) + "px"; box.append(pop); step = r.curve ? this.curveChart(pop, r) : this.monthChart(pop, r);
      const B = box.getBoundingClientRect(), q = c.getBoundingClientRect(), h = pop.offsetHeight, w = pop.offsetWidth, head = document.querySelector(".top").getBoundingClientRect().bottom;
      const up = q.top - h - 8 >= head || innerHeight - q.bottom < h + 8;  // above unless only the space below fits
      pop.style.left = Math.max(0, Math.min(B.width - w, q.left - B.left + (q.width - w) / 2)) + "px";
      pop.style.top = (up ? q.top - B.top - h - 8 : q.bottom - B.top + 8) + "px";
      pop.onpointerenter = () => clearTimeout(timer); pop.onpointerleave = e => { if (e.pointerType === "mouse" && !kept) later(close, 180); };
      addEventListener("pointerdown", outside, true);
    };
    box.querySelectorAll(".card2[data-m]").forEach(c => {
      c.onpointerenter = e => { if (e.pointerType === "mouse" && !kept) later(() => open(c), pop ? 60 : 120); };
      c.onpointerleave = e => { if (e.pointerType === "mouse" && !kept) later(close, 180); };
      c.onclick = () => { if (li === c && kept) return close(); open(c); kept = true; };
      const b = c.querySelector(".hit");
      b.onkeydown = e => { const k = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (e.key === "Escape") close(); else if (k && li === c) { e.preventDefault(); step(k); } };
      b.onblur = () => { if (li === c && kept && !pop.matches(":hover")) close(); };
    });
  },
  monthChart(el, r) {
    const { S, est, c, tone } = this.month(r), n = S.length, tm = p => pd(p[0]).getTime(), V = S.map(p => p[1]), day = p => fmtDate(p[0], false);
    const col = tone === "up" ? "var(--gain)" : tone === "dn" ? "var(--loss)" : "var(--ink-2)", iLo = V.indexOf(Math.min(...V)), iHi = V.indexOf(Math.max(...V));
    const R = r.repo && r.repo.length && r.repo[0][0] <= S[0][0] ? r.repo : null, repo = d => R.filter(p => p[0] <= d).at(-1)[1];  // the policy rate in force on a day
    const versus = i => { const x = Math.round((V[i] - repo(S[i][0])) * 100); return x ? `${Math.abs(x)} bps ${x > 0 ? "above" : "below"}` : "at the same level"; };
    const end = (t, i) => `<span>${t} <b>${this.level(r, V[i])}</b> · ${day(S[i])}</span>`;
    el.innerHTML = `<div class="mh"><span>Past month</span><b class="${tone}">${this.move(r, c)}</b></div><div class="mg"></div>
      <div class="mf">${est ? `<span>Dotted: from TradingEconomics’ one-month change. Daily readings began ${day(S[1])}.</span>` : end("Low", iLo) + end("High", iHi)}${R ? `<span class="full"><i class="k" style="background:var(--electric)"></i>RBI repo rate <b>${this.level(r, repo(S.at(-1)[0]))}</b> · TREPS ${versus(n - 1)}</span>` : ""}</div><span class="vh" aria-live="polite"></span>`;
    const g = el.querySelector(".mg"), W = g.clientWidth, Ht = 128, T = 10, B = 24, x0 = tm(S[0]), x1 = tm(S.at(-1));
    const Q = R ? S.map(p => repo(p[0])) : []; let lo = Math.min(V[iLo], ...Q), hi = Math.max(V[iHi], ...Q); const floor = r.kind === "rate" ? 0.05 : hi * 0.002;  // tiny moves are not blown up
    if (hi - lo < floor) { const m = (hi + lo) / 2; lo = m - floor / 2; hi = m + floor / 2; }
    const X = p => 6 + (tm(p) - x0) / (x1 - x0) * (W - 12), Y = v => Ht - B - 6 - (v - lo) / (hi - lo) * (Ht - T - B - 6);
    const pts = S.map((p, i) => [X(p), Y(V[i])]), real = est ? pts.slice(1) : pts, f = p => p.map(v => v.toFixed(2)).join(" "), z = pts.at(-1);
    const area = d2 => `<path d="${d2}V${Ht - B}H${(est ? pts : real)[0][0].toFixed(2)}Z" fill="url(#mfill)"/>`, line = this.smooth(real), dash = est ? `M${f(pts[0])}L${f(pts[1])}` : "";
    g.innerHTML = `<svg width="${W}" height="${Ht}" aria-hidden="true"><defs><linearGradient id="mfill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${col}" stop-opacity=".22"/><stop offset="1" stop-color="${col}" stop-opacity=".02"/></linearGradient></defs>
      ${area(est ? dash + line.replace(/^M/, "L") : line)}${R ? `<path d="M6 ${Y(Q[0])}${R.filter(p => p[0] > S[0][0]).map(p => `H${X(p).toFixed(2)}V${Y(p[1]).toFixed(2)}`).join("")}H${W - 6}" fill="none" stroke="var(--electric)" stroke-width="1.8"/>`
        : `<line x1="6" x2="${W - 6}" y1="${pts[0][1]}" y2="${pts[0][1]}" stroke="var(--ink-2)" stroke-opacity=".35" stroke-dasharray="3 4"/>`}
      ${est ? `<path d="${dash}" fill="none" stroke="${col}" stroke-width="2" stroke-dasharray="1 5" stroke-linecap="round"/>` : ""}${real.length > 1 ? `<path d="${line}" fill="none" stroke="${col}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>` : ""}
      <circle cx="${z[0]}" cy="${z[1]}" r="4" fill="${col}"/><text x="6" y="${Ht - 5}">${day(S[0])}</text><text x="${W - 6}" y="${Ht - 5}" text-anchor="end">${day(S.at(-1))}</text>
      ${this.CROSS(T, Ht - B, col)}</svg>`;
    return this.reader(el, g, pts, n, i => { const t = `${est && !i ? "About " : ""}${fmtDate(S[i][0])}`;
      return R ? [t, `TREPS ${this.level(r, V[i])}`, `Repo rate ${this.level(r, Q[i])}`, versus(i)[0].toUpperCase() + versus(i).slice(1)] : [this.level(r, V[i]), t]; });
  },
  /* The 2, 3, 5 and 10-year yields now and a month ago. */
  curveChart(el, r) {
    const C = r.curve, pc = v => v.toFixed(2) + "%", key = (c, t) => `<span><i class="k" style="background:${c}"></i>${t}</span>`, now = "var(--electric)", old = "#8F8BB0";
    const gap = k => this.level(r, (C.at(-1)[k] - C[0][k]) * 100);
    el.innerHTML = `<div class="mh"><span>Yield curve</span><span class="ks">${key(now, fmtDate(r.date, false))}${key(old, "A month ago")}</span></div><div class="mg"></div>
      <div class="mf"><span>10Y–2Y gap <b>${gap(1)}</b></span><span>A month ago <b>${gap(2)}</b></span></div><span class="vh" aria-live="polite"></span>`;
    const g = el.querySelector(".mg"), W = g.clientWidth, Ht = 150, T = 20, B = 24, all = C.flatMap(p => [p[1], p[2]]), lo = Math.min(...all), hi = Math.max(...all, lo + 0.05);
    const X = y => 18 + (y - C[0][0]) / (C.at(-1)[0] - C[0][0]) * (W - 36), Y = v => Ht - B - 18 - (v - lo) / (hi - lo) * (Ht - T - B - 18), P = k => C.map(p => [X(p[0]), Y(p[k])]);
    const a = P(1), b = P(2), dots = (p, c) => p.map(q => `<circle cx="${q[0]}" cy="${q[1]}" r="3.5" fill="${c}"/>`).join("");
    g.innerHTML = `<svg width="${W}" height="${Ht}" aria-hidden="true"><path d="${this.smooth(b)}" fill="none" stroke="${old}" stroke-width="1.8" stroke-dasharray="4 4"/>${dots(b, old)}<path d="${this.smooth(a)}" fill="none" stroke="${now}" stroke-width="2.4"/>${dots(a, now)}
      ${C.map((p, i) => `<text class="nv" x="${a[i][0] - (i === 1 && p[1] >= p[2] ? 9 : 0)}" y="${a[i][1] + (p[1] >= p[2] ? -9 : 17)}" text-anchor="middle">${p[1].toFixed(2)}</text><text x="${a[i][0]}" y="${Ht - 5}" text-anchor="middle">${p[0]}Y</text>`).join("")}${this.CROSS(T - 8, Ht - B, now)}</svg>`;
    return this.reader(el, g, a, C.length, i => [`${C[i][0]}-year G-Sec`, `Now ${pc(C[i][1])}`, `A month ago ${pc(C[i][2])}`, this.move({ kind: "rate" }, { chg: (C[i][1] - C[i][2]) * 100 }).replace(/<[^>]+>/g, "").replace(/^[▲▼] /, "") + " over the month"]);
  },
  CROSS: (y1, y2, col) => `<line class="xh" y1="${y1}" y2="${y2}" stroke="var(--ink-2)" stroke-opacity=".5" stroke-dasharray="2 3" visibility="hidden"/><circle class="hd" r="4.5" fill="${col}" stroke="#fff" stroke-width="2" visibility="hidden"/>`,
  /* Reads the nearest point under the pointer, or one step at a time for the
     arrow keys. lines(i) gives what to say about point i, most important first. */
  reader(el, g, pts, start, lines) {
    const xh = g.querySelector(".xh"), hd = g.querySelector(".hd"), say = el.querySelector("[aria-live]"); let cur = start;
    const show = (i, e) => {
      cur = i; const [x, y] = pts[i], q = g.getBoundingClientRect(), [a, ...rest] = lines(i);
      xh.setAttribute("x1", x); xh.setAttribute("x2", x); hd.setAttribute("cx", x); hd.setAttribute("cy", y); [xh, hd].forEach(o => o.setAttribute("visibility", "visible"));
      showTip(e || { clientX: q.left + x, clientY: q.top + y }, `<b>${a}</b>${rest.map(t => `<div>${t}</div>`).join("")}`);
      if (!e) say.textContent = [a, ...rest].join(", ");
    };
    g.onpointermove = g.onpointerdown = e => { const x = e.clientX - g.getBoundingClientRect().left; let b = 0; pts.forEach((p, i) => { if (Math.abs(p[0] - x) < Math.abs(pts[b][0] - x)) b = i; }); show(b, e); };
    g.onpointerleave = e => { if (e.pointerType === "mouse") { hideTip(); [xh, hd].forEach(o => o.setAttribute("visibility", "hidden")); } };
    return k => show(Math.max(0, Math.min(pts.length - 1, cur + k)));
  },

  /* A smooth line that passes through every point and never overshoots
     between them (monotone cubic), so it cannot show a gain that did not happen. */
  smooth(pts) {
    const n = pts.length, f = v => v.toFixed(2);
    if (n < 3) return pts.map((p, i) => (i ? "L" : "M") + f(p[0]) + " " + f(p[1])).join("");
    const h = [], g = [], m = [];
    for (let i = 0; i < n - 1; i++) { h[i] = pts[i + 1][0] - pts[i][0]; g[i] = (pts[i + 1][1] - pts[i][1]) / h[i]; }
    m[0] = g[0]; m[n - 1] = g[n - 2];
    for (let i = 1; i < n - 1; i++) { const a = 2 * h[i] + h[i - 1], b = h[i] + 2 * h[i - 1]; m[i] = g[i - 1] * g[i] <= 0 ? 0 : (a + b) / (a / g[i - 1] + b / g[i]); }
    return pts.slice(1).reduce((d, p, i) => d + `C${f(pts[i][0] + h[i] / 3)} ${f(pts[i][1] + m[i] * h[i] / 3)} ${f(p[0] - h[i] / 3)} ${f(p[1] - m[i + 1] * h[i] / 3)} ${f(p[0])} ${f(p[1])}`, `M${f(pts[0][0])} ${f(pts[0][1])}`);
  },

  /* ----------------------------------------------------------- charts */
  chart(el, d, H, P) {
    const all = d.series;
    if (!P) { el.innerHTML = '<div class="nochart">Not enough NAV history for this period.</div>'; return; }
    let S = all.filter(p => p[0] >= P.from && p[0] <= P.to);
    if (H === "1D") S = S.slice(-2);
    if (!S.length) { el.innerHTML = '<div class="nochart">No holdings in this period.</div>'; return; }
    // gain since the period began; ends exactly on the figure shown above the chart
    const base = S.at(-1)[3] - P.gain, G = S.map(p => p[3] - base), end = Math.round(P.gain), col = end > 0 ? "var(--hi-gain)" : end < 0 ? "var(--hi-loss)" : "#B9B6FF";
    const W = Math.max(260, el.clientWidth), small = W < 520, Ht = small ? 230 : 320, two = S.length <= 2, L = small ? 58 : 74, R = 14, T = 22, B = 28;
    const tm = p => pd(p[0]).getTime(), x0 = tm(S[0]), x1 = tm(S.at(-1));
    const fd = P.fd && P.fd.length >= S.length ? P.fd.slice(-S.length) : null, fdName = `FD at ${d.fd_rate}%`;  // same days as S
    let lo = Math.min(0, ...G, ...(fd || [])), hi = Math.max(0, ...G, ...(fd || []));
    const floor = Math.max(1, S.at(-1)[1] * 0.00002);  // a flat day stays flat instead of being blown up
    if (hi - lo < floor) { const m = (hi + lo) / 2; lo = m - floor / 2; hi = m + floor / 2; }
    const pad = (hi - lo) * 0.1; hi += pad; if (lo < 0) lo -= pad;
    const ticks = niceTicks(lo, hi, 4), step = ticks[1] - ticks[0] || 1;
    const px = two ? (W - L - R) * 0.12 : 0, X = t => x1 === x0 ? (L + W - R) / 2 : L + px + (t - x0) / (x1 - x0) * (W - L - R - 2 * px), Y = v => Ht - B - (v - lo) / (hi - lo) * (Ht - T - B);
    const line = this.smooth(S.map((p, i) => [X(tm(p)), Y(G[i])])), y0 = Y(0);
    let s = `<svg width="${W}" height="${Ht}" aria-hidden="true"><defs><linearGradient id="gfill" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="${end < 0 ? y0 : T}" y2="${end < 0 ? Ht - B : y0}"><stop offset="0" stop-color="${col}" stop-opacity="${end < 0 ? 0.04 : 0.38}"/><stop offset="1" stop-color="${col}" stop-opacity="${end < 0 ? 0.38 : 0.04}"/></linearGradient></defs>`
      + ticks.map(t => `<line x1="${L}" x2="${W - R}" y1="${Y(t)}" y2="${Y(t)}" stroke="#fff" stroke-opacity="${Math.abs(t) < step / 1e3 ? 0.45 : 0.1}" ${Math.abs(t) < step / 1e3 ? 'stroke-dasharray="4 4"' : ""}/><text x="${L - 8}" y="${Y(t) + 4}" text-anchor="end">${Math.abs(t) < step / 1e3 ? "₹0" : (t > 0 ? "+" : "−") + this.axis(Math.abs(t), step)}</text>`).join("");
    const long = x1 - x0 > 300 * 864e5, nx = two ? S.length - 1 : Math.max(1, Math.min(small ? 3 : 6, Math.floor((x1 - x0) / 864e5)));
    for (let i = 0; i <= nx; i++) { const t = nx ? x0 + (x1 - x0) * i / nx : x0, q = new Date(t);
      s += `<text x="${X(t)}" y="${Ht - 6}" text-anchor="${two ? "middle" : i === 0 ? "start" : i === nx ? "end" : "middle"}">${long ? MON[q.getMonth()] + " " + q.getFullYear() : q.getDate() + " " + MON[q.getMonth()]}</text>`; }
    const at = d2 => S.find(p => p[0] >= d2), fl = d.flows.filter(f => f[0] >= S[0][0] && f[0] <= S.at(-1)[0]);
    s += `<g class="draw">${S.length > 1 ? `<path d="${line}L${X(x1)} ${y0}L${X(x0)} ${y0}Z" fill="url(#gfill)"/>` : ""}${fd && S.length > 1 ? `<path d="${S.map((p, i) => `${i ? "L" : "M"}${X(tm(p)).toFixed(2)} ${Y(fd[i]).toFixed(2)}`).join("")}" fill="none" stroke="var(--yellow)" stroke-width="${small ? 1.8 : 2}" stroke-linejoin="round" stroke-linecap="round"/>` : ""}<path d="${line}" fill="none" stroke="${col}" stroke-width="${small ? 2.4 : 3}" stroke-linejoin="round" stroke-linecap="round"/>
      <circle cx="${X(x1)}" cy="${Y(G.at(-1))}" r="9" fill="${col}" opacity=".25"/><circle cx="${X(x1)}" cy="${Y(G.at(-1))}" r="4.5" fill="${col}"/></g>
      <line class="xh" y1="${T}" y2="${Ht - B}" stroke="#fff" stroke-opacity=".5" stroke-dasharray="2 3" visibility="hidden"/><circle class="hd" r="5.5" fill="${col}" stroke="#fff" stroke-width="2" visibility="hidden"/></svg><span class="vh" aria-live="polite"></span>`;
    el.innerHTML = s;
    el.tabIndex = 0; el.setAttribute("role", "group");
    el.setAttribute("aria-label", `Gain or loss chart, ${this.NAMES[H].toLowerCase()}: ends at ${this.signed(P.gain)} on ${fmtDate(S.at(-1)[0])}${fd ? `, against ${this.signed(fd.at(-1))} from an ${fdName}` : ""}. Use the left and right arrow keys to read each day.`);
    const xh = el.querySelector(".xh"), hd = el.querySelector(".hd"), say = el.querySelector("[aria-live]"); let cur = S.length - 1;
    const show = (i, e) => { cur = i; const p = S[i], x = X(tm(p)), r = el.getBoundingClientRect(), f = fl.filter(q => at(q[0]) === p);
      xh.setAttribute("x1", x); xh.setAttribute("x2", x); hd.setAttribute("cx", x); hd.setAttribute("cy", Y(G[i])); [xh, hd].forEach(n => n.setAttribute("visibility", "visible"));
      const row = (a, b) => `<div class="tr"><span>${a}</span><b>${b}</b></div>`;
      showTip(e || { clientX: r.left + x, clientY: r.top + Y(G[i]) }, `<b>${fmtDate(p[0])}</b>${row("Gain or loss", this.signed(G[i]))}${fd ? row(fdName, this.signed(fd[i])) : ""}${row("Portfolio value", this.full(p[1]))}${row("Capital invested", this.full(p[2]))}${f.map(q => row(q[1] > 0 ? "Invested" : "Redeemed", rsS(Math.abs(q[1])))).join("")}`);
      if (!e) say.textContent = `${fmtDate(p[0])}: gain or loss ${this.signed(G[i])}, ${fd ? `${fdName} ${this.signed(fd[i])}, ` : ""}value ${this.full(p[1])}, invested ${this.full(p[2])}`; };
    const hide = () => { hideTip(); [xh, hd].forEach(n => n.setAttribute("visibility", "hidden")); };
    const near = e => { const x = e.clientX - el.getBoundingClientRect().left; let b = 0; S.forEach((p, i) => { if (Math.abs(X(tm(p)) - x) < Math.abs(X(tm(S[b])) - x)) b = i; }); return b; };
    el.onpointermove = el.onpointerdown = e => show(near(e), e); el.onpointerleave = e => { if (e.pointerType === "mouse") hide(); }; el.onblur = hide;
    el.onkeydown = e => { const k = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (k) { e.preventDefault(); show(Math.max(0, Math.min(S.length - 1, cur + k))); } else if (e.key === "Escape") hide(); };
  },
};
