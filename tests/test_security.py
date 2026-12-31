"""The local API answers only this app's own page: no other website, host name or origin."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from conftest import PROJECT

from test_ai import KEY

from review_workbench import credentials, maintenance
from review_workbench.db import Database
from review_workbench.demo import TOKEN

ROOT = Path(__file__).resolve().parent.parent


def test_forged_requests(app, api):
    get = lambda **h: httpx.get(app.url + "/api/recent", cookies=dict(api.cookies), headers=h).status_code  # noqa: E731
    put = lambda **h: httpx.delete(app.url + "/api/drafts/999", cookies=dict(api.cookies), headers={k: v for k, v in h.items() if v}).status_code  # noqa: E731
    token = api.headers["X-CSRF-Token"]
    assert get() == 200 and put(Origin=app.url, **{"X-CSRF-Token": token}) == 404
    assert get(Host="evil.example") == get(Host=f"localhost:{app.port}") == get(Origin="http://evil.example") == get(Origin="null") == get(**{"Sec-Fetch-Site": "cross-site"}) == 403
    assert put(Origin=None, **{"X-CSRF-Token": token}) == put(Origin="http://evil.example", **{"X-CSRF-Token": token}) == put(Origin=app.url) == put(Origin=app.url, **{"X-CSRF-Token": "x"}) == 403
    assert httpx.get(app.url + "/api/recent").status_code == 401
    assert httpx.get(app.url + "/", headers={"Host": "evil.example"}).status_code == 403


def test_every_route_needs_a_session(app):
    routes = [(m, re.sub(r"\{.*?\}", "1", r.path)) for r in app.app.routes if hasattr(r, "methods") for m in r.methods if r.path != "/api/session"]
    assert len(routes) > 25
    for method, path in routes:
        assert httpx.request(method, app.url + path, headers={"Origin": app.url}).status_code == 401, (method, path)


def test_only_the_apps_own_page_gets_a_session(app):
    """AD-23: no code is asked for, so what keeps other websites out is that they cannot start or use a session."""
    post = lambda **h: httpx.post(app.url + "/api/session", headers=h)  # noqa: E731
    for refused in ({}, {"Origin": "http://evil.example"}, {"Origin": "null"}, {"Origin": f"http://localhost:{app.port}"}, {"Origin": "http://127.0.0.1:1"},
                    {"Origin": app.url, "Host": "evil.example"}, {"Origin": app.url, "Sec-Fetch-Site": "cross-site"}, {"Origin": app.url, "Sec-Fetch-Site": "same-site"}):
        r = post(**refused)
        assert r.status_code == 403 and "set-cookie" not in r.headers and "csrf" not in r.json(), refused
    r = post(Origin=app.url)
    cookie = r.headers["set-cookie"].lower()
    assert r.status_code == 200 and "httponly" in cookie and "samesite=strict" in cookie and "access-control-allow-origin" not in r.headers
    assert httpx.get(app.url + "/api/session").json() == {"csrf": None}  # the token is given only with the cookie
    assert httpx.get(app.url + "/api/session", cookies=dict(r.cookies)).json() == r.json()
    app.app.state.access.renew()  # a restart: sessions from before it end
    assert httpx.get(app.url + "/api/recent", cookies=dict(r.cookies)).status_code == 401


def test_limits_and_headers(app, api):
    assert api.post("/api/open", content=b"x" * (1 << 20 | 1)).status_code == 413
    assert api.post("/api/open", content=iter([b"{}"])).status_code == 413  # no declared length
    assert api.post("/api/revisions/1/drafts", json={"body": "  "}).status_code == 422
    h = api.get("/").headers
    assert "default-src 'none'" in h["content-security-policy"] and "http" not in h["content-security-policy"] and h["x-content-type-options"] == "nosniff"
    for path in ("/../pyproject.toml", "/%2e%2e/pyproject.toml", "/..%2fpyproject.toml", "/docs", "/openapi.json"):
        assert api.get(path).status_code == 404


def test_brand_assets_are_served_locally(app):
    if not (ROOT / "frontend/dist/index.html").exists():
        pytest.skip("the interface is not built")
    page = httpx.get(app.url + "/").text
    assert "<title>Roz Lens</title>" in page
    for name, kind in (("favicon.ico", "icon"), ("roz-lens-favicon.svg", "image/svg+xml"), ("roz-lens-icon.svg", "image/svg+xml")):
        r = httpx.get(f"{app.url}/{name}")
        assert r.status_code == 200 and kind in r.headers["content-type"] and r.content == (ROOT / "frontend/public" / name).read_bytes(), name
        assert name.endswith(".ico") or not re.search(r"<script|<image|<foreignObject|\bon\w+=|href=\"[^#]|url\([^#]", r.text), name  # draws only with what is in the file
    ico = (ROOT / "frontend/public/favicon.ico").read_bytes()
    assert [ico[6 + 16 * i] for i in range(ico[4])] == [16, 32, 48]
    for name in re.findall(r"!\[[^]]*\]\(([^)]+)\)", (ROOT / "README.md").read_text()):
        assert (ROOT / name).is_file(), name


def test_errors_reveal_nothing(app, api, monkeypatch):
    monkeypatch.setattr(app.service, "recent", lambda: 1 / 0)
    r = api.get("/api/recent")
    assert r.status_code == 500 and r.json() == {"error": "internal", "message": "Something went wrong in Roz Lens."}


def test_secrets_are_only_in_secrets_json(app, api, rev, tmp_path, capfd):
    """AD-27: a remembered key is in secrets.json (0600, in a 0700 folder) and nowhere else: not in the database, repositories, logs or a backup,
    not in any answer and not in what is printed. The demo's GitLab token is never written anywhere."""
    assert api.put("/api/ai/models/fast", json={"address": "https://models.example.invalid/v1", "model": "m", "key": KEY, "remember": True}).status_code == 204
    for path in ("/api/status", "/api/recent", f"/api/revisions/{rev}", f"/api/revisions/{rev}/discussions", "/api/preferences", "/api/ai/models"):
        text = api.get(path).text
        assert TOKEN not in text and KEY not in text, path
    app.service.demo.overrides[f"/projects/{PROJECT}/merge_requests/42/discussions"] = 401
    assert TOKEN not in api.get(f"/api/revisions/{rev}/discussions").text
    home = tmp_path / "home"
    maintenance.backup(home / "demo/review.db", home / "backup.db")
    out = repr(app.service.client()) + repr(app.service.ai_keys) + "".join(capfd.readouterr())
    assert TOKEN not in out and KEY not in out
    assert [p for p in home.rglob("*") if p.is_file() and TOKEN.encode() in p.read_bytes()] == []
    assert [p.relative_to(home) for p in home.rglob("*") if p.is_file() and KEY.encode() in p.read_bytes()] == [Path(credentials.SECRETS)]
    assert json.loads((home / credentials.SECRETS).read_text()) == {"ai:fast": KEY}
    assert (home / credentials.SECRETS).stat().st_mode & 0o777 == 0o600 and home.stat().st_mode & 0o777 == 0o700
    assert (home / "demo").stat().st_mode & 0o77 == 0 and (home / "demo/review.db").stat().st_mode & 0o77 == 0


def test_a_saved_key_survives_a_restart_and_an_unticked_one_does_not(tmp_path):
    from review_workbench.__main__ import build
    home = tmp_path / "home"
    s = build(home, demo=True)
    s.save_ai_model("kept", "https://models.example.invalid/v1", "m", KEY, remember=True)
    s.save_ai_model("this-run", "https://models.example.invalid/v1", "m", KEY + "2", remember=False)
    assert [m["key"] for m in s.ai_models()["models"]] == [True, True] and json.loads((home / credentials.SECRETS).read_text()) == {"ai:kept": KEY}
    s.demo.close()
    again = build(home, demo=True)
    assert {m["name"]: m["key"] for m in again.ai_models()["models"]} == {"kept": True, "this-run": False}
    again.save_ai_model("kept", "https://models.example.invalid/v1", "m", KEY, remember=False)  # unticked later: removed from the file
    assert json.loads((home / credentials.SECRETS).read_text()) == {}
    again.save_ai_model("kept", "https://models.example.invalid/v1", "m", KEY, remember=True)
    again.delete_ai_model("kept")
    assert json.loads((home / credentials.SECRETS).read_text()) == {}
    again.demo.close()


class Keyring:
    def __init__(self, broken=False):
        self.kept, self.broken = {}, broken

    def set_password(self, s, u, p):
        raise AssertionError("the keychain is never written")

    def get_password(self, s, u):
        if self.broken:
            raise RuntimeError("locked")
        return self.kept.get((s, u))

    def delete_password(self, s, u):
        raise AssertionError("the keychain is left as it is")


def test_token_store(tmp_path):
    path = tmp_path / "home" / credentials.SECRETS
    path.parent.mkdir(mode=0o700)
    s = credentials.TokenStore(path)
    assert s.set("i", "tok", remember=False) is False and not path.exists() and s.get("i") == "tok"  # this run only
    assert credentials.TokenStore(path).get("i") is None
    assert s.set("i", "tok", remember=True) is True and credentials.TokenStore(path).get("i") == "tok" and path.stat().st_mode & 0o777 == 0o600
    assert s.set("j", "other", remember=True) and json.loads(path.read_text()) == {"i": "tok", "j": "other"}
    assert s.clear("i") and s.get("i") is None and json.loads(path.read_text()) == {"j": "other"}
    memory = credentials.TokenStore()
    assert memory.set("i", "tok", remember=True) is False and memory.get("i") == "tok" and memory.clear("i") and memory.get("i") is None
    assert sorted(p.name for p in path.parent.iterdir()) == [credentials.SECRETS]  # no temporary file is left behind


def test_secrets_file_is_written_atomically_and_private_from_the_start(tmp_path, monkeypatch):
    path = tmp_path / credentials.SECRETS
    tmp_path.chmod(0o700)
    credentials.TokenStore(path).set("i", "old", remember=True)
    seen, replace = [], credentials.os.replace

    def replacing(source, target):
        seen.append(Path(source).stat().st_mode & 0o777)
        return replace(source, target)
    monkeypatch.setattr(credentials.os, "replace", replacing)
    umask = os.umask(0)  # even with a permissive umask
    try:
        credentials.TokenStore(path).set("i", "new", remember=True)
    finally:
        os.umask(umask)
    assert seen == [0o600] and path.stat().st_mode & 0o777 == 0o600
    monkeypatch.setattr(credentials.os, "replace", lambda s, t: 1 / 0)  # a failure halfway leaves the old file whole
    assert credentials.TokenStore(path).set("i", "newer", remember=True) is False
    assert json.loads(path.read_text()) == {"i": "new"} and sorted(p.name for p in tmp_path.iterdir()) == [credentials.SECRETS]


def test_changes_at_the_same_time_are_all_kept(tmp_path):
    """The app and the demo can run side by side with one secrets.json: each change reads and writes under a lock, so none is lost."""
    import threading
    path = tmp_path / credentials.SECRETS
    tmp_path.chmod(0o700)
    stores = [credentials.TokenStore(path) for _ in range(8)]
    threads = [threading.Thread(target=lambda s=s, i=i: [s.set(f"ai:{i}-{n}", "k", remember=True) for n in range(5)]) for i, s in enumerate(stores)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(json.loads(path.read_text())) == 40


def test_open_permissions_are_tightened(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    path = home / credentials.SECRETS
    path.write_text(json.dumps({"ai:x": KEY}))
    home.chmod(0o755)
    path.chmod(0o644)
    assert credentials.tighten(path) is True and path.stat().st_mode & 0o777 == 0o600 and home.stat().st_mode & 0o777 == 0o700
    assert credentials.tighten(path) is False
    path.chmod(0o640)
    home.chmod(0o750)
    assert credentials.TokenStore(path).get("ai:x") == KEY and path.stat().st_mode & 0o777 == 0o600 and home.stat().st_mode & 0o777 == 0o700  # reading tightens too


def test_an_unreadable_secrets_file_is_never_overwritten(tmp_path):
    path = tmp_path / credentials.SECRETS
    for broken in ("not json " + KEY, '["a list"]', '{"i": 1}'):
        path.write_text(broken)
        s = credentials.TokenStore(path)
        assert s.get("i") is None and s.set("i", "tok", remember=True) is False and s.get("i") == "tok" and not s.clear("i")
        assert path.read_text() == broken
    with pytest.raises(ValueError) as e:
        credentials._read(path)
    assert KEY not in str(e.value)


def test_stored_token_is_replaced_or_reported(app, api, tmp_path, monkeypatch):
    path = tmp_path / "home" / credentials.SECRETS
    app.service.tokens = credentials.TokenStore(path)
    app.service.tokens.set("demo", "older-token", remember=True)
    assert api.put("/api/token", json={"token": TOKEN, "remember": False}).json() == {"saved": False} and "older-token" not in path.read_text()
    assert credentials.TokenStore(path).get("demo") is None and api.get("/api/status").json()["token"]
    app.service.tokens.set("demo", "older-token", remember=True)
    monkeypatch.setattr(credentials, "_write", lambda path, saved: 1 / 0)
    r = api.delete("/api/token").json()
    assert r["error"] == "token_kept" and "secrets.json" in r["message"] and "older-token" not in str(r)


def test_only_named_secure_stores(monkeypatch):
    monkeypatch.setattr(credentials.importlib, "import_module", lambda name: (_ for _ in ()).throw(ImportError))
    assert credentials.secure_backend() is None
    assert {m for m, _ in credentials.SECURE} == {"keyring.backends.macOS", "keyring.backends.SecretService", "keyring.backends.kwallet"}


def test_keychain_entries_are_copied_once(tmp_path):
    """Upgrading from a version that used the system keychain: what is there is copied to secrets.json once; the keychain is not changed."""
    from review_workbench.db import Database
    home = tmp_path / "home"
    (home / "demo").mkdir(parents=True)
    db, demo = Database(home / "review.db"), Database(home / "demo/review.db")
    with db.write() as c:
        c.execute("INSERT INTO setting VALUES('gitlab', ?)", (json.dumps({"url": "https://gitlab.example.com", "ssh_host": "gitlab.example.com"}),))
        c.execute("INSERT INTO ai_model(name, address, model, created_at) VALUES('fast', 'https://models.example.invalid/v1', 'm', 'now'), ('no key', 'https://models.example.invalid/v1', 'm', 'now')")
    with demo.write() as c:
        c.execute("INSERT INTO ai_model(name, address, model, created_at) VALUES('demo model', 'https://models.example.invalid/v1', 'm', 'now')")
    ring = Keyring()
    ring.kept = {("review-workbench", "https://gitlab.example.com"): TOKEN, ("review-workbench", "ai:fast"): KEY, ("review-workbench", "ai:demo model"): KEY + "d",
                 ("other-app", "ai:fast"): "not ours"}
    before, path = dict(ring.kept), home / credentials.SECRETS
    assert credentials.copy_from_keychain(path, home, ring) == (3, 0)
    assert json.loads(path.read_text()) == {"https://gitlab.example.com": TOKEN, "ai:fast": KEY, "ai:demo model": KEY + "d"} and ring.kept == before
    assert path.stat().st_mode & 0o777 == 0o600
    credentials.TokenStore(path).clear("ai:fast")  # forgotten after the copy: it does not come back
    assert credentials.copy_from_keychain(path, home, ring) == (0, 0) and "ai:fast" not in json.loads(path.read_text())
    path.write_text(json.dumps({"ai:fast": "entered since"}))  # a value already in the file is never replaced
    assert credentials.copy_from_keychain(path, home, ring) == (0, 0) and json.loads(path.read_text()) == {"ai:fast": "entered since"}
    path.unlink()  # deleting all saved secrets: the keychain's old entries do not come back
    assert credentials.copy_from_keychain(path, home, ring) == (0, 0) and not path.exists()
    (home / credentials.COPIED).unlink()
    assert credentials.copy_from_keychain(path, home, Keyring(broken=True)) == (0, 4) and json.loads(path.read_text()) == {}
    path.unlink(), (home / credentials.COPIED).unlink()
    assert credentials.copy_from_keychain(path, home, None) == (0, 0) and json.loads(path.read_text()) == {}  # no keychain, as on Ubuntu
    assert (home / credentials.COPIED).stat().st_mode & 0o777 == 0o600


def test_keychain_copy_with_a_relative_home(tmp_path, monkeypatch):
    """Regression (PR #30 review): `--home data` made the read-only database address fail, and the app did not start."""
    from review_workbench.db import Database
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    with Database(tmp_path / "data/review.db").write() as c:
        c.execute("INSERT INTO ai_model(name, address, model, created_at) VALUES('fast', 'https://models.example.invalid/v1', 'm', 'now')")
    ring = Keyring()
    ring.kept = {("review-workbench", "ai:fast"): KEY}
    assert credentials.copy_from_keychain(Path("data") / credentials.SECRETS, Path("data"), ring) == (1, 0)
    assert json.loads((tmp_path / "data" / credentials.SECRETS).read_text()) == {"ai:fast": KEY}


def test_keychain_copy_waits_for_another_start(tmp_path):
    """Regression (PR #30 review): the app and the demo starting together could both copy, and the later copy overwrote a key saved meanwhile."""
    import fcntl
    import threading
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    path, ring, done = home / credentials.SECRETS, Keyring(), []
    ring.kept = {("review-workbench", "ai:fast"): "from the keychain"}
    folder = os.open(home, os.O_RDONLY)
    fcntl.flock(folder, fcntl.LOCK_EX)  # the other start, in the middle of its copy
    try:
        copying = threading.Thread(target=lambda: done.append(credentials.copy_from_keychain(path, home, ring)))
        copying.start()
        copying.join(0.3)
        assert copying.is_alive() and not path.exists()
        path.write_text(json.dumps({"ai:new": "saved since"}))
    finally:
        os.close(folder)
    copying.join(5)
    assert done == [(0, 0)] and json.loads(path.read_text()) == {"ai:new": "saved since"}


def test_setup_with_a_real_style_server(tmp_path, app):
    """The non-demo path: address, token check, then repositories, with the token saved in a secrets file."""
    from review_workbench.db import Database
    from review_workbench.git import GitStore
    from review_workbench.service import AppError, Service
    path, demo = tmp_path / credentials.SECRETS, app.service.demo
    s = Service(Database(tmp_path / "x.db"), GitStore(tmp_path / "g"), credentials.TokenStore(path))
    with pytest.raises(AppError, match="Set the GitLab address first"):
        s.set_token("t" * 20, True)
    s.configure(demo.url, "gitlab.demo.example")
    demo.overrides["/personal_access_tokens/self"] = {"scopes": ["read_user"]}
    with pytest.raises(Exception, match="token_missing_scope"):
        s.set_token(TOKEN, True)
    assert not path.exists() and not s.status()["token"]
    del demo.overrides["/personal_access_tokens/self"]
    assert s.set_token(TOKEN, True) == {"saved": True} and s.add_repository(PROJECT)[0]["project"] == PROJECT
    assert TOKEN.encode() not in (tmp_path / "x.db").read_bytes() and json.loads(path.read_text()) == {demo.url: TOKEN}
    s.configure(demo.url, "other.example")
    with pytest.raises(AppError, match="different host"):
        s.open_mr(PROJECT, 42)


def run_main(home, *args):
    """The command line with HOME set to a test folder, so that the real data folder is never seen."""
    env = {**os.environ, "HOME": str(home)}
    return subprocess.run([sys.executable, "-m", "review_workbench", *map(str, args)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)


def test_the_data_folder_is_renamed_once(tmp_path, capsys):
    from review_workbench.__main__ import default_home
    new, old = tmp_path / ".roz-lens", tmp_path / ".review-workbench"
    assert default_home(new, old) == new and not new.exists() and not old.exists()  # a new installation: made later, by the app
    (old / "demo").mkdir(parents=True)
    (old / "review.db").write_text("drafts")
    (old / credentials.SECRETS).write_text("{}")
    assert default_home(new, old) == new and not old.exists() and (new / "review.db").read_text() == "drafts" and (new / "demo").is_dir()
    assert capsys.readouterr().out.strip() == f"Moved {old} to {new}."
    old.mkdir()
    (old / "review.db").write_text("older")
    assert default_home(new, old) == new and (old / "review.db").read_text() == "older" and (new / "review.db").read_text() == "drafts"  # both: the old one is left alone
    assert "was left alone" in capsys.readouterr().out


def test_the_data_folder_is_not_renamed_while_in_use(tmp_path):
    from review_workbench.__main__ import default_home
    new, old = tmp_path / ".roz-lens", tmp_path / ".review-workbench"
    (old / "demo").mkdir(parents=True)
    for running in (old, old / "demo"):
        with maintenance.exclusive(running), pytest.raises(SystemExit, match="Stop it first"):
            default_home(new, old)
        assert old.is_dir() and not new.exists()


def test_the_command_line_renames_only_the_default_folder(tmp_path):
    old = tmp_path / ".review-workbench"
    (old / "demo").mkdir(parents=True)
    Database(old / "demo/review.db")
    given = run_main(tmp_path, "--demo", "--home", old, "--backup", tmp_path / "a.db")
    assert given.returncode == 0 and "Moved" not in given.stdout and old.is_dir() and not (tmp_path / ".roz-lens").exists()  # --home is used as given
    default = run_main(tmp_path, "--demo", "--backup", tmp_path / "b.db")
    assert default.returncode == 0 and "Moved" in default.stdout and not old.exists() and (tmp_path / ".roz-lens/demo/review.db").is_file()


# --- what M1a must not contain -----------------------------------------------------------------------------------------
def source(*patterns):
    return {p.relative_to(ROOT): p.read_text() for x in patterns for p in ROOT.glob(x)}


WRITES = {("POST", "/api/revisions/{rev}/discussions/{discussion}/reply"), ("PUT", "/api/revisions/{rev}/discussions/{discussion}/resolved"), ("POST", "/api/drafts/{draft_id}/send"),
          ("PATCH", "/api/revisions/{rev}/discussions/{discussion}/notes/{note}"), ("DELETE", "/api/revisions/{rev}/discussions/{discussion}/notes/{note}")}


def test_gitlab_writes_are_a_fixed_list(app):
    code = source("review_workbench/*.py")
    client, service = code[Path("review_workbench/gitlab.py")], code[Path("review_workbench/service.py")]
    writer = client.split("class WriteClient")[1].split("\ndef ")[0]
    assert re.findall(r"    def ([a-z]\w*)", writer) == ["reply", "comment", "resolve", "edit", "delete"] and set(re.findall(r'self\._write\("(\w+)"', writer)) == {"POST", "PUT", "DELETE"}
    assert "/discussions" in writer and not re.search(r"approv|/merge\b|rebase|labels|state_event|draft_notes", writer)
    assert client.split("class WriteClient")[0].count("self._send(url)") == 1 and "self._write" not in client.split("class WriteClient")[0]  # the read client can only GET
    assert [p for p, t in code.items() if "client(write=True)" in t or "WriteClient)(" in t] == [Path("review_workbench/service.py")] and service.count("client(write=True)") == 1
    users = {str(p) for p, t in code.items() if re.search(r"\burllib\.request\b|\bhttp\.client\b|\bimport (requests|httpx|socket)\b", t)}
    # __main__ only binds the local port; sandbox only opens a local port to prove that a sandboxed program cannot reach it
    assert users == {"review_workbench/gitlab.py", "review_workbench/ai.py", "review_workbench/__main__.py", "review_workbench/sandbox.py"}
    assert {str(p) for p, t in code.items() if "subprocess" in t} == {"review_workbench/git.py", "review_workbench/demo.py", "review_workbench/sandbox.py"}
    assert "shell=True" not in "".join(code.values()) and not re.search(r"['\"](push|send-pack|receive-pack)\b", code[Path("review_workbench/git.py")])
    routes = {(m, r.path) for r in app.app.routes if hasattr(r, "methods") for m in r.methods}
    assert {x for x in routes if re.search(r"send|repl|resolve|discussions/.+/notes|publish|submit|approv|merge(/|$)|proxy|exec|lsp", x[1])} == WRITES


def test_reads_never_write(app, api, rev):
    """Every local route that is not in the list leaves GitLab untouched, whatever is sent to it."""
    for method, path in sorted({(m, r.path) for r in app.app.routes if hasattr(r, "methods") for m in r.methods} - WRITES):
        if path not in ("/api/session", "/api/token", "/api/gitlab"):
            api.request(method, re.sub(r"\{.*?\}", "1", path), json={"body": "x", "path": "README.md", "viewed": True, "project": "acme/payments/checkout-service", "iid": 42})
    assert {m for m, _ in app.service.demo.requests} == {"GET"}


def test_no_ai_or_remote_assets_and_language_servers_only_in_the_sandbox(app, api):
    code = source("review_workbench/*.py", "frontend/src/*", "frontend/index.html", "pyproject.toml", "frontend/package.json")
    py = {p.name: t for p, t in code.items() if p.suffix == ".py"}
    # A language server is started in one place, through the sandbox, and only after the sandbox has proved itself on this computer.
    assert [n for n, t in py.items() if "sandbox.spawn(" in t] == ["navigation.py"] and py["navigation.py"].count("sandbox.spawn(") == 1
    assert "sandbox.self_test(" in py["navigation.py"] and "self.tools = {}" in py["navigation.py"].split("if self.reason:")[1][:40]
    assert [n for n, t in py.items() if re.search(r"\bPopen\(", t)] == ["git.py", "sandbox.py"] and "sandbox-exec" in py["sandbox.py"] and "--unshare-all" in py["sandbox.py"]
    assert app.service.navigator is None and api.get("/api/navigation").json()["enabled"] is False  # off unless asked for
    assert api.get("/api/revisions/1/navigate/definition", params={"path": "tools/reconcile.py", "line": 1, "column": 1}).status_code in (404, 409)
    # Models: no vendor library, one module that talks to them, one place that uses it, and one route that reaches a model (with a fixed sentence).
    assert not re.search(r"openai|anthropic|langchain|litellm", code[Path("pyproject.toml")] + code[Path("frontend/package.json")], re.I)
    # The app reads a model's key in one place; the evaluation command reads it only for `run --live` (tests/test_evaluate.py).
    assert sorted(n for n, t in py.items() if "Gateway(" in t and n != "ai.py") == ["evaluate.py", "service.py"] and py["service.py"].count("ai.Gateway(") == 1
    assert py["evaluate.py"].count("ai.Gateway(") == 1 and "def _model(" in py["evaluate.py"] and "evaluate" not in py["api.py"] + py["service.py"] + py["__main__.py"]
    assert [n for n, t in py.items() if ".ask_model(" in t] == ["service.py"] and py["service.py"].count(".ask_model(") == 1 and "Reply with the single word: ready" in py["service.py"]
    # What a review sends comes from review.py only, through one call in the reviewer; the reviewer gets a model only from the service.
    # The chat (issue #32, AD-28) is the one other caller: one call in chat.py, sending what chat.messages() puts together from what the user typed and
    # attached; it also gets its model only from the service, and neither reads GitLab nor makes drafts itself.
    assert sorted(n for n, t in py.items() if re.search(r"\.(stream|complete)\(", t) and n != "ai.py") == ["chat.py", "evaluate.py", "reviewer.py", "service.py"] and py["reviewer.py"].count("gateway.stream(review.messages(") == 1
    assert re.findall(r"\w+\.stream\(\w+", py["chat.py"]) == ["gateway.stream(sent"] and py["chat.py"].count("sent = messages(") == 1 and ".complete(" not in py["chat.py"]
    assert py["service.py"].count(".complete(") == 1 and not re.search(r"gitlab|WriteClient|send_draft|add_draft|subprocess", py["reviewer.py"])
    assert not re.search(r"gitlab|WriteClient|send_draft|add_draft|subprocess|\bgit\b|\bopen\(", py["chat.py"])
    assert not re.search(r"\bgit\b|gitlab|subprocess|\bopen\(", py["ai.py"].split('"""', 2)[2])  # the gateway reads no code and no GitLab data by itself
    routes = {(m, r.path) for r in app.app.routes if hasattr(r, "methods") for m in r.methods if "/ai" in r.path}
    assert routes == {("GET", "/api/ai/models"), ("PUT", "/api/ai/models/{name}"), ("DELETE", "/api/ai/models/{name}"), ("POST", "/api/ai/models/{name}/test"), ("PUT", "/api/ai/default"),
                      ("GET", "/api/revisions/{rev}/ai/runs"), ("POST", "/api/revisions/{rev}/ai/runs"), ("GET", "/api/ai/runs/{run}"), ("POST", "/api/ai/runs/{run}/cancel"), ("POST", "/api/ai/findings/{finding}/draft"), ("POST", "/api/ai/findings/{finding}/dismiss"),
                      ("GET", "/api/ai/queue")}  # the reviews running and waiting (issue #38, AD-30): this app's own records, read only
    # The chat (AD-28): the two routes that ask a question are the only other ones that reach a model; the others read, stop, delete or make a local draft.
    chats = {(m, r.path) for r in app.app.routes if hasattr(r, "methods") for m in r.methods if "chat" in r.path}
    assert chats == {("POST", "/api/revisions/{rev}/chats"), ("POST", "/api/revisions/{rev}/chats/{chat_id}/messages"), ("POST", "/api/revisions/{rev}/chat-attachment"), ("GET", "/api/revisions/{rev}/chats"),
                     ("GET", "/api/chats/{chat_id}"), ("POST", "/api/chats/{chat_id}/stop"), ("DELETE", "/api/chats/{chat_id}"), ("POST", "/api/chat/answers/{message}/draft")}
    assert py["api.py"].count("s.ask_chat(") == 2 and py["service.py"].count("self.answers.ask(") == 1
    # The chat's tools (issue #36, AD-29) run only inside the server's answering: chat.py calls them, service.py makes them for the version a question was
    # asked on, and no route reaches them. They read one commit through Git objects and run nothing else: no command the model chose, no network, no writes.
    t = py["tools.py"].split('"""', 2)[2]
    assert set(re.findall(r'git\.run\(self\.repo, "([\w-]+)"', t)) == {"ls-tree", "cat-file"} and len(re.findall(r"git\.\w+\(", t)) == t.count("git.run(") + t.count("git.search(") + t.count("git.text(") + t.count("git.names(")
    assert not re.search(r"subprocess|\bopen\(|\bos\.|urllib|socket|gitlab|\.write|unlink|\beval\(|\bexec\(|import (?!json|logging|posixpath|re\b|git\b)", t)
    assert [n for n, x in py.items() if "tools.Repo(" in x] == ["service.py"] and [n for n, x in py.items() if re.search(r"\btools\.run\(", x)] == ["chat.py"] and "tools" not in py["api.py"]
    assert not [r.path for r in app.app.routes if re.search(r"tool|read_file|list_folder|grep", r.path)]
    for path, text in code.items():
        urls = {u for u in re.findall(r"https?://[^\s'\"`)<>]+", text) if not re.match(r"http://127\.0\.0\.1|https://(host|gitlab\.example\.com|\w+\.demo\.example|tracker\.example)|http://tracker\.example", u)}
        assert not urls, (path, urls)  # no registry, CDN or other address


def test_lockfiles_work_with_any_mirror():
    lock = (ROOT / "frontend/package-lock.json").read_text()
    assert '"resolved"' not in lock and lock.count('"integrity"') > 50
    req = (ROOT / "requirements.lock").read_text()
    assert "://" not in req and req.count("--hash=sha256:") > 50
