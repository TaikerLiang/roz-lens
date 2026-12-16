#!/usr/bin/env python3
"""M0.1 GitLab validation. READ ONLY: every API call is an allowlisted GET (gitlab_read.py); Git is only ls-remote and fetch.

  python3 gitlab_probe.py --url https://gitlab.example --project group/sub/repo --mr 123 [--ssh] [--ca-file FILE]

The token is prompted for (or read from stdin when piped) and is never written, logged or passed as an argument.
Output holds statuses and counts only: no host, project, names, titles, comments or code."""
import argparse, collections, getpass, hashlib, json, os, re, subprocess, sys, tempfile
from pathlib import Path
from urllib.parse import urlsplit

from anchors import FileMap, Unverified
from gitlab_read import GitLabError, ReadClient, check_origin
from gitsafe import ENV, HARDEN, SHA

SSH = "ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=15"


class Report:
    def __init__(self): self.rows = []
    def add(self, name, status, **facts): self.rows.append(dict(check=name, status=status, **facts)); return status == "PASS"

    def run(self, name, fn):
        """UNAVAILABLE=404, FORBIDDEN=403: distinguished from network and auth trouble, never collapsed."""
        try: return fn()
        except GitLabError as e: self.add(name, {"not_found": "UNAVAILABLE", "forbidden": "FORBIDDEN"}.get(e.kind, "ERROR"), reason=e.kind, http=e.status)
        except Exception as e: self.add(name, "ERROR", reason=type(e).__name__)      # message may contain private data


def git_net(repo, *args, ssh):
    env = {**ENV, "GIT_SSH_COMMAND": ssh, **{k: os.environ[k] for k in ("SSH_AUTH_SOCK",) if k in os.environ}}
    r = subprocess.run(["git", *HARDEN, "-c", "protocol.ssh.allow=always", "-C", str(repo), *args], env=env, capture_output=True, timeout=600)
    if r.returncode: raise GitLabError("host_key" if b"Host key verification failed" in r.stderr else "ssh_denied" if b"Permission denied" in r.stderr else "git_failed")
    return r.stdout.decode()


def check_ssh_url(url, host):
    m = re.fullmatch(r"(?:ssh://)?([A-Za-z0-9_][\w.\-]*)@([A-Za-z0-9][A-Za-z0-9.\-]*)(?::\d+/|[:/])([\w.\-/]+)", url or "")
    if not m or m[2].lower() != host.lower() or ".." in m[3]: raise GitLabError("ssh_url_not_on_allowed_host")
    return url


def verify_mapping(rep, repo, refs, diffs, discussions):
    """Read-only proof of position mapping: our git map vs GitLab's diff, then vs positions GitLab already stores."""
    maps, why = {}, collections.Counter()
    for d in diffs:
        try: maps[d["old_path"], d["new_path"]] = FileMap(repo, refs["base_sha"], refs["head_sha"], d["old_path"], d["new_path"]).verify(d)
        except Unverified as e: why[str(e)] += 1
    hard = why["local diff differs from GitLab"]
    rep.add("diff_matches_local_git", "MISMATCH" if hard else "PASS" if maps else "UNKNOWN", files=len(diffs), verified=len(maps), inline_disabled=dict(why))
    c = collections.Counter()
    for n in (n for d in discussions for n in d.get("notes", [])):
        p = n.get("position")
        if not p or p.get("position_type") != "text": continue
        if any(p.get(k) != refs[k] for k in ("base_sha", "head_sha")): c["other_revision"] += 1; continue
        m = maps.get((p["old_path"], p["new_path"]))
        if not m: c["file_unverified"] += 1; continue
        o, w = p.get("old_line"), p.get("new_line"); r = m.by_new.get(w) if w else m.by_old.get(o)
        c["match" if r and (r.old, r.new) == (o, w) else "mismatch"] += 1
        for end in (p.get("line_range") or {}).values():
            if not isinstance(end, dict) or not end.get("line_code"): continue
            q = m.by_new.get(end.get("new_line")) if end.get("new_line") else m.by_old.get(end.get("old_line"))
            c["range_code_match" if q and m.line_code(q) == end["line_code"] else "range_code_mismatch"] += 1
    bad = c["mismatch"] + c["range_code_mismatch"]
    rep.add("existing_comment_positions", "MISMATCH" if bad else "PASS" if c["match"] else "UNKNOWN", **c)


def probe(cl, project, iid, ssh=False, host="", ssh_command=SSH, _remote=None):
    rep = Report(); k = dict(project=project, iid=iid)

    def token():
        t, _ = cl.get("token_self"); scopes = sorted(t.get("scopes", [])); extra = [s for s in scopes if not s.startswith("read_")]
        return rep.add("token_scope", "FAIL" if extra or "read_api" not in scopes else "PASS", scopes=scopes, expires=bool(t.get("expires_at")))
    if not rep.run("token_scope", token):      # policy: read-only tokens only; scopes that cannot be verified count as unsafe
        rep.add("stopped", "FAIL", reason="token is not verifiably read-only; no further requests were made"); return rep

    def version():
        try: v, _ = cl.get("metadata")
        except GitLabError as e:
            if e.kind != "not_found": raise
            v, _ = cl.get("version")
        rep.add("version", "PASS", version=v.get("version"), enterprise=v.get("enterprise"))
    rep.run("version", version)

    def proj(): p, _ = cl.get("project", project=project); rep.add("project", "PASS", nested=project.count("/") > 1, namespace_matches=p.get("path_with_namespace") == project); return p
    pj = rep.run("project", proj)
    if not pj: return rep

    def paging():
        a, h = cl.get("mr_list", project=project, state="all", per_page=1, page=1); nxt = h.get("X-Next-Page"); b = cl.get("mr_list", project=project, state="all", per_page=1, page=2)[0] if nxt else []
        rep.add("pagination", "PASS" if a and b and a[0]["iid"] != b[0]["iid"] else "UNKNOWN", next_page_header=nxt is not None, total_header=h.get("X-Total") is not None, link_header=h.get("Link") is not None)
    rep.run("pagination", paging)

    def mr():
        m, _ = cl.get("mr", **k); r = m.get("diff_refs") or {}
        ok = all(SHA.match(r.get(x) or "") for x in ("base_sha", "start_sha", "head_sha")) and m.get("sha") == r["head_sha"]
        rep.add("mr_metadata", "PASS" if ok else "MISMATCH", state=m.get("state"), fork=m.get("source_project_id") != m.get("target_project_id"), changes_count=m.get("changes_count")); return m if ok else None
    m = rep.run("mr_metadata", mr)
    if not m: return rep
    refs = {x: m["diff_refs"][x] for x in ("base_sha", "start_sha", "head_sha")}

    def versions():
        v, _, done = cl.pages("mr_versions", **k); got = {a: v[0].get(b) for a, b in (("base_sha", "base_commit_sha"), ("start_sha", "start_commit_sha"), ("head_sha", "head_commit_sha"))} if v else None
        rep.add("diff_versions", "PASS" if got == refs else "MISMATCH", versions=len(v), complete=done, latest_matches_diff_refs=got == refs)
    rep.run("diff_versions", versions)

    def diffs():
        src = "diffs"
        try: d, n, done = cl.pages("mr_diffs", **k)
        except GitLabError as e:
            if e.kind != "not_found": raise
            c, _ = cl.get("mr_changes", **k); d, n, done, src = c["changes"], 1, not c.get("overflow"), "changes (older GitLab)"
        want = str(m.get("changes_count") or ""); flags = {f: sum(bool(x.get(f)) for x in d) if any(f in x for x in d) else "not reported" for f in ("collapsed", "too_large")}
        rep.add("diffs", "PASS" if done and want == str(len(d)) else "TRUNCATED" if want.endswith("+") or not done else "MISMATCH", source=src, files=len(d), pages=n, empty_diff_text=sum(not x.get("diff") for x in d),
                renamed=sum(bool(x.get("renamed_file")) for x in d), largest_diff_kb=max((len(x.get("diff") or "") for x in d), default=0) // 1024, **flags); return d
    ds = rep.run("diffs", diffs) or []

    def discussions():
        d, n, done = cl.pages("mr_discussions", per_page=50, **k); notes = [x for y in d for x in y["notes"]]; pos = [x["position"] for x in notes if x.get("position")]
        rep.add("discussions", "PASS" if done else "TRUNCATED", threads=len(d), pages=n, notes=len(notes), system=sum(bool(x.get("system")) for x in notes), inline=len(pos), multiline=sum(bool(p.get("line_range")) for p in pos),
                resolvable=sum(bool(x.get("resolvable")) for x in notes), position_keys=sorted({q for p in pos for q in p})); return d
    disc = rep.run("discussions", discussions) or []

    def commits():
        c, n, done = cl.pages("mr_commits", **k); rep.add("commits", "PASS" if c and done and c[0]["id"] == refs["head_sha"] else "MISMATCH", commits=len(c), pages=n, newest_is_head=bool(c) and c[0]["id"] == refs["head_sha"])
    rep.run("commits", commits)

    def pipelines():
        p, _, _ = cl.pages("mr_pipelines", **k)
        if not p: rep.add("pipelines", "UNKNOWN", reason="MR has no pipelines"); return
        j, _ = cl.get("pipeline_jobs", project=project, pipeline=p[0]["id"]); rep.add("pipelines", "PASS", pipelines=len(p), latest_status=p[0].get("status"), latest_is_for_head=p[0].get("sha") == refs["head_sha"], jobs_first_page=len(j))
    rep.run("pipelines", pipelines)
    rep.run("draft_notes_readable", lambda: rep.add("draft_notes_readable", "PASS", own_drafts=len(cl.pages("mr_draft_notes", **k)[0])))

    def approvals():
        a, _ = cl.get("mr_approvals", **k); rep.add("approvals_readable", "PASS", reports_user_can_approve="user_can_approve" in a, approve_action="UNKNOWN until write test")
    rep.run("approvals_readable", approvals)

    if not ssh:
        for n in ("ssh_access", "diff_matches_local_git", "existing_comment_positions"): rep.add(n, "UNKNOWN", reason="run with --ssh")
        return rep

    def over_ssh():
        url = _remote or check_ssh_url(pj.get("ssh_url_to_repo"), host); ref = f"refs/merge-requests/{iid}/head"
        with tempfile.TemporaryDirectory(prefix="rw-probe-") as t:        # mode 0700, deleted afterwards
            git_net(t, "init", "-q", "--bare", ssh=ssh_command)
            got = git_net(t, "ls-remote", "--", url, ref, ssh=ssh_command).split()
            rep.add("ssh_access", "PASS" if got and got[0] == refs["head_sha"] else "MISMATCH", mr_ref_available=bool(got), mr_ref_is_head=bool(got) and got[0] == refs["head_sha"])
            git_net(t, "fetch", "-q", "--no-tags", "--depth=1", "--", url, refs["base_sha"], refs["head_sha"], ssh=ssh_command)
            rep.add("ssh_fetch_by_sha", "PASS")
            verify_mapping(rep, t, refs, ds, disc)
    rep.run("ssh_fetch", over_ssh)
    return rep


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--url", required=True); a.add_argument("--project", required=True); a.add_argument("--mr", type=int, required=True)
    a.add_argument("--ssh", action="store_true", help="also fetch the MR's two commits over SSH into a temporary directory"); a.add_argument("--ssh-host", help="if SSH uses a different host name")
    a.add_argument("--ca-file"); a.add_argument("--out", default="results/gitlab.json"); o = a.parse_args(argv)
    try: host = o.ssh_host or check_origin(o.url).hostname
    except ValueError as e: a.error(str(e))
    tok = (getpass.getpass("read_api token (not echoed): ") if sys.stdin.isatty() else sys.stdin.readline()).strip()
    if not re.fullmatch(r"[\x21-\x7e]{8,}", tok): a.error("no valid token entered")
    rep = probe(ReadClient(o.url, tok, o.ca_file), o.project, o.mr, o.ssh, host)
    text = json.dumps(rep.rows, indent=1, ensure_ascii=True)
    if tok in text or o.project in text or urlsplit(o.url).hostname in text: sys.exit("refusing to write: output would contain private data")
    for r in rep.rows: print(f"{r['status']:<12}{r['check']:<28}" + " ".join(f"{k}={v}" for k, v in r.items() if k not in ("status", "check")))
    Path(o.out).parent.mkdir(parents=True, exist_ok=True)
    with open(os.open(o.out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f: f.write(text)
    sys.exit(any(r["status"] in ("FAIL", "ERROR", "MISMATCH") for r in rep.rows))


if __name__ == "__main__":
    sys.path[:0] = [str(Path(__file__).parent)]
    main()
