"""Go to definition, references, hover, outline, symbols and callers, answered by language servers (FR-13).
A server reads untrusted code, so it only ever runs inside the sandbox, on a copy of one commit, and is asked a fixed list of questions."""
import atexit
import glob
import json
import platform
import re
import shutil
import sys
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import git, sandbox

LANGUAGES = {".py": "python", ".pyi": "python", ".java": "java"}
BUILD_FILES = {"pom.xml", "gradlew", "gradlew.bat", "mvnw", "mvnw.cmd"}  # a Java server would run these; it never sees them
KINDS = {5: "class", 6: "method", 8: "field", 9: "constructor", 10: "enum", 11: "interface", 12: "function", 13: "variable", 14: "constant", 22: "enum member", 23: "struct"}
CAPABILITIES = {"textDocument": {"definition": {}, "references": {}, "hover": {"contentFormat": ["plaintext"]}, "documentSymbol": {"hierarchicalDocumentSymbolSupport": True}, "callHierarchy": {}},
                "workspace": {"symbol": {}, "configuration": True, "workspaceFolders": True}, "window": {"workDoneProgress": True}}
IDLE, MAX_SERVERS, MAX_MESSAGE, MAX_RESULTS = 15 * 60, 2, 64 << 20, 500


class Unavailable(Exception):
    pass


class Client:
    """JSON-RPC over the server's stdin and stdout. Requests from the server are answered with nothing and never acted on."""

    def __init__(self, proc, on_note=lambda m: None):
        self.p, self._id, self._answers, self._cv, self.dead, self.on_note = proc, 0, {}, threading.Condition(), False, on_note
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        f = self.p.stdout
        try:
            while True:
                size = 0
                while (h := f.readline()) not in (b"\r\n", b""):
                    if h.lower().startswith(b"content-length:"):
                        size = int(h.split(b":")[1])
                if not 0 < size <= MAX_MESSAGE:
                    break
                m = json.loads(f.read(size))
                if "method" in m and "id" in m:
                    self._send({"jsonrpc": "2.0", "id": m["id"], "result": [None] * len(m["params"]["items"]) if m["method"] == "workspace/configuration" else None})
                elif "method" in m:
                    self.on_note(m)
                else:
                    with self._cv:
                        self._answers[m["id"]] = m
                        self._cv.notify_all()
        except (ValueError, OSError, KeyError, TypeError):
            pass
        with self._cv:
            self.dead = True
            self._cv.notify_all()

    def _send(self, m):
        body = json.dumps(m).encode()
        try:
            with self._cv:
                self.p.stdin.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
                self.p.stdin.flush()
        except OSError:
            raise Unavailable("The language server stopped.") from None

    def notify(self, method, params):
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method, params, timeout=30):
        with self._cv:
            self._id += 1
            i = self._id
        self._send({"jsonrpc": "2.0", "id": i, "method": method, "params": params})
        with self._cv:
            if not self._cv.wait_for(lambda: i in self._answers or self.dead, timeout):
                raise Unavailable("The language server took too long to answer.")
            if i not in self._answers:
                raise Unavailable("The language server stopped.")
            m = self._answers.pop(i)
        if "error" in m:
            raise Unavailable("The language server could not answer this.")
        return m["result"]


class Server:
    def __init__(self, language, root, proc):
        self.language, self.root, self.proc, self.opened, self.lines, self.ready = language, root, proc, set(), {}, threading.Event()
        self.client, self.settled, self.used = Client(proc, self._note), 0, time.monotonic()

    def _note(self, m):
        """A server that is still reading the project answers with part of the truth, so nothing is asked before it says it has finished."""
        p = m.get("params") or {}
        if self.language == "java" and m["method"] == "language/status" and p.get("type") == "ServiceReady":
            self.ready.set()
        if self.language == "python" and m["method"] == "window/logMessage" and re.match(r"Found \d+ source files?|No source files found", str(p.get("message"))):
            self.ready.set()

    def uri(self, path):
        return (self.root / path).as_uri()

    def open(self, path):
        if not (self.root / path).is_file():
            raise Unavailable("This file cannot be navigated.")
        if path not in self.opened:
            self.opened.add(path)
            text = (self.root / path).read_bytes().decode("utf-8", "replace")
            self.client.notify("textDocument/didOpen", {"textDocument": {"uri": self.uri(path), "languageId": self.language, "version": 1, "text": text}})
        return {"uri": self.uri(path)}

    def place(self, uri, at=None):
        """A position inside the project as path, line and column with the text of that line; None for anything outside it."""
        u = urlparse(uri)
        try:
            path = Path(unquote(u.path)).resolve().relative_to(self.root).as_posix() if u.scheme == "file" else None
        except ValueError:
            path = None
        if path is None:
            return None
        if path not in self.lines:
            try:
                self.lines[path] = (self.root / path).read_bytes().decode("utf-8", "replace").split("\n")
            except OSError:
                return None
        line = (at or {}).get("line", 0)
        return dict(path=path, line=line + 1, column=(at or {}).get("character", 0) + 1, text=(self.lines[path][line] if line < len(self.lines[path]) else "").strip()[:200])


class Navigator:
    def __init__(self, root: Path, node=None, python_server=None, java_server=None, java_runtime=None, jdk=None):
        self.root, self._servers, self._lock, self._starting = Path(root).resolve(), {}, threading.Lock(), {}
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.reason = sandbox.self_test(self.root / "self-test")
        self.tools = {}
        if node and python_server and Path(python_server).is_file():
            self.tools["python"] = dict(node=str(node), server=str(Path(python_server).resolve()))
        if java_server and java_runtime and glob.glob(f"{java_server}/plugins/org.eclipse.equinox.launcher_*.jar"):
            self.tools["java"] = dict(server=str(Path(java_server).resolve()), runtime=str(Path(java_runtime).resolve()), jdk=str(Path(jdk or java_runtime).resolve()))
        if self.reason:
            self.tools = {}
        elif not self.tools:
            self.reason = "No language server was found."
        atexit.register(self.close)
        threading.Thread(target=self._reap, daemon=True).start()

    def status(self):
        return dict(enabled=bool(self.tools), reason=self.reason, languages=sorted(self.tools))

    def close(self):
        with self._lock:
            servers, self._servers = list(self._servers.values()), {}
        for s in servers:
            sandbox.kill(s.proc)

    def _reap(self):
        while True:
            time.sleep(60)
            with self._lock:
                old = [k for k, s in self._servers.items() if time.monotonic() - s.used > IDLE or s.client.dead]
                for s in [self._servers.pop(k) for k in old]:
                    sandbox.kill(s.proc)

    def _server(self, repo, sha, language):
        key = (str(repo), sha, language)
        with self._lock:
            starting = self._starting.setdefault(key, threading.Lock())
        with starting:
            with self._lock:
                s = self._servers.get(key)
                if s and not s.client.dead:
                    s.used = time.monotonic()
                    return s
                for k in sorted(self._servers, key=lambda k: self._servers[k].used)[:max(0, len(self._servers) - MAX_SERVERS + 1)]:
                    sandbox.kill(self._servers.pop(k).proc)
            s = self._start(Path(repo), sha, language)
            with self._lock:
                self._servers[key] = s
            return s

    def _start(self, repo, sha, language):
        home = self.root / repo.name / sha / language
        source, own = home / "source", home / "own"
        if not source.exists():  # one commit never changes, so its copy is made once
            shutil.rmtree(home, ignore_errors=True)
            git.export(repo, sha, home / "partial", skip=(lambda name: name in BUILD_FILES or name.endswith((".gradle", ".gradle.kts"))) if language == "java" else None)
            (home / "partial").rename(source)
        shutil.rmtree(own, ignore_errors=True)
        own.mkdir()
        tool, log = self.tools[language], open(own / "server.log", "wb")
        if language == "python":
            argv, ro, env, options, grace, wait = [tool["node"], "--max-old-space-size=2048", tool["server"], "--stdio"], [sandbox.runtime(tool["node"]), str(Path(tool["server"]).parent)], None, {}, 0, 60
        else:
            arm = platform.machine() in ("arm64", "aarch64")
            shutil.copytree(Path(tool["server"]) / (("config_mac" if sys.platform == "darwin" else "config_linux") + ("_arm" if arm else "")), own / "configuration")
            argv = [tool["runtime"] + "/bin/java", "-Declipse.application=org.eclipse.jdt.ls.core.id1", "-Dosgi.bundles.defaultStartLevel=4", "-Declipse.product=org.eclipse.jdt.ls.core.product",
                    f"-Djava.io.tmpdir={own}", f"-Duser.home={own}", "-Xmx1G", "-Djava.awt.headless=true", "--add-modules=ALL-SYSTEM", "--add-opens", "java.base/java.util=ALL-UNNAMED", "--add-opens", "java.base/java.lang=ALL-UNNAMED",
                    "-jar", glob.glob(tool["server"] + "/plugins/org.eclipse.equinox.launcher_*.jar")[0], "-configuration", str(own / "configuration"), "-data", str(own / "data")]
            ro, env, grace, wait = [tool["runtime"], tool["jdk"], tool["server"], *(["/usr/libexec/java_home"] if sys.platform == "darwin" else [])], {"JAVA_HOME": tool["runtime"]}, 20, 240
            roots = sorted(p.relative_to(source).as_posix() for p in source.rglob("src/*/java") if p.is_dir())[:200] or ["."]
            options = {"settings": {"java": {  # nothing is imported, built or downloaded: only the source folders are read
                "import": {"maven": {"enabled": False}, "gradle": {"enabled": False, "wrapper": {"enabled": False}}}, "autobuild": {"enabled": False},
                "configuration": {"updateBuildConfiguration": "disabled", "runtimes": [{"name": "JavaSE-21", "path": tool["jdk"], "default": True}]}, "project": {"sourcePaths": roots},
                "jdt": {"ls": {"androidSupport": {"enabled": False}, "protobufSupport": {"enabled": False}, "lombokSupport": {"enabled": False}}}}}}
        proc = sandbox.spawn(argv, ro=[*ro, str(source)], rw=[str(own)], env=env, memory_mb=3072 if language == "java" else 2048, stderr=log)
        log.close()
        s = Server(language, source, proc)
        try:
            s.client.request("initialize", {"processId": None, "rootUri": source.as_uri(), "workspaceFolders": [{"uri": source.as_uri(), "name": "project"}], "capabilities": CAPABILITIES, "initializationOptions": options}, wait)
            s.client.notify("initialized", {})
            if not s.ready.wait(wait):
                raise Unavailable("The language server did not finish reading the project.")
        except Unavailable:
            sandbox.kill(proc)
            raise
        s.settled = time.monotonic() + grace  # the Java server may still find nothing for a moment after it reports ready
        return s

    def ask(self, repo, sha, language, op, path=None, line=None, column=None, query=None):
        s = self._server(repo, sha, language)
        while True:
            found = self._ask(s, op, path, line, column, query)
            if found or op == "hover" or time.monotonic() > s.settled:
                return found
            time.sleep(0.5)

    def _ask(self, s, op, path, line, column, query):
        c = s.client
        if op == "symbols":
            found = [dict(name=x["name"], kind=KINDS.get(x.get("kind"), ""), container=x.get("containerName") or "", **at)
                     for x in c.request("workspace/symbol", {"query": query}) or [] if (at := s.place(x["location"]["uri"], (x["location"].get("range") or {}).get("start")))]
            return found[:MAX_RESULTS]
        doc = s.open(path)
        if op == "outline":
            out = []

            def walk(items, depth):
                for x in items or []:
                    start = (x.get("selectionRange") or x.get("range") or x.get("location", {}).get("range") or {}).get("start", {})
                    if x.get("kind") in KINDS and x["kind"] != 13:  # local variables and packages would bury the rest
                        out.append(dict(name=x["name"], kind=KINDS[x["kind"]], line=start.get("line", 0) + 1, column=start.get("character", 0) + 1, depth=depth))
                    walk(x.get("children"), depth + 1)
            walk(c.request("textDocument/documentSymbol", {"textDocument": doc}), 0)
            return out[:MAX_RESULTS * 4]
        at = {"textDocument": doc, "position": {"line": line - 1, "character": column - 1}}
        if op == "hover":
            r = (c.request("textDocument/hover", at) or {}).get("contents")
            parts = r if isinstance(r, list) else [r]
            return "\n\n".join(p if isinstance(p, str) else (p or {}).get("value", "") for p in parts).strip()[:4000]
        if op == "callers":
            items = c.request("textDocument/prepareCallHierarchy", at)
            calls = c.request("callHierarchy/incomingCalls", {"item": items[0]}) if items else []
            places = [(x["from"]["uri"], x["from"]["selectionRange"]["start"], x["from"]["name"]) for x in calls or []]
        else:
            r = c.request("textDocument/" + op, {**at, **({"context": {"includeDeclaration": False}} if op == "references" else {})})
            places = [(x.get("uri") or x["targetUri"], (x.get("range") or x["targetSelectionRange"])["start"], None) for x in (r if isinstance(r, list) else [r] if r else [])]
        inside = [dict(name=name, **p) if name else p for uri, start, name in places if (p := s.place(uri, start))]
        return dict(places=sorted(inside, key=lambda p: (p["path"], p["line"]))[:MAX_RESULTS], total=len(inside), outside=len(places) - len(inside))
