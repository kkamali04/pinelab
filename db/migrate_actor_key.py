"""Migrate the run uniqueness key to include a non-null actor.

Use --dry-run to inspect the selected database before --apply. The migration
verifies row counts and key collisions before committing the table rebuild.
"""
import argparse
import os
import sqlite3
import sys
import time

DEFAULT_ACTOR = "unknown"


def columns(con, table):
    return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]


def verify(con):
    """Everything that must be true BEFORE anything is rewritten."""
    out = {}
    out["rows"] = con.execute("SELECT count(*) FROM runs").fetchone()[0]
    out["null_actor"] = con.execute(
        "SELECT count(*) FROM runs WHERE actor IS NULL").fetchone()[0]
    # Would the wider key collide once NULLs are backfilled? If it would, the
    # rebuild would DROP rows, and that must stop the migration dead.
    out["collisions"] = con.execute(
        "SELECT count(*) FROM (SELECT phase, combo, COALESCE(actor, ?) a "
        "FROM runs GROUP BY phase, combo, a HAVING count(*) > 1)",
        (DEFAULT_ACTOR,)).fetchone()[0]
    # And the existing key, as a control: if THIS is not already unique then
    # the database does not match its own schema and nothing here is safe.
    out["existing_dupes"] = con.execute(
        "SELECT count(*) FROM (SELECT phase, combo FROM runs "
        "GROUP BY phase, combo HAVING count(*) > 1)").fetchone()[0]
    out["distinct_actors"] = con.execute(
        "SELECT count(DISTINCT COALESCE(actor, ?)) FROM runs",
        (DEFAULT_ACTOR,)).fetchone()[0]
    return out


def migrate(db, apply):
    con = sqlite3.connect(db, timeout=300)
    con.execute("PRAGMA foreign_keys=OFF")
    pre = verify(con)
    print("  rows                 : %d" % pre["rows"])
    print("  actor IS NULL        : %d  (backfilled to %r)"
          % (pre["null_actor"], DEFAULT_ACTOR))
    print("  distinct actors      : %d" % pre["distinct_actors"])
    print("  dupes on the CURRENT key (phase, combo): %d" % pre["existing_dupes"])
    print("  collisions on the NEW key (phase, combo, actor): %d"
          % pre["collisions"])

    if pre["collisions"]:
        sys.exit("  REFUSING: the new key collides, so the rebuild would DROP "
                 "rows. Resolve the duplicates first.")
    if pre["existing_dupes"]:
        sys.exit("  REFUSING: the CURRENT key already has duplicates, so this "
                 "database does not match its own schema.")
    if not apply:
        print("  dry run - nothing was written")
        return

    cols = columns(con, "runs")
    assert "actor" in cols, "no actor column"
    sql = con.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='runs'"
    ).fetchone()[0]
    # Rewrite the DDL rather than retyping 30 columns by hand: a hand-copied
    # schema is how a column quietly changes type or loses a default.
    new_sql = sql.replace("CREATE TABLE runs", "CREATE TABLE runs_new", 1)
    new_sql = new_sql.replace("UNIQUE(phase, combo)",
                              "UNIQUE(phase, combo, actor)", 1)
    assert "UNIQUE(phase, combo, actor)" in new_sql, "constraint not rewritten"

    collist = ", ".join(cols)
    sel = ", ".join(("COALESCE(actor, '%s')" % DEFAULT_ACTOR) if c == "actor"
                    else c for c in cols)
    t0 = time.time()
    con.execute("BEGIN IMMEDIATE")
    try:
        con.execute(new_sql)
        con.execute(f"INSERT INTO runs_new ({collist}) SELECT {sel} FROM runs")
        moved = con.execute("SELECT count(*) FROM runs_new").fetchone()[0]
        if moved != pre["rows"]:
            raise RuntimeError("copied %d of %d rows - REFUSING to swap"
                               % (moved, pre["rows"]))
        con.execute("DROP TABLE runs")
        con.execute("ALTER TABLE runs_new RENAME TO runs")
        con.execute("CREATE INDEX IF NOT EXISTS idx_runs_pf "
                    "ON runs(profit_factor DESC)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_runs_phase ON runs(phase)")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    post = verify(con)
    print("  rebuilt in %.1fs - rows %d -> %d, actor IS NULL %d -> %d"
          % (time.time() - t0, pre["rows"], post["rows"],
             pre["null_actor"], post["null_actor"]))
    got = con.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='runs'"
    ).fetchone()[0]
    print("  new key present      : %s"
          % ("UNIQUE(phase, combo, actor)" in got))
    con.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    if not os.path.exists(a.db):
        sys.exit("  no such database: %s" % a.db)
    migrate(a.db, a.apply)


if __name__ == "__main__":
    main()
