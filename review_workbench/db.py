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
    # Reviews become runs that are kept (AI-1): bound to the commits reviewed, with the model, profile and instruction version used, split into requests (tasks).
    # The database itself allows one running review per version. The one review a version could have so far becomes a finished run.
    ["""CREATE TABLE ai_run(id INTEGER PRIMARY KEY AUTOINCREMENT, revision_id INTEGER NOT NULL REFERENCES revision(id), base_sha TEXT NOT NULL, head_sha TEXT NOT NULL,
        name TEXT NOT NULL, address TEXT NOT NULL, model TEXT NOT NULL, profile TEXT NOT NULL, prompt_version TEXT NOT NULL, prompt_sha TEXT NOT NULL,
        status TEXT NOT NULL, cancel INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
        summary TEXT NOT NULL DEFAULT '', coverage TEXT NOT NULL DEFAULT '[]', budget TEXT NOT NULL DEFAULT '{}', error TEXT)""",
     "CREATE UNIQUE INDEX ai_run_one_active ON ai_run(revision_id) WHERE status IN ('QUEUED', 'PLANNING', 'COLLECTING_CONTEXT', 'REVIEWING', 'VERIFYING')",
     """CREATE TABLE ai_task(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL REFERENCES ai_run(id) ON DELETE CASCADE, seq INTEGER NOT NULL, kind TEXT NOT NULL,
        files TEXT NOT NULL, manifest TEXT NOT NULL, chars INTEGER NOT NULL, estimated_tokens INTEGER NOT NULL, status TEXT NOT NULL, received INTEGER NOT NULL DEFAULT 0,
        model_reported TEXT, input_tokens INTEGER, output_tokens INTEGER, finish TEXT, dropped INTEGER, ms INTEGER, error TEXT, started_at TEXT, finished_at TEXT, UNIQUE(run_id, seq))""",
     """INSERT INTO ai_run(id, revision_id, base_sha, head_sha, name, address, model, profile, prompt_version, prompt_sha, status, created_at, started_at, finished_at, summary, coverage)
        SELECT a.id, a.revision_id, r.base_sha, r.head_sha, a.name, COALESCE(m.address, ''), COALESCE(m.model, ''), 'quick', 'diff-1',
               '39b72676ea1a983915131c631481fef34130fb31237ce4181d75c8c505831ca7', 'COMPLETED', a.at, a.at, a.at, a.summary,
               (SELECT json_group_array(json_object('path', value, 'state', 'skipped', 'reason', 'Too large, or not text.', 'parts', json('[]'))) FROM json_each(a.left_out))
        FROM ai_review a JOIN revision r ON r.id=a.revision_id LEFT JOIN ai_model m ON m.name=a.name""",
     """CREATE TABLE ai_finding_new(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL REFERENCES ai_run(id) ON DELETE CASCADE, task_id INTEGER REFERENCES ai_task(id) ON DELETE SET NULL,
        path TEXT NOT NULL, line INTEGER, inline INTEGER NOT NULL, shown INTEGER, category TEXT, severity TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'open', draft_id INTEGER)""",
     "INSERT INTO ai_finding_new(id, run_id, path, line, inline, severity, title, body, state) SELECT id, review_id, path, line, inline, severity, title, body, state FROM ai_finding",
     "DROP TABLE ai_finding", "DROP TABLE ai_review", "ALTER TABLE ai_finding_new RENAME TO ai_finding"],
    ["ALTER TABLE ai_model ADD COLUMN allow_http INTEGER NOT NULL DEFAULT 0"],  # no longer used: http needs no permission (AD-24)
    # Per model, the minutes one request may take and whether to ask it not to think first; per request, how many characters of thinking arrived (AD-26).
    ["ALTER TABLE ai_model ADD COLUMN time_limit INTEGER NOT NULL DEFAULT 10",
     "ALTER TABLE ai_model ADD COLUMN thinking_off INTEGER NOT NULL DEFAULT 0",
     "ALTER TABLE ai_task ADD COLUMN thinking INTEGER NOT NULL DEFAULT 0"],
    # Conversations with a model about one merge request (issue #32, AD-28): each question with exactly what was attached to it and the version it
    # was asked on, and each answer with how it ended. The database allows one answer being written per conversation. Never sent to GitLab.
    ["CREATE TABLE chat(id INTEGER PRIMARY KEY AUTOINCREMENT, instance TEXT NOT NULL, project TEXT NOT NULL, iid INTEGER NOT NULL, title TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
     "CREATE INDEX chat_of_mr ON chat(instance, project, iid)",
     """CREATE TABLE chat_message(id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL REFERENCES chat(id) ON DELETE CASCADE, revision_id INTEGER NOT NULL REFERENCES revision(id),
        role TEXT NOT NULL, text TEXT NOT NULL, attachments TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL, name TEXT, model TEXT, time_limit REAL, thinking_off INTEGER,
        received INTEGER NOT NULL DEFAULT 0, thinking INTEGER NOT NULL DEFAULT 0, model_reported TEXT, input_tokens INTEGER, output_tokens INTEGER, finish TEXT, ms INTEGER, error TEXT,
        created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT)""",
     "CREATE UNIQUE INDEX chat_one_answer ON chat_message(chat_id) WHERE status='ANSWERING'"],
    # What the model read by itself while answering (issue #36, AD-29): one line per tool call, as shown, never what the tool returned; and a note
    # when the model service refused tool calling and the question was answered without tools.
    ["ALTER TABLE chat_message ADD COLUMN steps TEXT NOT NULL DEFAULT '[]'", "ALTER TABLE chat_message ADD COLUMN note TEXT"],
    # Per model, how many reviews using it run at the same time; the others wait in the order asked (issue #38, AD-30).
    ["ALTER TABLE ai_model ADD COLUMN reviews_at_once INTEGER NOT NULL DEFAULT 2"],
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
