"""Backup and cleanup, run from the command line. Drafts, progress and settings live in the database and are never cleaned up;
downloaded repositories are a cache, although an old version of a merge request cannot always be downloaded again."""
import fcntl
import os
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path


def backup(db_path: Path, target: Path):
    """A consistent copy of the database, safe to take while the app is running. It contains no token."""
    if target.exists():
        raise SystemExit(f"{target} already exists. Choose another name.")
    os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    source, copy = sqlite3.connect(db_path), sqlite3.connect(target)
    try:
        source.backup(copy)
    finally:
        source.close()
        copy.close()


@contextmanager
def exclusive(home: Path):
    """Held by the running app, and needed for cleanup, so that nothing is deleted while it is in use."""
    with open(home / "running.lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("Review Workbench is running with this data. Stop it first.") from None
        yield


def size(path: Path):
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def plan(db, store, older_than=None):
    """What cleanup would do with each downloaded repository: (path, megabytes, project, action, reason)."""
    cutoff = older_than is not None and (datetime.now(UTC) - timedelta(days=older_than)).isoformat()
    known = {}
    for row in db.all("""SELECT r.instance, r.project, COALESCE(MAX(s.opened_at), '') AS opened,
                                (SELECT COUNT(*) FROM draft d JOIN revision v ON v.id=d.revision_id WHERE v.instance=r.instance AND v.project=r.project) AS drafts
                         FROM revision r LEFT JOIN session s ON s.instance=r.instance AND s.project=r.project GROUP BY r.instance, r.project"""):
        known[store.path(row["instance"], row["project"])] = row
    out = []
    for path in sorted(store.root.glob("*.git")) if store.root.exists() else []:
        row = known.get(path)
        if not row:
            action, why = "delete", "no merge request here uses it"
        elif not cutoff or row["opened"] >= cutoff:
            action, why = "keep", "in use"
        elif row["drafts"]:
            action, why = "keep", f"{row['drafts']} drafts were written on it"
        else:
            action, why = "delete", f"not opened for {older_than} days"
        out.append((path, size(path) / 1e6, row["project"] if row else "unknown", action, why))
    return out


def cleanup(db, store, older_than=None, apply=False):
    steps = plan(db, store, older_than)
    for path, megabytes, project, action, why in steps:
        print(f"  {action:6}  {megabytes:8.1f} MB  {project}  ({why})")
        if apply and action == "delete":
            shutil.rmtree(path)
            Path(str(path) + ".lock").unlink(missing_ok=True)
    copies = store.root.parent / "navigation"  # copies of commits made for code navigation; made again when needed
    if copies.exists():
        steps.append((copies, size(copies) / 1e6, "code navigation", "delete", "made again when needed"))
        print(f"  delete  {steps[-1][1]:8.1f} MB  code navigation  (made again when needed)")
        if apply:
            shutil.rmtree(copies)
    freed = sum(s[1] for s in steps if s[3] == "delete")
    print(f"\n  {'Freed' if apply else 'Would free'} {freed:.1f} MB. Drafts, viewed marks and settings are never removed."
          + ("" if apply or not freed else "\n  Older versions of a merge request cannot always be downloaded again. Add --yes to delete."))
