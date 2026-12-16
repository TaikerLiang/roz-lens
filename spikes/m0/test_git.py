import hashlib, os, subprocess, time
from pathlib import Path
import pytest
from gitsafe import *

DEV_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           **{f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@example.invalid"))}}


def dev(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], env=DEV_ENV, check=True, capture_output=True, text=True).stdout.strip()


def tree_state(repo):
    h = hashlib.sha256()
    for p in sorted(Path(repo).rglob("*")):
        st = p.lstat()
        h.update(f"{p}{st.st_mode}{st.st_size}{st.st_mtime_ns}".encode())
        if p.is_file() and not p.is_symlink(): h.update(p.read_bytes())
    return h.hexdigest()


@pytest.fixture
def env(tmp_path):
    up = tmp_path / "dev"; up.mkdir()
    dev(up, "init", "-q", "-b", "main")
    (up / "a.txt").write_text("".join(f"line {i}\n" for i in range(1, 41)))
    (up / "ren.txt").write_text("".join(f"keep {i}\n" for i in range(1, 31)))
    (up / "gone.txt").write_text("x\ny\n")
    (up / "ws.py").write_text("if a:\n  b()\n  c()\nd()\n")
    (up / "bin.dat").write_bytes(bytes(range(256)))
    dev(up, "add", "-A"); dev(up, "commit", "-qm", "base"); base = dev(up, "rev-parse", "HEAD")
    dev(up, "checkout", "-qb", "feature")
    L = (up / "a.txt").read_text().splitlines()
    L[9] = "line 10 changed"; L.insert(20, "inserted A"); L.insert(21, "inserted B"); del L[30]
    (up / "a.txt").write_text("\n".join(L) + "\n")
    dev(up, "mv", "ren.txt", "moved.txt")
    (up / "moved.txt").write_text((up / "moved.txt").read_text().replace("keep 15", "keep fifteen"))
    dev(up, "rm", "-q", "gone.txt")
    (up / "ws.py").write_text("if a:\n    b()\n    c2()\nd()\n")
    (up / "bin.dat").write_bytes(bytes(reversed(range(256))))
    (up / "new.txt").write_text("n1\nn2")
    dev(up, "add", "-A"); dev(up, "commit", "-qm", "change"); head = dev(up, "rev-parse", "HEAD")
    # GitLab-style hidden ref: how fork MRs reach the target repo
    dev(up, "update-ref", "refs/merge-requests/7/head", head)
    bare = tmp_path / "app.git"; bare.mkdir(); git(bare, "init", "-q", "--bare")
    git(bare, "fetch", "-q", "--no-tags", f"file://{up}", "+refs/heads/main:refs/rw/main",
        "+refs/merge-requests/7/head:refs/rw/mr/7/v1", allow_protocol="file")
    return up, bare, base, head


def both(bare, a, b, old, new):
    f = lambda s, p: read_blob(bare, s, p).decode().split("\n")
    return f(a, old), f(b, new)


def test_line_map_matches_both_blobs(env):
    _, bare, base, head = env
    for old, new in (("a.txt", "a.txt"), ("ren.txt", "moved.txt")):
        # restrict by both names so rename detection still pairs them
        patch = git(bare, "diff", "--no-ext-diff", "--no-textconv", "-M", base, head, "--", old, new).decode()
        o, n = both(bare, base, head, old, new)
        ls = lines(patch); assert {x.kind for x in ls} == {"add", "del", "ctx"}
        for x in ls:
            if x.old: assert o[x.old - 1] == x.text
            if x.new: assert n[x.new - 1] == x.text


def test_position_shape(env):
    _, bare, base, head = env
    refs = dict(base_sha=base, start_sha=base, head_sha=head)
    ls = lines(git(bare, "diff", base, head, "--", "a.txt").decode())
    for kind, keys in (("add", {"new_line"}), ("del", {"old_line"}), ("ctx", {"old_line", "new_line"})):
        p = position(refs, "a.txt", "a.txt", next(x for x in ls if x.kind == kind))
        assert {k for k in p if k.endswith("_line")} == keys


def test_statuses_rename_delete_add_binary(env):
    _, bare, base, head = env
    st = git(bare, "diff", "--name-status", "-M", base, head).decode()
    assert "D\tgone.txt" in st and "A\tnew.txt" in st and "\tren.txt\tmoved.txt" in st
    assert b"-\t-\tbin.dat" in git(bare, "diff", "--numstat", base, head)
    assert "No newline at end" in diff(bare, base, head)


def test_whitespace_diff_is_not_a_valid_anchor_source(env):
    _, bare, base, head = env
    canon = lines(git(bare, "diff", base, head, "--", "ws.py").decode())
    ws = lines(git(bare, "diff", "-w", base, head, "--", "ws.py").decode())
    c = next(x for x in canon if x.text.strip() == "b()" and x.new)
    w = next(x for x in ws if x.text.strip() == "b()" and x.new)
    # Same visible new line, different position kind => must map through canonical diff
    assert c.new == w.new and c.kind == "add" and w.kind == "ctx"


def test_force_push_keeps_old_revision(env):
    up, bare, base, head = env
    dev(up, "commit", "-q", "--amend", "-m", "rewritten"); new = dev(up, "rev-parse", "HEAD")
    dev(up, "update-ref", "refs/merge-requests/7/head", new)
    git(bare, "fetch", "-q", "--no-tags", f"file://{up}", "+refs/merge-requests/7/head:refs/rw/mr/7/v2", allow_protocol="file")
    git(bare, "gc", "-q", "--prune=now")
    assert pin(bare, "refs/rw/mr/7/v1") == head and pin(bare, "refs/rw/mr/7/v2") == new
    assert read_blob(bare, head, "new.txt") == b"n1\nn2"


def test_unpinned_old_revision_is_lost_after_gc(env):
    up, bare, base, head = env
    git(bare, "update-ref", "-d", "refs/rw/mr/7/v1"); git(bare, "gc", "-q", "--prune=now")
    with pytest.raises(RuntimeError): pin(bare, head)


def test_rebase_viewed_transfer_by_blob_identity(env):
    up, bare, base, head = env
    dev(up, "checkout", "-q", "main"); (up / "other.txt").write_text("o\n"); dev(up, "add", "-A"); dev(up, "commit", "-qm", "m2")
    nb = dev(up, "rev-parse", "HEAD")
    dev(up, "checkout", "-q", "feature"); dev(up, "rebase", "-q", "main")
    (up / "new.txt").write_text("n1\nCHANGED"); dev(up, "commit", "-qam", "fix"); nh = dev(up, "rev-parse", "HEAD")
    git(bare, "fetch", "-q", "--no-tags", f"file://{up}", "+refs/heads/main:refs/rw/main", f"+refs/heads/feature:refs/rw/mr/7/v2", allow_protocol="file")
    def ident(b, h):  # path -> (old blob, new blob, status)
        out = git(bare, "diff", "--raw", "--no-abbrev", "-M", b, h).decode().splitlines()
        return {l.split("\t")[-1]: tuple(l.split("\t")[0].split()[2:5]) for l in out}
    a, b = ident(base, head), ident(nb, nh)
    assert a["a.txt"] == b["a.txt"] and a["moved.txt"] == b["moved.txt"]   # progress may transfer
    assert a["new.txt"] != b["new.txt"]                                      # progress resets
    # naive head-to-head incremental diff is polluted by target-branch changes
    assert "other.txt" in git(bare, "diff", "--name-only", head, nh).decode()


def test_developer_repo_untouched(env, tmp_path):
    up, bare, base, head = env
    (up / "wip.txt").write_text("uncommitted"); before = tree_state(up)
    git(bare, "fetch", "-q", "--no-tags", f"file://{up}", "+refs/merge-requests/7/head:refs/rw/mr/7/x", allow_protocol="file")
    snapshot(bare, head, tmp_path / "snap"); diff(bare, base, head)
    assert tree_state(up) == before


def test_hostile_repo_checkout(env, tmp_path):
    up, bare, base, head = env
    mark = tmp_path / "PWNED"; secret = tmp_path / "secret.txt"; secret.write_text("SYNTHETIC-SECRET")
    (up / ".gitattributes").write_text("*.txt filter=evil diff=evil\n")
    os.symlink(secret, up / "link"); os.symlink("/etc", up / "dirlink")
    (up / ".gitmodules").write_text('[submodule "s"]\n path=s\n url=ext::sh -c "touch %s"\n' % mark)
    (up / ".githooks").mkdir(); h = up / ".githooks/post-checkout"; h.write_text(f"#!/bin/sh\ntouch {mark}\n"); h.chmod(0o755)
    dev(up, "add", "-A"); dev(up, "commit", "-qm", "evil"); evil = dev(up, "rev-parse", "HEAD")
    git(bare, "fetch", "-q", "--no-tags", f"file://{up}", "+refs/heads/feature:refs/rw/evil", allow_protocol="file")
    # even a planted hook + configured filter in the bare repo hooks dir must not fire
    hk = bare / "hooks"; hk.mkdir(exist_ok=True); (hk / "post-checkout").write_text(f"#!/bin/sh\ntouch {mark}\n"); (hk / "post-checkout").chmod(0o755)
    snap = snapshot(bare, evil, tmp_path / "evil")
    assert not mark.exists()
    assert not (snap / "link").is_symlink() and "SYNTHETIC-SECRET" not in (snap / "link").read_text()
    assert not (snap / "dirlink").is_symlink()
    with pytest.raises(PermissionError): read_blob(bare, evil, "link")
    for p in ("../secret.txt", "/etc/passwd", "dirlink/passwd"):
        with pytest.raises((FileNotFoundError, RuntimeError)): read_blob(bare, evil, p)
    with pytest.raises(RuntimeError): git(bare, "fetch", f"ext::sh -c 'touch {mark}'")
    with pytest.raises(RuntimeError): pin(bare, "--upload-pack=touch")
    assert not mark.exists()


def test_perf_large_repo(tmp_path, capsys):
    up = tmp_path / "big"; up.mkdir(); dev(up, "init", "-q", "-b", "main")
    for d in range(100):
        (up / f"d{d}").mkdir()
        for f in range(50): (up / f"d{d}/f{f}.java").write_text("".join(f"int v{d}_{f}_{i} = {i};\n" for i in range(200)))
    dev(up, "add", "-A"); dev(up, "commit", "-qm", "b"); base = dev(up, "rev-parse", "HEAD")
    for d in range(100): (up / f"d{d}/f0.java").write_text("changed\n" * 200)
    dev(up, "commit", "-qam", "c"); head = dev(up, "rev-parse", "HEAD")
    bare = tmp_path / "b.git"; bare.mkdir(); git(bare, "init", "-q", "--bare")
    res = {}
    def t(n, f):
        s = time.perf_counter(); r = f(); res[n] = round((time.perf_counter() - s) * 1000); return r
    t("fetch", lambda: git(bare, "fetch", "-q", f"file://{up}", "+refs/heads/main:refs/rw/m", allow_protocol="file"))
    t("diff_100_files", lambda: diff(bare, base, head))
    t("ls_tree", lambda: git(bare, "ls-tree", "-r", "-z", head))
    t("read_blob", lambda: read_blob(bare, head, "d5/f5.java"))
    t("snapshot_5000_files", lambda: snapshot(bare, head, tmp_path / "s"))
    t("git_grep_sha", lambda: git(bare, "grep", "-nE", "v42_7_19[0-9]", head))
    t("rg_snapshot", lambda: subprocess.run(["/opt/homebrew/bin/rg", "--no-config", "-n", "v42_7_19[0-9]", str(tmp_path / "s")], capture_output=True, check=True))
    with capsys.disabled(): print("\nPERF ms (5000 files, 1M lines):", res)


def test_control_unhardened_git_is_exploitable(env, tmp_path):
    """Negative control: same attacks DO work without our flags, so the test above is meaningful."""
    up, bare, base, head = env
    mark = tmp_path / "PWNED"; os.symlink("/etc/hosts", up / "link")
    dev(up, "add", "-A"); dev(up, "commit", "-qm", "l"); sha = dev(up, "rev-parse", "HEAD")
    git(bare, "fetch", "-q", f"file://{up}", "+refs/heads/feature:refs/rw/l", allow_protocol="file")
    hk = bare / "hooks"; hk.mkdir(exist_ok=True); (hk / "post-checkout").write_text(f"#!/bin/sh\ntouch {mark}\n"); (hk / "post-checkout").chmod(0o755)
    subprocess.run(["git", "-C", str(bare), "worktree", "add", "-q", "--detach", str(tmp_path / "u"), sha], env=DEV_ENV, check=True, capture_output=True)
    assert mark.exists() and (tmp_path / "u/link").is_symlink()
