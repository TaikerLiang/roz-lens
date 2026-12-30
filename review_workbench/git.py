"""Hardened Git access. The remote is only ever read: ls-remote and fetch are the only network commands used."""
import contextlib
import fcntl
import hashlib
import os
import re
import subprocess
import tarfile
import threading
from pathlib import Path

SHA = re.compile(r"[0-9a-f]{40}")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
SSH = "ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=15"
ENV = {
    "PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/var/empty",
    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ATTR_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0",
}
HARDEN = [
    "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false", "-c", "protocol.allow=never",
    "-c", "submodule.recurse=false", "-c", "gc.auto=0", "-c", "maintenance.auto=false",
]
MAX_HITS = 500
RENAMES = "--find-renames=30%"  # the threshold GitLab is understood to use; a difference only turns inline drafts off


class GitError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def run(repo, *args, network=None, timeout=120):
    """network: None for local commands, or the single protocol to allow ('ssh', or 'file' in demo mode)."""
    env, extra = ENV, []
    if network:
        env = {**ENV, "GIT_SSH_COMMAND": SSH, **{k: os.environ[k] for k in ("SSH_AUTH_SOCK",) if k in os.environ}}
        extra = ["-c", f"protocol.{network}.allow=always"]
    try:
        r = subprocess.run(["git", *HARDEN, *extra, "-C", str(repo), *args], env=env, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise GitError("git_timeout", "Git took too long to respond.") from None
    if r.returncode:
        raise _explain(r.stderr)
    return r.stdout


def _explain(stderr):
    # Never echo stderr: it can contain remote addresses.
    for text, code, message in (
        (b"Host key verification failed", "ssh_host_key", "The GitLab SSH host key is not trusted on this computer. Add it to known_hosts first."),
        (b"Permission denied", "ssh_denied", "SSH access was denied. Check that your key is loaded and has access to this project."),
        (b"Could not resolve hostname", "ssh_unreachable", "The GitLab SSH host could not be found."),
        (b"Connection", "ssh_unreachable", "The GitLab SSH host could not be reached."),
        (b"couldn't find remote ref", "ref_missing", "GitLab did not offer this merge request's commits."),
    ):
        if text in stderr:
            return GitError(code, message)
    return GitError("git_failed", "A Git command failed.")


def text(raw):
    return raw.decode("utf-8", "replace")


def names(raw):
    """Paths are bytes. A name that is not UTF-8 stays distinct and readable, but cannot be opened."""
    return raw.decode("utf-8", "backslashreplace")


class GitStore:
    """One bare repository per GitLab project, owned by this app and separate from any developer clone."""

    def __init__(self, root: Path, protocol="ssh"):
        self.root, self.protocol = root, protocol

    def path(self, instance, project):
        return self.root / (hashlib.sha256(f"{instance}\n{project}".encode()).hexdigest()[:24] + ".git")

    @contextlib.contextmanager
    def _lock(self, repo):
        with open(str(repo) + ".lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def fetch_mr(self, instance, project, url, iid, base, head):
        """Fetches the MR and pins its head under our own ref, so a later force-push cannot remove it."""
        repo = self.path(instance, project)
        self.root.mkdir(parents=True, exist_ok=True)
        with self._lock(repo):
            if not (repo / "HEAD").exists():
                repo.mkdir(exist_ok=True)
                run(repo, "init", "-q", "--bare")
            pin = f"refs/rw/mr/{iid}/{head}"
            if not self._has(repo, pin):
                incoming = f"refs/rw/incoming/{iid}"
                fetch = lambda what: run(repo, "fetch", "-q", "--no-tags", "--no-write-fetch-head", "--", url, f"+{what}:{incoming}", network=self.protocol, timeout=1800)  # noqa: E731
                try:
                    fetch(f"refs/merge-requests/{iid}/head")
                except GitError as e:
                    if e.code != "ref_missing":
                        raise
                    try:  # GitLab removes the ref some time after a merge request is merged or closed
                        fetch(head)
                    except GitError:
                        raise e from None
                if text(run(repo, "rev-parse", incoming)).strip() != head:
                    raise GitError("mr_moved", "The merge request changed while it was being opened. Please try again.")
                run(repo, "update-ref", pin, head)
            if not self._has(repo, base):
                raise GitError("base_missing", "The merge request's base commit is not available over SSH.")
        return repo

    @staticmethod
    def _has(repo, ref):
        try:
            run(repo, "rev-parse", "-q", "--verify", "--end-of-options", ref + "^{commit}")
            return True
        except GitError:
            return False


def files(repo, base, head):
    """Every changed file, from local Git, so nothing is lost when GitLab truncates its own list."""
    opts = ["diff", "--no-ext-diff", "--no-textconv", "-z", RENAMES]
    out, raw = {}, names(run(repo, *opts, "--raw", "--no-abbrev", base, head, "--")).split("\0")
    i = 0
    while i < len(raw) and raw[i].startswith(":"):
        old_mode, new_mode, _, _, status = raw[i][1:].split()
        old = raw[i + 1]
        new = raw[i + 2] if status[0] in "RC" else old
        i += 3 if status[0] in "RC" else 2
        kind = {"A": "added", "D": "deleted", "R": "renamed"}.get(status[0], "modified")
        modes = {old_mode, new_mode}
        special = "submodule" if "160000" in modes else "symlink" if "120000" in modes else None
        out[old, new] = dict(old_path=old, new_path=new, path=new, status=kind, special=special, additions=0, deletions=0, binary=False)
    num = names(run(repo, *opts, "--numstat", base, head, "--")).split("\0")
    i = 0
    while i < len(num) and num[i]:
        add, rem, name = num[i].split("\t", 2)
        key = (name, name) if name else (num[i + 1], num[i + 2])
        i += 1 if name else 3
        if add == "-":
            out[key]["binary"] = True
        else:
            out[key].update(additions=int(add), deletions=int(rem))
    return list(out.values())


def _log(repo, *args):
    raw = text(run(repo, "log", "--format=%H%x1f%an%x1f%aI%x1f%s%x1f%b%x1e", *args))
    keys = ("sha", "author", "date", "title", "body")
    return [dict(zip(keys, (p.strip() for p in c.split("\x1f")))) for c in raw.split("\x1e") if c.strip()]


def commits(repo, base, head):
    return _log(repo, f"{base}..{head}", "--")


def export(repo, sha, dest, skip=None):
    """Writes the files of one commit into a new folder. Links and special files are left out, and so is every path that skip accepts."""
    def keep(member, path):
        if not (member.isfile() or member.isdir()) or (skip and skip(member.name)):
            return None
        member = tarfile.data_filter(member, path)
        return member.replace(mode=0o644, deep=False) if member.isfile() else member  # nothing in the copy can be run
    dest.parent.mkdir(parents=True, exist_ok=True)
    archive = dest.with_name(dest.name + ".tar")
    try:
        run(repo, "archive", "--format=tar", "-o", str(archive), sha, timeout=300)
        with tarfile.open(archive) as t:
            t.extractall(dest, filter=keep)
    finally:
        archive.unlink(missing_ok=True)


def history(repo, sha, path, limit=200):
    """Commits that changed one file, newest first. Returns (commits, complete)."""
    found = _log(repo, "-n", str(limit + 1), sha, "--", ":(literal)" + path)
    return found[:limit], len(found) <= limit


def is_ancestor(repo, commit, head):
    try:
        run(repo, "merge-base", "--is-ancestor", commit, head)
        return True
    except GitError:
        return False


def blame(repo, sha, path):
    """Who last changed each line. Returns (sha per line, {sha: author, date, title})."""
    lines, seen, current = [], {}, None
    for raw in run(repo, "blame", "--porcelain", sha, "--", path).split(b"\n"):
        if raw.startswith(b"\t"):
            lines.append(current)
        elif SHA.fullmatch(text(raw[:40])) and raw[40:41] == b" ":
            current = text(raw[:40])
            seen.setdefault(current, {})
        elif current and raw.split(b" ")[0] in (b"author", b"author-time", b"summary"):
            key, _, value = raw.partition(b" ")
            seen[current][text(key)] = text(value)
    return lines, {k: dict(author=v.get("author", ""), time=int(v.get("author-time", 0)), title=v.get("summary", "")) for k, v in seen.items()}


def parent(repo, sha):
    ids = text(run(repo, "rev-list", "--parents", "-n", "1", sha, "--")).split()
    return ids[1] if len(ids) > 1 else EMPTY_TREE


def tree(repo, sha):
    kinds = {"120000": "symlink", "160000": "submodule"}
    rows = (e.split("\t", 1) for e in names(run(repo, "ls-tree", "-r", "-z", sha)).split("\0") if e)
    return [dict(path=p, kind=kinds.get(meta.split()[0], "file")) for meta, p in rows]


def blob_id(repo, sha, path):
    try:
        return text(run(repo, "rev-parse", "-q", "--verify", "--end-of-options", f"{sha}:{path}")).strip() or None
    except GitError:
        return None


def blob(repo, sha, path):
    """Reads from the object database, so repository symlinks and '..' can never reach the real filesystem."""
    try:
        entry = run(repo, "ls-tree", "-z", sha, "--", ":(literal)" + path).split(b"\0")[0]
    except GitError:
        entry = b""
    meta = entry.split(b"\t")[0].split()
    if not entry or entry.split(b"\t", 1)[1] != path.encode() or meta[1] != b"blob":
        raise GitError("not_found", "That file does not exist at this revision.")
    return run(repo, "cat-file", "blob", meta[2].decode())


def search(repo, sha, query, regex=False, case=False, glob="", path=""):
    """git grep at a pinned commit, in one folder or file when path is given. Returns (hits, truncated)."""
    args = ["grep", "-n", "-I", "-z", "--column", "--full-name", "--no-textconv", "-E" if regex else "-F"]
    if not case:
        args.append("-i")
    args += ["-e", query, sha, "--"]
    if glob:
        args.append(":(glob)" + (glob if "/" in glob else "**/" + glob))
    if path:
        args.append(":(literal)" + path)
    p = subprocess.Popen(["git", *HARDEN, "-C", str(repo), *args], env={**ENV, "LC_ALL": "C.UTF-8"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    timed_out = threading.Event()
    timer = threading.Timer(20, lambda: (timed_out.set(), p.kill()))
    timer.start()
    hits, truncated = [], False
    try:
        record = b""
        for raw in p.stdout:
            record += raw
            if record.count(b"\0") < 3:  # the file's name contains a line break
                continue
            name, line, column, content = record.rstrip(b"\r\n").split(b"\0", 3)
            record = b""
            if len(hits) == MAX_HITS:
                truncated = True
                p.kill()
                break
            hits.append(dict(path=names(name[41:]), line=int(line), column=int(column), text=text(content[:400])))
        err = p.stderr.read()
        code = p.wait()
    finally:
        timer.cancel()
        p.kill()
        p.stdout.close()
        p.stderr.close()
    if timed_out.is_set():
        raise GitError("search_timeout", "The search took longer than 20 seconds. Try a narrower pattern or path.")
    if not truncated and code > 1:
        bad = regex and b"fatal" in err
        raise GitError("bad_pattern" if bad else "git_failed", "That regular expression is not valid." if bad else "The search failed.")
    return hits, truncated
