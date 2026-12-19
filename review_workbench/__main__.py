import argparse
import os
import shutil
import socket
from pathlib import Path

import uvicorn

from .api import create_app
from .credentials import TokenStore, secure_backend
from .db import Database
from .git import GitStore
from .maintenance import backup, cleanup, exclusive
from .navigation import Navigator
from .service import Service

STATIC = Path(__file__).resolve().parent.parent / "frontend" / "dist"


def build(home: Path, demo=False, new_revision=False, ca_file=None, navigation=None, ai_keys=None):
    """navigation: None to leave code navigation off, or where its language servers are (see Navigator)."""
    if demo:
        home = home / "demo"
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(home, 0o700)
    db = Database(home / "review.db")
    navigator = Navigator(home / "navigation", **navigation) if navigation is not None else None
    if not demo:
        return Service(db, GitStore(home / "repositories"), TokenStore(secure_backend()), ca_file, navigator=navigator, ai_keys=ai_keys)
    from .demo import PROJECT, TOKEN, Demo
    tokens = TokenStore(None)  # the demo never touches the system credential store
    tokens.set("demo", TOKEN, remember=False)
    service = Service(db, GitStore(home / "repositories", protocol="file"), tokens, ca_file, demo=Demo(home, new_revision), navigator=navigator, ai_keys=ai_keys)
    with db.write() as c:
        c.execute("INSERT OR IGNORE INTO repository(instance, project) VALUES('demo', ?)", (PROJECT,))
    return service


def main():
    p = argparse.ArgumentParser(prog="workbench", description="Personal code review workbench for GitLab. Runs on this computer only.")
    p.add_argument("--demo", action="store_true", help="use built-in synthetic data; contacts no server")
    p.add_argument("--demo-new-revision", action="store_true", help="like --demo, after someone pushed a new commit to !42")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--home", type=Path, default=Path.home() / ".review-workbench", help="where drafts and repositories are kept")
    p.add_argument("--ca-file", help="company CA certificate, if GitLab needs one")
    p.add_argument("--navigation", action="store_true", help="go to definition, references and more, through sandboxed language servers (off by default)")
    p.add_argument("--java-server", type=Path, metavar="DIR", help="with --navigation: an Eclipse JDT language server installation")
    p.add_argument("--java-runtime", type=Path, metavar="DIR", help="with --navigation: the Java installation that runs the Java server (default: JAVA_HOME)")
    p.add_argument("--jdk", type=Path, metavar="DIR", help="with --navigation: the JDK your projects are written for (default: the Java runtime)")
    p.add_argument("--backup", type=Path, metavar="FILE", help="copy drafts, progress and settings to FILE, then exit")
    p.add_argument("--cleanup", action="store_true", help="show which downloaded repositories can be deleted, then exit")
    p.add_argument("--older-than", type=int, metavar="DAYS", help="with --cleanup: also repositories not opened for this many days")
    p.add_argument("--yes", action="store_true", help="with --cleanup: delete what was shown")
    a = p.parse_args()
    demo, home = a.demo or a.demo_new_revision, a.home.expanduser()
    data = home / "demo" if demo else home
    if a.backup or a.cleanup:
        if not (data / "review.db").exists():
            raise SystemExit(f"There is no Review Workbench data in {data}.")
        if a.backup:
            backup(data / "review.db", a.backup.expanduser())
            return print(f"Saved to {a.backup}. It holds drafts, progress and settings, and no token.")
        with exclusive(data):
            return cleanup(Database(data / "review.db"), GitStore(data / "repositories"), a.older_than, a.yes)
    if not (STATIC / "index.html").exists():
        raise SystemExit("The interface has not been built yet. See 'Set up' in README.md.")
    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", a.port))
    except OSError:
        raise SystemExit(f"Port {a.port} is already in use. Try --port {a.port + 1}.") from None
    data.mkdir(parents=True, exist_ok=True, mode=0o700)
    with exclusive(data):
        serve(a, sock, demo, home)


def serve(a, sock, demo, home):
    tools = None
    if a.navigation:
        runtime = a.java_runtime or (os.environ.get("JAVA_HOME") and Path(os.environ["JAVA_HOME"]))
        tools = dict(node=shutil.which("node"), python_server=STATIC.parent / "node_modules" / "pyright" / "langserver.index.js", java_server=a.java_server, java_runtime=runtime, jdk=a.jdk)
    # Model keys go to the secure store in demo mode too: the demo's GitLab is synthetic, a model is not.
    service = build(home, demo, a.demo_new_revision, a.ca_file, tools, TokenStore(secure_backend()) if demo else None)
    print(f"\n  Review Workbench{' (demo data)' if demo else ''}\n  Open  http://127.0.0.1:{a.port}", flush=True)
    if a.navigation:
        state = service.navigation()
        print("  Code navigation: " + (", ".join(state["languages"]) if state["enabled"] else "off. " + state["reason"]), flush=True)
        for language, problem in state["problems"].items() if state["enabled"] else ():
            print(f"  No {language} navigation. {problem}", flush=True)
    print(flush=True)
    app = create_app(service, a.port, lambda code: print(f"  Access code: {code[:4]}-{code[4:]}  (works once)", flush=True), STATIC)
    uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, server_header=False, timeout_graceful_shutdown=2)).run(sockets=[sock])


if __name__ == "__main__":
    main()
