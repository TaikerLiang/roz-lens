import argparse
import os
import shutil
import socket
from contextlib import nullcontext
from pathlib import Path

import uvicorn

from .api import create_app
from .credentials import SECRETS, TokenStore, copy_from_keychain, secure_backend, tighten
from .db import Database
from .git import GitStore
from .maintenance import backup, cleanup, exclusive
from .navigation import Navigator
from .service import Service

STATIC = Path(__file__).resolve().parent.parent / "frontend" / "dist"


def build(home: Path, demo=False, new_revision=False, ca_file=None, navigation=None):
    """navigation: None to leave code navigation off, or where its language servers are (see Navigator)."""
    secrets = TokenStore(home / SECRETS)  # in the top folder, also for the demo: its GitLab is synthetic, a model is not
    if demo:
        home = home / "demo"
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(home, 0o700)
    db = Database(home / "review.db")
    navigator = Navigator(home / "navigation", **navigation) if navigation is not None else None
    if not demo:
        return Service(db, GitStore(home / "repositories"), secrets, ca_file, navigator=navigator)
    from .demo import PROJECT, TOKEN, Demo
    tokens = TokenStore()  # the demo's GitLab token is held in memory only
    tokens.set("demo", TOKEN, remember=False)
    service = Service(db, GitStore(home / "repositories", protocol="file"), tokens, ca_file, demo=Demo(home, new_revision), navigator=navigator, ai_keys=secrets)
    with db.write() as c:
        c.execute("INSERT OR IGNORE INTO repository(instance, project) VALUES('demo', ?)", (PROJECT,))
    return service


def default_home(new, old):
    """~/.roz-lens. Earlier versions used ~/.review-workbench, which is renamed the first time (AD-27)."""
    if not old.is_dir():
        return new
    if new.exists():
        print(f"  Using {new}. {old} was left alone; delete it when you no longer need it.", flush=True)
        return new
    try:
        with exclusive(old), (exclusive(old / "demo") if (old / "demo").is_dir() else nullcontext()):
            old.rename(new)
    except SystemExit:
        raise SystemExit(f"Roz Lens is running with {old}. Stop it first, so that the folder can be renamed to {new}.") from None
    except OSError as e:
        raise SystemExit(f"{old} could not be renamed to {new} ({e.strerror}). Rename it yourself, or start with --home {old}.") from None
    print(f"  Moved {old} to {new}.", flush=True)
    return new


def main():
    p = argparse.ArgumentParser(prog="workbench", description="Personal code review workbench for GitLab. Runs on this computer only.")
    p.add_argument("--demo", action="store_true", help="use built-in synthetic data; contacts no server")
    p.add_argument("--demo-new-revision", action="store_true", help="like --demo, after someone pushed a new commit to !42")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--home", type=Path, help="where drafts, repositories and saved tokens are kept (default: ~/.roz-lens)")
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
    demo, home = a.demo or a.demo_new_revision, a.home.expanduser() if a.home else default_home(Path.home() / ".roz-lens", Path.home() / ".review-workbench")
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
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    data.mkdir(exist_ok=True, mode=0o700)
    with exclusive(data):
        serve(a, sock, demo, home)


def serve(a, sock, demo, home):
    tools = None
    if a.navigation:
        runtime = a.java_runtime or (os.environ.get("JAVA_HOME") and Path(os.environ["JAVA_HOME"]))
        tools = dict(node=shutil.which("node"), python_server=STATIC.parent / "node_modules" / "pyright" / "langserver.index.js", java_server=a.java_server, java_runtime=runtime, jdk=a.jdk)
    secrets = home / SECRETS
    if not secrets.exists():  # once: what earlier versions saved in the system keychain
        copied, failed = copy_from_keychain(secrets, home, secure_backend())
        if copied or failed:
            print(f"  {copied} tokens and keys saved in the system keychain were copied to {secrets}. The keychain still has them; README.md says how to remove them."
                  + (f" {failed} could not be read: enter them again in Settings." if failed else ""), flush=True)
    if tighten(secrets):
        print(f"  {secrets} could be read by others. It is now readable by you only.", flush=True)
    service = build(home, demo, a.demo_new_revision, a.ca_file, tools)
    print(f"\n  Review Workbench{' (demo data)' if demo else ''}\n  Open  http://127.0.0.1:{a.port}", flush=True)
    if a.navigation:
        state = service.navigation()
        print("  Code navigation: " + (", ".join(state["languages"]) if state["enabled"] else "off. " + state["reason"]), flush=True)
        for language, problem in state["problems"].items() if state["enabled"] else ():
            print(f"  No {language} navigation. {problem}", flush=True)
    print(flush=True)
    app = create_app(service, a.port, STATIC)
    uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, server_header=False, timeout_graceful_shutdown=2)).run(sockets=[sock])


if __name__ == "__main__":
    main()
