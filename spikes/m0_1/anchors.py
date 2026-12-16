"""Canonical diff map. Git is the only source of truth for alignment and comment positions.
Fails closed: a file whose map cannot be verified against GitLab's own diff yields no positions."""
import hashlib, sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "m0"))
from gitsafe import git, lines  # noqa: E402  (M0 code, unmodified)


class Unverified(Exception):
    """Inline commenting must be disabled; str(e) is the reason shown to the user."""


@dataclass(frozen=True)
class Row:
    kind: str            # ctx | add | del
    old: int | None
    new: int | None
    text: str
    old_pos: int         # running counters, used only for GitLab line_code
    new_pos: int


def rows_of(patch):
    """Full-context patch => one hunk, so counters start at 1 and never jump."""
    out, o, n = [], 1, 1
    for l in lines(patch):
        out.append(Row(l.kind, l.old, l.new, l.text, o, n))
        o += l.old is not None; n += l.new is not None
    return out


class FileMap:
    def __init__(self, repo, base, head, old_path, new_path):
        self.old_path, self.new_path = old_path, new_path
        paths = list(dict.fromkeys([":(literal)" + old_path, ":(literal)" + new_path]))
        raw = git(repo, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "-M", "--unified=10000000", base, head, "--", *paths)
        if b"\nBinary files " in raw or raw.startswith(b"Binary files "): raise Unverified("binary file")
        try: patch = raw.decode("utf-8")
        except UnicodeDecodeError: raise Unverified("file is not UTF-8")
        if patch.count("\ndiff --git ") + patch.startswith("diff --git ") != 1: raise Unverified("local diff is not a single file")
        self.rows = rows_of(patch)
        if any("\r" in r.text.rstrip("\r") for r in self.rows): raise Unverified("file contains bare carriage returns")
        self.by_old = {r.old: r for r in self.rows if r.old is not None}
        self.by_new = {r.new: r for r in self.rows if r.new is not None}
        self.verified = False

    def verify(self, entry):
        """entry: one element of GitLab's MR diffs. Every GitLab line must exist identically in our map, and vice versa for changes."""
        if entry.get("too_large") or entry.get("collapsed") or entry.get("overflow"): raise Unverified("GitLab truncated this diff")
        if (entry["old_path"], entry["new_path"]) != (self.old_path, self.new_path): raise Unverified("paths differ")
        theirs = lines(entry.get("diff") or "")
        if not theirs: raise Unverified("GitLab returned no diff text")
        ours = {(r.kind, r.old, r.new, r.text) for r in self.rows}
        t = {(x.kind, x.old, x.new, x.text) for x in theirs}
        if not t <= ours or {x for x in ours if x[0] != "ctx"} != {x for x in t if x[0] != "ctx"}: raise Unverified("local diff differs from GitLab")
        self.verified = True
        return self

    def row(self, side, line):
        r = (self.by_old if side == "old" else self.by_new).get(line)
        if r is None: raise Unverified("line is not part of this diff")
        return r

    def line_code(self, r): return f"{hashlib.sha1(self.new_path.encode()).hexdigest()}_{r.old_pos}_{r.new_pos}"

    def position(self, refs, end, start=None):
        """end/start: (side, line). Shape follows GitLab docs; unproven until the write test (M1.8)."""
        if not self.verified: raise Unverified("diff not verified against GitLab")
        e = self.row(*end)
        p = dict(position_type="text", old_path=self.old_path, new_path=self.new_path, **refs)
        if e.old is not None: p["old_line"] = e.old
        if e.new is not None: p["new_line"] = e.new
        if start is not None:
            s = self.row(*start)
            if self.rows.index(s) > self.rows.index(e): raise Unverified("range is reversed")
            p["line_range"] = {k: {"line_code": self.line_code(r), **({"type": {"add": "new", "del": "old"}[r.kind]} if r.kind != "ctx" else {}),
                                   **({"old_line": r.old} if r.old is not None else {}), **({"new_line": r.new} if r.new is not None else {})} for k, r in (("start", s), ("end", e))}
        return p

