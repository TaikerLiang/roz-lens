"""Read-only tools the chat's model may call while it answers (issue #36, AD-29). Every one reads the one commit of the version a question was asked
on, from the app's own bare repository and through Git objects only: never a working tree or a checkout, so a link or '..' cannot reach the files of
this computer. Nothing here runs a command the model chose, uses the network or writes. What a tool returns is sent to the model service, and it
is repository content: untrusted data, which the chat's instructions tell the model never to follow."""
import json
import logging
import posixpath
import re

from . import git

READ_LINES, READ_CHARS, MAX_MATCHES, MAX_ENTRIES, MAX_PLACES, MAX_FILE = 400, 40_000, 100, 500, 50, 5 << 20
log = logging.getLogger(__name__)


class ToolError(Exception):
    """A refusal or a failure the model is told about; its text names no path outside the repository."""


def _fn(name, about, **params):
    required = [k for k, (_, _, optional) in params.items() if not optional]
    return {"type": "function", "function": {"name": name, "description": about, "parameters": {
        "type": "object", "properties": {k: {"type": t, "description": d} for k, (t, d, _) in params.items()}, "required": required, "additionalProperties": False}}}


PATH = ("string", "A path relative to the top of the repository, such as src/main/App.java", False)
READ = [
    _fn("read_file", f"Read lines of a file at the version under review. One call returns at most {READ_LINES} lines or {READ_CHARS:,} characters, numbered, and says how to read on.",
        path=PATH, start_line=("integer", "The first line to read, from 1. Default 1.", True), end_line=("integer", "The last line to read. Default: as far as one call reads.", True)),
    _fn("search", f"Find lines containing a text, ignoring case (plain text, not a pattern), at the version under review. Returns at most {MAX_MATCHES} lines as path:line: text.",
        text=("string", "The text to find, on one line.", False), path=("string", "Only search this folder or file. Default: the whole repository.", True)),
    _fn("list_folder", "List the files and folders in one folder at the version under review. Folders end with /.",
        path=("string", "The folder, relative to the top of the repository. Default: the top folder.", True)),
]
WHERE = dict(path=PATH, line=("integer", "The line the name is on, from 1.", False), symbol=("string", "The name on that line to look up, such as charge; or its column, from 1.", False))
NAVIGATE = [_fn("definition", "Find where a name used in the code is defined, by the language server.", **WHERE),
            _fn("references", "Find the places in the repository that use a name, by the language server.", **WHERE)]


def clean(path, what="path"):
    """A path inside the repository, as Git names it: '' for the top folder. Refuses what could leave it or reach Git's own files."""
    if not isinstance(path, str) or len(path) > 4096 or re.search(r"[\x00-\x1f\x7f]", path):
        raise ToolError(f"That is not a valid {what}.")
    parts = [p for p in path.split("/") if p not in ("", ".")]
    if path.startswith(("/", "~")) or re.match(r"[A-Za-z]:[\\/]", path):
        raise ToolError("Paths are relative to the top of the repository; absolute paths cannot be read.")
    if ".." in parts:
        raise ToolError("Paths cannot contain '..': only files inside the repository can be read.")
    if any(p.lower() == ".git" for p in parts):
        raise ToolError("Git's own files (.git) cannot be read.")
    return "/".join(parts)


class Repo:
    """The tools for one commit. navigate(op, path, line, column) asks the language server; None when code navigation is not ready, and then
    definition and references are not offered at all."""

    def __init__(self, repo, sha, navigate=None):
        self.repo, self.sha, self.navigate = repo, sha, navigate
        self.schema = READ + (NAVIGATE if navigate else [])

    def doing(self, name, args):
        """The step while a tool runs."""
        a = args if isinstance(args, dict) else {}
        return {"read_file": f"Reading {a.get('path')}…", "search": f"Searching \"{a.get('text')}\"…", "list_folder": f"Listing {a.get('path') or 'the top folder'}…",
                "definition": f"Looking for the definition of {a.get('symbol')}…", "references": f"Looking for references to {a.get('symbol')}…"}.get(name, f"Calling {name}…")

    def run(self, name, arguments):
        """(what the model is sent, the step shown). Never raises: a refusal or a failure is a result the model reads."""
        try:
            args = json.loads(arguments or "{}")
            if not isinstance(args, dict):
                raise ValueError
        except ValueError:
            return "Error: the arguments were not a JSON object.", dict(tool=name, text=f"Could not call {name}: its arguments were not valid", state="error")
        known = {f["function"]["name"]: f["function"]["parameters"] for f in self.schema}
        try:
            if name not in known:  # only the tools offered: never another method of this class
                raise ToolError(f"There is no tool named {name}. The tools are: {', '.join(known)}.")
            if set(args) - set(known[name]["properties"]) or set(known[name]["required"]) - set(args):
                raise ToolError(f"{name} takes {', '.join(known[name]['properties'])}, and needs {', '.join(known[name]['required'])}.")
            return getattr(self, name)(**args)
        except (ToolError, git.GitError) as e:
            what = f'"{args.get("text")}"' if name == "search" else str(args.get("path") or ("the top folder" if name == "list_folder" else ""))
            verb = {"read_file": "read", "search": "search for", "list_folder": "list", "definition": "look up a definition in", "references": "look up references in"}.get(name)
            return f"Error: {e}", dict(tool=name, text=f"{'Refused' if isinstance(e, ToolError) else 'Failed'} to {f'{verb} {what[:200]}' if verb else 'call ' + name}: {e}", state="error")
        except Exception as e:  # never leave the answer waiting; the text of an error can quote code, so only its kind is logged
            log.error("chat tool %s failed: %s", name, type(e).__name__)
            return "Error: the tool failed.", dict(tool=name, text=f"{name} failed", state="error")

    def _entry(self, path):
        """(type, object, size, path) of one path at this commit. A link is followed while it stays inside the repository."""
        for _ in range(8):
            if not path:
                return "tree", self.sha, None, ""
            raw = git.run(self.repo, "ls-tree", "-l", "-z", self.sha, "--", ":(literal)" + path).split(b"\0")[0]
            meta, _, name = raw.partition(b"\t")
            if not raw or name != path.encode():
                raise ToolError(f"{path} does not exist at this version.")
            mode, kind, oid, size = meta.decode().split()
            if mode != "120000":
                return kind, oid, size, path
            target = git.text(git.run(self.repo, "cat-file", "blob", oid))
            joined = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
            if target.startswith("/") or joined == ".." or joined.startswith("../"):
                raise ToolError(f"{path} is a link that points outside the repository, and cannot be read.")
            path = clean(joined)
        raise ToolError(f"{path} is a link to a link, too many times over.")

    def _text(self, path):
        kind, oid, size, real = self._entry(clean(path))
        if kind == "tree":
            raise ToolError(f"{real or 'That'} is a folder: use list_folder to see what it holds.")
        if kind != "blob":
            raise ToolError(f"{real} is a submodule, another repository, and cannot be read.")
        if int(size) > MAX_FILE:
            raise ToolError(f"{real} is larger than 5 MB and is not read.")
        raw = git.run(self.repo, "cat-file", "blob", oid)
        return real, raw

    @staticmethod
    def _line(value, what):
        if isinstance(value, str) and value.isdigit():  # some models send numbers as text
            value = int(value)
        if type(value) is not int or value < 1:
            raise ToolError(f"{what} must be a whole number from 1.")
        return value

    def read_file(self, path, start_line=1, end_line=None):
        real, raw = self._text(path)
        if b"\0" in raw[:8000]:
            return f"{real} is a binary file ({len(raw):,} bytes) and cannot be read as text.", dict(tool="read_file", text=f"Read {real}: a binary file, not read", state="done", path=real)
        lines = re.sub(r"\r(?!\n)", "␍", git.text(raw)).split("\n")
        lines = lines[:-1] if lines[-1] == "" else lines
        start, n = self._line(start_line, "start_line"), len(lines)
        end = n if end_line is None else self._line(end_line, "end_line")
        if not n:
            return f"{real} is empty.", dict(tool="read_file", text=f"Read {real}: empty", state="done", path=real, line=1)
        if start > n:
            raise ToolError(f"{real} has {n:,} lines.")
        if end < start:
            raise ToolError("end_line is before start_line.")
        out, used, last = [], 0, start - 1
        for i in range(start, min(end, n, start + READ_LINES - 1) + 1):
            row = f"{i}\t{lines[i - 1]}"
            if used + len(row) + 1 > READ_CHARS:
                if not out:  # one line longer than a whole read
                    out, last = [row[:READ_CHARS] + " [this line is cut here]"], i
                break
            out.append(row)
            used, last = used + len(row) + 1, i
        cut = last < min(end, n)
        tail = f"\n[Cut after line {last}: one read returns at most {READ_LINES} lines or {READ_CHARS:,} characters. Read on with start_line={last + 1}.]" if cut else ""
        whole = start == 1 and last == n
        head = f"{real}{f' (through the link {clean(path)})' if real != clean(path) else ''}, lines {start}–{last} of {n:,}:\n"
        return head + "\n".join(out) + tail, dict(tool="read_file", text=f"Read {real} (lines {start}–{last}{'' if whole else f' of {n:,}'})", state="done", path=real, line=start)

    def search(self, text, path=""):
        if not isinstance(text, str) or not text.strip() or "\n" in text or len(text) > 500:
            raise ToolError("Search for some text on one line, of at most 500 characters.")
        where = clean(path or "")
        hits, more = git.search(self.repo, self.sha, text, path=where)
        shown, total = hits[:MAX_MATCHES], f"{len(hits):,}{'+' if more else ''}"
        found = f" in {where}" if where else ""
        if not hits:
            return f"No lines contain \"{text}\"{found}.", dict(tool="search", text=f"Searched \"{text}\"{found} — no matches", state="done")
        note = f"\n[{total} matching lines; these are the first {MAX_MATCHES}. Search a folder or a longer text to see others.]" if len(hits) > MAX_MATCHES or more else ""
        return "\n".join(f"{h['path']}:{h['line']}: {h['text']}" for h in shown) + note, \
            dict(tool="search", text=f"Searched \"{text}\"{found} — {total} match{'' if total == '1' else 'es'}{f', {MAX_MATCHES} sent' if note else ''}", state="done")

    def list_folder(self, path=""):
        kind, oid, _, real = self._entry(clean(path or ""))
        if kind != "tree":
            raise ToolError(f"{real} is not a folder: use read_file to read it.")
        rows = [e for e in git.names(git.run(self.repo, "ls-tree", "-l", "-z", oid)).split("\0") if e]
        out = []
        for e in rows[:MAX_ENTRIES]:
            meta, name = e.split("\t", 1)
            mode, kind, _, size = meta.split()
            out.append(name + ("/" if kind == "tree" else " (a link)" if mode == "120000" else " (a submodule)" if kind == "commit" else f" ({int(size):,} bytes)"))
        more = f"\n[{len(rows):,} entries; these are the first {MAX_ENTRIES}.]" if len(rows) > MAX_ENTRIES else ""
        return f"{real or 'The top folder'}{'/' if real else ''} holds:\n" + ("\n".join(out) or "(nothing)") + more, \
            dict(tool="list_folder", text=f"Listed {real + '/' if real else 'the top folder'}", state="done")

    def _navigate(self, op, path, line, symbol):
        real, raw = self._text(path)
        lines = git.text(raw).removesuffix("\n").split("\n")
        line = self._line(line, "line")
        if line > len(lines):
            raise ToolError(f"{real} has {len(lines):,} lines.")
        if isinstance(symbol, int) or isinstance(symbol, str) and symbol.isdigit():
            column, name = int(symbol), None
        elif isinstance(symbol, str) and symbol.strip() and (m := re.search(r"(?<![\w$])" + re.escape(symbol.strip()) + r"(?![\w$])", lines[line - 1])):
            column, name = m.start() + 1, symbol.strip()
        else:
            raise ToolError(f"{symbol!r} is not on line {line} of {real}.")
        if not 1 <= column <= len(lines[line - 1]) + 1:
            raise ToolError(f"Line {line} of {real} has {len(lines[line - 1])} characters.")
        name = name or (re.match(r"[\w$]*", lines[line - 1][column - 1:]).group() or f"column {column}")
        found = self.navigate(op, real, line, len(lines[line - 1][:column - 1].encode("utf-16-le")) // 2 + 1)  # language servers count UTF-16 units, like the editor
        places = found["places"][:MAX_PLACES]
        where = [f"{p['path']}:{p['line']}: {p['text']}" for p in places]
        notes = ([f"[{found['total']:,} places; these are the first {MAX_PLACES}.]"] if found["total"] > MAX_PLACES else []) + \
            ([f"[And {found['outside']:,} outside the repository, such as in libraries, not shown.]"] if found["outside"] else [])
        about = f"{'Definition of' if op == 'definition' else 'References to'} {name} ({real}:{line})"
        result = f"{about}:\n" + ("\n".join(where + notes) if where or notes else "Nothing was found.")
        if op == "definition":
            first = places[0] if places else None
            text = f"Definition of {name} → {first['path']}:{first['line']}" + (f" and {len(places) - 1} more" if len(places) > 1 else "") if first else f"Definition of {name}: not found"
            return result, dict(tool=op, text=text, state="done", **({"path": first["path"], "line": first["line"]} if first else {}))
        return result, dict(tool=op, text=f"References to {name} — {found['total']:,} place{'' if found['total'] == 1 else 's'}", state="done")

    def definition(self, path, line, symbol):
        return self._navigate("definition", path, line, symbol)

    def references(self, path, line, symbol):
        return self._navigate("references", path, line, symbol)
