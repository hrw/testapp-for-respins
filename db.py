"""SQLite schema + connection helpers for the Fedora QA tracker."""
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("QAT_DB", os.path.join(BASE_DIR, "qatracker.db"))

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS releases (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    kernel      TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- tested images / spins: Budgie, CINN, cosmic, i3, KDE, ...
CREATE TABLE IF NOT EXISTS targets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    sort_order  INTEGER NOT NULL DEFAULT 0
);

-- test sections: Live USB/DVD, Live VM, Install to VM, ...
CREATE TABLE IF NOT EXISTS test_groups (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    sort_order  INTEGER NOT NULL DEFAULT 0
);

-- single test cases: Grub Checksum, Boot Success, Login, ...
CREATE TABLE IF NOT EXISTS tests (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id    INTEGER NOT NULL REFERENCES test_groups(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    sort_order  INTEGER NOT NULL DEFAULT 0,
    UNIQUE (group_id, name)
);

CREATE TABLE IF NOT EXISTS testers (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

-- which spins (columns) and which tests (rows) a given build uses:
-- these change over time (cosmic/MiracleWM/SWAY are recent additions)
CREATE TABLE IF NOT EXISTS release_targets (
    release_id  INTEGER NOT NULL REFERENCES releases(id) ON DELETE CASCADE,
    target_id   INTEGER NOT NULL REFERENCES targets(id)  ON DELETE CASCADE,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (release_id, target_id)
);

CREATE TABLE IF NOT EXISTS release_tests (
    release_id INTEGER NOT NULL REFERENCES releases(id) ON DELETE CASCADE,
    test_id    INTEGER NOT NULL REFERENCES tests(id)    ON DELETE CASCADE,
    PRIMARY KEY (release_id, test_id)
);

-- one sign-off: (release, test, target, tester)
CREATE TABLE IF NOT EXISTS results (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    release_id  INTEGER NOT NULL REFERENCES releases(id) ON DELETE CASCADE,
    test_id     INTEGER NOT NULL REFERENCES tests(id)    ON DELETE CASCADE,
    target_id   INTEGER NOT NULL REFERENCES targets(id)  ON DELETE CASCADE,
    tester_id   INTEGER NOT NULL REFERENCES testers(id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (release_id, test_id, target_id, tester_id)
);

-- optional free-form note attached to a single grid cell
CREATE TABLE IF NOT EXISTS cell_notes (
    release_id  INTEGER NOT NULL REFERENCES releases(id) ON DELETE CASCADE,
    test_id     INTEGER NOT NULL REFERENCES tests(id)    ON DELETE CASCADE,
    target_id   INTEGER NOT NULL REFERENCES targets(id)  ON DELETE CASCADE,
    note        TEXT NOT NULL DEFAULT '',
    updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (release_id, test_id, target_id)
);

-- general per-target notes ("Nik: Can't sign off on updates, 241MB")
CREATE TABLE IF NOT EXISTS target_notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    release_id  INTEGER NOT NULL REFERENCES releases(id) ON DELETE CASCADE,
    target_id   INTEGER NOT NULL REFERENCES targets(id)  ON DELETE CASCADE,
    author      TEXT NOT NULL DEFAULT '',
    text        TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def connect(path: str | None = None) -> sqlite3.Connection:
    db = sqlite3.connect(path or DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db(path: str | None = None) -> None:
    db = connect(path)
    db.executescript(SCHEMA)
    db.commit()
    db.close()
