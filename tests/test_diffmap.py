"""AD-1 and AD-3: Git decides positions, and anything unverifiable is refused with a reason."""
import re

import pytest
from conftest import make_repo

from review_workbench import git
from review_workbench.demo import repetitive
from review_workbench.diffmap import FileDiff, Unverified

J = "".join(f"line {i}\n" for i in range(1, 61))
CASES = {f"repetitive{s}": ("A.java", "A.java", *repetitive(s, 400)) for s in range(8)} | {
    "multiline": ("M.java", "M.java", J, J.replace("line 10\nline 11\nline 12\n", "x\ny\nz\nw\nv\n").replace("line 50\n", "line 50\n/* a\n b */\n")),
    "renamed": ("old/Name.java", "new/Other.java", J, J.replace("line 20\n", "changed\n").replace("line 40\n", "")),
    "first_and_last": ("F.java", "F.java", J, "top\n" + J.replace("line 60\n", "")),
    "no_final_newline": ("N.java", "N.java", "a\nb\nc", "a\nB\nc\nd"),
    "added": (None, "Add.java", "", "a\nb\n"), "deleted": ("Del.java", None, "a\nb\n", ""),
    "crlf": ("C.java", "C.java", "a\r\nb\r\nc\r\n", "a\r\nB\r\nc\r\n"), "eol_only": ("E.java", "E.java", "a\r\nb\r\nc\n", "a\r\nb\nc\n"),
    "unicode": ("測試 檔.java", "測試 檔.java", "// 中文\u2028x\nb\n", "// 中文\u2028x\nB 👩‍💻\n"),
    "looks_like_a_header": ("h.sql", "h.sql", "-- a\n++ b\n@@ -1 +1 @@\n", "-- a\n++ c\n@@ -1 +1 @@\n"),
}


def load(tmp, old_path, new_path, old, new, **options):
    first = {"keep": "k", **({old_path: old} if old_path else {})}
    second = {**({old_path: None} if old_path and old_path != new_path else {}), **({new_path: new} if new_path else {})}
    repo, (base, head), _ = make_repo(tmp, [first, second])
    file, = git.files(repo, base, head)
    return repo, base, head, FileDiff(repo, base, head, file, **options)


def gitlab_entry(repo, base, head, d):
    raw = git.run(repo, "diff", "-M", base, head, "--", d.old_path, d.new_path).decode()
    at = raw.find("\n@@ ")
    return dict(old_path=d.old_path, new_path=d.new_path, diff=raw[at + 1:] if at >= 0 else "")


def lines(t):
    return t.split("\n")[: -1 if t.endswith("\n") else None] if t else []


@pytest.mark.parametrize("name", CASES)
def test_positions_match_both_files(tmp_path, name):
    old_path, new_path, old, new = CASES[name]
    repo, base, head, d = load(tmp_path, *CASES[name])
    assert [r.text for r in d.rows if r.old] == lines(old) and [r.text for r in d.rows if r.new] == lines(new)
    d.verify(gitlab_entry(repo, base, head, d))
    assert d.reason is None
    refs = dict(base_sha=base, start_sha=base, head_sha=head)
    for r in d.rows:
        at = ("new", r.new) if r.new else ("old", r.old)
        if at[1] in d.anchors[at[0]]:
            p = d.position(refs, at, at)
            assert (p.get("old_line"), p.get("new_line")) == (r.old, r.new) and "line_range" not in p
            assert (p["old_path"], p["new_path"]) == (old_path or new_path, new_path or old_path)
            assert d.rows[d.locate(p)] == r
    assert all(("new", r.new)[1] in d.anchors["new"] for r in d.rows if r.kind == "add") and all(r.old in d.anchors["old"] for r in d.rows if r.kind == "del")


def test_ranges(tmp_path):
    repo, base, head, d = load(tmp_path, *CASES["multiline"])
    d.verify(gitlab_entry(repo, base, head, d))
    p = d.position({}, ("old", 10), ("new", 14))["line_range"]
    assert (p["start"]["type"], p["start"]["old_line"], p["end"]["type"], p["end"]["new_line"]) == ("old", 10, "new", 14)
    assert re.fullmatch(r"[0-9a-f]{40}_13_14", p["end"]["line_code"])
    with pytest.raises(Unverified, match="reversed"):
        d.position({}, ("new", 14), ("old", 10))
    with pytest.raises(Unverified, match="outside the sections"):
        d.position({}, ("new", 30), ("new", 30))


@pytest.mark.parametrize("change,why", [
    (None, "does not list"), ({"too_large": True}, "truncated"), ({"collapsed": True}, "truncated"), ({"diff": ""}, "no line diff"),
    ({"diff": ("z", "y")}, "differs"), ({"diff": ("@@ -7", "@@ -8")}, "differs")])
def test_mismatch_with_gitlab_is_refused(tmp_path, change, why):
    repo, base, head, d = load(tmp_path, "a", "a", J, J.replace("line 10\n", "z\n"))
    entry = gitlab_entry(repo, base, head, d)
    if change and isinstance(change.get("diff"), tuple):
        change = {"diff": entry["diff"].replace(*change["diff"])}
        assert change["diff"] != entry["diff"]
    d.verify(entry | change if change is not None else None)
    assert why in d.reason and d.anchors == {"old": set(), "new": set()}
    with pytest.raises(Unverified):
        d.position({}, ("new", 10), ("new", 10))


@pytest.mark.parametrize("old,new,why", [("é\n".encode("latin-1"), "è\n".encode("latin-1"), "UTF-8"), (b"a\rb\nc\n", b"a\rb\nd\n", "carriage")])
def test_undependable_text_is_shown_without_positions(tmp_path, old, new, why):
    *_, d = load(tmp_path, "f", "f", old, new)
    assert d.rows and why in d.reason and "\r" not in d.old_text


def test_binary_and_huge_files_are_named(tmp_path):
    with pytest.raises(Unverified, match="binary"):
        load(tmp_path, "f", "f", b"\0\1", b"\0\2")
    (tmp_path / "2").mkdir()
    with pytest.raises(Unverified, match="5 MB"):
        load(tmp_path / "2", "f", "f", "x" * 99 + "\n", ("x" * 99 + "\n") * 60000)


def test_ignoring_whitespace_keeps_line_numbers(tmp_path):
    old, new = "if a:\n  b()\n  c()\nd()\n", "if a:\n    b()\n    c2()\nd()\n"
    *_, d = load(tmp_path, "w.py", "w.py", old, new, ignore_whitespace=True)
    assert [(r.kind, r.old, r.new) for r in d.rows] == [("ctx", 1, 1), ("ctx", 2, 2), ("del", 3, None), ("add", None, 3), ("ctx", 4, 4)]
    (tmp_path / "2").mkdir()
    *_, only = load(tmp_path / "2", "w.py", "w.py", old, old.replace("  ", "\t"), ignore_whitespace=True)
    assert {r.kind for r in only.rows} == {"ctx"} and len(only.rows) == 4


def test_file_replaced_by_a_folder(tmp_path):
    repo, (a, b), _ = make_repo(tmp_path, [{"conf": "a\nb\n"}, {"conf": None}])
    (tmp_path / "2").mkdir()
    repo, (a, _, b), _ = make_repo(tmp_path / "2", [{"conf": "a\nb\n"}, {"conf": None}, {"conf/x": "new\n", "conf/y": "other\n"}])
    gone = next(f for f in git.files(repo, a, b) if f["path"] == "conf")
    assert [(r.kind, r.text) for r in FileDiff(repo, a, b, gone).rows] == [("del", "a"), ("del", "b")]


def test_doubled_carriage_return_is_not_an_ordinary_line_end(tmp_path):
    *_, d = load(tmp_path, "f", "f", b"a\r\r\nb\r\r\n", b"a\r\r\nc\r\r\n")
    assert "carriage" in d.reason and d.old_text == "a␍\r\nb␍\r\n" and len(d.rows) == 3


def test_rename_with_many_changes(tmp_path):
    old = "".join(f"line number {i}\n" for i in range(100))
    *_, d = load(tmp_path, "old.txt", "new.txt", old, "".join(l if i % 5 < 2 else f"rewritten {i * 7}\n" for i, l in enumerate(old.splitlines(True))))
    assert (d.old_path, d.new_path) == ("old.txt", "new.txt") and {r.kind for r in d.rows} == {"ctx", "add", "del"}
