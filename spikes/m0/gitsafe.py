"""Spike T0.3: hardened git invocation, immutable snapshots, canonical diff line map."""
import hashlib, os, re, subprocess
from dataclasses import dataclass
from pathlib import Path

SHA = re.compile(r"^[0-9a-f]{40}$")
ENV = {
    "PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/var/empty",
    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_ATTR_NOSYSTEM": "1",
}
HARDEN = [
    "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false",
    "-c", "core.symlinks=false", "-c", "protocol.allow=never",
    "-c", "submodule.recurse=false",
]


def git(repo, *args, allow_protocol=None, check=True):
    extra = ["-c", f"protocol.{allow_protocol}.allow=always"] if allow_protocol else []
    r = subprocess.run(["git", *HARDEN, *extra, "-C", str(repo), *args],
                       env=ENV, capture_output=True, timeout=120)
    if check and r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace"))
    return r.stdout


def pin(repo, ref):
    sha = git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
    assert SHA.match(sha)
    return sha


def read_blob(repo, sha, path):
    """Reads from the object DB: no filesystem path is ever opened."""
    assert SHA.match(sha)
    out = git(repo, "ls-tree", "-z", sha, "--", ":(literal)" + path).split(b"\0")[0]
    if not out:
        raise FileNotFoundError(path)
    mode, kind, oid = out.split(b"\t")[0].decode().split()
    if mode == "120000":
        raise PermissionError("symlink")
    if kind != "blob":
        raise IsADirectoryError(path)
    return git(repo, "cat-file", "blob", oid)


def diff(repo, a, b, *opts):
    return git(repo, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "-M",
               "--src-prefix=a/", "--dst-prefix=b/", *opts, a, b, "--").decode(errors="surrogateescape")


@dataclass(frozen=True)
class Line:
    kind: str          # add | del | ctx
    old: int | None
    new: int | None
    text: str


HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def lines(patch):
    """Line map for a single-file patch."""
    out, o, n = [], None, None
    for raw in patch.split("\n"):
        m = HUNK.match(raw)
        if m:
            o, n = int(m[1]), int(m[2])
        elif o is None or raw.startswith("\\") or raw == "":
            continue
        elif raw[0] == "+":
            out.append(Line("add", None, n, raw[1:])); n += 1
        elif raw[0] == "-":
            out.append(Line("del", o, None, raw[1:])); o += 1
        elif raw[0] == " ":
            out.append(Line("ctx", o, n, raw[1:])); o += 1; n += 1
    return out


def position(refs, old_path, new_path, line):
    """GitLab text position (documented model; not verified on a real instance)."""
    p = dict(position_type="text", old_path=old_path, new_path=new_path, **refs)
    if line.old is not None: p["old_line"] = line.old
    if line.new is not None: p["new_line"] = line.new
    return p


def snapshot(bare, sha, dest):
    git(bare, "worktree", "add", "--detach", "--force", str(dest), sha)
    for root, dirs, files in os.walk(dest):
        for f in files:
            p = Path(root, f)
            if not p.is_symlink(): p.chmod(0o444)
    return dest
