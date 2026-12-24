"use strict";
/* Email and password sign-in without a server. Each person has a key pair.
   accounts.json holds the public half and the private half locked with their
   email and password; it contains no emails or passwords. Each build encrypts
   the data with a new key and locks that key to every public key.
   See docs/sign-in.md */
const Auth = {
  ITER: 1000000, me: null,  // me: { id, email, key }
  un: s => Uint8Array.from(atob(s), c => c.charCodeAt(0)),
  b64: b => btoa(Array.from(new Uint8Array(b), c => String.fromCharCode(c)).join("")),
  RSA: { name: "RSA-OAEP", hash: "SHA-256" },
  async lock(email, password, salt, iter, use) {
    const text = email.trim().toLowerCase() + "\n" + password.normalize("NFC");
    const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(text), "PBKDF2", false, ["deriveKey"]);
    return crypto.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt, iterations: iter }, base, { name: "AES-GCM", length: 256 }, false, [use]);
  },
  async get(url) { const r = await fetch(url + "?t=" + Date.now(), { cache: "no-store" }); if (!r.ok) throw new Error("The data could not be loaded. Try again later."); return r.json(); },
  /* The signed-in person's key, or null if the email or password is wrong. */
  async signIn(email, password) {
    for (const a of await this.get("accounts.json")) {
      try {
        const k = await this.lock(email, password, this.un(a.salt), a.iter, "decrypt");
        const raw = await crypto.subtle.decrypt({ name: "AES-GCM", iv: this.un(a.iv) }, k, this.un(a.priv));
        return this.me = { id: a.id, email: email.trim().toLowerCase(), key: await crypto.subtle.importKey("pkcs8", raw, this.RSA, false, ["decrypt"]) };
      } catch (e) { if (e.name !== "OperationError") throw e; }
    }
    return null;
  },
  /* The portfolio, or an error named "NoAccess" when this key no longer opens it. */
  async data() {
    const e = await this.get("data.enc"), mine = e.keys && e.keys[this.me.id];
    try {
      if (!mine) throw 0;
      const raw = await crypto.subtle.decrypt(this.RSA, this.me.key, this.un(mine));
      const k = await crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["decrypt"]);
      return JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt({ name: "AES-GCM", iv: this.un(e.iv) }, k, this.un(e.ct))));
    } catch { throw Object.assign(new Error("Please sign in again."), { name: "NoAccess" }); }
  },
  /* A new key pair under a new password, as a code for tools/accounts.py. */
  async change(password) {
    const pair = await crypto.subtle.generateKey({ ...this.RSA, modulusLength: 3072, publicExponent: new Uint8Array([1, 0, 1]) }, true, ["encrypt", "decrypt"]);
    const salt = crypto.getRandomValues(new Uint8Array(16)), iv = crypto.getRandomValues(new Uint8Array(12));
    const k = await this.lock(this.me.email, password, salt, this.ITER, "encrypt");
    const priv = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, k, await crypto.subtle.exportKey("pkcs8", pair.privateKey));
    return btoa(JSON.stringify({ id: this.me.id, pub: this.b64(await crypto.subtle.exportKey("spki", pair.publicKey)), salt: this.b64(salt), iv: this.b64(iv), iter: this.ITER, priv: this.b64(priv) }));
  },
  /* Why a new password is too weak, or "". The locked keys are public, so it has to withstand unlimited guessing. */
  weak(p) {
    const s = p.toLowerCase(), who = this.me.email.split("@")[0].split(/[^a-z]+/).filter(x => x.length > 2);
    if (p.length < 14) return "Use at least 14 characters.";
    if (new Set(s).size < 7) return "Use a wider mix of characters.";
    if (["blurgs", "password", "treasury", "12345", "qwerty", ...who].some(x => s.includes(x))) return "Leave out your name, Blurgs and common words like “password”.";
    return "";
  },
  /* Staying signed in: the browser keeps a key that cannot be copied out of it, never the password. */
  store(mode, act) {
    return new Promise((ok, no) => {
      const o = indexedDB.open("treasury", 1);
      o.onupgradeneeded = () => o.result.createObjectStore("me"); o.onerror = () => no(o.error);
      o.onsuccess = () => { const t = o.result.transaction("me", mode), r = act(t.objectStore("me")); t.oncomplete = () => { o.result.close(); ok(r.result); }; t.onerror = () => no(t.error); };
    });
  },
  remember() { return this.store("readwrite", s => s.put(this.me, "me")).catch(() => {}); },
  async recall() { return this.me = await this.store("readonly", s => s.get("me")).catch(() => null) || null; },
  signOut() { this.me = null; return this.store("readwrite", s => s.delete("me")).catch(() => {}); },

  /* ------------------------------------------------ the account menu */
  menu() {
    return `<button class="reload" id="who" aria-label="Account" title="Account" aria-expanded="false" aria-controls="acct"><svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4.5 20.5c.8-4 3.800-6 7.500-6s6.700 2 7.500 6"/></svg></button>
      <div class="srcs acct" id="acct" hidden><p class="em">${esc(this.me ? this.me.email : "Local preview")}</p>${this.me ? `<button type="button" id="chg">Change password</button><button type="button" id="out">Sign out</button>` : ""}</div>`;
  },
  bind() {
    const b = document.getElementById("who"), p = document.getElementById("acct"), set = o => { p.hidden = !o; b.setAttribute("aria-expanded", o); };
    document.addEventListener("click", e => { if (e.target.closest("#who")) set(p.hidden); else if (!p.contains(e.target)) set(false); });
    document.addEventListener("keydown", e => { if (e.key === "Escape" && !p.hidden) { set(false); b.focus(); } });
    if (!this.me) return;
    document.getElementById("out").onclick = async () => { await this.signOut(); location.hash = ""; location.reload(); };
    document.getElementById("chg").onclick = () => { set(false); this.dialog(); };
  },
  dialog() {
    const d = document.createElement("dialog"); d.className = "pwd"; d.setAttribute("aria-labelledby", "pwd-h");
    d.innerHTML = `<form><h2 id="pwd-h">Change password</h2>
      <input type="email" autocomplete="username" value="${esc(this.me.email)}" hidden>
      <label>Current password<input type="password" id="p0" autocomplete="current-password" required></label>
      <label>New password<input type="password" id="p1" autocomplete="new-password" required aria-describedby="pwd-n"></label>
      <label>New password again<input type="password" id="p2" autocomplete="new-password" required></label>
      <p class="n" id="pwd-n">At least 14 characters. Three or four unrelated words work well.</p>
      <div class="err" role="alert"></div>
      <div class="row"><button type="button" class="link" data-x>Cancel</button><button class="btn" type="submit">Change password</button></div></form>`;
    document.body.append(d); d.showModal(); d.onclose = () => d.remove(); d.querySelector("[data-x]").onclick = () => d.close();
    const q = s => d.querySelector(s), err = q(".err"), go = q(".btn");
    q("form").onsubmit = async e => {
      e.preventDefault();
      const p = q("#p1").value, bad = p !== q("#p2").value ? "The two new passwords don’t match." : this.weak(p);
      if (bad) { err.textContent = bad; return; }
      err.textContent = ""; go.disabled = true; go.textContent = "Working…";
      const was = this.me;
      try {
        const ok = await this.signIn(was.email, q("#p0").value); this.me = was;
        if (!ok || ok.id !== was.id) { err.textContent = "Your current password is wrong."; go.disabled = false; go.textContent = "Change password"; return; }
        const code = await this.change(p);
        q("form").outerHTML = `<div><h2 id="pwd-h">One more step</h2><p class="n">Copy this code and send it to the person who runs this site. It does not reveal your password. Your current password keeps working until they apply it.</p>
          <textarea readonly rows="5" aria-label="Code to send">${code}</textarea><div class="row"><button type="button" class="link" data-x>Close</button><button type="button" class="btn">Copy code</button></div></div>`;
        q("[data-x]").onclick = () => d.close(); q("textarea").onclick = e => e.target.select();
        q(".btn").onclick = async e => { try { await navigator.clipboard.writeText(code); e.target.textContent = "Copied"; } catch { q("textarea").select(); } };
      } catch { this.me = was; err.textContent = "That did not work. Check your connection and try again."; go.disabled = false; go.textContent = "Change password"; }
    };
  },
};
