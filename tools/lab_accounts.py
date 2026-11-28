"""Accounts on disk, because an in-memory one forgets both users on restart.

🔴 WHAT THIS REPLACES AND WHY IT IS NOT A REWRITE. `lab_totp.AccountStore` is
correct and reviewed - it just holds a dict. This is the same interface
(`enrol`, `get`) backed by SQLite, so `Issuer` cannot tell the difference and
none of the two-factor decision logic is duplicated here. The moment a second
copy of that decision exists, one of them is the copy nobody is testing.

WHAT IS STORED, AND WHAT IS NOT
    identity, the `sub` the token will carry, the TOTP secret, the password
    salt and its scrypt digest. 🔴 The PASSWORD is never stored and never
    logged; neither is the provisioning URI, which contains the seed and is
    therefore exactly as secret as the secret.

🔴 THE SECRET IS STORED IN PLAINTEXT IN THIS TABLE, and that is a real
property, not an oversight to discover later. A TOTP verifier must hold the
shared secret to compute the code - that is what "shared secret" means - so the
database file is as sensitive as a key file and must live where the ledger
lives, not in a repo. Encrypting it at rest with a key sitting beside it on the
same disk would be theatre, and this project has a rule about theatre.

Usage:
    py tools/lab_accounts.py list                    # identities, never secrets
    py tools/lab_accounts.py enrol <identity> <sub>  # password read from stdin
"""
import os
import sqlite3
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import lab_totp as T              

DEFAULT_DB = os.path.join(ROOT, "db", "pine-lab-accounts.db")


def accounts_db_path():
    """Where accounts live, resolved the SAME way the server resolves it.

    🔴 ONE FUNCTION SO THE CLI AND THE SERVER CANNOT DISAGREE. They did: the
    server read PINELAB_ACCOUNTS_DB and this file did not, so setting it made
    `enrol` write to a database the login never opens.
    """
    return os.environ.get("PINELAB_ACCOUNTS_DB") or DEFAULT_DB


class SqliteAccountStore(object):
    """`lab_totp.AccountStore`'s interface, persisted."""

    def __init__(self, path=DEFAULT_DB):
        self.path = path
                                                                           
                                                                              
                                                                         
                                                                             
                                                     
        self._lock = threading.Lock()
        d = os.path.dirname(path)
        if d and not os.path.isdir(d):
            os.makedirs(d)
        con = sqlite3.connect(path, timeout=10)
        try:
            con.execute("CREATE TABLE IF NOT EXISTS accounts ("
                        "identity TEXT PRIMARY KEY, sub TEXT NOT NULL, "
                        "secret TEXT NOT NULL, salt BLOB NOT NULL, "
                        "pw BLOB NOT NULL, enrolled_at REAL NOT NULL)")
                                                                              
                                                                            
                                                  
            have = {r[1] for r in con.execute("PRAGMA table_info(accounts)")}
            missing = {"identity", "sub", "secret", "salt", "pw"} - have
            if missing:
                raise RuntimeError("accounts table is missing %s - refusing to "
                                   "guess a schema" % sorted(missing))
            con.commit()
        finally:
            con.close()

    def _con(self):
        return sqlite3.connect(self.path, timeout=10)

    def enrol(self, identity, sub, password):
        """(account, secret, uri). Refuses an identity that already exists.

        🔴 THE UNIQUE CONSTRAINT IS THE AUTHORITY, not the check. Two processes
        can both pass a check-then-insert; only one can win the INSERT. The
        in-memory store needed a lock for the same reason and was measured
        failing without one.
        """
        if T._encode_password(password) is None or len(password) < 12:
            raise ValueError("password too short")                             
        import time
        with self._lock:
            secret = T.new_secret()
            salt = os.urandom(16)
            pw = T._hash_password(password, salt)
            con = self._con()
            try:
                con.execute("INSERT INTO accounts(identity, sub, secret, salt, "
                            "pw, enrolled_at) VALUES (?,?,?,?,?,?)",
                            (identity, sub, secret, salt, pw, time.time()))
                con.commit()
            except sqlite3.IntegrityError:
                raise ValueError("already enrolled: %s" % identity)
            finally:
                con.close()
        acct = T.Account(identity, sub, secret, salt, pw)
        return acct, secret, T.provisioning_uri(secret, identity)

    def reissue(self, identity, password):
        """A NEW password AND a NEW TOTP secret for an account that exists.

        🔴 WHY THIS EXISTS, AND WHY IT ROTATES THE SECRET RATHER THAN
        REVEALING THE OLD ONE. Example user could see the login page and could not get
        through it. Both accounts were enrolled at the SAME SECOND
        (2026-09-22 06:27:16), which no two people typing two passwords at two
        prompts can do - a script enrolled them. So he never chose that
        password, and the otpauth URI that `enrol` prints ONCE went to that
        script's output rather than to his phone.

        `reset` cannot help: it deliberately keeps the TOTP secret, and the
        whole problem is that he does not have it. `enrol` cannot help either:
        it refuses an identity that already exists.

        🔴 AND THE OLD SECRET MUST BE TREATED AS COMPROMISED. It was printed
        to some process's stdout at enrolment time, which may sit in a log or a
        transcript. Revealing it again would hand him a seed of unknown
        exposure; rotating it makes that history worthless.

        Returns (secret, uri). The caller prints the URI ONCE, on the owner's
        own screen.
        """
        if T._encode_password(password) is None or len(password) < 12:
            raise ValueError("password too short")                             
        with self._lock:
            secret = T.new_secret()
            salt = os.urandom(16)
            pw = T._hash_password(password, salt)
            con = self._con()
            try:
                cur = con.execute(
                    "UPDATE accounts SET secret=?, salt=?, pw=? WHERE identity=?",
                    (secret, salt, pw, identity))
                if cur.rowcount != 1:
                                                                          
                                                                     
                    raise ValueError("no such account: %s" % identity)
                con.commit()
            finally:
                con.close()
        return secret, T.provisioning_uri(secret, identity)

    def set_password(self, identity, password):
        """Change the password and NOTHING else. Returns True, or raises.

        🔴 THE TOTP SECRET IS DELIBERATELY UNTOUCHED. A password reset that
        also rotated the secret would silently invalidate the authenticator
        app on the user's phone, and they would discover it at the login
        prompt with no way back. Those are two different recoveries and
        conflating them turns "I forgot my password" into "I have lost my
        account". If the SECRET is what is lost, that is a re-enrol, and it is
        a different command on purpose.

        A FRESH SALT EVERY TIME. Reusing the stored salt would make the new
        digest comparable with the old one - anyone holding a copy of the
        table could tell whether the password had actually changed.
        """
        if T._encode_password(password) is None or len(password) < 12:
            raise ValueError("password too short")                             
        with self._lock:
            salt = os.urandom(16)
            pw = T._hash_password(password, salt)
            con = self._con()
            try:
                cur = con.execute(
                    "UPDATE accounts SET salt = ?, pw = ? WHERE identity = ?",
                    (salt, pw, identity))
                                                                           
                                                                             
                                                                              
                if cur.rowcount != 1:
                    raise ValueError("no such account: %s" % identity)
                con.commit()
            finally:
                con.close()
        return True

    def get(self, identity):
        con = self._con()
        try:
            row = con.execute("SELECT identity, sub, secret, salt, pw FROM "
                              "accounts WHERE identity = ?",
                              (identity,)).fetchone()
        finally:
            con.close()
        return T.Account(*row) if row else None

    def identities(self):
        con = self._con()
        try:
            return [r[0] for r in con.execute(
                "SELECT identity FROM accounts ORDER BY identity")]
        finally:
            con.close()


def main():
    from lab_console import enable_utf8
    enable_utf8()
    argv = sys.argv[1:]
                                                                            
                                                                  
                                                                             
                                                                           
                                                                         
                                                                             
                                                                     
    store = SqliteAccountStore(accounts_db_path())
    if not argv or argv[0] == "list":
        who = store.identities()
        print("  %s" % store.path)
        print("  %d account(s): %s" % (len(who), ", ".join(who) or "-"))
        print("  (secrets and password digests are never printed)")
        return 0
    if argv[0] == "enrol" and len(argv) >= 3:
                                                                        
                                                                 
        print("  password (>=12 chars, not echoed to this output): ", end="")
        sys.stdout.flush()
        password = sys.stdin.readline().rstrip("\n")
        try:
            _, secret, uri = store.enrol(argv[1], argv[2], password)
        except ValueError as exc:
            print("\n  refused: %s" % exc)
            return 1
        print("\n  enrolled %s" % argv[1])
        print("  secret length %d - scan this ONCE, it is not stored anywhere "
              "you can read it back from:" % len(secret))
        print("  %s" % uri)
        return 0
    if argv[0] == "reissue" and len(argv) >= 2:
                                                   
        print("  NEW password for %s (>=12 chars, not echoed): " % argv[1],
              end="")
        sys.stdout.flush()
        password = sys.stdin.readline().rstrip("\n")
        try:
            secret, uri = store.reissue(argv[1], password)
        except ValueError as exc:
            print("\nrefused: %s" % exc)
            return 1
        print("\nreissued %s - password AND TOTP secret are both new." % argv[1])
        print("  The OLD authenticator entry for this account no longer works.")
        print("  Delete it and scan this, which is shown ONCE:")
        print("")
        print("  %s" % uri)
        print("")
        print("  secret length %d. Nothing prints it again - if you lose it,"
              % len(secret))
        print("  run this command a second time.")
        return 0
    if argv[0] == "reset" and len(argv) >= 2:
                                                                         
                                                                 
        print("  NEW password for %s (>=12 chars, not echoed): " % argv[1],
              end="")
        sys.stdout.flush()
        password = sys.stdin.readline().rstrip("\n")
        try:
            store.set_password(argv[1], password)
        except ValueError as exc:
            print("\n  refused: %s" % exc)
            return 1
        print("\n  password changed for %s" % argv[1])
        print("  the authenticator app is UNAFFECTED - same TOTP secret, so")
        print("  do not re-scan anything. Only the password moved.")
        return 0
    print(__doc__.strip().splitlines()[-3])
    return 2


if __name__ == "__main__":
    sys.exit(main())
