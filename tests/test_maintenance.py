"""Backup and cleanup: drafts are never lost, and nothing is deleted while the app runs."""
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import PROJECT

from review_workbench import maintenance

ROOT = Path(__file__).resolve().parent.parent


def run(*args):
    return subprocess.run([sys.executable, "-m", "review_workbench", "--demo", *map(str, args)], cwd=ROOT, capture_output=True, text=True)


@pytest.fixture
def used(app, api, rev, tmp_path):
    api.post(f"/api/revisions/{rev}/drafts", json={"body": "keep me"})
    return app, tmp_path / "home"


def test_backup_is_a_complete_copy(used, tmp_path):
    app, home = used
    target = tmp_path / "copy.db"
    assert "no token" in run("--home", home, "--backup", target).stdout  # while the app is running
    copy = sqlite3.connect(target)
    assert copy.execute("SELECT body FROM draft").fetchall() == [("keep me",)] and copy.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert target.stat().st_mode & 0o77 == 0
    again = run("--home", home, "--backup", target)
    assert again.returncode and "already exists" in again.stderr
    assert "no Review Workbench data" in run("--home", tmp_path / "empty", "--backup", tmp_path / "x").stderr


def test_cleanup_keeps_what_is_used(used, capsys):
    app, home = used
    store, db = app.service.store, app.service.db
    orphan = store.root / "0123456789abcdef01234567.git"
    orphan.mkdir()
    (orphan / "pack").write_bytes(b"x" * 2_000_000)
    repo = store.path("demo", PROJECT)
    assert [(p.name, action) for p, _, _, action, _ in maintenance.plan(db, store)] == sorted([(orphan.name, "delete"), (repo.name, "keep")])
    maintenance.cleanup(db, store)  # a preview deletes nothing
    assert orphan.exists() and "Would free 2.0 MB" in capsys.readouterr().out
    maintenance.cleanup(db, store, apply=True)
    assert not orphan.exists() and repo.exists()
    with db.write() as c:
        c.execute("UPDATE session SET opened_at='2020-01-01T00:00:00+00:00'")
    assert [s[3:] for s in maintenance.plan(db, store, older_than=30)] == [("keep", "1 drafts were written on it")]
    with db.write() as c:
        c.execute("DELETE FROM draft")
    maintenance.cleanup(db, store, older_than=30, apply=True)
    assert not repo.exists() and db.one("SELECT COUNT(*) AS n FROM revision")["n"] == 1  # the record of the review stays


def test_cleanup_waits_for_the_app_to_stop(used):
    app, home = used
    assert "Would free" in run("--home", home, "--cleanup").stdout
    with maintenance.exclusive(home / "demo"):  # what the running app holds
        refused = run("--home", home, "--cleanup", "--yes")
    assert refused.returncode and "Stop it first" in refused.stderr and app.service.store.path("demo", PROJECT).exists()
