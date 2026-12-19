"""SQLite storage. The database holds drafts, progress and settings; GitLab stays the authority for everything published."""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

# Append only. Each entry runs once, in its own transaction.
MIGRATIONS = [
    ["CREATE TABLE setting(key TEXT PRIMARY KEY, value TEXT NOT NULL)",
     "CREATE TABLE repository(id INTEGER PRIMARY KEY, instance TEXT NOT NULL, project TEXT NOT NULL, UNIQUE(instance, project))",
     """CREATE TABLE revision(id INTEGER PRIMARY KEY, instance TEXT NOT NULL, project TEXT NOT NULL, iid INTEGER NOT NULL,
          base_sha TEXT NOT NULL, start_sha TEXT NOT NULL, head_sha TEXT NOT NULL, version INTEGER, observed_at TEXT NOT NULL,
          snapshot TEXT NOT NULL, UNIQUE(instance, project, iid, base_sha, start_sha, head_sha))""",
     "CREATE TABLE session(instance TEXT, project TEXT, iid INTEGER, revision_id INTEGER NOT NULL REFERENCES revision(id), PRIMARY KEY(instance, project, iid))",
     "CREATE TABLE viewed(revision_id INTEGER NOT NULL REFERENCES revision(id), path TEXT NOT NULL, PRIMARY KEY(revision_id, path))",
     """CREATE TABLE draft(id INTEGER PRIMARY KEY, revision_id INTEGER NOT NULL REFERENCES revision(id), path TEXT,
          start_side TEXT, start_line INTEGER, end_side TEXT, end_line INTEGER, position TEXT, excerpt TEXT,
          body TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
          CHECK((path IS NULL) = (position IS NULL)))"""],
    # AUTOINCREMENT: the number of a deleted draft is never given to another one, so a forgotten window cannot overwrite it.
    ["ALTER TABLE session ADD COLUMN opened_at TEXT NOT NULL DEFAULT ''",
     "ALTER TABLE draft RENAME TO draft_1",
     """CREATE TABLE draft(id INTEGER PRIMARY KEY AUTOINCREMENT, revision_id INTEGER NOT NULL REFERENCES revision(id), path TEXT,
          start_side TEXT, start_line INTEGER, end_side TEXT, end_line INTEGER, position TEXT, excerpt TEXT,
          body TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
          CHECK((path IS NULL) = (position IS NULL)))""",
     "INSERT INTO draft SELECT * FROM draft_1", "DROP TABLE draft_1"],
    # What was sent to GitLab and how it ended. Never the text.
    ["CREATE TABLE write_log(id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL, result TEXT NOT NULL)"],
    ["ALTER TABLE draft ADD COLUMN state TEXT NOT NULL DEFAULT 'local'"],  # local | sending | unknown
    # Models that can be asked, and a record of each request: which model, why, how it ended and how large. Never the text. Keys are not stored here.
    ["CREATE TABLE ai_model(name TEXT PRIMARY KEY, address TEXT NOT NULL, model TEXT NOT NULL, created_at TEXT NOT NULL)",
     "CREATE TABLE ai_log(id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, name TEXT NOT NULL, purpose TEXT NOT NULL, result TEXT NOT NULL, input_tokens INTEGER, output_tokens INTEGER, ms INTEGER)"],
    # The latest review a model gave of one version, and what the user did with each finding: open | drafted | dismissed.
    ["CREATE TABLE ai_review(id INTEGER PRIMARY KEY AUTOINCREMENT, revision_id INTEGER NOT NULL REFERENCES revision(id), name TEXT NOT NULL, at TEXT NOT NULL, summary TEXT NOT NULL, left_out TEXT NOT NULL)",
     """CREATE TABLE ai_finding(id INTEGER PRIMARY KEY AUTOINCREMENT, review_id INTEGER NOT NULL REFERENCES ai_review(id) ON DELETE CASCADE, path TEXT NOT NULL, line INTEGER, inline INTEGER NOT NULL,
        severity TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'open')"""],
]


class Database:
    def __init__(self, path: Path):
        self.path = path
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        with self.connect() as c:
            c.execute("PRAGMA journal_mode=WAL")
            version = c.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise SystemExit("This data was created by a newer version of Review Workbench.")
        for i in range(version, len(MIGRATIONS)):
            with self.write() as c:
                if c.execute("PRAGMA user_version").fetchone()[0] == i:
                    for statement in MIGRATIONS[i]:
                        try:
                            c.execute(statement)
                        except sqlite3.OperationalError as e:  # one release added draft.state inside step 3
                            if "duplicate column name" not in str(e):
                                raise
                    c.execute(f"PRAGMA user_version={i + 1}")

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA synchronous=FULL")
        try:
            yield c
        finally:
            c.close()

    @contextmanager
    def write(self):
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
            except BaseException:
                c.execute("ROLLBACK")
                raise
            c.execute("COMMIT")

    def all(self, sql, *args):
        with self.connect() as c:
            return [dict(r) for r in c.execute(sql, args)]

    def one(self, sql, *args):
        return next(iter(self.all(sql, *args)), None)
