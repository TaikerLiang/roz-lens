"""Hardened Git access: hostile repositories, pinned revisions and search."""
import os
from pathlib import Path

import pytest
from conftest import make_repo

from review_workbench import git


@pytest.fixture
def upstream(tmp_path):
    repo, shas, run = make_repo(tmp_path, [{"a.txt": "one\n", "src/B.java": "class B { int x; }\n"}, {"a.txt": "two\n"}])
    run("update-ref", "refs/merge-requests/5/head", shas[1])
    return repo, shas, run, git.GitStore(tmp_path / "store", protocol="file")


def fetch(up, base, head):
    repo, _, _, store = up
    return store.fetch_mr("i", "g/p", f"file://{repo}", 5, base, head)


def test_old_revision_survives_force_push(upstream):
    repo, (base, head), run, store = upstream
    bare = fetch(upstream, base, head)
    (repo / "a.txt").write_text("rewritten\n")
    run("commit", "-qam", "x", "--amend")
    new = run("rev-parse", "HEAD")
    run("update-ref", "refs/merge-requests/5/head", new)
    fetch(upstream, base, new)
    git.run(bare, "gc", "-q", "--prune=now")
    assert git.blob(bare, head, "a.txt") == b"two\n" and git.blob(bare, new, "a.txt") == b"rewritten\n"


def test_moved_mr_is_not_mislabelled(upstream):
    _, (base, head), *_ = upstream
    with pytest.raises(git.GitError) as e:
        fetch(upstream, base, "0" * 40)
    assert e.value.code == "mr_moved"


def test_upstream_is_untouched(upstream):
    repo, shas, *_ = upstream
    state = lambda: sorted((str(p), p.lstat().st_mtime_ns, p.lstat().st_size) for p in Path(repo).rglob("*"))  # noqa: E731
    before = state()
    fetch(upstream, *shas)
    assert state() == before


def test_hostile_repository(tmp_path):
    mark, secret = tmp_path / "PWNED", tmp_path / "secret"
    secret.write_text("SYNTHETIC-SECRET")
    repo, (base,), run = make_repo(tmp_path, [{"a.txt": "x\n", ".gitattributes": "*.txt filter=evil diff=evil\n"}])
    os.symlink(secret, repo / "link")
    os.symlink("/etc", repo / "dir")
    run("config", "diff.evil.textconv", f"touch {mark};cat")
    run("config", "diff.external", f"touch {mark}")
    run("config", "core.fsmonitor", f"touch {mark}")
    (repo / "a.txt").write_text("y\n")
    run("add", "-A")
    run("-c", "core.fsmonitor=false", "commit", "-qm", "evil")
    head = run("rev-parse", "HEAD")
    mark.unlink(missing_ok=True)
    files = {f["path"]: f for f in git.files(repo, base, head)}
    assert files["link"]["special"] == files["dir"]["special"] == "symlink"
    from review_workbench.diffmap import FileDiff
    assert FileDiff(repo, base, head, files["a.txt"]).rows
    git.search(repo, head, "y")
    assert not mark.exists()
    assert git.blob(repo, head, "link") == str(secret).encode()  # the link's text, never its target
    for path in ("dir/passwd", "../secret", "/etc/passwd", "a.txt/", ":(glob)*", "nope", "dir\0x"[:3] + "/"):
        with pytest.raises(git.GitError):
            git.blob(repo, head, path)


def test_only_one_protocol_is_allowed(upstream, tmp_path):
    for url in (f"ext::sh -c 'touch {tmp_path}/PWNED'", "http://127.0.0.1:9/x", "--upload-pack=touch"):
        with pytest.raises(git.GitError):
            git.GitStore(tmp_path / "other").fetch_mr("i", "g/p", url, 5, "0" * 40, "1" * 40)
    with pytest.raises(git.GitError):  # local paths are only for the demo
        git.GitStore(tmp_path / "third").fetch_mr("i", "g/p", f"file://{upstream[0]}", 5, *upstream[1])
    assert not (tmp_path / "PWNED").exists()


def test_search(tmp_path):
    repo, (sha,), _ = make_repo(tmp_path, [{"A.java": "Foo(1);\nfoo(2);\n", "deep/b.py": "x = foo(3)  # a.b\naxb\n", "bin": b"\0foo", "many.txt": "hit\n" * 700, "tab:\tname.md": "foo: 12:34\n"}])
    find = lambda *a, **k: [(h["path"], h["line"]) for h in git.search(repo, sha, *a, **k)[0]]  # noqa: E731
    assert find("foo") == [("A.java", 1), ("A.java", 2), ("deep/b.py", 1), ("tab:\tname.md", 1)]
    assert find("foo", case=True) == [("A.java", 2), ("deep/b.py", 1), ("tab:\tname.md", 1)]
    assert find("a.b") == [("deep/b.py", 1)] and find("a.b", regex=True) == [("deep/b.py", 1), ("deep/b.py", 2)]
    assert find("foo", glob="*.py") == [("deep/b.py", 1)] == find("foo", glob="deep/**") and find("nothing") == []
    assert git.search(repo, sha, "foo", glob="*.md")[0][0]["text"] == "foo: 12:34"
    hits, truncated = git.search(repo, sha, "hit")
    assert len(hits) == 500 and truncated
    assert find("--open-files-in-pager=touch") == []
    for bad in ("(", "[a"):
        with pytest.raises(git.GitError) as e:
            find(bad, regex=True)
        assert e.value.code == "bad_pattern"


def test_errors_do_not_reveal_addresses():
    e = git._explain(b"git@secret.corp.example: Permission denied (publickey).")
    assert e.code == "ssh_denied" and "corp" not in e.message


def test_merged_mr_whose_ref_was_removed(upstream):
    repo, (base, head), run, store = upstream
    run("update-ref", "-d", "refs/merge-requests/5/head")
    run("config", "uploadpack.allowAnySHA1InWant", "true")
    assert git.blob(fetch(upstream, base, head), head, "a.txt") == b"two\n"
    with pytest.raises(git.GitError) as e:
        store.fetch_mr("i", "g/p", f"file://{repo}", 5, base, "1" * 40)
    assert e.value.code == "ref_missing"


def test_search_in_other_languages_and_odd_names(tmp_path):
    repo, (sha,), _ = make_repo(tmp_path, [{"a.md": "L'ÉTÉ\n退款會\n", "two\nlines.md": "needle\nneedle\n"}])
    find = lambda *a, **k: [(h["path"], h["line"]) for h in git.search(repo, sha, *a, **k)[0]]  # noqa: E731
    assert find("été") == [("a.md", 1)] and find("退.會", regex=True) == [("a.md", 2)]
    assert find("needle") == [("two\nlines.md", 1), ("two\nlines.md", 2)]


def test_names_that_are_not_utf8_stay_separate(tmp_path):
    repo, (base,), run = make_repo(tmp_path, [{"a": "x"}])
    import subprocess
    blob = run("rev-parse", "HEAD:a")
    entries = b"".join(b"100644 blob " + blob.encode() + b"\t" + n + b"\0" for n in (b"caf\xe8", b"caf\xe9"))
    tree = subprocess.run(["git", "-C", str(repo), "mktree", "-z"], input=entries, capture_output=True, check=True).stdout.decode().strip()
    head = run("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit-tree", tree, "-p", base, "-m", "x")
    assert {f["path"] for f in git.files(repo, base, head)} >= {"caf\\xe8", "caf\\xe9"}
