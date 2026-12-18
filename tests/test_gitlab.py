"""AD-4, AD-12: named reads only, tokens that cannot be checked are refused, errors stay distinct."""
import http.server
import threading
import time
import urllib.request

import pytest
from conftest import PROJECT

from review_workbench.demo import TOKEN
from review_workbench.gitlab import MESSAGES, READ_OPS, GitLabError, ReadClient, check_origin, check_ssh_url

SELF = "/personal_access_tokens/self"


@pytest.fixture
def demo(app):
    return app.service.demo


@pytest.fixture
def client(demo):
    return ReadClient(demo.url, TOKEN)


def test_only_named_reads(client):
    assert all("{" not in p.format(project="p", iid=1, pipeline=1) for p in READ_OPS.values())
    with pytest.raises(KeyError):
        client.get("user")
    for bad in (dict(project="a/../b"), dict(project="a"), dict(project="a/b?x=1"), dict(project="/a/b"), dict(project=PROJECT, iid="42"), dict(project=PROJECT, iid=-1), dict(project=PROJECT, iid=True),
                dict(project=PROJECT, iid=1, private_token="x"), dict(project=PROJECT, iid=1, state="opened&x=1")):
        with pytest.raises(ValueError):
            client.get("mr", **bad)
    with pytest.raises(TypeError):
        READ_OPS["x"] = "/x"


def test_pages_are_joined(client, demo):
    everything, complete = client.pages("mr_discussions", project=PROJECT, iid=42, per_page=2)
    assert [t["id"] for t in everything] == [t["id"] for t in demo.discussions(42)] and complete
    assert client.pages("mr_discussions", project=PROJECT, iid=42, per_page=2, limit=1)[1] is False


@pytest.mark.parametrize("answer,code", [
    ({"scopes": ["read_api"]}, None), ({"scopes": ["read_api", "read_repository"]}, None), ({"scopes": ["api"]}, None), ({"scopes": ["read_api", "write_repository"]}, None),
    ({"scopes": ["read_api", "some_future_scope"]}, None), ({"scopes": ["read_user"]}, "token_missing_scope"), ({"scopes": ["write_repository"]}, "token_missing_scope"), ({"scopes": []}, "token_unverifiable"), ({"scopes": "read_api"}, "token_unverifiable"), ({}, "token_unverifiable"), ([], "token_unverifiable"),
    (404, "token_unverifiable"), (403, "token_unverifiable"), (500, "token_unverifiable"), (401, "unauthorized"), (429, "rate_limited")])
def test_token_check_fails_closed(app, api, answer, code):
    app.service.demo.overrides[SELF] = answer
    app.service._scopes.clear()
    r = api.get("/api/repositories/1/merge-requests")
    assert r.status_code == (502 if code else 200) and (not code or r.json()["error"] == "gitlab_" + code)
    if code:  # nothing else was asked with a token that was not accepted
        assert {p for _, p in app.service.demo.requests} == {SELF}


@pytest.mark.parametrize("status,code", [(401, "unauthorized"), (403, "forbidden"), (404, "not_found"), (429, "rate_limited"), (500, "http_error"), (302, "redirect_refused")])
def test_errors_stay_distinct(demo, client, status, code):
    demo.overrides[f"/projects/{PROJECT}"] = status
    with pytest.raises(GitLabError) as e:
        client.get("project", project=PROJECT)
    assert e.value.code == code and e.value.message == MESSAGES[code]


def _serve(handle):
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            handle(self)

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f"http://127.0.0.1:{s.server_port}"


def test_redirect_never_forwards_the_token():
    seen = []
    other, other_url = _serve(lambda h: (seen.append(h.headers.get("PRIVATE-TOKEN")), h.send_response(200), h.end_headers()))
    first, url = _serve(lambda h: (h.send_response(302), h.send_header("Location", other_url + "/x"), h.end_headers()))
    with pytest.raises(GitLabError, match="redirect_refused"):
        ReadClient(url, TOKEN).get("token_self")
    assert seen == []
    first.server_close(), other.server_close()


def test_slow_html_and_missing_servers():
    slow, url = _serve(lambda h: time.sleep(1))
    with pytest.raises(GitLabError, match="unreachable"):
        ReadClient(url, TOKEN, timeout=0.2).get("token_self")
    page, url = _serve(lambda h: (h.send_response(200), h.end_headers(), h.wfile.write(b"<html>Sign in")))
    with pytest.raises(GitLabError, match="not_json"):
        ReadClient(url, TOKEN).get("token_self")
    page.shutdown(), page.server_close()
    with pytest.raises(GitLabError, match="unreachable"):
        ReadClient(url, TOKEN, timeout=1).get("token_self")


def test_addresses():
    assert check_origin("https://gitlab.example.com/sub/").geturl() == "https://gitlab.example.com/sub"
    for bad in ("http://gitlab.example.com", "https://u:p@h", "https://h?x=1", "file:///etc/passwd", "gitlab.example.com", "", "https://"):
        with pytest.raises(ValueError):
            check_origin(bad)
    for good in ("git@git.example.com:a/b.git", "ssh://git@git.example.com:2222/a/b.git"):
        assert check_ssh_url(good, "git.example.com") == good
    for bad in ("git@evil.example:a/b.git", "ssh://git@git.example.com.evil.example/a", "-oProxyCommand=x@git.example.com:a", "ext::sh", "https://git.example.com/a/b.git", None, "git@git.example.com:../x"):
        with pytest.raises(ValueError):
            check_ssh_url(bad, "git.example.com")


def test_no_system_proxy_surprise(client):
    """The client never installs a global opener, so nothing else in the process inherits its handlers."""
    assert urllib.request._opener is None


def test_local_addresses_bypass_the_proxy(demo, monkeypatch):
    for k in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    assert ReadClient(demo.url, TOKEN).get("token_self")[0]["scopes"] == ["api"]


def test_a_garbled_or_cut_reply_to_a_write_is_unconfirmed_not_refused(demo, monkeypatch):
    """Regression: these errors are not OSError, so the draft went back to 'not sent' although GitLab may have stored the comment."""
    import http.client

    from review_workbench.gitlab import GitLabError, WriteClient
    w = WriteClient(demo.url, TOKEN)
    for error in (http.client.BadStatusLine("x"), http.client.IncompleteRead(b"{"), http.client.RemoteDisconnected("x")):
        monkeypatch.setattr(w, "_open", lambda *a, error=error, **k: (_ for _ in ()).throw(error))
        with pytest.raises(GitLabError) as e:
            w.comment(PROJECT, 42, "text")
        assert e.value.code == "write_unknown"
