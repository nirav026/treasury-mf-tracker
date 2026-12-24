"use strict";
/* Funds page: one fund at a time. All figures come ready-made from
   tracker/funds.py; this file only formats and draws them. Shares the
   Dashboard's components (dashboard.js, dashboard.css) and period. */
const Fund = {
  ASSESSMENT: false,  // the reasons behind the badge; hidden for now, set to true to bring the section back
  s: { peers: false, off: {}, open: {} },
  NAMES: { "1D": "Latest day", "1W": "Past week", "1M": "Past month", FYTD: "This financial year", ALL: "Since we invested" },
  /* ------------------------------------------------------- formatting */
  bp(v, sign = true) { if (nz(v)) return "N/A"; const x = v * 1e4, t = Math.abs(x).toFixed(Math.abs(x) < 9.95 ? 1 : 0); return (+t === 0 || !sign ? "" : x > 0 ? "+" : "−") + t.replace(/\.0$/, "") + " bps"; },
  bt(v) { return nz(v) || Math.abs(v) < 5e-6 ? "" : v > 0 ? "up" : "dn"; },
  p(v, d = 2) { return nz(v) ? "N/A" : (v < 0 && +(-v * 100).toFixed(d) ? "−" : "") + Math.abs(v * 100).toFixed(d) + "%"; },
  chip(a) {
    const [c, i] = { keep: ["ok", "ok"], watch: ["watch", "watch"], review: ["review", "review"], exit: ["review", "decision"], unknown: ["unknown", "unknown"] }[a.state];
    return `<span class="stat ${c}"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="8" cy="8" r="6.6"/>${Dash.ICON[i]}</svg>${esc(a.label)}</span>`;
  },
  seg(name, opts, on, label) { return `<div class="seg" data-seg="${name}" role="radiogroup" aria-label="${label}">${opts.map(([v, t, tt]) => `<button role="radio" data-v="${v}" aria-checked="${v === on}" tabindex="${v === on ? 0 : -1}"${tt ? ` title="${tt}"` : ""}>${t}</button>`).join("")}</div>`; },
  more(id, title, body, note = "") { return `<details class="more" data-id="${id}" ${this.s.open[id] ? "open" : ""}><summary>${title}${note ? `<small>${note}</small>` : ""}</summary><div class="mb">${body}</div></details>`; },
  // names used wherever the fund is compared with something
  ref(o) { return o.ref.kind !== "median" ? { short: "Benchmark" } : { short: "Middle fund" }; },

  /* ------------------------------------------------------------ page */
  render(el, app, arg) {
    this.app = app; this.el = el;
    const D = app.D, all = D.fund_pages || [], H = app.state.horizon;
    const sample = App.sampleBar(D);
    if (!all.length) {
      el.innerHTML = `<div class="dash">${sample}<h1 class="vh">Funds</h1><section class="hero-panel"><div class="nochart"><b>No active investments</b>${D.dashboard.series.length ? 'All holdings have been redeemed. Past performance is on the <a href="#dashboard">Dashboard</a>.' : "Each fund will have its own analysis here once investments are added."}</div></section></div>`;
      return;
    }
    let o = all.find(f => String(f.code) === String(arg || this.s.code)), gone = arg && !o;
    o = o || all[0];
    if (this.s.code !== o.code) this.s.code = o.code;
    this.o = o;
    const X = o.periods[H];
    el.innerHTML = `<div class="dash fund"><h1 class="vh">${esc(o.name)}</h1>${sample}
      ${gone ? '<div class="warnbar">That fund is not in the current holdings, so the largest holding is shown instead.</div>' : ""}
      ${o.stale ? `<div class="warnbar">This fund's latest price is from ${fmtDate(o.nav_date)}, so the figures below may be out of date.</div>` : ""}
      <div class="fbar"><label><span class="vh">Fund</span><select id="fsel" aria-label="Choose a fund">${all.map(f => `<option value="${f.code}" ${f === o ? "selected" : ""}>${esc(f.name)}</option>`).join("")}</select></label>
        ${this.seg("h", Dash.PERIODS.map(p => [p, p, this.NAMES[p]]), H, "Time period for the portfolio and funds")}</div>
      ${this.hero(o, X, H)}
      ${this.ASSESSMENT ? this.verdict(o) : ""}</div>`;
    this.bind(el, app, o, H);
  },

  hero(o, X, H) {
    const R = this.ref(o), C = o.compare[H], B = C && C.ref, end = B ? B.r[B.at] : null, gap = B ? C.ours.r[B.at] - end : null,
      late = B && B.at < C.days.length - 1 ? ` Benchmark published up to ${fmtDate(C.days[B.at])}, so both are compared to that day.` : "";  // same last day for both
    const upto = late ? `, to ${fmtDate(C.days[B.at], false)}` : "";
    const st = (l, v, t = "", c = "") => `<div><dt>${l}</dt><dd class="${c}" ${t ? `title="${esc(t)}"` : ""}>${v}</dd></div>`;
    const off = o.ref.official ? ` (${o.ref.official})` : "", note = o.ref.kind === "official" ? `Benchmark: ${o.ref.name}. It has no costs, while our return is after the fund's costs.${late}` : o.ref.kind === "benchmark" ? `Measured with ${o.ref.via}, the nearest free match, after its costs. The official benchmark${off} needs a paid licence.` : `No free benchmark matches this category${off ? `; the official one is ${o.ref.official}` : ""}. The middle fund of the category is shown instead.`;
    const tip = `Growth in each fund's price from the same first day. Our return above can differ slightly, as it counts when money was added. ${note}`;
    return `<section class="hero-panel" aria-label="Our investment">
      <div class="hero2"><div>
        <div class="h"><h2>${esc(o.category)} <span class="mut">· ${esc(o.plan)} plan · ${esc(o.option)}</span></h2>${this.ASSESSMENT ? `<a class="chipl" href="#funds/${o.code}" data-to="verdict" aria-label="Assessment: ${esc(o.assessment.label)}. Go to the reasons">${this.chip(o.assessment)}</a>` : this.chip(o.assessment)}</div>
        <div class="val"><span class="v">${Dash.full(o.value)}</span></div>
        <div class="chg" aria-live="polite">${X ? `<span class="${Dash.tone(X.gain)}">${Dash.signed(X.gain)} (${Dash.ret(X.ret)})</span><small>${this.NAMES[H]} · ${Dash.range(X.from, X.to)} · before tax</small>` : `<span class="mut">N/A</span><small>${this.NAMES[H]} · not enough history</small>`}</div>
      </div></div>
      <dl class="stats">${st("Capital invested", rsS(o.capital), "Cost of the units still held, first in first out")}${st("Share of portfolio", this.p(o.share, 1))}
        ${st(`${R.short} return${upto}`, Dash.ret(end), `${o.ref.kind === "median" ? "Price growth" : o.ref.name + ". Growth"} over the period, as in the chart.${late}`)}${st(`Against ${R.short.toLowerCase()}${upto}`, this.bp(gap), `Our fund's return less the benchmark's. 100 bps is 1%.${late}`, this.bt(gap))}</dl>
      <div class="chartp"><div class="ch"><span class="ct">Return, ${this.NAMES[H].toLowerCase()}<button type="button" class="flag" data-tip="${esc(tip)}" aria-label="About this chart: ${esc(tip)}">*</button></span>
          <button type="button" role="switch" class="sw2" id="f-peers" aria-checked="${this.s.peers && !!(C && C.peers.length)}" ${C && C.peers.length ? "" : `disabled title="No similar fund has enough prices for this period"`}><span>Peer Comparison</span><i></i></button></div>
        <div class="plot" id="f-main"></div><ul class="lgd" id="f-lgd" aria-label="Lines in the chart"></ul></div>
      ${this.more("inv", "Investment details", `<dl class="stats">${st("Units held", o.units.toLocaleString("en-IN", { maximumFractionDigits: 3 }))}${st("Average purchase NAV", "₹" + o.avg_nav.toFixed(4))}${st("Latest NAV", "₹" + o.nav.toFixed(4) + `<small>${fmtDate(o.nav_date, false)}</small>`)}${st("First purchase", fmtDate(o.first))}</dl>`)}
    </section>`;
  },
  verdict(o) {
    const A = o.assessment, M = A.manual, lab = { concern: "Concern", watch: "Watch", ok: "Fine", info: "Noted" };
    return `<section class="block" id="verdict" tabindex="-1" aria-label="Assessment"><div class="sh"><h2>Assessment</h2></div><div class="panel pad"><div class="vh2">${this.chip(A)}<span class="mut">${A.state === "exit" ? "Proposed by a person, awaiting approval" : `Automatic check · data to ${fmtDate(A.date)}`}</span></div>
      ${A.why ? `<p class="lead">${esc(A.why)}, so this cannot be completed reliably.</p>` : `<ul class="rs">${A.reasons.map(r => `<li>${esc(r)}</li>`).join("")}</ul>`}
      ${A.state === "unknown" ? "" : `<p><b>Watchpoint:</b> ${esc(A.watchpoint)}.</p>`}
      <p class="man">${M ? `<b>Recorded decision:</b> ${esc(M.title || "Decision")}${M.amount_inr ? ` (${rsS(+M.amount_inr)})` : ""} · ${esc(M.status || "pending")}${M.by ? ` · ${esc(M.by)}` : ""}${M.date ? ` · ${fmtDate(M.date)}` : ""}${M.due ? ` · due ${fmtDate(M.due)}` : ""}${M.note ? `<br>${esc(M.note)}` : ""}` : "No decision has been recorded by a person for this fund."}</p>
      ${this.more("chk", "How this was decided", `<ul class="cks">${A.checks.map(c => `<li><span class="ck ${c.state}">${lab[c.state]}</span><div><b>${esc(c.name)}</b><br>${esc(c.text)}</div></li>`).join("")}</ul><p class="note">Not checked: ${A.not_checked.map(esc).join(". ")}.</p><p class="note"><b>Keep</b>: nothing needs attention. <b>Watch</b>: at least one check does. <b>Review</b>: two concerns, one concern with two watch items, or a serious alert. <b>Exit proposed</b>: only when a person records it. Recent gains or losses alone never set the status.</p>`)}</div></section>`;
  },

  /* ------------------------------------------------------- behaviour */
  bind(el, app, o, H) {
    const again = (find) => { const a = find && el.querySelector(find), top = a && a.getBoundingClientRect().top; hideTip(); this.render(el, app, o.code);
      const n = find && el.querySelector(find); if (n) { (n.matches(".seg") ? n.querySelector("[aria-checked=true]") : n).focus({ preventScroll: true }); if (getComputedStyle(n.closest(".fbar") || n).position !== "sticky") scrollBy(0, n.getBoundingClientRect().top - top); } };
    el.querySelector("#fsel").onchange = e => { app.go(e.target.value, true); el.querySelector("#fsel").focus({ preventScroll: true }); };
    el.querySelectorAll(".seg").forEach(g => {
      const set = v => { const k = g.dataset.seg; if (k === "h") app.state.horizon = v; else this.s[k] = v; again(`.seg[data-seg="${k}"]`); };
      const b = [...g.querySelectorAll("button")]; b.forEach(x => x.onclick = () => set(x.dataset.v));
      g.onkeydown = e => { const k = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]; if (!k) return; e.preventDefault(); const i = b.findIndex(x => x.getAttribute("aria-checked") === "true"); set(b[(i + k + b.length) % b.length].dataset.v); };
    });
    if (this.ASSESSMENT) el.querySelector("[data-to]").onclick = e => { e.preventDefault(); const v = el.querySelector("#verdict"); v.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); v.focus({ preventScroll: true }); };
    el.querySelectorAll("[data-tip]").forEach(b => { const r = () => { const q = b.getBoundingClientRect(); showTip({ clientX: q.left, clientY: q.bottom - 6 }, `<div>${esc(b.dataset.tip)}</div>`); };
      b.onmouseenter = b.onfocus = r; b.onmouseleave = b.onblur = hideTip; b.onclick = e => { e.stopPropagation(); e.preventDefault(); r(); }; b.addEventListener("keydown", e => { if (e.key === "Escape") hideTip(); }); });
    el.querySelectorAll("details.more").forEach(d => d.ontoggle = () => { this.s.open[d.dataset.id] = d.open; });

    this.perf(o, H);
    const sw = el.querySelector("#f-peers"); sw.onclick = () => { this.s.peers = !this.s.peers; sw.setAttribute("aria-checked", this.s.peers); this.perf(o, H, this.s.peers); };
  },
  /* ------------------------------------------- the performance chart */
  LINE: { ours: ["", 3.4], ref: ["#D9D7FF", 2, "6 5"], p0: ["#FFD23F", 2.4], p1: ["#4CC3FF", 2.4], p2: ["#FF8A3D", 2.4] },
  lines(o, C) {
    const L = [{ k: "ours", name: o.name, r: C.ours.r }], v = C.ours.r.at(-1);
    if (C.ref) L.push({ k: "ref", name: { official: o.ref.name, benchmark: "Benchmark" }[o.ref.kind] || "Middle fund in category", r: C.ref.r, at: C.ref.at });
    if (this.s.peers) C.peers.forEach((p, i) => L.push({ k: "p" + i, name: p.name, r: p.r }));
    const own = v > 0 ? "var(--hi-gain)" : v < 0 ? "var(--hi-loss)" : "#fff";  // green or red, as on the Dashboard
    return L.map(l => ({ ...l, col: this.LINE[l.k][0] || own, w: this.LINE[l.k][1], dash: this.LINE[l.k][2], on: l.k === "ours" || !this.s.off[l.name] }));
  },
  /* How another line stands against ours, in words. */
  versus(v, ours) { if (nz(v) || nz(ours)) return ""; const d = v - ours, t = this.bp(Math.abs(d), false); return /^0(\.0)? /.test(t) ? "same as ours" : `${t} ${d > 0 ? "ahead" : "behind"}`; },
  perf(o, H, fade) {
    const box = this.el.querySelector("#f-main"), lg = this.el.querySelector("#f-lgd"), C = o.compare[H], S = this.s;
    if (!C) { box.innerHTML = `<div class="nochart">Not enough prices to draw this period.</div>`; lg.innerHTML = ""; return; }
    const L = this.lines(o, C), last = l => l.r[l.at ?? l.r.length - 1], ours = last(L[0]), vis = L.filter(l => l.on);
    const ends = L.map(last).filter(v => !nz(v)), dp = Math.max(...ends) - Math.min(...ends) < 1e-3 ? 3 : 2;  // a third decimal when the lines finish close together
    const show = v => { const t = Math.abs(v * 100).toFixed(dp); return (+t === 0 ? "" : v > 0 ? "+" : "−") + t + "%"; };
    lg.innerHTML = L.map(l => { const me = l.k === "ours", b = `<span class="nm"><svg width="20" height="6" aria-hidden="true"><line x1="0" x2="20" y1="3" y2="3" stroke="${l.col}" stroke-width="4" ${l.dash ? 'stroke-dasharray="5 3"' : ""}/></svg><span>${esc(l.name)}</span></span><b>${nz(last(l)) ? "N/A" : show(last(l))}</b><small>${me ? "Our fund" : l.on ? this.versus(last(l), L[0].r[l.at ?? l.r.length - 1]) + (l.at < C.days.length - 1 ? `, to ${fmtDate(C.days[l.at], false)}` : "") : "Hidden"}</small>`;
      return `<li data-k="${l.k}" class="${l.on ? "" : "off"}">${me ? `<div class="it">${b}</div>` : `<button type="button" class="it" aria-pressed="${l.on}" title="${esc(l.name)}: select to ${l.on ? "hide" : "show"}">${b}</button>`}</li>`; }).join("")
      + (C.ref ? "" : `<li class="none">${o.ref.kind === "official" ? "Benchmark not published yet for this period." : "Benchmark unavailable for this period."}</li>`) + (S.peers && C.peers.length && C.peers.length < 3 ? `<li class="none">Only ${C.peers.length} similar fund${C.peers.length > 1 ? "s have" : " has"} enough prices for this period.</li>` : "");
    this.draw(box, { name: `${o.name} ${vis.length > 1 ? "against " + vis.slice(1).map(l => l.name).join(", ") : ""}, ${this.NAMES[H].toLowerCase()}, return`, zero: true, dark: true, tall: true, still: fade !== undefined, gap: 2e-5, ends: show, empty: "Not enough prices to draw this period.",
      series: [...vis.slice(1).reverse(), vis[0]].map(l => ({ pts: C.days.map((d, i) => [d, l.r[i]]), col: l.col, w: l.w, dash: l.dash, k: l.k, cls: fade && l.k[0] === "p" ? "in" : "", main: l.k === "ours", fill: l.k === "ours" })),
      tip: i => { const me = L[0].r[i], low = v => nz(v) ? -9e99 : v; return `<table class="cmp">${[...vis].sort((a, b) => low(b.r[i]) - low(a.r[i])).map(l => `<tr class="${l.k === "ours" ? "me" : ""}"><td><i style="background:${l.col}"></i><span>${esc(l.name)}</span></td><td>${nz(l.r[i]) ? "no price" : show(l.r[i])}</td><td>${l.k === "ours" ? "" : this.versus(l.r[i], me)}</td></tr>`).join("")}</table>`; } });
    const hl = k => { box.classList.toggle("dim", !!k); box.querySelectorAll("[data-k]").forEach(p => p.classList.toggle("hot", p.dataset.k === k)); };
    lg.querySelectorAll("li[data-k]").forEach(li => { const k = li.dataset.k, b = li.querySelector("button"), l = L.find(x => x.k === k);
      li.onpointerenter = e => { if (e.pointerType === "mouse" && l.on) hl(k); }; li.onpointerleave = () => hl("");
      if (b) { b.onfocus = () => { if (l.on && b.matches(":focus-visible")) hl(k); }; b.onblur = () => hl(""); b.onclick = () => { S.off[l.name] = l.on; this.perf(o, H, false); this.el.querySelector(`#f-lgd li[data-k="${k}"] button`).focus({ preventScroll: true }); }; } });
  },

  /* One line chart for the whole page: smooth lines through every real point. */
  draw(el, c) {
    const M = c.series.find(s => s.main), P = M.pts.filter(p => !nz(p[1]));
    if (P.length < 2) { el.innerHTML = `<div class="nochart">${c.empty || "Not enough history."}</div>`; return; }
    const W = Math.max(260, el.clientWidth), small = W < 520, Ht = c.h || (c.tall ? (small ? 300 : 400) : small ? 240 : 320), tm = d => pd(d).getTime(), x0 = tm(P[0][0]), x1 = tm(P.at(-1)[0]), ink = c.dark ? "#fff" : "#130A44", B = 28, T = 16, ends = c.ends && !small ? c.series.map(q => ({ k: q.k, col: q.col, v: q.pts.at(-1)[1] })).filter(q => !nz(q.v)) : [], R = ends.length ? 74 : 16;
    const vs = c.series.flatMap(s => s.pts.map(p => p[1]).filter(v => !nz(v))); let lo = Math.min(...vs), hi = Math.max(...vs);
    if (c.zero) { lo = Math.min(0, lo); hi = Math.max(0, hi); }
    if (hi - lo < (c.gap || 1e-6)) { const m = (hi + lo) / 2, g = (c.gap || 1e-6) / 2; lo = m - g; hi = m + g; }
    const pad = (hi - lo) * 0.09; if (!(c.zero && hi === 0)) hi += pad; if (!(c.zero && lo === 0)) lo -= pad;
    const tk = niceTicks(lo, hi, c.h && c.h < 220 ? 3 : 4), st = tk[1] - tk[0] || 1; let dp = 0; while (dp < 4 && Math.abs(st * 100 * 10 ** dp - Math.round(st * 100 * 10 ** dp)) > 1e-6) dp++;
    const fmt = v => (v < -1e-12 ? "−" : "") + Math.abs(v * 100).toFixed(dp) + "%";
    const L = Math.max(44, ...tk.map(t => fmt(t).length * 6.9 + 12)), two = P.length === 2, px = two ? (W - L - R) * 0.12 : 0, X = d => L + px + (tm(d) - x0) / (x1 - x0 || 1) * (W - L - R - 2 * px), Y = v => Ht - B - (v - lo) / (hi - lo) * (Ht - T - B), id = "g" + el.id;
    let s = `<svg width="${W}" height="${Ht}" aria-hidden="true">` + tk.map(t => { const z = c.zero && Math.abs(t) < st / 1e3; return `<line x1="${L}" x2="${W - R}" y1="${Y(t)}" y2="${Y(t)}" stroke="${ink}" stroke-opacity="${z ? 0.4 : 0.1}" ${z && c.dark ? 'stroke-dasharray="3 4"' : ""}/><text x="${L - 8}" y="${Y(t) + 4}" text-anchor="end">${fmt(t)}</text>`; }).join("");
    const long = x1 - x0 > 300 * 864e5, nx = two ? 1 : Math.max(1, Math.min(small ? 3 : 6, Math.floor((W - L - R) / 95), Math.floor((x1 - x0) / 864e5)));
    for (let i = 0; i <= nx; i++) { const q = new Date(x0 + (x1 - x0) * i / nx), xx = L + px + (W - L - R - 2 * px) * i / nx; s += `<text x="${xx}" y="${Ht - 6}" text-anchor="${two ? "middle" : i === 0 ? "start" : i === nx ? "end" : "middle"}">${long ? MON[q.getMonth()] + " " + q.getFullYear() : q.getDate() + " " + MON[q.getMonth()]}</text>`; }
    s += `<g class="${c.still ? "" : "draw"}">`;
    let over = "";  // lines go above every fill
    c.series.forEach(q => { const pts = q.pts.filter(p => !nz(p[1]) && tm(p[0]) >= x0).map(p => [X(p[0]), Y(p[1])]); if (!pts.length) return;
      const d = Dash.smooth(pts);
      if (q.fill) { const y0 = Y(Math.max(lo, Math.min(hi, 0))), neg = P.at(-1)[1] < 0 || hi <= 0; s += `<defs><linearGradient id="${id}" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="${neg ? y0 : T}" y2="${neg ? Ht - B : y0}"><stop offset="0" stop-color="${q.col}" stop-opacity="${neg ? 0.03 : 0.3}"/><stop offset="1" stop-color="${q.col}" stop-opacity="${neg ? 0.3 : 0.03}"/></linearGradient></defs><path d="${d}L${pts.at(-1)[0]} ${y0}L${pts[0][0]} ${y0}Z" fill="url(#${id})"/>`; }
      over += `<path d="${d}" ${q.k ? `data-k="${q.k}" class="${q.cls || ""}"` : ""} fill="none" stroke="${q.col}" stroke-width="${q.w}" stroke-opacity="${q.op || 1}" ${q.dash ? `stroke-dasharray="${q.dash}"` : ""} stroke-linejoin="round" stroke-linecap="${q.dash ? "butt" : "round"}"/>`; });
    s += over;
    if (c.dark) { const y = Y(P.at(-1)[1]); s += `<circle cx="${X(P.at(-1)[0])}" cy="${y}" r="9" fill="${M.col}" opacity=".25"/><circle cx="${X(P.at(-1)[0])}" cy="${y}" r="4.5" fill="${M.col}"/>`; }
    if (ends.length) {  // each line's final figure beside it, spread apart so none overlap
      const e = ends.map(q => ({ ...q, y: Y(q.v) })).sort((a, b) => a.y - b.y || b.v - a.v), gap = 16; e.forEach((q, i) => { q.t = i ? Math.max(q.y, e[i - 1].t + gap) : q.y; });
      let sh = e.reduce((t, q) => t + q.t - q.y, 0) / e.length; sh = Math.min(sh, e[0].t - T); sh = Math.max(sh, e.at(-1).t - (Ht - B - 4)); e.forEach(q => { q.t -= sh; });
      s += e.map(q => `<g data-k="${q.k}"><path d="M${W - R + 5} ${q.y}L${W - R + 13} ${q.t}" stroke="${q.col}" stroke-opacity=".6" fill="none"/><text class="ev" x="${W - R + 17}" y="${q.t + 4}" style="fill:${q.col}">${c.ends(q.v)}</text></g>`).join("");
    }
    s += `</g><line class="xh" y1="${T}" y2="${Ht - B}" stroke="${ink}" stroke-opacity=".5" stroke-dasharray="2 3" visibility="hidden"/>${c.series.map(q => `<circle class="hd" r="5" fill="${q.col}" stroke="#fff" stroke-width="2" visibility="hidden"/>`).join("")}</svg><span class="vh" aria-live="polite"></span>`;
    el.innerHTML = s; el.tabIndex = 0; el.setAttribute("role", "group"); el.setAttribute("aria-label", `${c.name}. Use the left and right arrow keys to read each date.`);
    const xh = el.querySelector(".xh"), hd = [...el.querySelectorAll(".hd")], live = c.series, say = el.querySelector("[aria-live]"), ix = M.pts.map((p, i) => i).filter(i => !nz(M.pts[i][1])), xs = ix.map(i => X(M.pts[i][0])); let cur = ix.length - 1;
    const show = (k, e) => { cur = k; const i = ix[k], x = xs[k], r = el.getBoundingClientRect(); xh.setAttribute("x1", x); xh.setAttribute("x2", x); xh.setAttribute("visibility", "visible");
      live.forEach((q, j) => { const v = q.pts[i] && q.pts[i][1]; hd[j].setAttribute("visibility", nz(v) ? "hidden" : "visible"); if (!nz(v)) { hd[j].setAttribute("cx", x); hd[j].setAttribute("cy", Y(v)); } });
      const html = `<b>${fmtDate(M.pts[i][0])}</b>${c.tip(i)}`; showTip(e || { clientX: r.left + x, clientY: r.top + Y(M.pts[i][1]) }, html); if (!e) say.textContent = html.replace(/<\/(span|div|b)>/g, " ").replace(/<[^>]+>/g, ""); };
    const hide = () => { hideTip(); [xh, ...hd].forEach(n => n.setAttribute("visibility", "hidden")); };
    const near = e => { const x = e.clientX - el.getBoundingClientRect().left; let b = 0; xs.forEach((v, k) => { if (Math.abs(v - x) < Math.abs(xs[b] - x)) b = k; }); return b; };
    el.onpointermove = el.onpointerdown = e => show(near(e), e); el.onpointerleave = e => { if (e.pointerType === "mouse") hide(); }; el.onblur = hide;
    el.onkeydown = e => { const k = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (k) { e.preventDefault(); show(Math.max(0, Math.min(ix.length - 1, cur + k))); } else if (e.key === "Escape") hide(); };
  },
};
