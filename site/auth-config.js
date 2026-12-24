"use strict";
/* Google sign-in through Firebase. While this is null the page asks for the
   passphrase instead. These values identify the Firebase project; they are
   public by design and open nothing. Who may enter is decided by the Firestore
   rules, which live in the Firebase console. Never put the passphrase here.
   Setup: docs/sign-in.md */
window.AUTH = null;
// window.AUTH = { apiKey: "", authDomain: "", projectId: "", appId: "" };
