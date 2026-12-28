"""Revisions, discussions, drafts and progress through the HTTP API."""
import json

import pytest
from conftest import PROJECT

from review_workbench.gitlab import GitLabError, ReadClient

S = "src/main/java/com/acme/checkout/payment/PaymentService.java"


def draft(api, rev, start, end=None, path=S, body="note"):
    end = end or start
    return api.post(f"/api/revisions/{rev}/drafts", json=dict(body=body, path=path, start=dict(side=start[0], line=start[1]), end=dict(side=end[0], line=end[1])))


def test_links(app, api):
    base = f"https://gitlab.demo.example/{PROJECT}"
    for link in ("/-/merge_requests/42", "/-/merge_requests/42/diffs?x=1#note_3", "/merge_requests/42"):
        assert api.post("/api/open", json={"url": base + link}).status_code == 200
    for link, code in ((base, "bad_link"), (base + "/-/issues/1", "bad_link"), (f"https://evil.example/{PROJECT}/-/merge_requests/42", "wrong_host"), ("https://gitlab.demo.example/../x/-/merge_requests/1", "bad_link"), ("nonsense", "wrong_host")):
        assert api.post("/api/open", json={"url": link}).json()["error"] == code


def test_revision_and_commit(api, rev):
    r = api.get(f"/api/revisions/{rev}").json()
    assert (r["version"], len(r["files"]), len(r["commits"]), r["listed_by_gitlab"], r["mr"]["fork"]) == (1, 13, 4, 13, False)
    sha = r["commits"][-1]["sha"]
    files = [f["path"] for f in api.get(f"/api/revisions/{rev}/commit-files?commit={sha}").json()]
    assert len(files) == 3 and S not in files
    assert api.get(f"/api/revisions/{rev}/commit-files?commit={'0' * 40}").status_code == 404
    assert len(api.get(f"/api/revisions/{rev}/commit-files?commit={r['base_sha']}").json()) == 16  # any earlier commit of the branch can be read
    one = api.get(f"/api/revisions/{rev}/diff", params=dict(path=files[0], commit=sha)).json()
    whole = api.get(f"/api/revisions/{rev}/diff", params=dict(path=files[0])).json()
    assert one == whole and one["same"] == {"old": True, "new": True}  # only this commit touches the file, so it can be reviewed here
    assert api.get(f"/api/revisions/{rev}/file", params={"path": "src/main/resources/logo.png"}).json()["unavailable"]


def test_pipeline_names_its_revision(app, api, rev):
    p = api.get(f"/api/revisions/{rev}/pipelines").json()
    assert p["for_this_revision"] and [j["name"] for j in p["jobs"]][:2] == ["compile", "unit-tests"]
    app.service.demo.overrides[f"/projects/{PROJECT}/merge_requests/42/pipelines"] = [dict(id=942, sha="0" * 40, status="failed", web_url="x")]
    assert not api.get(f"/api/revisions/{rev}/pipelines").json()["for_this_revision"]
    app.service.demo.overrides[f"/projects/{PROJECT}/merge_requests/42/pipelines"] = []
    assert api.get(f"/api/revisions/{rev}/pipelines").json() == {"pipeline": None}


def test_discussions_are_placed_or_explained(api, rev):
    threads = api.get(f"/api/revisions/{rev}/discussions").json()["threads"]
    assert [(t["kind"], t["resolved"]) for t in threads] == [("general", False), ("inline", False), ("inline", False), ("inline", True), ("outdated", False), ("general", False)]
    assert (threads[1]["start_line"], threads[1]["line"], len(threads[1]["notes"])) == (57, 60, 2)


def test_draft_rules(api, rev):
    assert draft(api, rev, ("new", 57), ("new", 60)).status_code == 201
    for start, end, path in ((("new", 1), None, S), (("new", 60), ("new", 57), S), (("new", 99999), None, S), (("new", 1), None, "src/main/resources/rates.csv"), (("new", 1), None, "src/main/resources/logo.png"), (("new", 1), None, "docs/operations/contacts.md")):
        r = draft(api, rev, start, end, path)
        assert (r.status_code, r.json()["error"]) == (409, "unverified_position") and len(r.json()["message"]) > 20
    assert draft(api, rev, ("new", 1), path="README.md").status_code == 404
    assert api.post(f"/api/revisions/{rev}/drafts", json={"body": "general"}).status_code == 201
    inline, general = api.get(f"/api/revisions/{rev}/drafts").json()
    assert inline["excerpt"].startswith("        while (response.isTemporary()") and general["path"] is None
    assert api.patch(f"/api/drafts/{general['id']}", json={"body": "edited"}).status_code == 204
    assert api.delete(f"/api/drafts/{inline['id']}").status_code == 204 == api.delete(f"/api/drafts/{general['id']}").status_code
    assert api.delete(f"/api/drafts/{general['id']}").status_code == 404 and api.get(f"/api/revisions/{rev}/drafts").json() == []


def test_everything_survives_a_restart_and_a_new_revision(start):
    first = start()
    with first.client() as c:
        rev = c.post("/api/open", json={"project": PROJECT, "iid": 42}).json()["revision"]
        draft(c, rev, ("new", 60), body="keep me")
        c.put(f"/api/revisions/{rev}/viewed", json={"path": S, "viewed": True})
        c.put(f"/api/revisions/{rev}/tabs", json={"tabs": [{"kind": "diff", "path": S, "top": 40}], "active": 0})
        old = c.get(f"/api/revisions/{rev}/diff", params={"path": S}).json()
    first.stop()
    with start(new_revision=True).client() as c:
        opened = c.post("/api/open", json={"project": PROJECT, "iid": 42}).json()
        assert opened["revision"] == rev != opened["latest"]  # the user is told, not moved
        r = c.get(f"/api/revisions/{rev}").json()
        assert r["viewed"] == [S] and r["tabs"]["tabs"][0]["top"] == 40 and r["latest"] == opened["latest"] and len(r["revisions"]) == 2
        assert c.get(f"/api/revisions/{rev}/diff", params={"path": S}).json() == old
        new = c.get(f"/api/revisions/{opened['latest']}").json()
        assert new["viewed"] == [] and new["version"] == 2 and new["tabs"] is None
        kept, = c.get(f"/api/revisions/{opened['latest']}/drafts").json()
        assert (kept["body"], kept["revision_id"], kept["end_line"]) == ("keep me", rev, 60)
        assert c.put(f"/api/revisions/{opened['latest']}/current").status_code == 204
        assert c.post("/api/open", json={"project": PROJECT, "iid": 42}).json()["revision"] == opened["latest"]


def test_change_while_opening_is_refused(app, api, monkeypatch):
    demo, calls, real = app.service.demo, [], app.service.demo.mr

    def moving(iid):
        calls.append(1)
        return real(iid) if len(calls) == 1 else real(iid) | {"diff_refs": {"base_sha": "1" * 40, "start_sha": "1" * 40, "head_sha": "2" * 40}}
    monkeypatch.setattr(demo, "mr", moving)
    r = api.post("/api/open", json={"project": PROJECT, "iid": 42})
    assert (r.status_code, r.json()["error"]) == (409, "mr_moved") and api.get("/api/recent").json() == []


def test_older_gitlab_without_the_diffs_endpoint(app, api):
    demo, mr = app.service.demo, f"/projects/{PROJECT}/merge_requests/42"
    demo.overrides |= {mr + "/changes": {"changes": demo.diffs(42)}, mr + "/diffs": 404}
    rev = api.post("/api/open", json={"project": PROJECT, "iid": 42}).json()["revision"]
    assert api.get(f"/api/revisions/{rev}/diff", params={"path": S}).json()["no_inline"] is None


def test_many_diffs_are_fetched_in_small_pages(app, api, monkeypatch):
    """Regression (issue #8): GitLab 17.9.8 answered 500 for a page of 50 large diffs, so a merge request with 47 files could not be opened."""
    demo, asked, real = app.service.demo, [], ReadClient.get
    diffs = demo.diffs(42)
    many = diffs + [{**diffs[0], "old_path": f"extra/{i}.txt", "new_path": f"extra/{i}.txt"} for i in range(47 - len(diffs))]
    demo.overrides[f"/projects/{PROJECT}/merge_requests/42/diffs"] = many

    def heavy(self, op, **k):
        if op == "mr_diffs":
            asked.append((k["page"], k["per_page"]))
            if k["per_page"] > 20:
                raise GitLabError("http_error", 500)
        return real(self, op, **k)
    monkeypatch.setattr(ReadClient, "get", heavy)
    r = api.post("/api/open", json={"project": PROJECT, "iid": 42})
    assert r.status_code == 200, r.text
    snapshot = json.loads(app.service.db.one("SELECT snapshot FROM revision WHERE id=?", r.json()["revision"])["snapshot"])
    assert asked == [(1, 20), (2, 20), (3, 20)] and snapshot["diffs"] == many


def test_only_reads_reach_gitlab(app, api, rev):
    draft(api, rev, ("new", 60))
    for x in ("discussions", "pipelines"):
        api.get(f"/api/revisions/{rev}/{x}")
    assert {m for m, _ in app.service.demo.requests} == {"GET"}


def test_unknown_things(api, rev):
    assert api.get("/api/revisions/999").status_code == 404 == api.get(f"/api/revisions/{rev}/file", params={"path": "nope"}).status_code
    assert api.put(f"/api/revisions/{rev}/viewed", json={"path": "README.md", "viewed": True}).status_code == 404


@pytest.mark.parametrize("iid", [43])
def test_fork(api, iid):
    rev = api.post("/api/open", json={"project": PROJECT, "iid": iid}).json()["revision"]
    r = api.get(f"/api/revisions/{rev}").json()
    assert r["mr"]["fork"] and r["mr"]["draft"] and [f["path"] for f in r["files"]] == ["README.md", "docs/ledger.md"]


def test_link_in_another_case_is_the_same_review(app, api, rev):
    app.service.demo.overrides["/projects/ACME/Payments/checkout-service"] = app.service.demo.answer(f"/projects/{PROJECT}")
    assert api.post("/api/open", json={"project": "ACME/Payments/checkout-service", "iid": 42}).json()["revision"] == rev


def test_pipeline_of_a_fork(app, api):
    rev = api.post("/api/open", json={"project": PROJECT, "iid": 43}).json()["revision"]
    p = api.get(f"/api/revisions/{rev}/pipelines").json()
    assert p["pipeline"]["status"] == "failed" and len(p["jobs"]) == 4 and p["jobs_problem"] is None
    app.service.demo.overrides["/projects/12/pipelines/943/jobs"] = 403
    p = api.get(f"/api/revisions/{rev}/pipelines").json()
    assert p["pipeline"]["status"] == "failed" and p["jobs"] == [] and "not allowed" in p["jobs_problem"]


def test_number_of_a_deleted_draft_is_not_reused(api, rev):
    new = lambda: api.post(f"/api/revisions/{rev}/drafts", json={"body": "x"}).json()["id"]  # noqa: E731
    first = new()
    api.delete(f"/api/drafts/{first}")
    assert new() != first and api.patch(f"/api/drafts/{first}", json={"body": "from an old window"}).status_code == 404


def test_recent_follows_opening_order(api, rev):
    for iid in (43, 42):
        api.post("/api/open", json={"project": PROJECT, "iid": iid})
    assert [r["iid"] for r in api.get("/api/recent").json()] == [42, 43]


def test_drafts_from_the_first_database_version_are_kept(tmp_path, monkeypatch):
    from review_workbench import db
    monkeypatch.setattr(db, "MIGRATIONS", db.MIGRATIONS[:1])
    old = db.Database(tmp_path / "a.db")
    with old.write() as c:
        c.execute("INSERT INTO revision VALUES(1,'i','p',1,'a','b','c',1,'t','{}')")
        c.execute("INSERT INTO draft(id, revision_id, body, created_at, updated_at) VALUES(7,1,'kept','t','t')")
    monkeypatch.undo()
    new = db.Database(tmp_path / "a.db")
    assert new.one("SELECT id, body FROM draft") == {"id": 7, "body": "kept"}
    with new.write() as c:
        c.execute("DELETE FROM draft")
        assert c.execute("INSERT INTO draft(revision_id, body, created_at, updated_at) VALUES(1,'x','t','t')").lastrowid == 8


def test_commit_that_shows_a_file_differently(start):
    with start(new_revision=True).client() as c:
        rev = c.post("/api/open", json={"project": PROJECT, "iid": 42}).json()["revision"]
        first, last = (next(x["sha"] for x in c.get(f"/api/revisions/{rev}").json()["commits"] if x["title"].startswith(t)) for t in ("Retry temporary", "Send an idempotency"))
        for sha, same in ((first, {"old": True, "new": False}), (last, {"old": False, "new": True})):
            d = c.get(f"/api/revisions/{rev}/diff", params=dict(path=S, commit=sha)).json()
            assert d["same"] == same and "Drafts are not available here" in d["no_inline"] and d["anchors"] == {"old": [], "new": []}


T = "/projects/acme/payments/checkout-service/merge_requests/42/discussions/"


def test_reply(app, api, rev):
    demo, thread = app.service.demo, api.get(f"/api/revisions/{rev}/discussions").json()["threads"][1]
    url = f"/api/revisions/{rev}/discussions/{thread['id']}/reply"
    assert api.post(url, json={"body": "Thanks, **fixed**."}).status_code == 201
    after = api.get(f"/api/revisions/{rev}/discussions").json()
    assert after["can_reply"] and after["threads"][1]["notes"][-1]["body"] == "Thanks, **fixed**." and after["threads"][1]["kind"] == "inline"
    assert [(m, p) for m, p in demo.requests if m != "GET"] == [("POST", T + thread["id"] + "/notes")]
    assert api.post(url, json={"body": " "}).status_code == 422 and api.post(url.replace(thread["id"], "x"), json={"body": "a"}).status_code == 422
    assert api.post(url.replace(thread["id"], "0" * 40), json={"body": "a"}).json()["error"] == "gitlab_not_found"
    log = app.service.db.all("SELECT action, target, result FROM write_log")
    assert [x["result"] for x in log] == ["sent", "refused: not_found"] and "fixed" not in str(log)


def test_reply_that_gitlab_did_not_confirm_is_not_repeated(app, api, rev):
    demo, thread = app.service.demo, api.get(f"/api/revisions/{rev}/discussions").json()["threads"][1]
    demo.overrides[T + thread["id"] + "/notes"] = 500
    r = api.post(f"/api/revisions/{rev}/discussions/{thread['id']}/reply", json={"body": "once"})
    assert r.json()["error"] == "gitlab_write_unknown" and "may or may not" in r.json()["message"]
    assert sum(m == "POST" for m, _ in demo.requests) == 1 and app.service.db.one("SELECT result FROM write_log")["result"] == "unknown"


def test_read_only_token_cannot_reply(app, api, rev):
    demo = app.service.demo
    demo.overrides["/personal_access_tokens/self"] = {"scopes": ["read_api"]}
    app.service._scopes.clear()
    threads = api.get(f"/api/revisions/{rev}/discussions").json()
    r = api.post(f"/api/revisions/{rev}/discussions/{threads['threads'][1]['id']}/reply", json={"body": "x"})
    assert not threads["can_reply"] and (r.status_code, r.json()["error"]) == (403, "gitlab_token_cannot_write") and {m for m, _ in demo.requests} == {"GET"}


def sent(app):
    return [(m, p.split("/merge_requests/42")[1]) for m, p in app.service.demo.requests if m != "GET"]


def test_send_drafts(app, api, rev):
    R = "tools/reconcile.py"
    ids = [draft(api, rev, ("new", 57), ("new", 60), body="range").json()["id"], draft(api, rev, ("old", 9), path=R, body="removed line").json()["id"],
           api.post(f"/api/revisions/{rev}/drafts", json={"body": "general"}).json()["id"]]
    for i in ids:
        assert api.post(f"/api/drafts/{i}/send").json() == {"warning": None}
    made = api.get(f"/api/revisions/{rev}/discussions").json()["threads"][-3:]
    assert [(t["kind"], t.get("path", "")[-12:], t.get("start_line"), t.get("line"), t.get("side"), t["notes"][0]["body"], t["notes"][0]["mine"]) for t in made] == [
        ("inline", "Service.java", 57, 60, "new", "range", True), ("inline", "reconcile.py", None, 9, "old", "removed line", True), ("general", "", None, None, None, "general", True)]
    assert api.get(f"/api/revisions/{rev}/drafts").json() == [] and sent(app) == [("POST", "/discussions")] * 3
    assert [x["result"] for x in app.service.db.all("SELECT result FROM write_log")] == ["sent"] * 3 and api.post(f"/api/drafts/{ids[1]}/send").status_code == 404


def test_draft_is_not_sent_to_a_changed_merge_request(app, api, rev):
    inline, general = draft(api, rev, ("new", 60), body="inline").json()["id"], api.post(f"/api/revisions/{rev}/drafts", json={"body": "general"}).json()["id"]
    app.service.demo.v2 = True  # someone pushes
    r = api.post(f"/api/drafts/{inline}/send")
    assert (r.status_code, r.json()["error"]) == (409, "stale_revision") and sent(app) == []
    assert api.post(f"/api/drafts/{general}/send").status_code == 200  # a general comment belongs to no version
    assert [(d["body"], d["state"]) for d in api.get(f"/api/revisions/{rev}/drafts").json()] == [("inline", "local")]


def test_unconfirmed_and_rejected_drafts_are_kept(app, api, rev, tmp_path):
    demo, D = app.service.demo, "/projects/acme/payments/checkout-service/merge_requests/42/discussions"
    one = draft(api, rev, ("new", 60), body="text").json()["id"]
    state = lambda: [d["state"] for d in api.get(f"/api/revisions/{rev}/drafts").json()]  # noqa: E731
    demo.overrides[D] = 500
    assert api.post(f"/api/drafts/{one}/send").json()["error"] == "gitlab_write_unknown" and state() == ["unknown"] and len(sent(app)) == 1
    demo.overrides[D] = 400
    r = api.post(f"/api/drafts/{one}/send")  # sending again is the user's choice
    assert (r.status_code, r.json()["error"]) == (409, "gitlab_rejected") and state() == ["local"]
    del demo.overrides[D]
    with app.service.db.write() as c:  # a position GitLab does not accept
        c.execute("UPDATE draft SET position=replace(position, '\"new_line\": 60', '\"new_line\": 2')")
    assert api.post(f"/api/drafts/{one}/send").json()["error"] == "gitlab_rejected" and state() == ["local"]
    with app.service.db.write() as c:  # the app stopped in the middle of sending
        c.execute("UPDATE draft SET state='sending'")
    assert api.patch(f"/api/drafts/{one}", json={"body": "x"}).status_code == 409 == api.post(f"/api/drafts/{one}/send").status_code
    from review_workbench.__main__ import build
    app.service.demo.close()
    again = build(tmp_path / "home", demo=True)
    assert [d["state"] for d in again.drafts(rev)] == ["unknown"] and again.demo.requests == []
    again.demo.close()


def test_resolve_edit_and_delete(app, api, rev):
    threads = api.get(f"/api/revisions/{rev}/discussions").json()["threads"]
    theirs, base = threads[1], f"/api/revisions/{rev}/discussions/"
    assert not any(n["mine"] for t in threads for n in t["notes"])
    assert api.put(base + theirs["id"] + "/resolved", json={"resolved": True}).status_code == 204
    assert api.get(f"/api/revisions/{rev}/discussions").json()["threads"][1]["resolved"]
    assert api.put(base + theirs["id"] + "/resolved", json={"resolved": False}).status_code == 204
    note = api.post(base + theirs["id"] + "/reply", json={"body": "frist"}).json()["id"]
    assert api.patch(base + theirs["id"] + f"/notes/{note}", json={"body": "first"}).status_code == 204
    last = api.get(f"/api/revisions/{rev}/discussions").json()["threads"][1]
    assert (last["resolved"], last["notes"][-1]["body"], last["notes"][-1]["mine"]) == (False, "first", True)
    other = theirs["notes"][0]["id"]
    assert api.patch(base + theirs["id"] + f"/notes/{other}", json={"body": "hijack"}).json()["error"] == "gitlab_forbidden" == api.delete(base + theirs["id"] + f"/notes/{other}").json()["error"]
    assert api.delete(base + theirs["id"] + f"/notes/{note}").status_code == 204
    assert [n["id"] for n in api.get(f"/api/revisions/{rev}/discussions").json()["threads"][1]["notes"]] == [n["id"] for n in theirs["notes"]]
    assert [x["action"] for x in app.service.db.all("SELECT action FROM write_log ORDER BY id")] == ["resolve", "reopen", "reply", "edit", "edit", "delete", "delete"]


def test_read_only_token_cannot_write_anything(app, api, rev):
    one = draft(api, rev, ("new", 60)).json()["id"]
    app.service.demo.overrides["/personal_access_tokens/self"] = {"scopes": ["read_api"], "user_id": 99}
    app.service._scopes.clear()
    t = api.get(f"/api/revisions/{rev}/discussions").json()["threads"][1]
    base = f"/api/revisions/{rev}/discussions/{t['id']}"
    answers = [api.post(f"/api/drafts/{one}/send"), api.put(base + "/resolved", json={"resolved": True}), api.patch(base + "/notes/501", json={"body": "x"}), api.delete(base + "/notes/501")]
    assert {(r.status_code, r.json()["error"]) for r in answers} == {(403, "gitlab_token_cannot_write")} and sent(app) == []
    assert [d["state"] for d in api.get(f"/api/revisions/{rev}/drafts").json()] == ["local"]


def test_new_version_is_noticed_and_unchanged_files_stay_viewed(app, api, rev):
    R = "tools/reconcile.py"
    for path in (S, R):
        api.put(f"/api/revisions/{rev}/viewed", json={"path": path, "viewed": True})
    assert api.get(f"/api/revisions/{rev}/remote").json() == {"newer": False, "state": "opened"}
    app.service.demo.v2 = True  # someone pushes a commit that changes PaymentService.java
    before = api.get(f"/api/revisions/{rev}").json()
    assert api.get(f"/api/revisions/{rev}/remote").json()["newer"] and api.get(f"/api/revisions/{rev}").json() == before  # noticing changes nothing
    new = api.post("/api/open", json={"project": PROJECT, "iid": 42}).json()["latest"]
    assert api.get(f"/api/revisions/{new}").json()["viewed"] == [R] and api.get(f"/api/revisions/{rev}").json()["viewed"] == sorted([S, R])
    assert not api.get(f"/api/revisions/{rev}/remote").json()["newer"]
    api.post("/api/open", json={"project": PROJECT, "iid": 42})
    assert api.get(f"/api/revisions/{new}").json()["viewed"] == [R]


def test_compare_with_an_earlier_version(start):
    app = start()
    with app.client() as c:
        old = c.post("/api/open", json={"project": PROJECT, "iid": 42}).json()["revision"]
        v1 = c.get(f"/api/revisions/{old}").json()["head_sha"]
        app.service.demo.v2 = True
        new = c.post("/api/open", json={"project": PROJECT, "iid": 42}).json()["latest"]
        files = c.get(f"/api/revisions/{new}/commit-files", params={"commit": "since:" + v1}).json()
        assert sorted(f["path"].split("/")[-1] for f in files) == ["CardGateway.java", "PaymentService.java"]
        d = c.get(f"/api/revisions/{new}/diff", params={"path": S, "commit": "since:" + v1}).json()
        assert d["same"] == {"old": False, "new": True} and sum(r[0] == "add" for r in d["rows"]) == 1
        for bad in ("since:" + "0" * 40, "since:" + c.get(f"/api/revisions/{new}").json()["head_sha"]):
            assert c.get(f"/api/revisions/{new}/commit-files", params={"commit": bad}).status_code == 404
        assert c.get(f"/api/revisions/{old}/commit-files", params={"commit": "since:" + v1}).status_code == 404


def test_history_and_blame(api, rev):
    R = "tools/reconcile.py"
    h = api.get(f"/api/revisions/{rev}/history", params={"path": R}).json()
    assert [c["title"] for c in h["commits"]] == ["Ignore unsettled rows and subtract refunds in reconciliation", "Checkout service"] and h["complete"]
    b = api.get(f"/api/revisions/{rev}/blame", params={"path": R}).json()
    text = api.get(f"/api/revisions/{rev}/file", params={"path": R}).json()["text"]
    assert len(b["lines"]) == text.count("\n") and [b["commits"][b["lines"][i]]["author"] for i in (0, 8)] == ["Mina Okafor", "Priya Raman"]
    assert b["lines"][8] == h["commits"][0]["sha"] and b["commits"][b["lines"][0]]["title"] == "Checkout service"
    for path, status in (("nope", 404), ("src/main/resources/logo.png", 409)):
        assert api.get(f"/api/revisions/{rev}/blame", params={"path": path}).status_code == status
    assert api.get(f"/api/revisions/{rev}/history", params={"path": "nope"}).status_code == 404


@pytest.mark.parametrize("had_state", [False, True])
def test_database_from_before_draft_state_is_upgraded(tmp_path, monkeypatch, had_state):
    """Regression: draft.state was first added inside an existing step, so databases already past it never got the column."""
    from review_workbench import db
    add = db.MIGRATIONS[3][0]
    with monkeypatch.context() as m:
        m.setattr(db, "MIGRATIONS", db.MIGRATIONS[:3])
        old = db.Database(tmp_path / "review.db")
        if had_state:
            with old.write() as c:
                c.execute(add)
    new = db.Database(tmp_path / "review.db")
    assert new.one("PRAGMA user_version")["user_version"] == len(db.MIGRATIONS) and new.all("SELECT state FROM draft") == [] and new.all("SELECT name FROM ai_model") == []


def test_comment_templates_are_validated(api):
    prefs = api.get("/api/preferences").json()
    assert prefs["templates"] == []
    good = {**prefs, "templates": [{"name": "Nit", "body": "**Nit:** "}]}
    assert api.put("/api/preferences", json=good).status_code == 204 and api.get("/api/preferences").json() == good
    for bad in ([{"name": "", "body": "x"}], [{"name": "x", "body": ""}], [{"name": "x" * 61, "body": "x"}], [{"name": "x", "body": "x"}] * 31, "x"):
        assert api.put("/api/preferences", json={**prefs, "templates": bad}).status_code == 422
    assert api.get("/api/preferences").json() == good


def test_side_by_side_ratio_is_bounded_and_older_preferences_still_load(app, api):
    prefs = api.get("/api/preferences").json()
    assert prefs["split"] == 50
    for bad in (19.9, 80.5, "x"):
        assert api.put("/api/preferences", json={**prefs, "split": bad}).status_code == 422
    assert api.put("/api/preferences", json={**prefs, "split": 35.5}).status_code == 204 and api.get("/api/preferences").json()["split"] == 35.5
    app.service.put_setting("preferences", {k: v for k, v in prefs.items() if k != "split"} | {"left": 420})  # saved before the setting existed
    assert api.get("/api/preferences").json() == {**prefs, "left": 420, "split": 50}


def test_viewed_mark_is_not_carried_when_a_file_cannot_be_compared(app, api, rev, monkeypatch):
    """Regression: two failed lookups looked like two identical files."""
    api.put(f"/api/revisions/{rev}/viewed", json={"path": "tools/reconcile.py", "viewed": True})
    app.service.demo.v2 = True
    from review_workbench import git
    monkeypatch.setattr(git, "blob_id", lambda *a: None)
    new = api.post("/api/open", json={"project": PROJECT, "iid": 42}).json()["latest"]
    assert api.get(f"/api/revisions/{new}").json()["viewed"] == []
