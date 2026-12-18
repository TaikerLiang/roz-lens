"""Proves the probe's own behaviour against a FAKE server. Not evidence about any real GitLab."""
import copy, hashlib, http.server, json, os, re, subprocess, sys, threading
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
import pytest
import gitlab_probe, gitlab_read
from gitlab_probe import check_ssh_url, probe
from gitlab_read import GitLabError, READ_OPS, ReadClient
from gitsafe import git
from test_git import dev

TOK, PROJ = "glpat-SYNTHETIC-0123456789", "grp/sub/secret-repo"


class Fake:
    def __init__(self):
        self.log, self.routes, self.links = [], {}, False; outer = self
        class H(http.server.BaseHTTPRequestHandler):
            def any(self):
                u = urlsplit(self.path); q = parse_qs(u.query); outer.log.append((self.command, unquote(u.path), self.headers.get("PRIVATE-TOKEN")))
                r = outer.routes.get(unquote(u.path).removeprefix("/api/v4"), 404)
                if isinstance(r, tuple): self.send_response(r[0]); self.send_header("Location", r[1]); self.end_headers(); return
                if isinstance(r, int): self.send_response(r); self.end_headers(); self.wfile.write(b'{"message":"secret detail"}'); return
                h = {}
                if isinstance(r, list) and "page" in q:
                    n, p = int(q["per_page"][0]), int(q["page"][0]); more = len(r) > n * p; r = r[n * (p - 1): n * p]
                    h = ({"Link": f'<x>; rel="{"next" if more else "first"}"'} if outer.links else {"X-Next-Page": str(p + 1) if more else ""})
                b = r if isinstance(r, bytes) else json.dumps(r).encode(); self.send_response(200); [self.send_header(*x) for x in h.items()]; self.end_headers(); self.wfile.write(b)
            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = any
            def log_message(self, *a): pass
        self.s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=self.s.serve_forever, daemon=True).start(); self.url = f"http://127.0.0.1:{self.s.server_port}"


@pytest.fixture
def env(tmp_path):
    up = tmp_path / "up"; up.mkdir(); dev(up, "init", "-q", "-b", "main"); dev(up, "config", "uploadpack.allowAnySHA1InWant", "true")
    J = "".join(f"l{i}\n" for i in range(1, 31)); files = {f"f{i}.txt": J for i in range(23)} | {"old.txt": J}
    for n, t in files.items(): (up / n).write_text(t)
    dev(up, "add", "-A"); dev(up, "commit", "-qm", "b"); base = dev(up, "rev-parse", "HEAD")
    for i in range(23): (up / f"f{i}.txt").write_text(J.replace("l10\n", "ten\nextra\n"))
    dev(up, "mv", "old.txt", "new.txt"); (up / "new.txt").write_text(J.replace("l20\n", ""))
    dev(up, "add", "-A"); dev(up, "commit", "-qm", "h"); head = dev(up, "rev-parse", "HEAD"); dev(up, "update-ref", "refs/merge-requests/5/head", head)
    refs = dict(base_sha=base, start_sha=base, head_sha=head); D = []
    for o, n in [(f"f{i}.txt",) * 2 for i in range(23)] + [("old.txt", "new.txt")]:
        raw = git(up, "diff", "-M", base, head, "--", o, n).decode(); D.append(dict(old_path=o, new_path=n, renamed_file=o != n, collapsed=False, too_large=False, diff=raw[raw.index("\n@@ ") + 1:]))
    lc = lambda p, a, b: f"{hashlib.sha1(p.encode()).hexdigest()}_{a}_{b}"; pos = lambda p, **k: dict(position_type="text", old_path=p, new_path=p, **refs, **k)
    note = lambda p: dict(notes=[dict(body="PRIVATE COMMENT", system=False, resolvable=True, position=p)])
    f = Fake(); M = f"/projects/{PROJ}/merge_requests/5"; f.M = M
    f.routes = {"/personal_access_tokens/self": dict(scopes=["read_api"], expires_at="2027-01-01"), "/metadata": dict(version="0.0.0-fake", enterprise=False),
        f"/projects/{PROJ}": dict(path_with_namespace=PROJ, ssh_url_to_repo="git@127.0.0.1:grp/sub/secret-repo.git"), f"/projects/{PROJ}/merge_requests": [dict(iid=5), dict(iid=4)],
        M: dict(state="opened", sha=head, diff_refs=refs, source_project_id=2, target_project_id=1, changes_count="24", title="PRIVATE TITLE"),
        M + "/versions": [dict(base_commit_sha=base, start_commit_sha=base, head_commit_sha=head)], M + "/diffs": D, M + "/commits": [dict(id=head)],
        M + "/discussions": [note(pos("f0.txt", old_line=None, new_line=10)), note(pos("f0.txt", old_line=10, new_line=None)), note(pos("f1.txt", old_line=11, new_line=12)),
                             note(pos("f1.txt", old_line=None, new_line=11, line_range=dict(start=dict(line_code=lc("f1.txt", 11, 10), type="new", new_line=10), end=dict(line_code=lc("f1.txt", 11, 11), type="new", new_line=11)))), note(None)],
        M + "/pipelines": [dict(id=9, sha=head, status="success")], f"/projects/{PROJ}/pipelines/9/jobs": [dict(id=1)], M + "/draft_notes": [], M + "/approvals": dict(user_can_approve=False)}
    # protocol.allow=never is hardcoded, so the fake 'ssh' transport runs upload-pack locally
    ssh = tmp_path / "ssh"; ssh.write_text(f"#!/bin/sh\nexec git-upload-pack {up}\n"); ssh.chmod(0o755); f.ssh = str(ssh); f.up = up
    yield f; f.s.shutdown()


def run(f, **k):
    k = {**dict(ssh=True, host="127.0.0.1", ssh_command=f.ssh), **k}; return {r["check"]: r for r in probe(ReadClient(f.url, TOK), PROJ, 5, **k).rows}


def test_full_pass(env):
    r = run(env); assert {k: v["status"] for k, v in r.items() if v["status"] != "PASS"} == {}
    assert (r["diffs"]["files"], r["diffs"]["pages"], r["diffs"]["renamed"], r["mr_metadata"]["fork"]) == (24, 2, 1, True)
    assert r["diff_matches_local_git"]["verified"] == 24 and (r["existing_comment_positions"]["match"], r["existing_comment_positions"]["range_code_match"]) == (4, 2)


def test_only_allowlisted_gets_are_sent(env):
    run(env); assert {m for m, *_ in env.log} == {"GET"} and {t for *_, t in env.log} == {TOK}
    src = Path(gitlab_read.__file__).read_text() + Path(gitlab_probe.__file__).read_text(); assert not re.search(r"""["'](POST|PUT|PATCH|DELETE)["']|data=|"push""", src)
    c = ReadClient(env.url, TOK); n = len(env.log)
    with pytest.raises(KeyError): c.get("/projects/1/merge_requests/5/merge")
    with pytest.raises(TypeError): READ_OPS["x"] = "/y"
    for bad in (dict(project="../admin/x"), dict(project="a/b?x=1"), dict(project="a/b/../../c"), dict(project=PROJ, iid="5/merge"), dict(project=PROJ, iid=0), dict(project=PROJ, iid=5, scope="all"), dict(project=PROJ, iid=5, state="x&y=1")):
        with pytest.raises(ValueError): c.get("mr", **bad)
    assert len(env.log) == n


def test_token_without_read_api_stops_immediately(env):
    env.routes["/personal_access_tokens/self"]["scopes"] = ["read_user", "write_repository"]; r = run(env); assert list(r) == ["token_scope", "stopped"] and r["token_scope"]["status"] == "FAIL" and len(env.log) == 1


@pytest.mark.parametrize("reply", [404, 403, 401, 500, b"<html>", {}, dict(scopes=[]), dict(scopes=["read_user"]), dict(scopes=None), []])
def test_unverifiable_scopes_fail_closed(env, reply):
    env.routes["/personal_access_tokens/self"] = reply; r = run(env); assert list(r) == ["token_scope", "stopped"] and r["token_scope"]["status"] != "PASS" and len(env.log) == 1


@pytest.mark.parametrize("code,status,reason", [(404, "UNAVAILABLE", "not_found"), (403, "FORBIDDEN", "forbidden"), (401, "ERROR", "unauthorized"), (429, "ERROR", "rate_limited"), (500, "ERROR", "http_error"), ((302, "http://127.0.0.1:1/steal"), "ERROR", "redirect_refused"), (b"<html>", "ERROR", "not_json")])
def test_failures_are_distinguished(env, code, status, reason):
    env.routes[env.M + "/draft_notes"] = code; r = run(env)["draft_notes_readable"]; assert (r["status"], r["reason"]) == (status, reason)


def test_old_gitlab_fallbacks(env):
    d = env.routes.pop(env.M + "/diffs"); [x.pop(k) for x in d for k in ("collapsed", "too_large")]; env.routes[env.M + "/changes"] = dict(changes=d, overflow=False)
    env.routes["/version"] = dict(version="0.1-fake"); del env.routes["/metadata"]; env.links = True; r = run(env)
    assert r["diffs"]["source"].startswith("changes") and r["diffs"]["collapsed"] == "not reported" and r["version"]["version"] == "0.1-fake" and r["diff_matches_local_git"]["status"] == "PASS"


def test_mismatch_and_truncation_are_reported(env):
    D = env.routes[env.M + "/diffs"]; D[0]["diff"] = D[0]["diff"].replace("ten", "TEN"); D[1].update(too_large=True, diff=""); env.routes[env.M]["changes_count"] = "1000+"
    env.routes[env.M + "/discussions"][2]["notes"][0]["position"].update(old_path="f2.txt", new_path="f2.txt", old_line=12); r = run(env)
    assert r["diffs"]["status"] == "TRUNCATED" and r["diff_matches_local_git"]["status"] == "MISMATCH" and r["diff_matches_local_git"]["verified"] == 22
    assert r["existing_comment_positions"]["status"] == "MISMATCH" and r["existing_comment_positions"]["mismatch"] == 1


def test_ssh_url_is_pinned_to_host():
    for ok in ("git@gl.example:a/b.git", "ssh://git@gl.example:2222/a/b.git"): assert check_ssh_url(ok, "gl.example") == ok
    for bad in ("git@evil.example:a/b.git", "ext::sh -c x", "-oProxyCommand=x", "git@gl.example:../x", "file:///etc", "git@-oProxyCommand=x:a/b", None):
        with pytest.raises(GitLabError): check_ssh_url(bad, "gl.example")


def test_origin_rules():
    for bad in ("http://gl.example", "https://u:p@gl.example", "ftp://gl.example", "https://gl.example/?a=b"):
        with pytest.raises(ValueError): ReadClient(bad, TOK)
    assert TOK not in repr(ReadClient("https://gl.example", TOK))


def test_cli_output_has_no_private_data(env, tmp_path):
    out = tmp_path / "o/r.json"; p = subprocess.run([sys.executable, str(Path(gitlab_probe.__file__)), "--url", env.url, "--project", PROJ, "--mr", "5", "--out", str(out)], input=TOK + "\n", capture_output=True, text=True, env={**os.environ, "PYTHONPATH": ":".join(sys.path)})
    assert p.returncode == 0, p.stderr; blob = p.stdout + p.stderr + out.read_text()
    for s in (TOK, "127.0.0.1", "secret-repo", "PRIVATE", "f0.txt", "secret detail"): assert s not in blob
    assert out.stat().st_mode & 0o777 == 0o600


def test_unreachable():
    with pytest.raises(GitLabError, match="unreachable"): ReadClient("http://127.0.0.1:9", TOK, timeout=2).get("version")
