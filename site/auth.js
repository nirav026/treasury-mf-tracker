"use strict";
/* Google sign-in. The data stays encrypted; its key sits in one Firestore
   document that only the listed work emails can read. The key is fetched on
   each visit and kept in memory only. */
const Auth = {
  on: !!(window.AUTH && window.AUTH.projectId), SDK: "https://www.gstatic.com/firebasejs/13.5.1/", STORE: "https://firestore.googleapis.com/v1/",
  /* Load Google's code and restore an earlier sign-in. */
  ready() {
    return this._r ||= (async () => {
      const at = window.AUTH.sdk || this.SDK;
      const [app, lib] = await Promise.all([import(at + "firebase-app.js"), import(at + "firebase-auth.js")]);
      this.lib = lib; this.auth = lib.getAuth(app.initializeApp(window.AUTH));
      await this.auth.authStateReady();
    })().catch(e => { this._r = null; throw e; });
  },
  get user() { return this.auth && this.auth.currentUser; },
  async signIn() {
    const p = new this.lib.GoogleAuthProvider();
    p.setCustomParameters({ prompt: "select_account" });
    await this.lib.signInWithPopup(this.auth, p);
  },
  signOut() { return this.lib.signOut(this.auth); },
  /* The data key, or an error named "NotAllowed" for anyone not on the list. */
  async key() {
    const c = window.AUTH;
    const r = await fetch(`${c.store || this.STORE}projects/${c.projectId}/databases/(default)/documents/access/site`,
      { headers: { Authorization: "Bearer " + await this.user.getIdToken() }, cache: "no-store" });
    if (r.status === 401 || r.status === 403) { await this.signOut(); throw Object.assign(new Error("Unfortunately, you are not authorized."), { name: "NotAllowed" }); }
    const key = r.ok && ((await r.json()).fields || {}).key;
    if (!key || !key.stringValue) throw new Error("Sign-in worked, but the data could not be opened. Try again later.");
    return key.stringValue;
  },
  say(e) {
    const c = e.code || "";
    if (c === "auth/popup-closed-by-user" || c === "auth/cancelled-popup-request") return "";
    if (c === "auth/popup-blocked") return "Your browser blocked the Google window. Allow pop-ups for this site and try again.";
    if (c === "auth/unauthorized-domain") return "Sign-in isn’t set up for this web address.";
    if (c === "auth/network-request-failed" || e instanceof TypeError) return "Could not connect. Check your connection and try again.";
    return c ? "Google sign-in did not work. Try again." : e.message;
  },
};
