"""Two factors, bound to one account, so `aal2` is EARNED rather than asserted.

🔴 WHAT THIS EXISTS TO CLOSE, AND WHAT THE FIRST ATTEMPT GOT WRONG.

Tick 37 proved the gate verifies a locally signed ES256 token and refuses one
not asserting `aal2`. It proved nothing about two-factor, because every token
in that test carried the claim BECAUSE I WROTE IT.

The first version of THIS file added TOTP and called the problem solved. The
adversarial review's central finding, which I verified and accept: **TOTP alone
is ONE factor.** Possession of a secret is "something you have". Minting
`aal2` from it is the same lie as tick 37, one level up - and NIST 800-63B is
explicit that AAL2 needs two DISTINCT factors. So issuance here requires a
password (something you know) AND a current code (something you have), and
there is no way to ask for a token with only one.

FOUR MORE DEFECTS, EACH MEASURED ON THE FIRST VERSION BEFORE BEING FIXED:

  UNBOUND IDENTITY. `sub`, `secret` and the replay key were independent
  arguments, so a valid code for Alice's secret minted a token naming Bob -
  measured, printed `sub='BOB-SUBJECT-UUID' aal='aal2'`. Now the caller names
  an ACCOUNT and the store supplies its subject and secret together; there is
  no argument that can pair one person's code with another's identity.

  PRUNING RESURRECTED USED CODES. The used-set was pruned relative to whatever
  counter came last, so consuming a code, verifying five steps later, then
  going back accepted the FIRST code again - measured True. Replaced with a
  HIGH-WATER MARK: a counter at or below the highest one this account has
  consumed is refused, forever. That refuses replay, rollback, and
  out-of-order codes, and it cannot be pruned back into acceptance.

  UNICODE DIGITS RAISED. Six Arabic-Indic digits pass `str.isdigit()`, and
  `hmac.compare_digest` then raises TypeError on non-ASCII - so the promise
  that every rejection returns False was false. ASCII digits only.

  NO ATTEMPT LIMIT. 2,000 guesses were accepted without complaint. Six digits
  across a +/-1 window is three chances in a million per try; unlimited tries
  turn that into a certainty. Failures are counted per account and lock it.

NO DEPENDENCY, DELIBERATELY. `pyotp` is not installed and this repo has no
package-manager story. RFC 6238 is HMAC over a time counter, and `hashlib`
ships scrypt. The test checks this implementation against the RFC's OWN
published vectors, because code that generates and verifies with the same
routine agrees with itself no matter how wrong it is.

NEVER PRINTS A SECRET OR A PASSWORD. Enrolment returns the secret to its
caller because the caller must show it once; nothing here logs either.
"""
import base64
import hashlib
import hmac
import os
import struct
import threading
import time

DIGITS = 6
STEP = 30
DRIFT = 1          # steps either side; see the docstring before raising this

MAX_FAILURES = 5   # per account, within FAIL_WINDOW seconds
# 🔴 THE SECOND-FACTOR BUDGET'S NAMESPACE. It is keyed on the ACCOUNT and
# nothing else, so no amount of address rotation widens it. NUL fences it from
# the throttle's other namespaces exactly as decision #356 requires; the
# composite login key is hex, so it can never collide with this.
_SECOND_FACTOR_NS = "otp\x00"
FAIL_WINDOW = 900

# OWASP's scrypt guidance pairs this memory cost with p=5; p=1 at n=2**14 is
# below it. Memory is 128*n*r = 16.7 MB either way - p buys CPU, not RAM, so
# this stays inside OpenSSL's default 32 MB maxmem.
_SCRYPT = dict(n=2 ** 14, r=8, p=5, dklen=32)


def new_secret(nbytes=20):
    """A fresh base32 TOTP secret. 20 bytes = 160 bits, the RFC 4226 size."""
    return base64.b32encode(os.urandom(nbytes)).decode("ascii").rstrip("=")


def provisioning_uri(secret, account, issuer="Pine Lab"):
    """The otpauth:// URI a phone authenticator scans.

    🔴 THE WHOLE URI IS SECRET - it contains the seed. Treat it exactly as you
    would the secret itself; the reviewer was right that saying "the secret is
    never printed" while handing out this string would be a distinction
    without a difference.

    Built by hand rather than with urlencode so the parameter ORDER is stable -
    some authenticator apps are picky, and a stable string is also testable.
    """
    from urllib.parse import quote
    label = "%s:%s" % (quote(issuer), quote(account))
    return ("otpauth://totp/%s?secret=%s&issuer=%s&algorithm=SHA1"
            "&digits=%d&period=%d" % (label, secret, quote(issuer),
                                      DIGITS, STEP))


def _code_for(secret, counter, digits=DIGITS):
    """RFC 6238 / RFC 4226: HMAC-SHA1, dynamic truncation, `digits` digits."""
    pad = "=" * (-len(secret) % 8)
    key = base64.b32decode(secret + pad, casefold=True)
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    off = mac[-1] & 0x0F
    val = struct.unpack(">I", mac[off:off + 4])[0] & 0x7FFFFFFF
    return str(val % (10 ** digits)).zfill(digits)


def code_now(secret, at=None, digits=DIGITS):
    """The current code. For the TEST and for enrolment confirmation - a caller
    needing this in production holds the secret, which is the phone's job."""
    return _code_for(secret,
                     int((at if at is not None else time.time()) // STEP),
                     digits)


def _ascii_digits(code):
    """🔴 NOT str.isdigit(). That accepts Arabic-Indic and other Unicode digits,
    which then make hmac.compare_digest raise TypeError instead of returning
    False - measured, and the reason this function exists."""
    return (isinstance(code, str) and len(code) == DIGITS
            and all("0" <= ch <= "9" for ch in code))


# --------------------------------------------------------------------------
# High-water replay defence
# --------------------------------------------------------------------------

class MemoryHighWater(object):
    """Highest counter consumed per account, in ONE process.

    🔴 ADEQUATE FOR A SINGLE WORKER AND NOTHING MORE. Measured on the previous
    design: a second instance - which is what a second uvicorn worker is -
    accepts a code the first consumed. SqliteHighWater removes that rather
    than documenting it, because an implicit deployment constraint is a hole.

    🔴 THE LOCK IS NOT DECORATION. `read, compare, write` is three operations;
    without it two THREADS in one process can both pass the comparison before
    either writes. "One process" was never the safe boundary - serialized
    execution was.
    """

    def __init__(self):
        self._high = {}
        self._lock = threading.Lock()

    def consume(self, actor, counter):
        with self._lock:
            if counter <= self._high.get(actor, -1):
                return False
            self._high[actor] = counter
            return True


class SqliteHighWater(object):
    """Highest counter consumed per account, SHARED across processes.

    The conditional UPDATE is what does the work: two workers racing on the
    same counter both run `WHERE high < ?` and exactly one sees rowcount 1.
    That is an atomic test-and-set from the database, not a check-then-act in
    Python, which would race.
    """

    def __init__(self, path):
        import sqlite3
        self._sqlite3 = sqlite3
        self.path = path
        con = sqlite3.connect(path, timeout=10)
        try:
            con.execute("CREATE TABLE IF NOT EXISTS totp_high ("
                        "actor TEXT PRIMARY KEY, high INTEGER NOT NULL)")
            con.commit()
        finally:
            con.close()

    def consume(self, actor, counter):
        con = self._sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            con.execute("BEGIN IMMEDIATE")
            con.execute("INSERT OR IGNORE INTO totp_high(actor, high) "
                        "VALUES (?, -1)", (actor,))
            cur = con.execute("UPDATE totp_high SET high = ? "
                              "WHERE actor = ? AND high < ?",
                              (counter, actor, counter))
            won = cur.rowcount == 1
            con.execute("COMMIT")
            return won
        finally:
            con.close()


def _retry_after(times, limit, window, now):
    """Given one actor's live attempt times (ascending), how long until fewer
    than `limit` remain inside the window - i.e. until admit() says yes."""
    if len(times) < limit:
        return 0
    return max(0, times[len(times) - limit] + window - now)


class MemoryThrottle(object):
    """Attempt budget per account, in ONE process.

    🔴 WITHOUT A THROTTLE THE SIX DIGITS ARE DECORATION. A +/-1 window accepts
    three counters of a million, so unlimited tries is a certainty rather than
    a risk - 2,000 guesses went through an earlier version unremarked.

    🔴 ADMISSION, NOT AFTER-THE-FACT COUNTING. The attempt is RECORDED BEFORE
    the factors are checked, and `admit` answers from the record including its
    own. Counting failures afterwards lets any number of concurrent requests
    all pass the check before any of them records anything - the shape of the
    race is the same one `check-then-act` always has.

    🔴 THE LOCK IS NOT DECORATION - "one process" was never the safe boundary,
    serialized execution was.

    🔴 ADMISSION RETURNS A HANDLE, AND SUCCESS RELEASES ONLY ITS OWN.
    Clearing the whole account on success discarded reservations belonging to
    requests still in flight: one legitimate login finishing between four
    guesses and five more let nine failures complete inside a window
    advertised as five. Releasing one row means a SUCCESS costs no budget
    while other attempts keep theirs.

    🔴 A REFUSED ATTEMPT DOES NOT EXTEND THE LOCKOUT. Its row is removed
    again, so the window lapses on time instead of being renewed indefinitely
    by whoever is flooding it.
    """

    def __init__(self, limit=MAX_FAILURES, window=FAIL_WINDOW):
        self.limit, self.window = limit, window
        self._tries = {}
        self._next = 0
        self._lock = threading.Lock()

    def admit(self, actor, now):
        with self._lock:
            live = [(h, t) for h, t in self._tries.get(actor, ())
                    if now - t < self.window]
            if len(live) >= self.limit:
                self._tries[actor] = live
                return None
            self._next += 1
            handle = self._next
            live.append((handle, now))
            self._tries[actor] = live
            return handle

    def retry_after(self, actor, now):
        """Seconds until `actor` may be admitted again; 0 when it may now.
        Read-only - it records nothing and extends nothing."""
        with self._lock:
            times = sorted(t for _, t in self._tries.get(actor, ())
                           if now - t < self.window)
        return _retry_after(times, self.limit, self.window, now)

    def release(self, actor, handle):
        with self._lock:
            live = [(h, t) for h, t in self._tries.get(actor, ())
                    if h != handle]
            if live:
                self._tries[actor] = live
            else:
                self._tries.pop(actor, None)

    def sweep(self, now):
        """Drop expired reservations and empty accounts.

        🔴 WITHOUT THIS THE DICT GROWS WITH EVERY IDENTITY EVER ATTEMPTED,
        including ones that do not exist - one attempt per made-up name is
        enough to keep a key forever. Releasing on success does not reclaim an
        abandoned identity, because nothing about it ever succeeds. Same
        contract as SqliteThrottle.sweep: for a caller to run periodically,
        deliberately NOT on the login path.
        """
        with self._lock:
            for actor in list(self._tries):
                live = [(h, t) for h, t in self._tries[actor]
                        if now - t < self.window]
                if live:
                    self._tries[actor] = live
                else:
                    del self._tries[actor]


class SqliteThrottle(object):
    """Attempt budget per account, SHARED across processes.

    🔴 THIS IS THE SAME LESSON AS THE REPLAY STORE, AND I HAD TO BE TOLD TWICE.
    A per-process budget of five gives W workers a budget of 5W, and a restart
    hands out a fresh one. The high-water mark does not cap guessing, because a
    WRONG code never advances it.

    The insert and the count happen inside one IMMEDIATE transaction, which
    ends before any password hashing begins - holding a write transaction
    across scrypt would serialise every login on the slowest step.

    🔴 TWO BUDGETS IN ONE TABLE NEED TWO KEY SPACES. A deployment wants a
    per-account budget AND a per-address one, and the cheapest way to have both
    is one table - but then a caller who submits the identity "ip:127.0.0.1"
    writes rows under the key the address budget uses. MEASURED: five such
    attempts consumed five of the address budget's twenty, on behalf of
    everyone behind that address. Not a bypass - nobody can ENROL that name,
    enrolment is a CLI - but a caller must not be able to spend a budget that
    is not theirs.

    `namespace` is a fixed prefix chosen by the DEPLOYMENT, never by a caller,
    joined with a NUL. No namespace may contain a NUL, so the first one in a
    stored key always ends the namespace and two key spaces cannot be made to
    collide however exotic the identity string is.
    """

    def __init__(self, path, limit=MAX_FAILURES, window=FAIL_WINDOW,
                 namespace=""):
        import sqlite3
        if "\x00" in namespace:
            raise ValueError("a throttle namespace may not contain a NUL")
        self._sqlite3 = sqlite3
        self._ns = namespace
        self.path, self.limit, self.window = path, limit, window
        con = sqlite3.connect(path, timeout=10)
        try:
            con.execute("CREATE TABLE IF NOT EXISTS totp_attempts ("
                        "actor TEXT NOT NULL, at REAL NOT NULL, "
                        "token TEXT NOT NULL DEFAULT '')")
            # PRAGMA table_info, never a SELECT that might match a different
            # column name. A table written by an older build has no `token`.
            have = {r[1] for r in
                    con.execute("PRAGMA table_info(totp_attempts)")}
            if "token" not in have:
                con.execute("ALTER TABLE totp_attempts ADD COLUMN "
                            "token TEXT NOT NULL DEFAULT ''")
            con.execute("CREATE INDEX IF NOT EXISTS totp_attempts_actor "
                        "ON totp_attempts(actor, at)")
            con.commit()
        finally:
            con.close()

    def _key(self, actor):
        return "%s\x00%s" % (self._ns, actor)

    def admit(self, actor, now):
        actor = self._key(actor)
        con = self._sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            con.execute("BEGIN IMMEDIATE")
            # 🔴 SCOPED TO THIS ACTOR, not the whole table. A global
            # expiry sweep on every admission scans a table that grows with
            # every attempted identity, inside the single writer slot. This
            # uses the (actor, at) index and touches only this account's rows;
            # other accounts are cleaned by sweep(), off the login path.
            con.execute("DELETE FROM totp_attempts WHERE actor = ? AND at <= ?",
                        (actor, now - self.window))
            n = con.execute("SELECT COUNT(*) FROM totp_attempts "
                            "WHERE actor = ?", (actor,)).fetchone()[0]
            if n >= self.limit:
                con.execute("COMMIT")
                return None
            # 🔴 A RANDOM TOKEN, NOT THE ROWID. SQLite REUSES the rowid of a
            # deleted row unless the table is AUTOINCREMENT - measured: alice's
            # attempt took rowid 1, expired, and bob's next attempt took rowid 1
            # as well. A handle held across an expiry would then release
            # somebody else's reservation.
            # 16 bytes, not 8: the review noted that a random handle with no
            # uniqueness constraint is probabilistic rather than guaranteed.
            # Widening it is free and makes a same-account collision absurd.
            token = os.urandom(16).hex()
            con.execute("INSERT INTO totp_attempts(actor, at, token) "
                        "VALUES (?,?,?)", (actor, now, token))
            con.execute("COMMIT")
            return token
        finally:
            con.close()

    def retry_after(self, actor, now):
        """Seconds until `actor` may be admitted again; 0 when it may now.
        A plain read - no row is inserted, so asking never extends a lockout."""
        con = self._sqlite3.connect(self.path, timeout=10)
        try:
            times = [r[0] for r in con.execute(
                "SELECT at FROM totp_attempts WHERE actor = ? AND at > ? "
                "ORDER BY at", (self._key(actor), now - self.window))]
        finally:
            con.close()
        return _retry_after(times, self.limit, self.window, now)

    def release(self, actor, handle):
        actor = self._key(actor)
        con = self._sqlite3.connect(self.path, timeout=10)
        try:
            con.execute("DELETE FROM totp_attempts WHERE actor = ? "
                        "AND token = ?", (actor, handle))
            con.commit()
        finally:
            con.close()

    def sweep(self, now):
        """Expire every actor's old rows. For a caller to run periodically -
        deliberately NOT on the login path."""
        con = self._sqlite3.connect(self.path, timeout=10)
        try:
            con.execute("DELETE FROM totp_attempts WHERE at <= ?",
                        (now - self.window,))
            con.commit()
        finally:
            con.close()


# --------------------------------------------------------------------------
# Accounts: the binding the first version did not have
# --------------------------------------------------------------------------

class Account(object):
    """One person: identity, the `sub` their token carries, both factors.

    🔴 THE POINT IS THAT THESE TRAVEL TOGETHER. When `sub` and `secret` were
    separate arguments to the issuer, a valid code for one person minted a
    token naming another - measured. A caller here names an account and gets
    all of it or none of it.
    """

    __slots__ = ("identity", "sub", "secret", "salt", "pw")

    def __init__(self, identity, sub, secret, salt, pw):
        self.identity, self.sub, self.secret = identity, sub, secret
        self.salt, self.pw = salt, pw


def _encode_password(password):
    """The password's bytes, or None if it is not a usable string.

    🔴 `isinstance(str)` IS NOT ENOUGH. A Python string may hold an unpaired
    surrogate - "\\ud800" - which passes every type check and then raises
    UnicodeEncodeError inside scrypt. Measured: it escaped as an exception
    instead of a refusal, and skipped the attempt accounting on its way out.
    """
    if not isinstance(password, str) or not password:
        return None
    try:
        return password.encode("utf-8")
    except UnicodeEncodeError:
        return None


def _hash_password(password, salt):
    raw = _encode_password(password)
    return hashlib.scrypt(b"" if raw is None else raw, salt=salt, **_SCRYPT)


def pw_version(acct):
    """A short fingerprint of the account's CURRENT password record.

    Carried in every session token as `pwv`; the viewer's gate compares it
    with the stored account on each request. set_password and reissue both
    write a FRESH SALT, so any password change makes every token minted
    before it stop verifying - session revocation on password change, with
    no session table. Derived from the salt (random, not secret-bearing),
    never from the scrypt digest itself."""
    return hashlib.sha256(b"pinelab-pwv:" + bytes(acct.salt)).hexdigest()[:16]


# A record to hash against when the identity is unknown or locked, so those
# paths cost what a real one costs. See Issuer.issue.
_DUMMY_SALT = b"\x00" * 16


class AccountStore(object):
    """Enrolment and lookup. In-memory; a deployment swaps in a durable one."""

    def __init__(self):
        self._by_id = {}
        # 🔴 The duplicate check and the insert are separated by scrypt,
        # which is a wide window on purpose. Measured without this lock: two
        # concurrent enrolments of the SAME identity BOTH succeeded.
        self._lock = threading.Lock()

    def enrol(self, identity, sub, password):
        """Returns (account, secret, uri). 🔴 The secret and the URI are shown
        ONCE, by the caller, to the person enrolling - never logged.

        🔴 REFUSES AN IDENTITY THAT ALREADY EXISTS. It used to overwrite
        silently, so a second enrolment call replaced someone's secret and
        password with no signal - measured. Replacing a credential is a
        separate, authenticated flow, not a side effect of enrolment.
        """
        if _encode_password(password) is None or len(password) < 12:
            raise ValueError("password too short")     # never echoes the value
        with self._lock:
            if identity in self._by_id:
                raise ValueError("already enrolled: %s" % identity)
            secret = new_secret()
            salt = os.urandom(16)
            acct = Account(identity, sub, secret, salt,
                           _hash_password(password, salt))
            self._by_id[identity] = acct
        return acct, secret, provisioning_uri(secret, identity)

    def get(self, identity):
        return self._by_id.get(identity)


class Es256Signer(object):
    """Signs for the ENGINE's gate: ES256, verified against a JWKS by kid."""

    def __init__(self, private_pem, kid):
        self._pem, self._kid = private_pem, kid

    def sign(self, claims):
        import jwt
        return jwt.encode(claims, self._pem, algorithm="ES256",
                          headers={"kid": self._kid})


class Hs256Signer(object):
    """Signs for the VIEWER's session cookie: HS256 over PINELAB_JWT_SECRET.

    🔴 TWO GATES, ONE DECISION. The viewer verifies an HS256 cookie
    (`server.py:verify_session_token`); the engine verifies an ES256 bearer
    (`viewer/api/auth.py`). They are different gates and neither is going away.
    What must NOT be duplicated is the part that decides whether both factors
    were presented - a second copy of that is a second thing to get wrong, and
    the copy that drifts is the one nobody is testing. So the signer varies and
    `Issuer.issue` does not.
    """

    def __init__(self, secret):
        if not secret:
            # An empty HMAC key signs happily and verifies against anything
            # else built the same way. The viewer already refuses to serve with
            # no secret; the issuer must refuse to MINT with none.
            raise ValueError("refusing to sign a session with an empty secret")
        self._secret = secret

    def sign(self, claims):
        import jwt
        return jwt.encode(claims, self._secret, algorithm="HS256")


class Issuer(object):
    """Mints an `aal2` token ONLY for an account that presented BOTH factors.

    🔴 THE SIGNING KEY AND THE VERIFICATION POLICY LIVE HERE, not in the
    arguments. The previous version took a `verifier` parameter, so an object
    whose verify() always returned True minted a token with `code=None`. A
    caller holding the signing key can always sign anything, so that was never
    a remote exploit - but it did defeat the claim that the function
    structurally cannot mint without a code, and the claim is the product.

    🔴 BOTH STORES ARE REQUIRED ARGUMENTS, NOT DEFAULTS. An earlier version
    built a private in-process store whenever one was omitted, so two issuers
    in the SAME process each accepted the same code - measured, both minted.
    A default that is safe only in a lab is worse than no default, because it
    makes the unsafe deployment the one you get by not thinking about it.
    """

    def __init__(self, private_pem, kid, store, high, throttle, signer=None):
        if high is None or throttle is None:
            raise ValueError("high-water and throttle stores are required; "
                             "pass MemoryHighWater()/MemoryThrottle() only "
                             "for a single-process lab run")
        self._store = store
        self._high, self._throttle = high, throttle
        # Defaults to the engine's ES256 from the arguments already required -
        # this is not a store-shaped default that is safe only in a lab, it is
        # the same signing that was here before the signer became pluggable.
        self._signer = (signer if signer is not None
                        else Es256Signer(private_pem, kid))

    def _match_counter(self, acct, code, at):
        """The counter a valid code belongs to, or None. CONSUMES NOTHING.

        🔴 MATCHING AND CONSUMING ARE SEPARATE BECAUSE THEY HAPPEN AT DIFFERENT
        TIMES. When this consumed on match, a request with a WRONG PASSWORD and
        a right code burned that code - so a typo cost the user their code, and
        anyone holding an intercepted code but no password could invalidate it
        at will. Measured: the correct password, presented second, was refused.
        """
        if not _ascii_digits(code):
            return None
        now = int((at if at is not None else time.time()) // STEP)
        for delta in range(-DRIFT, DRIFT + 1):
            counter = now + delta
            if hmac.compare_digest(_code_for(acct.secret, counter), code):
                return counter
        return None

    def locked_for(self, identity, at=None, throttle_key=None):
        """Seconds until this caller's attempt budget re-opens (0 = open).

        Blind test C10: a person who mistyped their password five times then
        typed the RIGHT one and was told "did not match" for minutes - the
        lockout is correct, the message was not. This lets the caller say so.

        🔴 IT READS ONLY THE PRIMARY BUDGET, which counts attempts whatever
        their outcome and exists for unknown identities too, so "locked"
        reveals nothing about which factor (or whether the account) is right.
        The second-factor budget is deliberately NOT consulted: it is spent
        only by PASSWORD-CORRECT attempts, so reporting it would confirm a
        password. Asking records nothing and never extends the lockout.
        """
        wall = time.time() if at is None else at
        key = identity if throttle_key is None else throttle_key
        return self._throttle.retry_after(key, wall)

    def issue(self, identity, password, code, aud="authenticated",
              ttl=3600, at=None, throttle_key=None):
        """A token, or None. Never says WHICH factor failed.

        One uniform refusal: a caller able to tell "wrong password" from
        "wrong code" from "no such account" can enumerate accounts and can
        confirm a stolen password without ever holding the phone. The attempt
        is counted either way, so guessing one factor burns the budget for both.

        🔴 `throttle_key` SEPARATES "who is being looked up" FROM "whose budget
        this spends", and it defaults to the identity, which is the behaviour
        that shipped. It exists because the account budget is keyed on identity
        ALONE, so a stranger's failures lock the real owner out. MEASURED
        against this class, at MAX_FAILURES=5 and a 20-per-address budget:

            attacker, ONE address, two known identities: 12 requests spent
            both real users, each from their own address : LOCKED OUT
            the address budget was never exhausted      : 12 of 20

        The per-address fix does not reach that, because the attacker never
        spends the address budget. Passing a composite key scopes the failures
        to the source that caused them.

        THE TRADE-OFF IS REAL AND THE CALLER OWNS IT: a composite key gives a
        DISTRIBUTED attacker MAX_FAILURES PASSWORD attempts per address per
        account instead of MAX_FAILURES per account in total. It trades
        guessing resistance for availability. This module does not choose; it
        only makes the choice expressible.

        🔴 BUT IT NO LONGER LETS THAT CHOICE REACH THE SECOND FACTOR. Because
        one budget was spent by both factors, a composite key used to widen
        CODE guessing by the number of addresses an attacker could reach. A
        separate account-keyed budget, spent only once the password has
        verified, now bounds that independently of the key the caller passes.
        See the comment at the decision point below.
        """
        wall = time.time() if at is None else at
        key = identity if throttle_key is None else throttle_key
        # 🔴 ADMISSION FIRST, before any work. It records this attempt and
        # answers from a record that includes it, so concurrent requests cannot
        # all pass the check before any of them is counted.
        handle = self._throttle.admit(key, wall)
        acct = self._store.get(identity)
        # 🔴 HASH ON EVERY ADMITTED PATH, INCLUDING MALFORMED AND
        # UNKNOWN. Skipping it for a malformed password made a KNOWN account do
        # LESS work than an unknown one - measured, scrypt called 0 times
        # against 1, which is a loud account-existence signal whatever the
        # return value says. _hash_password digests b"" for anything unusable.
        digest = _hash_password(password, acct.salt if acct is not None
                                else _DUMMY_SALT)
        if acct is None or handle is None:
            return None
        first = (_encode_password(password) is not None
                 and hmac.compare_digest(digest, acct.pw))
        # Both are evaluated before either is acted on, so a wrong password
        # does not refuse any sooner than a wrong code.
        counter = self._match_counter(acct, code, at)

        # 🔴 A SECOND-FACTOR BUDGET THAT ADDRESS ROTATION CANNOT WIDEN.
        #
        # The budget above is spent by BOTH factors - this class says so
        # itself: "guessing one factor burns the budget for both". So when the
        # caller passes a composite throttle_key to stop a stranger locking an
        # owner out, it also hands an attacker who ALREADY HAS THE PASSWORD
        # MAX_FAILURES code guesses PER ADDRESS. MEASURED: a +/-1 window
        # accepts 3 codes of 1,000,000, so the account-wide bound is 5 per 900s
        # (about 480 a day, p ~ 0.14%); at 1,000 addresses it becomes 5,000 per
        # 900s, which is most of a day's certainty. That is not a cost worth
        # paying and it is not one the caller should have to know about.
        #
        # This budget is keyed on the ACCOUNT alone and is spent ONLY when the
        # PASSWORD VERIFIED. A stranger without the password can never reach
        # it, so it cannot recreate the lockout the composite key exists to
        # stop.
        #
        # 🔴 WHAT IT DOES NOT CLAIM, because review was right to press on both:
        #
        #   - SOMEONE HOLDING THE PASSWORD CAN STILL DENY THE OWNER THEIR
        #     SECOND FACTOR. MAX_FAILURES password-correct, code-wrong
        #     attempts close the account for FAIL_WINDOW, the owner's correct
        #     pair included. The lockout is not removed; it is moved from
        #     anyone who knows an email address to someone who already holds
        #     the password. That is the boundary, stated rather than implied.
        #   - IT IS NOT A PASSWORD ORACLE BY EXHAUSTION - observing the
        #     refusal costs MAX_FAILURES attempts that were ALREADY
        #     password-correct. It says NOTHING about TIMING: the branch below
        #     does an extra throttle round trip only after the password
        #     verifies, and that difference has not been measured.
        sf_key = _SECOND_FACTOR_NS + acct.identity
        if first and counter is None:
            # right password, wrong code: this is the guess that must be
            # bounded across every address at once.
            self._throttle.admit(sf_key, wall)
            return None
        if not (first and counter is not None):
            return None
        # A CORRECT pair must still be refused once that budget is gone -
        # otherwise the cap is advisory and the guesser simply keeps going
        # until one lands. Admit-then-release mirrors the primary budget: a
        # SUCCESS does not spend it.
        sf_handle = self._throttle.admit(sf_key, wall)
        if sf_handle is None:
            return None
        self._throttle.release(sf_key, sf_handle)
        # 🔴 CONSUME LAST, and mint only if this request won it. Two concurrent
        # requests with the same valid credentials both reach here; the store's
        # test-and-set decides which one gets the token.
        if not self._high.consume(acct.identity, counter):
            return None
        self._throttle.release(key, handle)
        now = int(wall)
        # `email` is here because the viewer's /api/session hands it to the UI;
        # the engine's gate ignores claims it does not know.
        return self._signer.sign({"sub": acct.sub, "aud": aud, "aal": "aal2",
                                  "amr": ["pwd", "otp"],
                                  "email": acct.identity,
                                  "pwv": pw_version(acct),
                                  "iat": now - 5, "exp": now + ttl})
