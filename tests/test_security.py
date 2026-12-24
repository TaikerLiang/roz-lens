"""The local API answers only this app's own page: no other website, host name or origin."""
import re
from pathlib import Path

import httpx
import pytest
from conftest import PROJECT

from review_workbench import credentials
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


def test_token_never_leaves_memory(app, api, rev, tmp_path, capfd):
    for path in ("/api/status", "/api/recent", f"/api/revisions/{rev}", f"/api/revisions/{rev}/discussions", "/api/preferences"):
        assert TOKEN not in api.get(path).text
    app.service.demo.overrides[f"/projects/{PROJECT}/merge_requests/42/discussions"] = 401
    assert TOKEN not in api.get(f"/api/revisions/{rev}/discussions").text
    assert TOKEN not in repr(app.service.client()) + "".join(capfd.readouterr())
    leaks = [p for p in (tmp_path / "home").rglob("*") if p.is_file() and TOKEN.encode() in p.read_bytes()]
    assert leaks == []
    home = tmp_path / "home/demo"
    assert home.stat().st_mode & 0o77 == 0 and (home / "review.db").stat().st_mode & 0o77 == 0


class Keyring:
    def __init__(self, broken=False):
        self.kept, self.broken = {}, broken

    def set_password(self, s, u, p):
        if self.broken:
            raise RuntimeError("locked")
        self.kept[s, u] = p

    def get_password(self, s, u):
        return self.kept.get((s, u))

    def delete_password(self, s, u):
        del self.kept[s, u]


def test_token_store():
    ring = Keyring()
    s = credentials.TokenStore(ring)
    assert s.set("i", "tok", remember=False) is False and not ring.kept and s.get("i") == "tok"
    assert s.set("i", "tok", remember=True) is True and credentials.TokenStore(ring).get("i") == "tok"
    s.clear("i")
    assert not ring.kept and s.get("i") is None
    for store in (credentials.TokenStore(None), credentials.TokenStore(Keyring(broken=True))):
        assert store.set("i", "tok", remember=True) is False and store.get("i") == "tok"  # memory only, and it says so


def test_stored_token_is_replaced_or_reported(app, api):
    ring = Keyring()
    app.service.tokens = credentials.TokenStore(ring)
    ring.kept["review-workbench", "demo"] = "older-token"
    assert api.put("/api/token", json={"token": TOKEN, "remember": False}).json() == {"saved": False} and not ring.kept
    ring.kept["review-workbench", "demo"] = "older-token"
    ring.delete_password = lambda s, u: 1 / 0
    assert api.delete("/api/token").json()["error"] == "token_kept"


def test_only_named_secure_stores(monkeypatch):
    monkeypatch.setattr(credentials.importlib, "import_module", lambda name: (_ for _ in ()).throw(ImportError))
    assert credentials.secure_backend() is None
    assert {m for m, _ in credentials.SECURE} == {"keyring.backends.macOS", "keyring.backends.SecretService", "keyring.backends.kwallet"}


def test_setup_with_a_real_style_server(tmp_path, app):
    """The non-demo path: address, token check, then repositories, with a fake credential store."""
    from review_workbench.db import Database
    from review_workbench.git import GitStore
    from review_workbench.service import AppError, Service
    ring, demo = Keyring(), app.service.demo
    s = Service(Database(tmp_path / "x.db"), GitStore(tmp_path / "g"), credentials.TokenStore(ring))
    with pytest.raises(AppError, match="Set the GitLab address first"):
        s.set_token("t" * 20, True)
    s.configure(demo.url, "gitlab.demo.example")
    demo.overrides["/personal_access_tokens/self"] = {"scopes": ["read_user"]}
    with pytest.raises(Exception, match="token_missing_scope"):
        s.set_token(TOKEN, True)
    assert not ring.kept and not s.status()["token"]
    del demo.overrides["/personal_access_tokens/self"]
    assert s.set_token(TOKEN, True) == {"saved": True} and s.add_repository(PROJECT)[0]["project"] == PROJECT
    assert TOKEN.encode() not in (tmp_path / "x.db").read_bytes()
    s.configure(demo.url, "other.example")
    with pytest.raises(AppError, match="different host"):
        s.open_mr(PROJECT, 42)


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
    assert sorted(n for n, t in py.items() if re.search(r"\.(stream|complete)\(", t) and n != "ai.py") == ["evaluate.py", "reviewer.py", "service.py"] and py["reviewer.py"].count("gateway.stream(review.messages(") == 1
    assert py["service.py"].count(".complete(") == 1 and not re.search(r"gitlab|WriteClient|send_draft|add_draft|subprocess", py["reviewer.py"])
    assert not re.search(r"\bgit\b|gitlab|subprocess|\bopen\(", py["ai.py"].split('"""', 2)[2])  # the gateway reads no code and no GitLab data by itself
    routes = {(m, r.path) for r in app.app.routes if hasattr(r, "methods") for m in r.methods if "/ai" in r.path}
    assert routes == {("GET", "/api/ai/models"), ("PUT", "/api/ai/models/{name}"), ("DELETE", "/api/ai/models/{name}"), ("POST", "/api/ai/models/{name}/test"), ("PUT", "/api/ai/default"),
                      ("GET", "/api/revisions/{rev}/ai/runs"), ("POST", "/api/revisions/{rev}/ai/runs"), ("GET", "/api/ai/runs/{run}"), ("POST", "/api/ai/runs/{run}/cancel"), ("POST", "/api/ai/findings/{finding}/draft"), ("POST", "/api/ai/findings/{finding}/dismiss")}
    for path, text in code.items():
        urls = {u for u in re.findall(r"https?://[^\s'\"`)<>]+", text) if not re.match(r"http://127\.0\.0\.1|https://(host|gitlab\.example\.com|\w+\.demo\.example|tracker\.example)|http://tracker\.example", u)}
        assert not urls, (path, urls)  # no registry, CDN or other address


def test_lockfiles_work_with_any_mirror():
    lock = (ROOT / "frontend/package-lock.json").read_text()
    assert '"resolved"' not in lock and lock.count('"integrity"') > 50
    req = (ROOT / "requirements.lock").read_text()
    assert "://" not in req and req.count("--hash=sha256:") > 50
