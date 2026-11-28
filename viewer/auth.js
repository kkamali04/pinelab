/* Pine Lab front door - Supabase email + TOTP, talked to over plain fetch.
 *
 * No CDN and no @supabase/supabase-js on purpose: viewer/server.py is a
 * stdlib-only server with no bundler and no network at run time, and the three
 * endpoints this needs are ordinary REST calls.
 *
 * 🔴 SECRETS: the only Supabase key that appears here is the ANON key, which is
 * the publishable one - it is in the URL bar of every Supabase browser app and
 * is protected by row-level security, not by secrecy. The SERVICE key must
 * never reach this file, or any file the server hands to a browser. It is not
 * read by viewer/server.py at all.
 *
 * What ends up in the cookie is the ACCESS TOKEN (a JWT). server.py verifies
 * its HMAC before serving anything, so a hand-written cookie is not a session.
 */
(function (global) {
  "use strict";

  var COOKIE = "pl_session";

  function jsonFetch(url, opts) {
    return fetch(url, opts).then(function (r) {
      return r.text().then(function (t) {
        var body = null;
        try { body = t ? JSON.parse(t) : null; } catch (e) { body = { raw: t }; }
        return { ok: r.ok, status: r.status, body: body };
      });
    });
  }

  /* Supabase's error shape is not one shape. Pull a human sentence out of
   * whichever of the four it used, and never render "[object Object]". */
  function errText(res) {
    var b = res && res.body;
    if (!b) return "HTTP " + (res ? res.status : "?");
    return b.error_description || b.msg || b.message ||
      (typeof b.error === "string" ? b.error : null) ||
      ("HTTP " + res.status);
  }

  var PL = {
    cookieName: COOKIE,

    /* Who does the SERVER think we are? This is the only source of truth for
     * "am I signed in" - the client cannot decide that about itself. */
    session: function () {
      return jsonFetch("/api/session", { credentials: "same-origin" })
        .then(function (r) { return r.body || {}; });
    },

    /* Step 1: password. On a project with TOTP enrolled this returns an aal1
     * session - enough to start a challenge, NOT enough to pass the gate. */
    signIn: function (cfg, email, password) {
      return jsonFetch(cfg.supabase_url + "/auth/v1/token?grant_type=password", {
        method: "POST",
        headers: {
          "apikey": cfg.supabase_anon_key,
          "Authorization": "Bearer " + cfg.supabase_anon_key,
          "Content-Type": "application/json"
        },
        body: JSON.stringify({ email: email, password: password })
      });
    },

    /* Enrolled factors for the half-signed-in user. The sign-in payload
     * usually carries them; this is the fallback when it does not. */
    factors: function (cfg, accessToken) {
      return jsonFetch(cfg.supabase_url + "/auth/v1/factors", {
        headers: {
          "apikey": cfg.supabase_anon_key,
          "Authorization": "Bearer " + accessToken
        }
      });
    },

    /* Step 2: the authenticator code. challenge -> verify, and the token that
     * comes back is the aal2 one the gate will accept. */
    verifyTotp: function (cfg, accessToken, factorId, code) {
      var h = {
        "apikey": cfg.supabase_anon_key,
        "Authorization": "Bearer " + accessToken,
        "Content-Type": "application/json"
      };
      var base = cfg.supabase_url + "/auth/v1/factors/" + encodeURIComponent(factorId);
      return jsonFetch(base + "/challenge", { method: "POST", headers: h, body: "{}" })
        .then(function (c) {
          if (!c.ok) throw new Error("challenge failed: " + errText(c));
          return jsonFetch(base + "/verify", {
            method: "POST", headers: h,
            body: JSON.stringify({ challenge_id: c.body.id, code: code })
          });
        });
    },

    /* THE LOCAL FRONT DOOR. Both factors in one call, because the issuer
     * refuses to grade them separately - a caller that can tell "wrong
     * password" from "wrong code" can confirm a stolen password without ever
     * holding the phone.
     *
     * 🔴 NOTHING HERE TOUCHES document.cookie. The server sets the session
     * itself, HttpOnly, so script cannot read it back - which also means
     * setSession() below would silently do nothing on this path. That is the
     * whole reason this returns the response instead of a token.
     */
    localLogin: function (identity, password, code) {
      return jsonFetch("/api/login", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ identity: identity, password: password,
                               code: code })
      });
    },

    /* The cookie is what every later fetch() carries. Same-origin fetch sends
     * cookies by default, which is why app.js needed no edit to be gated.
     * Secure is set only on https so this still works on http://localhost.
     *
     * 🔴 SUPABASE PATH ONLY. It writes document.cookie, so the cookie it makes
     * is readable by script and cannot be HttpOnly. The local route sets a
     * better one server-side; do not call this there. */
    setSession: function (accessToken, expiresInSeconds) {
      var bits = [COOKIE + "=" + accessToken, "Path=/", "SameSite=Lax"];
      if (expiresInSeconds) bits.push("Max-Age=" + Math.floor(expiresInSeconds));
      if (location.protocol === "https:") bits.push("Secure");
      document.cookie = bits.join("; ");
    },

    clearSession: function () {
      document.cookie = COOKIE + "=; Path=/; Max-Age=0; SameSite=Lax";
    },

    /* 🔴 THE ONLY SIGN-OUT THAT WORKS FOR A LOCAL SESSION. That cookie is
     * HttpOnly, so clearSession() above cannot touch it - it returns happily
     * and the user stays signed in, which is worse than no button. */
    logout: function () {
      return jsonFetch("/api/logout", {
        method: "POST", credentials: "same-origin"
      });
    },

    /* The strategy list, READ FROM THE SERVER AT RUN TIME. Never a hardcoded
     * array: the engine owns which families exist, and a copy here would go
     * stale silently. A failure stays a failure all the way to the screen. */
    strategies: function () {
      return jsonFetch("/api/strategies-available", { credentials: "same-origin" })
        .then(function (r) {
          var b = r.body || {};
          return {
            ok: r.ok && !b.error,
            status: r.status,
            list: b.strategies || [],
            error: b.error || (r.ok ? null : "HTTP " + r.status),
            source: b.source || null
          };
        })
        .catch(function (e) {
          return { ok: false, status: 0, list: [], error: "request failed: " + e.message };
        });
    },

    errText: errText
  };

  global.PL = PL;
})(window);
