"""Reviews by a model as persistent runs (AI-1). A run belongs to one immutable version (base and head commit), records which model, profile and
instruction version it used, and is never replaced: a new review is a new run. Each run executes on its own background thread, its parts one
after another; a model runs as many reviews at the same time as its setting allows and the others wait in the order asked (AD-30). Runs report
progress, can be cancelled, and a run that was going on when the app stopped is marked interrupted, never resumed by itself: asking a model
again is always the user's decision. Only this module and the evaluation decide what is sent, and both take it from review.py."""
import json
import logging
import sqlite3
import threading
import time
from datetime import UTC, datetime

from . import ai, review

ACTIVE = ("QUEUED", "PLANNING", "COLLECTING_CONTEXT", "REVIEWING", "VERIFYING")
FINAL = ("COMPLETED", "PARTIAL", "FAILED", "CANCELLED", "INTERRUPTED")
FATAL = {"no_key", "bad_address", "key_rejected", "not_found", "redirect_refused", "tls_error", "thinking_refused"}  # every later request of the run would fail the same way
MAX_WAITING = 20  # runs queued or running at once, over all merge requests
log = logging.getLogger(__name__)


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


class Refused(Exception):
    def __init__(self, status, code, message):
        super().__init__(code)
        self.status, self.code, self.message = status, code, message


class Cancelled(Exception):
    pass


class Reviewer:
    def __init__(self, db, changes, gateway):
        """changes(revision id) -> [review.Change]; gateway(model name) -> (ai.Gateway, {name, address, model}), raising ai.AIError or Refused."""
        self.db, self._changes, self._gateway = db, changes, gateway
        self._events, self._streams, self._lock, self._running = {}, {}, threading.Lock(), {}  # _running: run id -> model name, for each run that has a thread
        self.recover()

    def recover(self):
        """At start-up nothing is running yet, so a run left in a running state was cut off by a stop or a crash. Its finished parts are kept."""
        with self.db.write() as c:
            c.execute(f"UPDATE ai_task SET status='INTERRUPTED', finished_at=? WHERE status IN ('QUEUED', 'RUNNING') AND run_id IN (SELECT id FROM ai_run WHERE status IN {ACTIVE})", (now(),))
            c.execute(f"UPDATE ai_run SET status='INTERRUPTED', finished_at=?, error=? WHERE status IN {ACTIVE}",
                      (now(), "Review Workbench stopped while this review was running. Findings from parts that had finished are kept."))

    # --- asking -----------------------------------------------------------------------------------------------------------------
    def start(self, rev_id, name, profile="quick"):
        prof = review.PROFILES.get(profile)
        if not prof:
            raise Refused(422, "invalid", "There is no such review profile.")
        _, meta = self._gateway(name)  # fails now, not later, when the model or its key is missing
        r = self.db.one("SELECT base_sha, head_sha FROM revision WHERE id=?", rev_id)
        try:
            with self.db.write() as c:
                if c.execute(f"SELECT COUNT(*) FROM ai_run WHERE status IN {ACTIVE}").fetchone()[0] >= MAX_WAITING:
                    raise Refused(429, "busy", "Several reviews are already waiting. Wait for one to finish, or cancel one.")
                run_id = c.execute("""INSERT INTO ai_run(revision_id, base_sha, head_sha, name, address, model, profile, prompt_version, prompt_sha, status, created_at)
                                      VALUES(?,?,?,?,?,?,?,?,?,'QUEUED',?)""", (rev_id, r["base_sha"], r["head_sha"], meta["name"], meta["address"], meta["model"], prof.name,
                                                                               prof.prompt, review.prompt_sha(prof.prompt), now())).lastrowid
        except sqlite3.IntegrityError:  # the database allows one running review per version
            raise Refused(409, "running", "A review of this version is already running.") from None
        with self._lock:
            self._events[run_id] = threading.Event()
        self.schedule()
        return run_id

    def schedule(self):
        """Starts every waiting review whose model has a free place, first asked first (AD-30). Called when a review is asked for, when one ends and
        when a model is saved. The places taken are the threads that exist, so whatever happened to a review, its place is free once its thread ends."""
        with self._lock:
            limits = {m["name"]: m["reviews_at_once"] for m in self.db.all("SELECT name, reviews_at_once FROM ai_model")}
            for r in self.db.all("SELECT id, name FROM ai_run WHERE status='QUEUED' ORDER BY id"):
                taken = sum(1 for name in self._running.values() if name == r["name"])
                if r["id"] in self._events and r["id"] not in self._running and taken < limits.get(r["name"], 1):  # no event: start() has not finished with it yet
                    threading.Thread(target=self._work, args=(r["id"],), name=f"review-{r['id']}", daemon=True).start()
                    self._running[r["id"]] = r["name"]

    def cancel(self, run_id):
        with self.db.write() as c:
            row = c.execute("SELECT status FROM ai_run WHERE id=?", (run_id,)).fetchone()
            if not row or row[0] not in ACTIVE:
                raise Refused(409, "not_running", "This review is not running.")
            c.execute("UPDATE ai_run SET cancel=1 WHERE id=?", (run_id,))
        with self._lock:
            event = self._events.get(run_id)
        if event:
            event.set()  # first, so a request that starts now sees it
        with self.db.write() as c:  # waiting, or nothing is working on it any more (its worker failed): it ends here
            c.execute(f"UPDATE ai_run SET status='CANCELLED', finished_at=? WHERE id=? AND (status='QUEUED' OR (? AND status IN {ACTIVE}))", (now(), run_id, event is None))
            c.execute("UPDATE ai_task SET status='CANCELLED' WHERE run_id=? AND status IN ('QUEUED', 'RUNNING') AND (SELECT status FROM ai_run WHERE id=?)='CANCELLED'", (run_id, run_id))
        with self._lock:
            stream = self._streams.get(run_id)
            if run_id not in self._running:
                self._events.pop(run_id, None)  # it was waiting and never got a thread, which would have dropped it
        if stream:
            stream.close()  # stops the request now, also one still waiting for the model to start answering

    # --- reading ----------------------------------------------------------------------------------------------------------------
    def runs(self, rev_id):
        return self.db.all("""SELECT r.id, r.status, r.name, r.model, r.profile, r.created_at, r.finished_at,
                                     (SELECT COUNT(*) FROM ai_finding f WHERE f.run_id=r.id) AS findings, (SELECT COUNT(*) FROM ai_finding f WHERE f.run_id=r.id AND f.state='open') AS open
                              FROM ai_run r WHERE r.revision_id=? ORDER BY r.id DESC""", rev_id)

    def queue(self):
        """Every review that is running or waiting, over all merge requests: the running ones first, each group in the order asked. A waiting one has
        its place in line for its model. Only names, numbers and times: no text that was sent or received, no address and no key."""
        rows = self.db.all(f"""SELECT r.id, r.revision_id AS revision, r.name, r.model, r.status, r.created_at,
                                      (SELECT COUNT(*) FROM ai_task t WHERE t.run_id=r.id) AS parts, (SELECT COUNT(*) FROM ai_task t WHERE t.run_id=r.id AND t.status!='QUEUED') AS part,
                                      (SELECT COUNT(*) FROM ai_run q WHERE q.status='QUEUED' AND q.name=r.name AND q.id<=r.id) AS place
                               FROM ai_run r WHERE r.status IN {ACTIVE} ORDER BY r.status='QUEUED', r.id""")
        return [{**r, "status": "waiting" if r["status"] == "QUEUED" else "running", "place": r["place"] if r["status"] == "QUEUED" else None} for r in rows]

    def run(self, run_id):
        r = self.db.one("SELECT * FROM ai_run WHERE id=?", run_id)
        if not r:
            return None
        r["budget"] = json.loads(r["budget"])
        r["tasks"] = self.db.all("SELECT id, seq, files, manifest, chars, estimated_tokens, status, started_at, received, thinking, model_reported, input_tokens, output_tokens, finish, dropped, ms, error FROM ai_task WHERE run_id=? ORDER BY seq", run_id)
        for t in r["tasks"]:
            t["files"], t["manifest"] = json.loads(t["files"]), json.loads(t["manifest"])
        done = [t for t in r["tasks"] if t["status"] == "DONE"]
        planned = json.loads(r["coverage"])  # what was planned; while running it is shown as such, afterwards only answered requests count
        r["coverage"] = planned if r["status"] in ACTIVE else review.settle(planned, {t["seq"] for t in done})
        r["usage"] = {k: sum(t[k + "_tokens"] for t in done) if done and all(t[k + "_tokens"] is not None for t in done) else None for k in ("input", "output")}
        r["findings"] = self.db.all("SELECT id, task_id, path, line, inline, shown, category, severity, title, body, state, draft_id FROM ai_finding WHERE run_id=? ORDER BY id", run_id)
        return r

    # --- running ----------------------------------------------------------------------------------------------------------------
    def _work(self, run_id):
        try:
            self._execute(run_id)
        except Exception as e:  # never leave a run looking alive; the text of an error can quote code, so only its kind is logged
            log.error("review %s failed: %s", run_id, type(e).__name__)
            try:
                self._finish(run_id, "FAILED", "Something went wrong while reviewing. Try again.")
            except Exception as e2:  # the run stays active; cancel() can still end it, since no worker holds it any more
                log.error("review %s could not be marked failed: %s", run_id, type(e2).__name__)
        finally:
            with self._lock:
                self._events.pop(run_id, None)
                self._streams.pop(run_id, None)
                self._running.pop(run_id, None)
            try:
                self.schedule()  # its place is free: the next one waiting for this model starts
            except Exception as e:  # the next review asked for, or the next to end, schedules again
                log.error("the next review could not be started: %s", type(e).__name__)

    def _move(self, run_id, before, after, **values):
        sets = "".join(f", {k}=?" for k in values)
        with self.db.write() as c:
            return c.execute(f"UPDATE ai_run SET status=?{sets} WHERE id=? AND status=?", (after, *values.values(), run_id, before)).rowcount == 1

    def _finish(self, run_id, status, error=None):
        with self.db.write() as c:
            c.execute("UPDATE ai_task SET status='CANCELLED' WHERE run_id=? AND status IN ('QUEUED', 'RUNNING')", (run_id,))
            c.execute(f"UPDATE ai_run SET status=?, error=?, finished_at=? WHERE id=? AND status IN {ACTIVE}", (status, error, now(), run_id))

    def _task(self, task_id, **values):
        with self.db.write() as c:
            c.execute(f"UPDATE ai_task SET {', '.join(k + '=?' for k in values)} WHERE id=?", (*values.values(), task_id))

    def _execute(self, run_id):
        run = self.db.one("SELECT * FROM ai_run WHERE id=?", run_id)
        event = self._events.get(run_id) or threading.Event()
        if not self._move(run_id, "QUEUED", "PLANNING", started_at=now()):
            return  # cancelled while waiting
        prof = review.PROFILES[run["profile"]]
        changes = self._changes(run["revision_id"])
        parts, coverage = review.plan(changes, prof)
        anchors = {c.path: c.anchors for c in changes}
        budget = dict(part_chars=prof.part_chars, max_parts=prof.max_parts, max_tokens=prof.max_tokens, parts=len(parts), estimated_input_tokens=sum(p.estimated_tokens for p in parts))
        with self.db.write() as c:
            c.execute("UPDATE ai_run SET coverage=?, budget=? WHERE id=?", (json.dumps(coverage), json.dumps(budget), run_id))
            tasks = [c.execute("INSERT INTO ai_task(run_id, seq, kind, files, manifest, chars, estimated_tokens, status) VALUES(?,?,'review',?,?,?,?,'QUEUED')",
                               (run_id, i, json.dumps(p.files), json.dumps(p.manifest), len(p.text), p.estimated_tokens)).lastrowid for i, p in enumerate(parts, 1)]
        if not parts:
            return self._finish(run_id, "FAILED", "There are no text changes here to review.")
        if not self._move(run_id, "PLANNING", "REVIEWING"):
            return self._finish(run_id, "CANCELLED")
        try:
            gateway, meta = self._gateway(run["name"])
        except (ai.AIError, Refused) as e:
            return self._finish(run_id, "FAILED", e.message)
        if (meta["address"], meta["model"]) != (run["address"], run["model"]):
            return self._finish(run_id, "FAILED", "The model's settings changed after this review was asked for. Ask again.")
        budget.update(time_limit=meta["time_limit"], thinking_off=bool(meta["thinking_off"]))  # minutes one request may take, and whether thinking was turned off
        with self.db.write() as c:
            c.execute("UPDATE ai_run SET budget=? WHERE id=?", (json.dumps(budget), run_id))
        summaries, failures, cancelled = [], [], False
        for i, (part, task_id) in enumerate(zip(parts, tasks), 1):
            if event.is_set() or self.db.one("SELECT cancel FROM ai_run WHERE id=?", run_id)["cancel"]:
                cancelled = True
                break
            if failures and failures[-1].code in FATAL:
                self._task(task_id, status="SKIPPED", error="Not asked, because an earlier request failed in a way that would repeat.")
                continue
            try:
                summary = self._review(run, prof, gateway, part, i, len(parts), task_id, anchors, event)
                if summary:
                    summaries.append(summary if len(parts) == 1 else f"**Part {i}:** {summary}")
            except Cancelled:
                cancelled = True
                self._task(task_id, status="CANCELLED", finished_at=now())
                break
            except ai.AIError as e:
                failures.append(e)
                self._task(task_id, status="FAILED", error=e.message, finished_at=now())
        with self.db.write() as c:
            c.execute("UPDATE ai_run SET summary=? WHERE id=?", ("\n\n".join(summaries), run_id))
            done = c.execute("SELECT COUNT(*) FROM ai_task WHERE run_id=? AND status='DONE'", (run_id,)).fetchone()[0]
        if cancelled:
            return self._finish(run_id, "CANCELLED")
        error = failures[0].message if failures else None
        self._finish(run_id, "COMPLETED" if not failures else "PARTIAL" if done else "FAILED", error)

    def _review(self, run, prof, gateway, part, number, total, task_id, anchors, event):
        """One request. Its findings are stored at once, so a later failure does not lose them."""
        started, received, last = time.monotonic(), 0, 0.0
        self._task(task_id, status="RUNNING", started_at=now())
        result, reply, stream = "failed", None, None
        try:
            stream = gateway.stream(review.messages(part, number, total, prof.prompt), max_tokens=prof.max_tokens)
            with self._lock:
                self._streams[run["id"]] = stream
            if event.is_set():
                stream.close()
                raise Cancelled
            try:
                for piece in stream:  # an empty piece: the model is thinking
                    first, received = piece and not received, received + len(piece)
                    if event.is_set():
                        raise Cancelled
                    if first or time.monotonic() - last > 1:  # the first piece of the answer at once, so the status says the answer has started
                        last = time.monotonic()
                        self._task(task_id, received=received, thinking=stream.thinking)
            except ai.AIError:
                if event.is_set():  # closing the stream to cancel ends it early
                    raise Cancelled from None
                raise
            finally:
                stream.close()
                with self._lock:
                    self._streams.pop(run["id"], None)
            reply = stream.reply
            parsed = review.parse(reply.text)
            if parsed is None:
                result = "bad_answer"
                raise ai.AIError("not_a_review", detail="It was cut off at the length limit." if reply.finish == "length" else None)
            result = "answered"
        except Cancelled:
            result = "cancelled"
            raise
        except ai.AIError as e:
            result = result if result == "bad_answer" else e.code
            raise
        finally:
            ms = int((time.monotonic() - started) * 1000)
            usage = reply.usage if reply else {}
            with self.db.write() as c:
                c.execute("INSERT INTO ai_log(at, name, purpose, result, input_tokens, output_tokens, ms) VALUES(?,?,?,?,?,?,?)", (now(), run["name"], "review", result, usage.get("input"), usage.get("output"), ms))
                c.execute("UPDATE ai_task SET received=?, thinking=?, model_reported=?, input_tokens=?, output_tokens=?, finish=?, ms=? WHERE id=?",
                          (received, getattr(stream, "thinking", 0), reply and reply.model, usage.get("input"), usage.get("output"), reply and reply.finish, ms, task_id))
        with self.db.write() as c:
            for f in parsed["findings"]:
                if f["path"] in part.files:  # a finding about a file this request did not carry cannot be checked, so it is not kept
                    c.execute("""INSERT INTO ai_finding(run_id, task_id, path, line, inline, shown, category, severity, title, body) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                              (run["id"], task_id, f["path"], f["line"], int(f["line"] in anchors.get(f["path"], ()) and f["line"] in part.shown.get(f["path"], ())), int(f["line"] in part.shown.get(f["path"], ())),
                               f["category"], f["severity"], f["title"], f["body"]))
            c.execute("UPDATE ai_task SET status='DONE', finished_at=?, dropped=? WHERE id=?",
                      (now(), sum(1 for f in parsed["findings"] if f["path"] not in part.files), task_id))
        return parsed["summary"]
