"""Canonical diff map (AD-1, AD-3). Git decides alignment and comment positions; anything unverifiable gets no position."""
import hashlib
import re
from dataclasses import dataclass

from . import git

HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
MAX_BYTES = 5 << 20


class Unverified(Exception):
    """str(e) is the reason shown to the user."""


@dataclass(frozen=True)
class Row:
    kind: str  # ctx | add | del
    old: int | None
    new: int | None
    text: str
    old_pos: int  # running counters, used only for GitLab's line_code
    new_pos: int


def parse(patch):
    """Rows of a single-file patch, starting after the file header."""
    out, o, n = [], None, None
    for raw in patch.split("\n"):
        m = HUNK.match(raw)
        if m:
            o, n = int(m[1]), int(m[2])
        elif o is None or raw == "" or raw[0] == "\\":
            continue
        elif raw[0] == "+":
            out.append(Row("add", None, n, raw[1:], o, n))
            n += 1
        elif raw[0] == "-":
            out.append(Row("del", o, None, raw[1:], o, n))
            o += 1
        elif raw[0] == " ":
            out.append(Row("ctx", o, n, raw[1:], o, n))
            o += 1
            n += 1
    return out


def split(content):
    lines = content.split("\n")
    return lines[:-1] if lines[-1] == "" else lines


class FileDiff:
    """One changed file between two commits, with full context."""

    def __init__(self, repo, base, head, file, ignore_whitespace=False):
        self.old_path, self.new_path = file["old_path"], file["new_path"]
        self.reason = None  # why inline drafts are unavailable
        self.anchors = {"old": set(), "new": set()}
        self.rows, self.old_text, self.new_text = [], "", ""
        if file["binary"]:
            raise Unverified("This is a binary file.")
        if file["special"]:
            raise Unverified(f"This is a {file['special']}, not a regular file.")
        old = b"" if file["status"] == "added" else git.blob(repo, base, self.old_path)
        new = b"" if file["status"] == "deleted" else git.blob(repo, head, self.new_path)
        if max(len(old), len(new)) > MAX_BYTES:
            raise Unverified("This file is larger than 5 MB and is not shown.")
        try:
            self.old_text, self.new_text = old.decode("utf-8"), new.decode("utf-8")
        except UnicodeDecodeError:
            self.old_text, self.new_text = git.text(old), git.text(new)
            self.reason = "This file is not UTF-8, so line positions cannot be verified."
        if any("\r" in line.removesuffix("\r") for t in (self.old_text, self.new_text) for line in t.split("\n")):
            # Editors treat a bare carriage return as a line break and Git does not. Show it as a symbol instead.
            self.old_text, self.new_text = (re.sub(r"\r(?!\n)", "␍", t) for t in (self.old_text, self.new_text))
            self.reason = self.reason or "This file contains bare carriage returns, so line positions cannot be verified."
        both = {self.old_path, self.new_path}
        paths = [":(literal)" + p for p in sorted(both)]
        # A path also matches a folder of the same name, which is a different change.
        paths += [f":(exclude,literal){p}/" for p in sorted(both) if not any(q.startswith(p + "/") for q in both)]
        raw = git.text(git.run(repo, "diff", "--no-ext-diff", "--no-textconv", "--no-color", git.RENAMES, "--unified=10000000",
                               *(["-w"] if ignore_whitespace else []), base, head, "--", *paths))
        self.rows = parse(raw)
        o, n = split(self.old_text), split(self.new_text)
        if not self.rows:  # pure rename, mode change, or only whitespace differs
            if len(o) != len(n):
                raise Unverified("Git returned no usable diff for this file.")
            self.rows = [Row("ctx", i + 1, i + 1, t, i + 1, i + 1) for i, t in enumerate(n)]
        if [r.old for r in self.rows if r.old] != list(range(1, len(o) + 1)) or [r.new for r in self.rows if r.new] != list(range(1, len(n) + 1)):
            raise Unverified("Git's diff does not cover this file completely.")
        if not self.reason and not ignore_whitespace and any(r.text != (n[r.new - 1] if r.new else o[r.old - 1]) for r in self.rows):
            self.reason = "The diff does not match the file content, so line positions cannot be verified."
        self.by_old = {r.old: i for i, r in enumerate(self.rows) if r.old}
        self.by_new = {r.new: i for i, r in enumerate(self.rows) if r.new}

    def verify(self, entry):
        """Compares with GitLab's own diff entry. On success, lines inside GitLab's sections become anchors."""
        if not self.reason:
            self.reason = self._compare(entry)
        if not self.reason:
            for r in parse(entry["diff"]):
                if r.old:
                    self.anchors["old"].add(r.old)
                if r.new:
                    self.anchors["new"].add(r.new)
        return self

    def _compare(self, entry):
        if entry is None:
            return "GitLab does not list this file the same way, so line positions cannot be verified."
        if entry.get("too_large") or entry.get("collapsed"):
            return "GitLab truncated this file's diff, so line positions cannot be verified."
        theirs = {(r.kind, r.old, r.new, r.text) for r in parse(entry.get("diff") or "")}
        if not theirs:
            return "GitLab provides no line diff for this file."
        ours = {(r.kind, r.old, r.new, r.text) for r in self.rows}
        changed = lambda rows: {r for r in rows if r[0] != "ctx"}  # noqa: E731
        if not theirs <= ours or changed(ours) != changed(theirs):
            return "GitLab's diff differs from the local one, so line positions cannot be verified."
        return None

    def row(self, side, line):
        i = (self.by_old if side == "old" else self.by_new).get(line)
        if i is None:
            raise Unverified("That line is not part of this diff.")
        return i

    def line_code(self, r):
        return f"{hashlib.sha1(self.new_path.encode()).hexdigest()}_{r.old_pos}_{r.new_pos}"

    def position(self, refs, start, end):
        """start and end are (side, line). Follows GitLab's documented shape; first real use is M1b."""
        if self.reason:
            raise Unverified(self.reason)
        for side, line in (start, end):
            if line not in self.anchors[side]:
                raise Unverified("That line is outside the sections GitLab shows in its diff.")
        a, b = self.row(*start), self.row(*end)
        if a > b:
            raise Unverified("The selected range is reversed.")
        s, e = self.rows[a], self.rows[b]
        numbers = lambda r: {k: v for k, v in (("old_line", r.old), ("new_line", r.new)) if v}  # noqa: E731
        p = dict(position_type="text", old_path=self.old_path, new_path=self.new_path, **refs, **numbers(e))
        if a != b:
            side = {"add": {"type": "new"}, "del": {"type": "old"}, "ctx": {}}
            p["line_range"] = {k: {"line_code": self.line_code(r), **side[r.kind], **numbers(r)} for k, r in (("start", s), ("end", e))}
        return p

    def locate(self, position):
        """Row index of an existing GitLab position, or None if it does not land exactly on one of our rows."""
        old, new = position.get("old_line"), position.get("new_line")
        i = self.by_new.get(new) if new else self.by_old.get(old)
        return i if i is not None and (self.rows[i].old, self.rows[i].new) == (old, new) else None
