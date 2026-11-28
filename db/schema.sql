-- EXECUTION GENERATIONS. runs.exec_generation and run_events.exec_generation
-- name the execution contract a row was produced under, because a metric is only
-- comparable within one. Everything up to and including
--   2026-09-18T04:42:36.317588+00:00
-- is generation 'pre-eod-fix': produced while the end-of-day rule fired twice per
-- EST session and "flat before the close" actually filled at the next day's open.
-- Those rows are not wrong as a record of what that engine did; they are OBSOLETE
-- as evidence about the strategy, and mixing them with post-fix rows in one
-- ranking is unrecoverable once done.
--
-- runs is a mutable projection and was labelled in place. run_events is
-- append-only by trigger and REFUSED the same UPDATE - correctly, so its legacy
-- rows carry NULL and their generation is DERIVED from the cutoff above. New
-- events stamp the column explicitly.

-- pine-lab.db schema. The DATABASE itself is gitignored (50 MB binary that
-- changes every run); its SHAPE is code and belongs in version control.
--
-- THIS FILE IS A VERBATIM DUMP OF THE LIVE DEFINITIONS, NOT A TIDIED COPY.
-- Executing it must reproduce sqlite_master byte for byte, so nothing here is
-- reformatted - including the 8-space indentation in run_events (created from a
-- triple-quoted Python string) and the run-on `ts ... script_sha256 TEXT` line
-- in `runs` (SQLite appends ALTER TABLE ADD COLUMN text inline). Pretty-printing
-- any of it breaks the only acceptance test this file has.
--
-- Repaired 2026-09-17. The previous version was a CONFIRMED BLOCKER: it was
-- missing runs.actor, the entire run_events table, its three indexes, and BOTH
-- of its append-only triggers, plus code_commits, code_changes and
-- runs_baseline_presplit. A restore from it left viewer/api/db.py unable to
-- write at all - every /backtest would have failed on "no such table:
-- run_events" - and silently dropped the append-only guarantee that the audit
-- trail depends on.
--
-- Regenerate (and this is also how to verify it):
--   py -c "import sqlite3;print(chr(10).join(r[0] for r in sqlite3.connect('db/pine-lab.db').execute(\"select sql from sqlite_master where sql is not null\")))"
-- Acceptance test: build an empty database from this file alone and diff its
-- full sqlite_master against the live one. The diff must be empty.
--
-- LINE ENDINGS ARE PART OF THE CONTENT, AND THEY ARE NOW PINNED IN
-- .gitattributes AT THE REPO ROOT:  db/schema.sql text eol=lf
--
-- SQLite stores each CREATE statement as literal text, so the line endings of
-- THIS FILE end up inside sqlite_master. core.autocrlf=true is set on this
-- machine and there was no .gitattributes, so a fresh Windows checkout got
-- CRLF. Measured, not predicted: with `git -c core.autocrlf=true
-- acceptance test below then reports 14 of 22 objects differing - all 14 by
-- line endings ONLY, 0 real differences. With .gitattributes in place the same
--
-- READ THIS FILE VERBATIM WHEN YOU RUN THE DIFF: open(..., newline="") in
-- Python, or `sqlite3 fresh.db < db/schema.sql`. Python's DEFAULT text mode
-- translates CRLF to \n on read, which makes the acceptance test pass on a CRLF
-- checkout and so HIDES the very drift it exists to catch.

CREATE TABLE code_changes (
  id         INTEGER PRIMARY KEY,
  sha        TEXT NOT NULL,
  path       TEXT NOT NULL,
  insertions INTEGER,
  deletions  INTEGER,
  UNIQUE(sha, path)
);

CREATE TABLE code_commits (
  sha        TEXT PRIMARY KEY,
  authored   TEXT NOT NULL,
  author     TEXT,
  subject    TEXT NOT NULL,
  body       TEXT,
  files      INTEGER,
  insertions INTEGER,
  deletions  INTEGER
);

CREATE TABLE decisions (
  id        INTEGER PRIMARY KEY,
  dated     TEXT NOT NULL,
  decision  TEXT NOT NULL UNIQUE,
  rationale TEXT,
  evidence  TEXT
);

CREATE TABLE grades (
  id INTEGER PRIMARY KEY, phase TEXT, combo TEXT, symbol TEXT DEFAULT 'DEMO',
  profit_factor REAL, max_dd_pct REAL, total_trades INTEGER,
  pf_score REAL, dd_score REAL, sample_score REAL, robust_score REAL,
  composite REAL, grade TEXT, neighbours INTEGER, neighbour_mean_pf REAL,
  note TEXT, UNIQUE(phase, combo)
);

CREATE TABLE lessons (
  id INTEGER PRIMARY KEY, dated TEXT NOT NULL, category TEXT,
  mistake TEXT NOT NULL UNIQUE, how_found TEXT, cost TEXT, fix TEXT, rule TEXT
);

CREATE TABLE reviews (
  id          INTEGER PRIMARY KEY,
  reviewer    TEXT NOT NULL,
  round       TEXT,
  target      TEXT,
  score       INTEGER,
  verdict     TEXT,
  file        TEXT,
  bytes       INTEGER,
  captured_at TEXT,
  UNIQUE(reviewer, round)
);

CREATE TABLE run_events (
          id            INTEGER PRIMARY KEY,
          ts            TEXT NOT NULL,
          actor         TEXT NOT NULL,
          source        TEXT NOT NULL,          -- 'sweep' | 'viewer' | 'migration'
          phase         TEXT NOT NULL,
          combo         TEXT NOT NULL,
          symbol        TEXT,
          strategy      TEXT,
          engine        TEXT,
          window        TEXT,
          profit_factor REAL,
          total_trades  INTEGER,
          net_pnl       REAL,
          max_dd_pct    REAL,
          win_rate_pct  REAL,
          winners       INTEGER,
          gross_profit  REAL,
          gross_loss    REAL,
          prev_pf       REAL,                   -- what this write displaced
          prev_actor    TEXT
        , prev_total_trades INTEGER, prev_row_json TEXT, buy_hold_return REAL, buy_hold_return_pct REAL, exec_generation TEXT);

CREATE TABLE runs (
  id            INTEGER PRIMARY KEY,
  phase         TEXT NOT NULL,
  combo         TEXT NOT NULL,
  exit_mode     TEXT,
  symbol        TEXT DEFAULT 'DEMO',
  timeframe     TEXT DEFAULT '5',
  net_pnl       REAL, net_pct REAL,
  max_dd        REAL, max_dd_pct REAL,
  profit_factor REAL,
  win_rate_pct  REAL, winners INTEGER, total_trades INTEGER,
  gross_profit  REAL, gross_loss REAL,
  ts            TEXT, "strategy" TEXT, "engine" TEXT, "window" TEXT, actor TEXT, buy_hold_return REAL, sharpe_ratio REAL, sortino_ratio REAL, max_runup REAL, max_runup_pct REAL, commission_paid REAL, script_sha256 TEXT, buy_hold_return_pct REAL, exec_generation TEXT, bars_sha256 TEXT,
  UNIQUE(phase, combo)
);

CREATE TABLE runs_baseline_presplit(
  id INT,
  phase TEXT,
  combo TEXT,
  exit_mode TEXT,
  symbol TEXT,
  timeframe TEXT,
  net_pnl REAL,
  net_pct REAL,
  max_dd REAL,
  max_dd_pct REAL,
  profit_factor REAL,
  win_rate_pct REAL,
  winners INT,
  total_trades INT,
  gross_profit REAL,
  gross_loss REAL,
  ts TEXT,
  strategy TEXT,
  engine TEXT,
  "window" TEXT
);

CREATE TABLE script_meta (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, label TEXT,
  what_changed TEXT, why TEXT,
  result_pf REAL, result_net REAL, result_dd_pct REAL, result_trades INTEGER,
  gross_profit REAL, gross_loss REAL, status TEXT, caveat TEXT
);

CREATE TABLE scripts (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL,
  path        TEXT NOT NULL,
  sha256      TEXT NOT NULL UNIQUE,
  bytes       INTEGER, lines INTEGER,
  first_seen  TEXT NOT NULL,
  mtime       TEXT,
  source      TEXT NOT NULL
);

CREATE TABLE symbol_configs (
  id            INTEGER PRIMARY KEY,
  symbol        TEXT NOT NULL UNIQUE,
  gate_pct      REAL,
  exit_mode     TEXT,
  direction     TEXT,
  open_bars     INTEGER,
  rsi_len       INTEGER,
  rsi_mid       REAL,
  profit_factor REAL,
  net_pnl       REAL,
  gross_profit  REAL,
  gross_loss    REAL,
  max_dd_pct    REAL,
  total_trades  INTEGER,
  gross_loss_ungated REAL,
  loss_cut_pct  REAL,
  status        TEXT,
  note          TEXT,
  updated       TEXT
);

CREATE INDEX idx_changes_path ON code_changes(path);

CREATE INDEX idx_commits_date ON code_commits(authored);

CREATE INDEX idx_runs_pf ON runs(profit_factor DESC);

CREATE INDEX idx_runs_phase ON runs(phase);

CREATE INDEX ix_baseline_combo on runs_baseline_presplit(phase, combo);

CREATE INDEX ix_revents_actor ON run_events(actor);

CREATE INDEX ix_revents_combo ON run_events(phase, combo);

CREATE INDEX ix_revents_ts ON run_events(ts);

CREATE TRIGGER run_events_no_delete
        BEFORE DELETE ON run_events
        BEGIN SELECT RAISE(ABORT, 'run_events is append-only'); END;

CREATE TRIGGER run_events_no_update
        BEFORE UPDATE ON run_events
        BEGIN SELECT RAISE(ABORT, 'run_events is append-only'); END;
