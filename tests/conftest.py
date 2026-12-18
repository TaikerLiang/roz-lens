import glob
import os
import shutil
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
import uvicorn

from review_workbench.__main__ import STATIC, build
from review_workbench.api import create_app

PROJECT = "acme/payments/checkout-service"


# Language servers for the navigation tests. Java needs RW_JAVA_SERVER (an Eclipse JDT language server), RW_JAVA_RUNTIME and optionally RW_JDK.
TOOLS = dict(node=shutil.which("node"), python_server=STATIC.parent / "node_modules/pyright/langserver.index.js",
             java_server=os.environ.get("RW_JAVA_SERVER"), java_runtime=os.environ.get("RW_JAVA_RUNTIME"), jdk=os.environ.get("RW_JDK"))


class App:
    """The real application on a real port, against the synthetic GitLab."""

    def __init__(self, home, **options):
        if options.get("navigation") is True:
            options["navigation"] = TOOLS
        self.service, self.codes = build(Path(home), demo=True, **options), []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.app = create_app(self.service, self.port, self.codes.append, STATIC if (STATIC / "index.html").exists() else None)
        self.server = uvicorn.Server(uvicorn.Config(self.app, log_level="error", access_log=False, timeout_graceful_shutdown=1))
        self.thread = threading.Thread(target=lambda: self.server.run(sockets=[self.sock]), daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.01)

    @contextmanager
    def client(self):
        with httpx.Client(base_url=self.url, headers={"Origin": self.url}, timeout=30) as c:
            c.headers["X-CSRF-Token"] = c.post("/api/session", json={"code": self.codes[-1]}).json()["csrf"]
            yield c

    def stop(self):
        if self.service.navigator:
            self.service.navigator.close()
        if not self.thread.is_alive():
            return
        self.server.should_exit = True
        self.thread.join(5)
        self.service.demo.close()


@pytest.fixture
def start(tmp_path):
    apps = []

    def _start(home=tmp_path / "home", **options):
        apps.append(App(home, **options))
        return apps[-1]
    yield _start
    for a in apps:
        a.stop()


@pytest.fixture
def app(start):
    return start()


@pytest.fixture
def api(app):
    with app.client() as c:
        yield c


@pytest.fixture
def rev(api):
    return api.post("/api/open", json={"project": PROJECT, "iid": 42}).json()["revision"]


def make_repo(tmp, commits):
    """A repository from a list of {path: bytes | str | None}. Returns (path, [sha, ...])."""
    r = tmp / "r"
    r.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           **{f"GIT_{a}_{b}": v for a in ("AUTHOR", "COMMITTER") for b, v in (("NAME", "t"), ("EMAIL", "t@example.invalid"))}}

    def run(*a):
        return subprocess.run(["git", "-C", str(r), *a], env=env, check=True, capture_output=True, text=True).stdout.strip()
    run("init", "-q", "-b", "main")
    shas = []
    for files in commits:
        for p, content in files.items():
            f = r / p
            if content is None:
                f.unlink()
            else:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(content.encode() if isinstance(content, str) else content)
        run("add", "-A")
        run("commit", "-q", "--allow-empty", "-m", "c")
        shas.append(run("rev-parse", "HEAD"))
    return r, shas, run


def chromium():
    home = os.path.expanduser("~")
    known = [os.environ.get("RW_CHROMIUM"), *sorted(glob.glob(home + "/Library/Caches/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell"), reverse=True),
             *sorted(glob.glob(home + "/.cache/ms-playwright/chromium-*/chrome-linux*/chrome"), reverse=True), shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("chromium-browser"),
             "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    return next((c for c in known if c and Path(c).exists()), None)


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright
    if not chromium():
        pytest.skip("no Chrome or Chromium found; set RW_CHROMIUM")
    if not (STATIC / "index.html").exists():
        pytest.skip("the interface is not built")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=chromium())
        yield b
        b.close()


@pytest.fixture
def visit(browser):
    """Opens the app signed in. Fails the test on any console error, blocked resource or request to another server."""
    pages = []

    def _visit(app, **options):
        page = browser.new_context(viewport={"width": 1440, "height": 900}, **options).new_page()
        page.problems = []
        page.on("pageerror", lambda e: str(e) != "Canceled" and page.problems.append(str(e)))  # Monaco cancels pending work on dispose
        page.on("console", lambda m: m.type == "error" and page.problems.append(m.text))
        page.on("request", lambda r: None if r.url.startswith((app.url, "data:", "blob:")) else page.problems.append("external: " + r.url))
        pages.append(page)
        page.goto(app.url)
        page.fill("#code", app.codes[-1])
        page.get_by_role("button", name="Continue").click()
        page.get_by_label("Open a merge request").wait_for()
        return page
    yield _visit
    for p in pages:
        p.context.close()
    assert [x for p in pages for x in p.problems] == []
