"""Review logic: opening merge requests, pinned revisions, discussions, local drafts and progress."""
import hashlib
import json
import re
import threading
import time
from datetime import UTC, datetime
from functools import lru_cache
from urllib.parse import unquote, urlsplit

from . import ai, chat, git, navigation, review, reviewer, tools
from .diffmap import FileDiff, Unverified
from .gitlab import PROJECT, GitLabError, ReadClient, WriteClient, check_origin, check_ssh_url

MR_FIELDS = ("iid", "title", "description", "state", "draft", "source_branch", "target_branch", "web_url", "created_at", "updated_at", "labels")


class AppError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def person(u):
    return {"name": (u or {}).get("name", "Unknown"), "username": (u or {}).get("username", "")}


# Commits are immutable, so these results never go stale.
changed_files = lru_cache(64)(git.files)
commit_list = lru_cache(64)(git.commits)


class Service:
    def __init__(self, db, store, tokens, ca_file=None, demo=None, navigator=None, ai_keys=None):
        self.db, self.store, self.tokens, self.ca_file, self.demo, self.navigator = db, store, tokens, ca_file, demo, navigator
        self.ai_keys = ai_keys or tokens  # API keys for models: the same kind of store as the GitLab token, secrets.json or memory
        self.reviewer = reviewer.Reviewer(db, self._review_changes, self._gateway_checked)
        self.answers = chat.Answers(db, self._gateway_checked, self._chat_tools)  # the chat (AD-28) gets its model the same way as reviews, and its tools from here (AD-29)
        self._scopes, self._diffs, self._lock = {}, {}, threading.Lock()  # what GitLab confirmed about each token
        with db.write() as c:  # a comment that was being sent when the app stopped may or may not have arrived
            c.execute("UPDATE draft SET state='unknown' WHERE state='sending'")

    # --- setup ---------------------------------------------------------------------------------------------------
    def setting(self, key):
        row = self.db.one("SELECT value FROM setting WHERE key=?", key)
        return json.loads(row["value"]) if row else None

    def put_setting(self, key, value):
        with self.db.write() as c:
            c.execute("INSERT INTO setting VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))

    @property
    def instance(self):
        """Stable name of the configured GitLab. The demo server's port changes, its identity does not."""
        return "demo" if self.demo else (self.setting("gitlab") or {}).get("url")

    @property
    def url(self):
        return self.demo.url if self.demo else self.instance

    def status(self):
        g = self.setting("gitlab") or {}
        return dict(demo=bool(self.demo), url=self.demo.public_url if self.demo else g.get("url"), ssh_host=g.get("ssh_host"),
                    token=bool(self.instance and self.tokens.get(self.instance)))

    def configure(self, url, ssh_host):
        if self.demo:
            raise AppError(409, "demo", "The demo uses its own built-in GitLab data.")
        try:
            origin = check_origin(url)
        except ValueError as e:
            raise AppError(400, "bad_url", str(e)) from None
        if ssh_host and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-]*", ssh_host):
            raise AppError(400, "bad_host", "Enter the SSH host as a plain host name.")
        self.put_setting("gitlab", {"url": origin.geturl(), "ssh_host": ssh_host or origin.hostname})

    def set_token(self, token, remember):
        if not self.instance:
            raise AppError(409, "not_configured", "Set the GitLab address first.")
        if not re.fullmatch(r"[\x21-\x7e]{8,255}", token):
            raise AppError(400, "bad_token", "That does not look like a GitLab token.")
        self._scopes[token] = ReadClient(self.url, token, self.ca_file).verify_token()
        if not remember:
            self.forget_token()  # otherwise an older stored token would come back after a restart
        return dict(saved=self.tokens.set(self.instance, token, remember))

    def forget_token(self):
        if not self.tokens.clear(self.instance):
            raise AppError(500, "token_kept", "The saved token could not be removed. Stop Roz Lens and delete its line in secrets.json in the data folder.")

    def client(self, write=False):
        token = self.instance and self.tokens.get(self.instance)
        if not token:
            raise AppError(401, "no_token", "Enter your GitLab token to continue.")
        c = (WriteClient if write else ReadClient)(self.url, token, self.ca_file)
        if token not in self._scopes:  # a remembered token may have changed since it was saved
            self._scopes[token] = c.verify_token()
        if write and "api" not in self._scopes[token]["scopes"]:
            raise GitLabError("token_cannot_write")
        return c

    # --- repositories and merge requests ---------------------------------------------------------------------------
    def repositories(self):
        return self.db.all("SELECT id, project FROM repository WHERE instance=? ORDER BY project", self.instance)

    def add_repository(self, project):
        project = project.strip().strip("/")
        if not PROJECT.fullmatch(project):
            raise AppError(400, "bad_project", "Enter the project path, such as group/subgroup/project.")
        path = self.client().get("project", project=project)[0]["path_with_namespace"]
        with self.db.write() as c:
            c.execute("INSERT OR IGNORE INTO repository(instance, project) VALUES(?,?)", (self.instance, path))
        return self.repositories()

    def remove_repository(self, repo_id):
        with self.db.write() as c:
            c.execute("DELETE FROM repository WHERE id=? AND instance=?", (repo_id, self.instance))

    def merge_requests(self, repo_id, state, page):
        repo = self.db.one("SELECT project FROM repository WHERE id=? AND instance=?", repo_id, self.instance)
        if not repo:
            raise AppError(404, "not_found", "That repository is not in your list.")
        items, following = self.client().page("mr_list", page=page, project=repo["project"], state=state)
        return dict(project=repo["project"], next=following, items=[
            {**{k: m.get(k) for k in ("iid", "title", "state", "draft", "source_branch", "target_branch", "updated_at")}, "author": person(m.get("author"))} for m in items])

    def parse_mr_url(self, url):
        base, u = urlsplit(self.status()["url"] or ""), urlsplit(url.strip())
        if (u.scheme, u.netloc.lower()) != (base.scheme, base.netloc.lower()) or not u.path.startswith(base.path):
            raise AppError(400, "wrong_host", "That link is not on your configured GitLab.")
        m = re.fullmatch(r"/(.+?)(?:/-)?/merge_requests/(\d{1,9})(?:/.*)?", unquote(u.path[len(base.path):]))
        if not m or not PROJECT.fullmatch(m[1]):
            raise AppError(400, "bad_link", "That is not a merge request link.")
        return m[1], int(m[2])

    def open_mr(self, project, iid):
        """Records the latest revision, then returns the one the user was already reviewing, if any."""
        c = self.client()
        info = c.get("project", project=project)[0]
        project = info["path_with_namespace"]  # GitLab ignores case in links, our records do not
        key = dict(project=project, iid=iid)
        mr = c.get("mr", **key)[0]
        refs = mr.get("diff_refs") or {}
        if not all(git.SHA.fullmatch(refs.get(k) or "") for k in ("base_sha", "start_sha", "head_sha")):
            raise AppError(409, "no_diff", "GitLab has no diff for this merge request yet.")
        ids = (self.instance, project, iid, refs["base_sha"], refs["start_sha"], refs["head_sha"])
        latest = self.db.one("SELECT id FROM revision WHERE instance=? AND project=? AND iid=? AND base_sha=? AND start_sha=? AND head_sha=?", *ids)
        if self.demo:
            remote = self.demo.remote
        else:
            try:
                remote = check_ssh_url(info.get("ssh_url_to_repo"), self.setting("gitlab")["ssh_host"])
            except ValueError:
                raise AppError(409, "ssh_host", "GitLab gave an SSH address on a different host than the one configured.") from None
        self.store.fetch_mr(self.instance, project, remote, iid, refs["base_sha"], refs["head_sha"])
        snapshot = {**{k: mr.get(k) for k in MR_FIELDS}, "author": person(mr.get("author")), "fork": mr.get("source_project_id") != mr.get("target_project_id")}
        if latest:
            snapshot["diffs"] = json.loads(self.db.one("SELECT snapshot FROM revision WHERE id=?", latest["id"])["snapshot"])["diffs"]
        else:
            try:
                snapshot["diffs"], _ = c.pages("mr_diffs", per_page=20, **key)  # GitLab 17.9 can fail with a 500 when one page carries 50 large diffs
            except GitLabError as e:
                if e.code != "not_found":
                    raise
                snapshot["diffs"] = c.get("mr_changes", **key)[0]["changes"]
            if c.get("mr", **key)[0].get("diff_refs") != refs:
                raise AppError(409, "mr_moved", "The merge request changed while it was being opened. Please try again.")
        versions, _ = c.pages("mr_versions", **key)
        number = next((len(versions) - i for i, v in enumerate(versions) if v.get("head_commit_sha") == refs["head_sha"] and v.get("start_commit_sha") == refs["start_sha"]), None)
        with self.db.write() as d:
            d.execute("""INSERT INTO revision(instance, project, iid, base_sha, start_sha, head_sha, version, observed_at, snapshot) VALUES(?,?,?,?,?,?,?,?,?)
                         ON CONFLICT DO UPDATE SET snapshot=excluded.snapshot, version=excluded.version""", (*ids, number, now(), json.dumps(snapshot)))
            newest = d.execute("SELECT id FROM revision WHERE instance=? AND project=? AND iid=? AND base_sha=? AND start_sha=? AND head_sha=?", ids).fetchone()[0]
            d.execute("""INSERT INTO session(instance, project, iid, revision_id, opened_at) VALUES(?,?,?,?,?)
                         ON CONFLICT DO UPDATE SET opened_at=excluded.opened_at""", (self.instance, project, iid, newest, datetime.now(UTC).isoformat()))
            current = d.execute("SELECT revision_id FROM session WHERE instance=? AND project=? AND iid=?", ids[:3]).fetchone()[0]
            d.execute("INSERT INTO setting VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (f"latest:{self.instance}/{project}!{iid}", json.dumps(newest)))
        if not latest and current != newest:
            self._carry_viewed(current, newest)
        return dict(revision=current, latest=newest)

    def _carry_viewed(self, old_id, new_id):
        """A file keeps its viewed mark in a new version only if both sides of its diff are byte-for-byte the same."""
        old, new = self._revision(old_id), self._revision(new_id)
        marks = {v["path"] for v in self.db.all("SELECT path FROM viewed WHERE revision_id=?", old_id)}
        was = {f["path"]: f for f in changed_files(old["repo"], old["base_sha"], old["head_sha"])} if marks else {}

        def same(f, o, side, sha, absent):
            was_id = git.blob_id(new["repo"], old[sha], o[side])  # None means it could not be read, which proves nothing
            return f["status"] == absent or (was_id is not None and was_id == git.blob_id(new["repo"], new[sha], f[side]))
        keep = [f["path"] for f in changed_files(new["repo"], new["base_sha"], new["head_sha"]) if marks
                if (o := was.get(f["path"])) and f["path"] in marks and (o["status"], o["old_path"]) == (f["status"], f["old_path"])
                and same(f, o, "old_path", "base_sha", "added") and same(f, o, "new_path", "head_sha", "deleted")]
        with self.db.write() as c:
            c.executemany("INSERT OR IGNORE INTO viewed VALUES(?,?)", [(new_id, p) for p in keep])

    def remote(self, rev_id):
        """Asks GitLab whether the merge request has moved past what is stored here. Changes nothing."""
        r = self._revision(rev_id)
        mr = self.client().get("mr", project=r["project"], iid=r["iid"])[0]
        refs = mr.get("diff_refs") or {}
        known = self._revision(self.setting(f"latest:{r['instance']}/{r['project']}!{r['iid']}"))
        return dict(newer=any(refs.get(k) != known[k] for k in ("base_sha", "start_sha", "head_sha")), state=mr.get("state"))

    def use_revision(self, rev_id):
        r = self._revision(rev_id)
        with self.db.write() as c:
            c.execute("UPDATE session SET revision_id=? WHERE instance=? AND project=? AND iid=?", (rev_id, r["instance"], r["project"], r["iid"]))

    def recent(self):
        rows = self.db.all("SELECT s.project, s.iid, r.id AS revision, r.snapshot FROM session s JOIN revision r ON r.id=s.revision_id WHERE s.instance=? ORDER BY s.opened_at DESC LIMIT 10", self.instance)
        return [{**{k: r[k] for k in ("project", "iid", "revision")}, "title": json.loads(r["snapshot"])["title"]} for r in rows]

    # --- one pinned revision ----------------------------------------------------------------------------------------
    def _revision(self, rev_id):
        r = self.db.one("SELECT * FROM revision WHERE id=? AND instance=?", rev_id, self.instance)
        if not r:
            raise AppError(404, "not_found", "That revision is not available.")
        r["repo"] = self.store.path(r["instance"], r["project"])
        return r

    def revision(self, rev_id):
        r = self._revision(rev_id)
        snap = json.loads(r["snapshot"])
        diffs = snap.pop("diffs")
        all_revs = self.db.all("""SELECT r.id, r.version, r.head_sha, r.base_sha, r.observed_at, (SELECT COUNT(*) FROM draft d WHERE d.revision_id=r.id) AS drafts
                                  FROM revision r WHERE instance=? AND project=? AND iid=? ORDER BY r.id""", r["instance"], r["project"], r["iid"])
        files = changed_files(r["repo"], r["base_sha"], r["head_sha"])
        return dict(id=r["id"], project=r["project"], mr=snap, base_sha=r["base_sha"], start_sha=r["start_sha"], head_sha=r["head_sha"], version=r["version"],
                    latest=self.setting(f"latest:{r['instance']}/{r['project']}!{r['iid']}"), revisions=all_revs, files=files, listed_by_gitlab=len(diffs),
                    commits=commit_list(r["repo"], r["base_sha"], r["head_sha"]), viewed=[v["path"] for v in self.db.all("SELECT path FROM viewed WHERE revision_id=?", rev_id)],
                    tabs=self.setting(f"tabs:{rev_id}"))

    def _commit_range(self, r, commit):
        if commit is None:
            return r["base_sha"], r["head_sha"]
        if commit.startswith("since:"):  # everything that changed after an earlier version of this merge request
            other = self.db.one("SELECT id FROM revision WHERE instance=? AND project=? AND iid=? AND head_sha=? AND id!=?", r["instance"], r["project"], r["iid"], commit[6:], r["id"])
            if not other:
                raise AppError(404, "not_found", "That version is not available.")
            return commit[6:], r["head_sha"]
        if not git.is_ancestor(r["repo"], commit, r["head_sha"]):
            raise AppError(404, "not_found", "That commit is not part of this revision.")
        return git.parent(r["repo"], commit), commit

    def commit_files(self, rev_id, commit):
        r = self._revision(rev_id)
        return changed_files(r["repo"], *self._commit_range(r, commit))

    def _file(self, r, path, commit=None):
        a, b = self._commit_range(r, commit)
        f = next((f for f in changed_files(r["repo"], a, b) if f["path"] == path), None)
        if not f:
            raise AppError(404, "not_found", "That file is not changed here.")
        return a, b, f

    def _diff(self, r, path, commit=None, ignore_whitespace=False):
        key = (r["id"], path, commit, ignore_whitespace)
        cached = self._diffs.get(key)
        if cached is None:
            a, b, f = self._file(r, path, commit)
            d = FileDiff(r["repo"], a, b, f, ignore_whitespace)
            if commit is None and not ignore_whitespace:
                entry = next((e for e in json.loads(r["snapshot"])["diffs"] if (e["old_path"], e["new_path"]) == (f["old_path"], f["new_path"])), None)
                d.verify(entry)
            with self._lock:
                while len(self._diffs) >= 128:
                    self._diffs.pop(next(iter(self._diffs)))
                self._diffs[key] = d
            return d
        return cached

    def _same(self, r, f, a, b):
        """Which sides of a single commit's diff show exactly the file that the full merge request diff shows.
        Comments belong to lines of the full diff, so they are only placed on a side that is identical."""
        mr = next((m for m in changed_files(r["repo"], r["base_sha"], r["head_sha"]) if m["path"] == f["path"]), None)
        if not mr:
            return {"old": False, "new": False}

        def same(side, sha, ours, empty):
            if empty in (f["status"], mr["status"]):
                return f["status"] == mr["status"]
            one = git.blob_id(r["repo"], sha, f[side + "_path"])
            return one is not None and one == git.blob_id(r["repo"], r["base_sha" if side == "old" else "head_sha"], mr[side + "_path"])
        return {"old": same("old", a, f, "added"), "new": same("new", b, f, "deleted")}

    def diff(self, rev_id, path, commit=None, ignore_whitespace=False):
        r = self._revision(rev_id)
        a, b, f = self._file(r, path, commit)
        same = self._same(r, f, a, b) if commit else {"old": True, "new": True}
        try:
            d = self._diff(r, path, commit, ignore_whitespace)
            # Positions always come from the full MR diff, whatever is being displayed.
            canonical = d if commit is None and not ignore_whitespace else self._diff(r, path) if all(same.values()) else None
        except Unverified as e:
            return dict(file=f, unavailable=str(e))
        reason = "Drafts are not available here, because this view shows the file differently from the whole merge request." if canonical is None else canonical.reason
        return dict(file=f, same=same, old_text=d.old_text, new_text=d.new_text, rows=[(x.kind, x.old, x.new) for x in d.rows], no_inline=reason,
                    anchors={s: ranges(v) for s, v in canonical.anchors.items()} if canonical else {"old": [], "new": []})

    def tree(self, rev_id):
        r = self._revision(rev_id)
        return git.tree(r["repo"], r["head_sha"])

    def file(self, rev_id, path):
        r = self._revision(rev_id)
        raw = git.blob(r["repo"], r["head_sha"], path)
        if b"\0" in raw[:8000]:
            return dict(path=path, unavailable="This is a binary file.")
        if len(raw) > 5 << 20:
            return dict(path=path, unavailable="This file is larger than 5 MB and is not shown.")
        return dict(path=path, text=re.sub(r"\r(?!\n)", "␍", git.text(raw)))

    def history(self, rev_id, path):
        r = self._revision(rev_id)
        git.blob(r["repo"], r["head_sha"], path)
        found, complete = git.history(r["repo"], r["head_sha"], path)
        return dict(commits=found, complete=complete)

    def blame(self, rev_id, path):
        r = self._revision(rev_id)
        if "unavailable" in (shown := self.file(rev_id, path)):
            raise AppError(409, "unavailable", shown["unavailable"])
        lines, found = git.blame(r["repo"], r["head_sha"], path)
        return dict(lines=lines, commits=found)

    # --- models ----------------------------------------------------------------------------------------------------
    def ai_models(self):
        default = self.setting("ai_default")
        return dict(models=[dict(name=m["name"], address=m["address"], model=m["model"], key=bool(self.ai_keys.get("ai:" + m["name"])), default=m["name"] == default,
                                                                 time_limit=m["time_limit"], thinking_off=bool(m["thinking_off"]), reviews_at_once=m["reviews_at_once"])
                                                                     for m in self.db.all("SELECT name, address, model, time_limit, thinking_off, reviews_at_once FROM ai_model ORDER BY name COLLATE NOCASE")])

    def save_ai_model(self, name, address, model, key, remember, time_limit=10, thinking_off=False, reviews_at_once=2):
        address = ai.check_address(address)
        old = self.db.one("SELECT address FROM ai_model WHERE name=?", name)
        if not old and self.db.one("SELECT COUNT(*) AS n FROM ai_model")["n"] >= 20:
            raise AppError(409, "too_many", "Remove a model before adding another.")
        if old and old["address"] != address and not key:  # a stored key is never sent to a new address
            self.forget_ai_key(name)
        with self.db.write() as c:
            c.execute("""INSERT INTO ai_model(name, address, model, created_at, time_limit, thinking_off, reviews_at_once) VALUES(?,?,?,?,?,?,?)
                         ON CONFLICT(name) DO UPDATE SET address=excluded.address, model=excluded.model, time_limit=excluded.time_limit, thinking_off=excluded.thinking_off,
                                                         reviews_at_once=excluded.reviews_at_once""",
                      (name, address, model, now(), time_limit, int(thinking_off), reviews_at_once))
        if key:
            if not remember:
                self.forget_ai_key(name)  # otherwise an older stored key would come back after a restart
            self.ai_keys.set("ai:" + name, key, remember)
        if not self.setting("ai_default"):
            self.put_setting("ai_default", name)
        self.reviewer.schedule()  # more reviews at once: those waiting for this model start now; fewer: they start later, and none is stopped (AD-30)

    def forget_ai_key(self, name):
        if not self.ai_keys.clear("ai:" + name):
            raise AppError(500, "key_kept", "The saved key could not be removed. Stop Roz Lens and delete its line in secrets.json in the data folder.")

    def delete_ai_model(self, name):
        self.forget_ai_key(name)
        with self.db.write() as c:
            c.execute("DELETE FROM ai_model WHERE name=?", (name,))
        if self.setting("ai_default") == name:
            self.put_setting("ai_default", next((m["name"] for m in self.ai_models()["models"]), None))

    def set_ai_default(self, name):
        self._ai_model(name)
        self.put_setting("ai_default", name)

    def _ai_model(self, name):
        m = self.db.one("SELECT name, address, model, time_limit, thinking_off FROM ai_model WHERE name=?", name or self.setting("ai_default") or "")
        if not m:
            raise AppError(404, "no_model", "Add a model in Settings first.")
        return m

    def _gateway(self, name, test=False):
        """The one place a model's key is read: for the connection test here, for reviews in reviewer.py and for the chat in chat.py. A test waits at most two minutes."""
        m = self._ai_model(name)
        limit = min(m["time_limit"] * 60, ai.TEST_LIMIT) if test else m["time_limit"] * 60
        return ai.Gateway(m["address"], self.ai_keys.get("ai:" + m["name"]), m["model"], self.ca_file, limit, bool(m["thinking_off"])), m

    def _gateway_checked(self, name):
        try:
            return self._gateway(name)
        except AppError as e:
            raise reviewer.Refused(e.status, e.code, e.message) from None

    def ask_model(self, purpose, messages, name=None, **options):
        """One whole answer, counted and timed; its text is recorded nowhere. Reviews are asked by reviewer.py instead, in parts and with progress."""
        m, started, result, reply = self._ai_model(name), time.monotonic(), "failed", None
        try:
            reply = self._gateway(m["name"], test=True)[0].complete(messages, **options)
            result = "answered"
            return reply
        except ai.AIError as e:
            result = e.code
            raise
        finally:
            with self.db.write() as c:
                c.execute("INSERT INTO ai_log(at, name, purpose, result, input_tokens, output_tokens, ms) VALUES(?,?,?,?,?,?,?)",
                          (now(), m["name"], purpose, result, reply and reply.usage.get("input"), reply and reply.usage.get("output"), int((time.monotonic() - started) * 1000)))

    def test_ai_model(self, name):
        """Sends one fixed sentence, and no code, to find out whether the address, model and key work."""
        started = time.monotonic()
        reply = self.ask_model("test", [{"role": "user", "content": "Reply with the single word: ready"}], name, max_tokens=256)
        return dict(reply=reply.text.strip()[:200], model=reply.model, ms=int((time.monotonic() - started) * 1000), usage=reply.usage)

    # --- review by a model: only on the user's request, and nothing it says reaches GitLab unless the user makes and sends a draft ---
    def _review_changes(self, rev_id):
        """The changed files of a version for a review, with the lines GitLab can take a comment on where the position was verified."""
        r, out = self._revision(rev_id), []
        for f in changed_files(r["repo"], r["base_sha"], r["head_sha"]):
            try:
                d = self._diff(r, f["path"])
            except Unverified as e:  # binary, too large, or not a regular file
                out.append(review.Change(f["path"], f["status"], skipped=str(e)))
                continue
            out.append(review.Change(f["path"], f["status"], d.rows, anchors=frozenset() if d.reason else frozenset(d.anchors["new"])))
        return out

    def ai_runs(self, rev_id):
        self._revision(rev_id)
        return dict(runs=self.reviewer.runs(rev_id))

    def ai_run(self, run_id):
        run = self.reviewer.run(run_id)
        if not run:
            raise AppError(404, "not_found", "That review does not exist.")
        self._revision(run["revision_id"])
        return run

    def ai_queue(self):
        """The reviews that are running or waiting, over all merge requests of this GitLab, each with what is needed to name it and to open it."""
        out = []
        for q in self.reviewer.queue():
            r = self.db.one("SELECT project, iid, version, head_sha, snapshot FROM revision WHERE id=? AND instance=?", q["revision"], self.instance)
            if r:
                out.append({**q, "project": r["project"], "iid": r["iid"], "version": r["version"], "head_sha": r["head_sha"], "title": json.loads(r["snapshot"])["title"]})
        return dict(reviews=out)

    def start_ai_run(self, rev_id, name=None, profile="quick"):
        self._revision(rev_id)
        try:
            return self.ai_run(self.reviewer.start(rev_id, name, profile))
        except reviewer.Refused as e:
            raise AppError(e.status, e.code, e.message) from None

    def cancel_ai_run(self, run_id):
        self.ai_run(run_id)
        try:
            self.reviewer.cancel(run_id)
        except reviewer.Refused as e:
            raise AppError(e.status, e.code, e.message) from None

    def _finding(self, finding_id):
        f = self.db.one("""SELECT f.*, v.revision_id FROM ai_finding f JOIN ai_run v ON v.id=f.run_id JOIN revision r ON r.id=v.revision_id
                           WHERE f.id=? AND r.instance=? AND f.state='open'""", finding_id, self.instance)
        if not f:
            raise AppError(404, "not_found", "That finding is no longer open.")
        return f

    def draft_ai_finding(self, finding_id):
        """Turns a finding into a draft on this computer, which the user can edit, send or delete like any other."""
        f = self._finding(finding_id)
        body, at = (f"**{f['title']}**\n\n" if f["title"] else "") + f["body"], ("new", f["line"])
        draft = self.add_draft(f["revision_id"], body, f["path"], at, at) if f["inline"] else self.add_draft(f["revision_id"], f"`{f['path']}{':' + str(f['line']) if f['line'] else ''}`\n\n{body}")
        self._close_finding(finding_id, "drafted", draft)
        return draft

    def dismiss_ai_finding(self, finding_id):
        self._finding(finding_id)
        self._close_finding(finding_id, "dismissed")

    def _close_finding(self, finding_id, state, draft_id=None):
        with self.db.write() as c:
            c.execute("UPDATE ai_finding SET state=?, draft_id=? WHERE id=?", (state, draft_id, finding_id))

    # --- chat with a model (issue #32, AD-28): sends what the user typed and attached, and the conversation so far; kept here, never sent to GitLab ---
    def chat_attachment(self, rev_id, a):
        """What one attachment holds at this version, and the names it is shown and sent under. A selection brings its own text, the lines the user selected."""
        r, kind, path = self._revision(rev_id), a["kind"], a.get("path")
        name = path and path.split("/")[-1]
        if kind in ("selection", "file") and not path or kind == "finding" and not a.get("finding") or kind == "discussion" and not a.get("discussion") or \
                kind == "selection" and (a.get("side") not in ("old", "new") or not a.get("start") or not a.get("end") or a["end"] < a["start"] or a.get("text") is None):
            raise AppError(422, "invalid", "That attachment is not complete.")
        keep = {k: a.get(k) for k in ("path", "side", "start", "end", "commit", "finding", "discussion") if a.get(k) is not None}
        if kind == "selection":
            commit = a.get("commit") or ""
            span, where = f"{a['start']}–{a['end']}" if a["end"] != a["start"] else str(a["start"]), f" since {commit[6:14]}" if commit.startswith("since:") else f" in commit {commit[:8]}" if commit else ""
            label, text = f"{name}:{span}{' (old version)' if a['side'] == 'old' else ''}{where}", a["text"]
            about = f"{path}, line{'s' if a['end'] != a['start'] else ''} {span} of the {a['side']} version{where}"
        elif kind == "file":
            shown = self.file(rev_id, path)
            if "unavailable" in shown:
                raise AppError(409, "unavailable", shown["unavailable"])
            label, about, text = f"{name} (whole file)", f"{path}, the whole file at this version", shown["text"]
        elif kind == "diff":
            files = [f for f in changed_files(r["repo"], r["base_sha"], r["head_sha"]) if path in (None, f["path"])]
            if path and not files:
                raise AppError(404, "not_found", "That file is not changed here.")
            changes = []
            for f in files:
                try:
                    changes.append(review.Change(f["path"], f["status"], self._diff(r, f["path"]).rows))
                except Unverified as e:  # binary, too large, or not a regular file
                    changes.append(review.Change(f["path"], f["status"], skipped=str(e)))
            parts, coverage = review.plan(changes, review.Profile("chat", "diff-1", chat.ATTACHMENT_CHARS, 1, 1))
            label = f"Changes to {name}" if path else "Diff of this version"
            if any(c["state"] in ("partly", "not_covered") for c in coverage):
                raise AppError(413, "too_large", f"{label} is more than the {chat.ATTACHMENT_CHARS:,} characters one attachment can hold. Attach single files or selected lines instead.")
            if not parts:
                raise AppError(409, "unavailable", "There are no changed lines to attach here.")
            left = [f"{c['path']} ({c['reason'].rstrip('.')})" for c in coverage if c["state"] == "skipped"]
            text = parts[0].text.rstrip("\n")
            about = (f"the changes to {path}" if path else "the changes of this version") + (", as changed lines with three lines around each. Each line starts with its number in the new version "
                                                                                             "(removed lines have none), then + (added), - (removed) or a space (unchanged)") + (f". Not included: {'; '.join(left)}" if left else "")
        elif kind == "finding":
            f = self.db.one("""SELECT f.* FROM ai_finding f JOIN ai_run v ON v.id=f.run_id JOIN revision x ON x.id=v.revision_id
                               WHERE f.id=? AND x.instance=? AND x.project=? AND x.iid=?""", a["finding"], r["instance"], r["project"], r["iid"])
            if not f:
                raise AppError(404, "not_found", "That finding does not exist.")
            where = f"{f['path']}{':' + str(f['line']) if f['line'] else ''}"
            label, about = f"Finding: {f['title'] or f['body'][:60]}", f"a finding of an earlier AI review of this merge request, about {where}"
            text = f"{f['severity']} severity{', ' + f['category'] if f['category'] else ''}, about {where}\n\n" + (f"{f['title']}\n\n" if f["title"] else "") + f["body"]
        else:
            t = next((t for t in self.discussions(rev_id)["threads"] if t["id"] == a["discussion"]), None)
            if not t:
                raise AppError(404, "not_found", "That discussion is not on this merge request.")
            where = t.get("path") and f"{t['path'].split('/')[-1]}{':' + str(t['line']) if t.get('line') else ''}"
            label = f"Discussion on {where}" if where else f"Discussion by {t['notes'][0]['author']['name']}"
            about = "a discussion on the merge request" + (f", about {t['path']}{':' + str(t['line']) if t.get('line') else ''}" if where else "") + (" (resolved)" if t["resolved"] else "")
            text = "\n\n".join(f"{n['author']['name']} wrote on {n['created_at'][:10]}:\n{n['body']}" for n in t["notes"])
        if len(text) > chat.ATTACHMENT_CHARS:
            raise AppError(413, "too_large", f"{label} is {len(text):,} characters, more than the {chat.ATTACHMENT_CHARS:,} one attachment can hold. Select fewer lines instead.")
        # sha names what the chip showed, so a question can send only that: a discussion may change between attaching and sending
        return dict(kind=kind, **keep, label=label, about=about, text=text, chars=len(text), sha=hashlib.sha256(json.dumps([about, text]).encode()).hexdigest())

    def _chat(self, chat_id):
        c = self.db.one("SELECT * FROM chat WHERE id=? AND instance=?", chat_id, self.instance)
        if not c:
            raise AppError(404, "not_found", "That chat no longer exists.")
        return c

    def chats(self, rev_id):
        """This merge request's conversations, newest first."""
        r = self._revision(rev_id)
        return dict(chats=self.db.all("""SELECT c.id, c.title, c.created_at, c.updated_at, (SELECT COUNT(*) FROM chat_message m WHERE m.chat_id=c.id AND m.role='user') AS questions
                                         FROM chat c WHERE c.instance=? AND c.project=? AND c.iid=? ORDER BY c.id DESC""", r["instance"], r["project"], r["iid"]))

    def chat(self, chat_id):
        c, question = self._chat(chat_id), None
        rows = self.db.all("""SELECT m.id, m.role, m.text, m.attachments, m.revision_id, v.version, v.head_sha, m.status, m.name, m.model, m.time_limit, m.received, m.thinking,
                                     m.finish, m.error, m.steps, m.note, m.created_at, m.started_at, m.finished_at FROM chat_message m JOIN revision v ON v.id=m.revision_id WHERE m.chat_id=? ORDER BY m.id""", chat_id)
        for m in rows:
            m["attachments"], m["steps"] = json.loads(m["attachments"]), json.loads(m["steps"])
            if m["role"] == "user":
                question = m
            else:
                m["inline"] = self._inline_place(question) if m["text"] and m["status"] != "ANSWERING" else None
        return dict(id=c["id"], title=c["title"], created_at=c["created_at"], messages=rows)

    def _inline_place(self, question):
        """Where an answer can become an inline draft: the last line of the question's one selection, if that is a line GitLab takes a comment on."""
        a = question["attachments"][0] if question and len(question["attachments"]) == 1 else {}
        if a.get("kind") != "selection" or a.get("commit"):
            return None
        try:
            r = self._revision(question["revision_id"])
            d = self._diff(r, a["path"])
            row = d.rows[d.row(a["side"], a["end"])]
            at = ("new", row.new) if row.new else ("old", row.old)
            d.position({k: r[k] for k in ("base_sha", "start_sha", "head_sha")}, at, at)
        except (Unverified, AppError, git.GitError):
            return None
        return dict(path=a["path"], side=at[0], line=at[1])

    def _chat_tools(self, rev_id):
        """What the model may read while answering a question asked on this version: its head commit, through Git objects (tools.py). Definition and
        references only when code navigation is on and serves a language this version has files in; otherwise they are not offered."""
        r = self._revision(rev_id)
        served = set(self.navigation()["languages"])
        ready = served and any(navigation.LANGUAGES.get(f["path"][f["path"].rfind("."):].lower()) in served for f in git.tree(r["repo"], r["head_sha"]) if "." in f["path"])

        def navigate(op, path, line, column):
            try:
                return self.navigate(rev_id, op, path, line, column)
            except AppError as e:
                raise tools.ToolError(e.message) from None
        return tools.Repo(r["repo"], r["head_sha"], navigate if ready else None)

    def ask_chat(self, rev_id, question, attachments, name=None, chat_id=None):
        """A question, in a new conversation or the given one. Each attachment is read again here, so what is stored is exactly what is sent, and must still be what was shown when it was attached."""
        r = self._revision(rev_id)
        if chat_id is not None:
            c = self._chat(chat_id)
            if (c["project"], c["iid"]) != (r["project"], r["iid"]):
                raise AppError(404, "not_found", "That chat belongs to another merge request.")
        sent = [self.chat_attachment(rev_id, a) for a in attachments]
        for a, s in zip(attachments, sent):
            if a.get("sha") != s["sha"]:
                raise AppError(409, "changed", f"{s['label']} has changed since it was attached. Remove it and attach it again to see what will be sent.")
        try:
            return self.chat(self.answers.ask(rev_id, question, sent, name, chat_id, (r["instance"], r["project"], r["iid"])))
        except reviewer.Refused as e:
            raise AppError(e.status, e.code, e.message) from None

    def stop_chat(self, chat_id):
        self._chat(chat_id)
        try:
            self.answers.stop(chat_id)
        except reviewer.Refused as e:
            raise AppError(e.status, e.code, e.message) from None

    def delete_chat(self, chat_id):
        self._chat(chat_id)
        try:
            self.answers.stop(chat_id)
        except reviewer.Refused:
            pass  # nothing was being answered
        with self.db.write() as c:
            c.execute("DELETE FROM chat WHERE id=?", (chat_id,))

    def draft_chat_answer(self, message_id, inline=False):
        """Turns an answer into a draft on this computer, on the version it was asked on. Like every draft, it reaches GitLab only when the user sends it."""
        m = self.db.one("SELECT m.* FROM chat_message m JOIN chat c ON c.id=m.chat_id WHERE m.id=? AND c.instance=? AND m.role='assistant'", message_id, self.instance)
        if not m or not m["text"].strip():
            raise AppError(404, "not_found", "That answer does not exist, or has no text.")
        if m["status"] == "ANSWERING":
            raise AppError(409, "answering", "Wait until the answer is complete.")
        if not inline:
            return self.add_draft(m["revision_id"], m["text"])
        q = self.db.one("SELECT revision_id, attachments FROM chat_message WHERE chat_id=? AND id<? AND role='user' ORDER BY id DESC LIMIT 1", m["chat_id"], message_id)
        place = self._inline_place(q and {**q, "attachments": json.loads(q["attachments"])})
        if not place:
            raise AppError(409, "no_line", "This answer can only become a general draft.")
        at = (place["side"], place["line"])
        return self.add_draft(m["revision_id"], m["text"], place["path"], at, at)

    def navigation(self):
        return self.navigator.status() if self.navigator else dict(enabled=False, reason="Code navigation is turned off.", languages=[], problems={})

    def navigate(self, rev_id, op, path=None, line=None, column=None, query=None, language=None):
        """One of a fixed list of questions about the code at this version, answered by a sandboxed language server."""
        r = self._revision(rev_id)
        if path is not None:
            git.blob(r["repo"], r["head_sha"], path)
            language = navigation.LANGUAGES.get(path[path.rfind("."):].lower() if "." in path else "")
        if language not in self.navigation()["languages"]:
            raise AppError(409, "navigation_unavailable", self.navigation()["reason"] or "Code navigation is not available for this kind of file.")
        try:
            return self.navigator.ask(r["repo"], r["head_sha"], language, op, path, line, column, query)
        except navigation.Unavailable as e:
            raise AppError(503, "navigation_failed", str(e)) from None

    def search(self, rev_id, query, regex, case, glob):
        r = self._revision(rev_id)
        hits, truncated = git.search(r["repo"], r["head_sha"], query, regex, case, glob)
        return dict(hits=hits, truncated=truncated)

    # --- live GitLab data -------------------------------------------------------------------------------------------
    def pipelines(self, rev_id):
        r = self._revision(rev_id)
        c = self.client()
        items, _ = c.page("mr_pipelines", project=r["project"], iid=r["iid"])
        if not items:
            return dict(pipeline=None)
        p = next((p for p in items if p.get("sha") == r["head_sha"]), items[0])
        try:  # a fork's pipeline belongs to the fork, which the user may not be allowed to see
            (jobs, complete), problem = c.pages("pipeline_jobs", project=p.get("project_id") or r["project"], pipeline=p["id"], limit=5), None
        except GitLabError as e:
            jobs, complete, problem = [], True, e.message
        return dict(pipeline={k: p.get(k) for k in ("id", "status", "sha", "web_url")}, for_this_revision=p.get("sha") == r["head_sha"], jobs_complete=complete, jobs_problem=problem,
                    merge_result=bool(re.fullmatch(r"refs/merge-requests/\d+/(merge|train)", p.get("ref") or "")),
                    jobs=[{k: j.get(k) for k in ("id", "name", "stage", "status", "web_url", "allow_failure")} for j in jobs])

    def discussions(self, rev_id):
        r, c = self._revision(rev_id), self.client()
        me = self._scopes[c._token]
        can_write = "api" in me["scopes"]
        threads, complete = c.pages("mr_discussions", project=r["project"], iid=r["iid"])
        out = []
        for t in threads:
            notes = [n for n in t["notes"] if not n.get("system")]
            if notes:
                resolvable = [n for n in notes if n.get("resolvable")]
                out.append(dict(id=t["id"], **self._place(r, notes[0].get("position")), resolvable=bool(resolvable), resolved=bool(resolvable) and all(n.get("resolved") for n in resolvable),
                                notes=[dict(id=n["id"], mine=can_write and (n.get("author") or {}).get("id") == me["user_id"] is not None, author=person(n.get("author")), created_at=n["created_at"], edited=n.get("updated_at", n["created_at"]) != n["created_at"], body=n["body"]) for n in notes]))
        return dict(threads=out, complete=complete, can_reply=can_write)

    # --- GitLab writes: each happens once, when the user asks, and is never repeated automatically --------------------
    def _send(self, r, action, target, call):
        result = "unknown"
        try:
            answer = call(self.client(write=True))
            result = "sent"
            return answer
        except GitLabError as e:
            result = "unknown" if e.code == "write_unknown" else "refused: " + e.code
            raise
        finally:
            with self.db.write() as c:  # what and when, never the text
                c.execute("INSERT INTO write_log(at, action, target, result) VALUES(?,?,?,?)", (now(), action, f"{r['project']}!{r['iid']} {target}", result))

    def reply(self, rev_id, discussion, body):
        r = self._revision(rev_id)
        return dict(id=self._send(r, "reply", f"discussion {discussion}", lambda c: c.reply(r["project"], r["iid"], discussion, body))["id"])

    def resolve(self, rev_id, discussion, resolved):
        r = self._revision(rev_id)
        self._send(r, "resolve" if resolved else "reopen", f"discussion {discussion}", lambda c: c.resolve(r["project"], r["iid"], discussion, resolved))

    def edit_note(self, rev_id, discussion, note, body):
        r = self._revision(rev_id)
        self._send(r, "edit", f"note {note}", lambda c: c.edit(r["project"], r["iid"], discussion, note, body))

    def delete_note(self, rev_id, discussion, note):
        r = self._revision(rev_id)
        self._send(r, "delete", f"note {note}", lambda c: c.delete(r["project"], r["iid"], discussion, note))

    def send_draft(self, draft_id):
        """Turns one local draft into a GitLab comment. The draft is removed only when GitLab confirms it."""
        with self.db.write() as c:
            self._own_draft(c, draft_id)
            d = dict(c.execute("SELECT * FROM draft WHERE id=?", (draft_id,)).fetchone())
            if d["state"] == "sending":
                raise AppError(409, "sending", "This draft is already being sent.")
            c.execute("UPDATE draft SET state='sending' WHERE id=?", (draft_id,))
        r, state = self._revision(d["revision_id"]), d["state"]
        try:
            position = d["position"] and json.loads(d["position"])
            if position:  # its lines belong to one version of the merge request
                refs = self.client().get("mr", project=r["project"], iid=r["iid"])[0].get("diff_refs") or {}
                if any(refs.get(k) != r[k] for k in ("base_sha", "start_sha", "head_sha")):
                    raise AppError(409, "stale_revision", "The merge request has changed since this draft was written, so it was not sent. Open the latest version and write it there.")
            try:
                made = self._send(r, "comment", f"{d['path']}:{d['end_line']}" if position else "general", lambda c: c.comment(r["project"], r["iid"], d["body"], position))
            except GitLabError as e:
                state = "unknown" if e.code == "write_unknown" else "local"
                raise
            state = "sent"
        finally:
            with self.db.write() as c:
                c.execute("DELETE FROM draft WHERE id=?" if state == "sent" else "UPDATE draft SET state=? WHERE id=?", (draft_id,) if state == "sent" else (state, draft_id))
        got = ((made.get("notes") or [{}])[0].get("position") or {}) if position else {}
        moved = position and any(got.get(k) != position.get(k) for k in ("old_path", "new_path", "old_line", "new_line"))
        return dict(warning="GitLab stored this comment on a different line than the one you chose. Check it in the discussions." if moved else None)

    def _place(self, r, p):
        """Shows a thread inline only when its stored position lands exactly on one of our rows."""
        if not p:
            return dict(kind="general")
        path, line = p.get("new_path") or p.get("old_path"), p.get("new_line") or p.get("old_line")
        place = dict(kind="outdated", path=path, line=line, side="new" if p.get("new_line") else "old")
        if p.get("position_type") == "text" and (p.get("base_sha"), p.get("head_sha")) == (r["base_sha"], r["head_sha"]):
            try:
                i = self._diff(r, path).locate(p)
            except (Unverified, AppError, git.GitError):
                i = None
            place["kind"] = "unplaced" if i is None else "inline"
            start = (p.get("line_range") or {}).get("start") or {}
            place["start_line"] = start.get("new_line") or start.get("old_line")
        elif (p.get("base_sha"), p.get("head_sha")) == (r["base_sha"], r["head_sha"]):
            place["kind"] = "unplaced"
        return place

    # --- local drafts and progress ------------------------------------------------------------------------------------
    def drafts(self, rev_id):
        r = self._revision(rev_id)
        return self.db.all("""SELECT d.id, d.revision_id, v.version, v.head_sha, d.path, d.start_side, d.start_line, d.end_side, d.end_line, d.excerpt, d.body, d.state, d.created_at, d.updated_at
                              FROM draft d JOIN revision v ON v.id=d.revision_id WHERE v.instance=? AND v.project=? AND v.iid=? ORDER BY d.id""", r["instance"], r["project"], r["iid"])

    def add_draft(self, rev_id, body, path=None, start=None, end=None):
        r, position, excerpt = self._revision(rev_id), None, None
        if path is not None:
            try:
                d = self._diff(r, path)
                refs = {k: r[k] for k in ("base_sha", "start_sha", "head_sha")}
                position = json.dumps(d.position(refs, start, end))
                excerpt = "\n".join(x.text for x in d.rows[d.row(*start): d.row(*end) + 1][:12])
            except Unverified as e:
                raise AppError(409, "unverified_position", str(e)) from None
        with self.db.write() as c:
            t = now()
            return c.execute("INSERT INTO draft(revision_id, path, start_side, start_line, end_side, end_line, position, excerpt, body, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                             (rev_id, path, *(start or (None, None)), *(end or (None, None)), position, excerpt, body, t, t)).lastrowid

    def _own_draft(self, c, draft_id):
        if not c.execute("SELECT 1 FROM draft d JOIN revision r ON r.id=d.revision_id WHERE d.id=? AND r.instance=?", (draft_id, self.instance)).fetchone():
            raise AppError(404, "not_found", "That draft no longer exists.")

    def edit_draft(self, draft_id, body):
        with self.db.write() as c:
            self._own_draft(c, draft_id)
            if not c.execute("UPDATE draft SET body=?, updated_at=? WHERE id=? AND state!='sending'", (body, now(), draft_id)).rowcount:
                raise AppError(409, "sending", "This draft is being sent to GitLab.")

    def delete_draft(self, draft_id):
        with self.db.write() as c:
            self._own_draft(c, draft_id)
            c.execute("DELETE FROM draft WHERE id=?", (draft_id,))

    def set_viewed(self, rev_id, path, viewed):
        self._file(self._revision(rev_id), path)
        with self.db.write() as c:
            c.execute("INSERT OR IGNORE INTO viewed VALUES(?,?)" if viewed else "DELETE FROM viewed WHERE revision_id=? AND path=?", (rev_id, path))


def ranges(lines):
    out = []
    for n in sorted(lines):
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return out
