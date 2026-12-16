"""Spike T0.7: migrations, cross-process leases, crash recovery, backup, uncertain submit."""
import os, signal, sqlite3, subprocess, sys, textwrap, time
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
import sqlalchemy as sa

DDL = """
CREATE TABLE workspace(id INTEGER PRIMARY KEY, sha TEXT UNIQUE NOT NULL, state TEXT NOT NULL CHECK(state IN('creating','ready','cleaning','removed')));
CREATE TABLE lease(id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL REFERENCES workspace(id), owner TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE draft(id INTEGER PRIMARY KEY, body TEXT NOT NULL, position TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN('draft','submitting','submitted','failed','unknown','stale')), remote_id TEXT UNIQUE);
"""


def connect(p):
    c = sqlite3.connect(p, isolation_level=None, timeout=5)
    for s in ("journal_mode=WAL", "foreign_keys=ON", "busy_timeout=5000", "synchronous=FULL"): c.execute("PRAGMA " + s)
    return c


def lease(c, ws, owner, ttl=30):
    c.execute("BEGIN IMMEDIATE")
    try:
        ok = c.execute("SELECT 1 FROM workspace WHERE id=? AND state='ready'", (ws,)).fetchone()
        if ok: c.execute("INSERT INTO lease(workspace_id,owner,expires) VALUES(?,?,?)", (ws, owner, time.time() + ttl))
        c.execute("COMMIT"); return bool(ok)
    except BaseException: c.execute("ROLLBACK"); raise


def claim_cleanup(c, ws):
    c.execute("BEGIN IMMEDIATE")
    n = c.execute("UPDATE workspace SET state='cleaning' WHERE id=? AND state='ready' AND NOT EXISTS(SELECT 1 FROM lease WHERE workspace_id=? AND expires>?)", (ws, ws, time.time())).rowcount
    c.execute("COMMIT"); return n == 1


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "review.db"; c = connect(p); c.executescript(DDL); c.execute("INSERT INTO workspace VALUES(1,'abc','ready')")
    return p, c


def test_constraints(db):
    _, c = db
    assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    with pytest.raises(sqlite3.IntegrityError): c.execute("INSERT INTO lease VALUES(9,999,'x',0)")
    with pytest.raises(sqlite3.IntegrityError): c.execute("INSERT INTO draft VALUES(9,'b','p','bogus',NULL)")


def test_lease_blocks_cleanup_and_expires(db):
    _, c = db
    assert lease(c, 1, "a", ttl=0.2) and not claim_cleanup(c, 1)
    time.sleep(0.25); assert claim_cleanup(c, 1) and not lease(c, 1, "b")


def test_lease_vs_cleanup_race_across_processes(db):
    p, c = db
    code = textwrap.dedent("""
        import sys; sys.path.insert(0, %r)
        from test_store import *
        c = connect(sys.argv[1]); w = int(sys.argv[3])
        print(int(lease(c, w, 'p') if sys.argv[2] == 'l' else claim_cleanup(c, w)))""" % os.path.dirname(os.path.abspath(__file__)))
    wins = {"lease": 0, "clean": 0}
    for w in range(2, 14):
        c.execute("INSERT INTO workspace VALUES(?,?,'ready')", (w, f"s{w}"))
        ps = [subprocess.Popen([sys.executable, "-c", code, str(p), k, str(w)], stdout=subprocess.PIPE) for k in "lc"]
        l, cl = (int(x.communicate()[0]) for x in ps)
        assert l + cl == 1, (w, l, cl)          # never both, never neither
        wins["lease" if l else "clean"] += 1
    print(wins)


def test_sigkill_mid_transaction_recovers(db):
    p, c = db
    c.execute("INSERT INTO draft VALUES(1,'keep','pos','submitting',NULL)")
    code = "import sqlite3,sys,time;c=sqlite3.connect(sys.argv[1],isolation_level=None);c.execute('BEGIN IMMEDIATE');c.execute(\"UPDATE draft SET body='torn'\");print('x',flush=True);time.sleep(60)"
    pr = subprocess.Popen([sys.executable, "-c", code, str(p)], stdout=subprocess.PIPE); pr.stdout.readline(); pr.send_signal(signal.SIGKILL); pr.wait()
    c2 = connect(p)
    assert c2.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert c2.execute("SELECT body FROM draft").fetchone()[0] == "keep"
    # startup reconciliation: in-flight writes become unknown, never auto-retried
    c2.execute("UPDATE draft SET state='unknown' WHERE state='submitting'")
    assert c2.execute("SELECT state FROM draft").fetchone()[0] == "unknown"


def test_failed_migration_rolls_back(tmp_path):
    e = sa.create_engine(f"sqlite:///{tmp_path}/m.db")
    # pysqlite autocommits DDL by default; explicit BEGIN makes migrations atomic
    @sa.event.listens_for(e, "connect")
    def _c(d, _): d.isolation_level = None
    @sa.event.listens_for(e, "begin")
    def _b(conn): conn.exec_driver_sql("BEGIN")
    with e.begin() as conn: conn.exec_driver_sql("CREATE TABLE t(id INTEGER PRIMARY KEY)")
    with pytest.raises(sa.exc.OperationalError):
        with e.begin() as conn:
            op = Operations(MigrationContext.configure(conn)); op.add_column("t", sa.Column("a", sa.Text)); op.execute("INSERT INTO nope VALUES(1)")
    assert [c["name"] for c in sa.inspect(e).get_columns("t")] == ["id"]


def test_online_backup_restores_during_open_write(db, tmp_path):
    p, c = db
    c.execute("INSERT INTO draft VALUES(1,'d','p','draft',NULL)")
    w = connect(p); w.execute("BEGIN IMMEDIATE"); w.execute("UPDATE draft SET body='uncommitted'")
    b = sqlite3.connect(tmp_path / "bk.db"); c.backup(b); w.execute("ROLLBACK")
    assert b.execute("SELECT body FROM draft").fetchone()[0] == "d" and b.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


class FakeRemote:
    """Mock only. Says nothing about a real GitLab."""
    def __init__(s): s.notes = []
    def post(s, body, pos, mode="ok"):
        if mode == "reject": raise ValueError("400")
        if mode != "lost": s.notes.append((str(len(s.notes) + 1), body, pos))
        if mode in ("timeout", "lost"): raise TimeoutError
        return s.notes[-1][0]


def submit(c, r, i, mode="ok"):
    c.execute("UPDATE draft SET state='submitting' WHERE id=? AND state='draft'", (i,))
    body, pos = c.execute("SELECT body,position FROM draft WHERE id=?", (i,)).fetchone()
    try: c.execute("UPDATE draft SET state='submitted',remote_id=? WHERE id=?", (r.post(body, pos, mode), i))
    except ValueError: c.execute("UPDATE draft SET state='failed' WHERE id=?", (i,))
    except TimeoutError: c.execute("UPDATE draft SET state='unknown' WHERE id=?", (i,))


def reconcile(c, r, i):
    body, pos = c.execute("SELECT body,position FROM draft WHERE id=? AND state='unknown'", (i,)).fetchone()
    used = {x[0] for x in c.execute("SELECT remote_id FROM draft WHERE remote_id IS NOT NULL")}
    hits = [n for n in r.notes if n[1:] == (body, pos) and n[0] not in used]
    if len(hits) == 1: c.execute("UPDATE draft SET state='submitted',remote_id=? WHERE id=?", (hits[0][0], i))


def test_partial_and_uncertain_batch(db):
    _, c = db; r = FakeRemote()
    for i, m in enumerate(("ok", "reject", "timeout", "lost"), 1):
        c.execute("INSERT INTO draft VALUES(?,?,?, 'draft',NULL)", (i, f"b{i}", "p")); submit(c, r, i, m)
    st = lambda: [x[0] for x in c.execute("SELECT state FROM draft ORDER BY id")]
    assert st() == ["submitted", "failed", "unknown", "unknown"]
    reconcile(c, r, 3); reconcile(c, r, 4)
    assert st() == ["submitted", "failed", "submitted", "unknown"]   # 4 needs the human
    assert len(r.notes) == 2                                          # no duplicate post


def test_perf(db, capsys):
    _, c = db
    s = time.perf_counter()
    for i in range(500): c.execute("INSERT INTO draft(body,position,state) VALUES('b','p','draft')")
    d = (time.perf_counter() - s) / 500 * 1000
    with capsys.disabled(): print(f"\nPERF sqlite durable commit mean: {d:.2f} ms")
