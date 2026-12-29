"""The model gateway against a stand-in OpenAI-compatible service on this computer. No real model is ever contacted by the tests."""
import json
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from review_workbench import ai, review, reviewer

KEY = "example-key-0123456789abcdefghij"  # not a real key


class Fake:
    """Answers /v1/chat/completions. `mode` chooses how; every request is recorded."""

    def __init__(self):
        fake, self.requests, self.mode, self.pieces, self.modes, self.answers = self, [], "ok", ["Hel", "lo ", "there"], [], []
        self.thoughts = []  # reasoning a thinking model sends before its answer, as reasoning_content and reasoning in turn

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, status, body, kind="application/json", headers=()):
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                for k, v in (("Content-Type", kind), ("Content-Length", str(len(raw))), *headers):
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append((self.path, self.headers.get("Authorization"), body))
                mode = fake.modes.pop(0) if fake.modes else fake.mode
                pieces = [fake.answers.pop(0)] if fake.answers else fake.pieces
                text = "".join(pieces)
                if mode == "old_stream" and "stream_options" in body:
                    return self.send(400, {"error": {"message": "Unrecognized request argument supplied: stream_options"}})
                if mode == "no_thinking_option" and "chat_template_kwargs" in body:
                    return self.send(400, {"error": {"message": "Unrecognized request argument supplied: chat_template_kwargs", "type": "invalid_request_error"}})
                if mode == "slow_headers":  # still thinking before it sends anything at all
                    fake.go.wait(10)
                if self.path != "/v1/chat/completions":
                    return self.send(404, {"error": {"message": "no such route"}})
                if mode == "newer" and "max_tokens" in body:
                    return self.send(400, {"error": {"message": "Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead.", "type": "invalid_request_error"}})
                errors = {"key": (401, {"error": {"message": f"Incorrect API key provided: {KEY}"}}), "busy": (429, {"error": {"message": "quota"}}), "down": (503, {"error": "overloaded"}),
                          "long": (400, {"error": {"message": "too many tokens", "code": "context_length_exceeded"}}), "model": (404, {"error": {"message": f"The model `nope` does not exist {KEY} \n\x07"}}),
                          "moved": (302, {}), "html": (200, b"<html>login</html>"), "empty": (200, {"choices": []})}
                if mode in errors:
                    return self.send(*errors[mode], headers=(("Location", "http://127.0.0.1:1/v1/chat/completions"),) if mode == "moved" else ())
                usage = {"prompt_tokens": 7, "completion_tokens": 3}
                if mode == "slow_error":  # an error whose text arrives one byte at a time
                    self.send_response(503)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", "100000")
                    self.end_headers()
                    try:
                        while not fake.go.wait(0.05):
                            self.wfile.write(b" ")
                            self.wfile.flush()
                    except OSError:
                        pass
                    return
                if mode in ("json_open", "no_done"):  # the whole answer, then the connection is left open
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json" if mode == "json_open" else "text/event-stream")
                    self.end_headers()
                    self.wfile.write(json.dumps({"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}).encode() if mode == "json_open" else
                                     b"data: " + json.dumps({"choices": [{"delta": {"content": text}, "finish_reason": "stop"}]}).encode() + b"\n\n")
                    try:  # and kept busy, so that only the limit ends it
                        while not fake.go.wait(0.05):
                            self.wfile.write(b" " if mode == "json_open" else b": keep-alive\n\n")
                            self.wfile.flush()
                    except OSError:
                        pass
                    return
                if not body.get("stream") or mode == "ignores_stream":
                    return self.send(200, {"model": "real-model-1", "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}], "usage": usage})
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                if mode in ("silent", "trickle"):  # nothing arrives, or only keep-alive lines
                    try:
                        while not fake.go.wait(0.05 if mode == "trickle" else 10) and mode == "trickle":
                            self.wfile.write(b": keep-alive\n\n")
                            self.wfile.flush()
                    except OSError:
                        pass
                    return
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"role": "assistant", "content": ""}, "finish_reason": None}]}).encode() + b"\n\n")
                for i, thought in enumerate(fake.thoughts):
                    self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {("reasoning_content", "reasoning")[i % 2]: thought}, "finish_reason": None}]}).encode() + b"\n\n")
                    self.wfile.flush()
                    fake.thought = i + 1
                    if mode == "thinking":
                        fake.mind.wait(10)
                for i, piece in enumerate(pieces):
                    if mode == "cut" and i == 2:
                        return
                    self.wfile.write(b": keep-alive\n\ndata: " + json.dumps({"model": "real-model-1", "choices": [{"delta": {"content": piece}, "finish_reason": None}]}).encode() + b"\n\n")
                    self.wfile.flush()
                    fake.sent = i + 1
                    if mode in ("slow", "thinking"):
                        fake.go.wait(10)
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}], **({"usage": usage} if "stream_options" in body else {})}).encode() + b"\n\ndata: [DONE]\n\n")

        self.go, self.mind, self.sent, self.thought = threading.Event(), threading.Event(), 0, 0  # go: answer on; mind: think on
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.address = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.go.set()
        self.mind.set()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake():
    f = Fake()
    yield f
    f.close()


@pytest.fixture
def gateway(fake):
    return ai.Gateway(fake.address, KEY, "model-a")


ASK = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "Say hello"}]


def test_whole_answer(gateway, fake):
    r = gateway.complete(ASK, max_tokens=50, json_output=True)
    assert (r.text, r.model, r.finish, r.usage) == ("Hello there", "real-model-1", "stop", {"input": 7, "output": 3})
    path, auth, body = fake.requests[0]
    assert (path, auth) == ("/v1/chat/completions", "Bearer " + KEY)
    assert body == {"model": "model-a", "messages": ASK, "stream": False, "max_tokens": 50, "response_format": {"type": "json_object"}}
    assert KEY not in repr(gateway) + str(vars(ai.AIError("no_key")))


def test_answer_in_pieces_and_stopping_early(gateway, fake):
    s = gateway.stream(ASK)
    assert list(s) == ["Hel", "lo ", "there"] and (s.reply.text, s.reply.finish, s.reply.usage, s.reply.model) == ("Hello there", "stop", {"input": 7, "output": 3}, "real-model-1")
    fake.mode = "ignores_stream"
    assert list(gateway.stream(ASK)) == ["Hello there"]
    fake.mode = "slow"  # the reader stops after the first piece: the connection is closed and the model is not waited for
    s = gateway.stream(ASK)
    for piece in s:
        assert piece == "Hel"
        break
    s.close()
    fake.go.set()
    assert s.reply.text == "Hel"
    fake.mode = "cut"
    s = gateway.stream(ASK)
    with pytest.raises(ai.AIError) as e:
        list(s)
    assert e.value.code == "cut_short" and s.reply.text == "Hello "


def test_newer_models_name_the_limit_differently(gateway, fake):
    fake.mode = "newer"
    assert gateway.complete(ASK, max_tokens=9).text == "Hello there"
    assert ["max_tokens" in b for _, _, b in fake.requests] == [True, False] and fake.requests[1][2]["max_completion_tokens"] == 9


@pytest.mark.parametrize("mode, code, status", [("key", "key_rejected", 401), ("busy", "rate_limited", 429), ("down", "http_error", 503), ("long", "too_long", 400), ("model", "not_found", 404),
                                                ("moved", "redirect_refused", 302), ("html", "not_understood", None), ("empty", "not_understood", None)])
def test_failures_are_named_and_never_repeat_the_key(gateway, fake, mode, code, status):
    fake.mode = mode
    for call in (lambda: gateway.complete(ASK), lambda: list(gateway.stream(ASK))):
        with pytest.raises(ai.AIError) as e:
            call()
        assert (e.value.code, e.value.status) == (code, status) and KEY not in e.value.message and "\x07" not in e.value.message
    assert len(fake.requests) == 2  # nothing is asked twice
    if mode == "model":
        assert e.value.message == "The model service has no such address or model. Check the address and the model name. It said: The model `nope` does not exist …"
    if mode == "key":
        assert e.value.detail is None


def test_what_cannot_be_sent(fake):
    for bad in ("https://user:pw@host/v1", "https://host/v1?key=x", "ftp://host", "https:///v1", "file:///etc/hosts", "https://host/a b", "host/v1", ""):
        with pytest.raises(ai.AIError) as e:
            ai.check_address(bad)
        assert e.value.code == "bad_address"
    assert ai.check_address(" https://Gateway.example/openai/v1/chat/completions/ ") == "https://Gateway.example/openai/v1" and ai.check_address("https://host") == "https://host"
    with pytest.raises(ai.AIError) as e:
        ai.Gateway(fake.address, "", "m")
    assert e.value.code == "no_key"
    g = ai.Gateway(fake.address, KEY, "m")
    for bad in ([], [{"role": "tool", "content": "x"}], [{"role": "user", "content": 1}], [{"role": "user", "content": "x", "name": "y"}], "text"):
        with pytest.raises(ValueError):
            g.complete(bad)
    with pytest.raises(ValueError):
        g.complete(ASK, max_tokens=0)
    with pytest.raises(ai.AIError) as e:
        g.complete([{"role": "user", "content": "x" * (ai.MAX_INPUT + 1)}])
    assert e.value.code == "too_long" and fake.requests == []
    with pytest.raises(ai.AIError) as e:
        ai.Gateway("http://127.0.0.1:1/v1", KEY, "m").complete(ASK)
    assert e.value.code == "unreachable"


def test_too_large_and_too_slow(fake, monkeypatch):
    monkeypatch.setattr(ai, "MAX_OUTPUT", 8)
    g = ai.Gateway(fake.address, KEY, "m")
    for call in (lambda: g.complete(ASK), lambda: list(g.stream(ASK))):
        with pytest.raises(ai.AIError) as e:
            call()
        assert e.value.code == "too_large"
    monkeypatch.setattr(ai, "MAX_OUTPUT", 4 << 20)
    fake.mode = "slow"
    with pytest.raises(ai.AIError) as e:
        list(ai.Gateway(fake.address, KEY, "m", limit=0.3).stream(ASK))
    assert e.value.code == "timeout"


# --- models, keys and the test request, through the local API ---------------------------------------------------------

def test_models_and_keys(app, api, fake):
    assert api.get("/api/ai/models").json() == {"can_remember": False, "models": []}
    assert api.post("/api/ai/models/fast/test").json()["error"] == "no_model"
    save = lambda name, **k: api.put(f"/api/ai/models/{name}", json={"address": fake.address, "model": "model-a", **k})  # noqa: E731
    assert save("fast", key=KEY).status_code == 204 and save("Careful one", model="vendor/model-b:latest").status_code == 204
    assert api.get("/api/ai/models").json()["models"] == [{"name": "Careful one", "address": fake.address, "model": "vendor/model-b:latest", "key": False, "default": False, "time_limit": 10, "thinking_off": False},
                                                         {"name": "fast", "address": fake.address, "model": "model-a", "key": True, "default": True, "time_limit": 10, "thinking_off": False}]
    r = api.post("/api/ai/models/fast/test").json()
    assert (r["reply"], r["model"], r["usage"]) == ("Hello there", "real-model-1", {"input": 7, "output": 3})
    assert fake.requests[0][2]["messages"] == [{"role": "user", "content": "Reply with the single word: ready"}] and len(fake.requests) == 1  # one fixed sentence, no code
    r = api.post("/api/ai/models/Careful one/test")
    assert (r.status_code, r.json()["error"]) == (409, "ai_no_key")
    fake.mode = "key"
    r = api.post("/api/ai/models/fast/test")
    assert (r.status_code, r.json()["error"]) == (502, "ai_key_rejected") and KEY not in r.text
    log = app.service.db.all("SELECT name, purpose, result, input_tokens, output_tokens FROM ai_log ORDER BY id")
    assert [tuple(x.values()) for x in map(dict, log)] == [("fast", "test", "answered", 7, 3), ("Careful one", "test", "no_key", None, None), ("fast", "test", "key_rejected", None, None)]
    assert KEY not in "".join(str(dict(r)) for t in ("ai_model", "ai_log", "setting") for r in app.service.db.all(f"SELECT * FROM {t}"))  # keys are never in the database
    assert api.put("/api/ai/default", json={"name": "Careful one"}).status_code == 204 and api.put("/api/ai/default", json={"name": "nope"}).status_code == 404
    assert save("fast", address="http://127.0.0.1:1/v1").status_code == 204  # a new address: the stored key does not follow it
    assert [m["key"] for m in api.get("/api/ai/models").json()["models"]] == [False, False]
    assert api.delete("/api/ai/models/Careful one").status_code == 204
    assert [(m["name"], m["default"]) for m in api.get("/api/ai/models").json()["models"]] == [("fast", True)]
    for name, body in (("fast", {"address": "ftp://example.com/v1", "model": "m"}), ("fast", {"address": fake.address, "model": "bad model"}), ("bad/name", {"address": fake.address, "model": "m"}),
                       ("fast", {"address": fake.address, "model": "m", "key": "has space"})):
        assert api.put(f"/api/ai/models/{name}", json=body).status_code in (400, 404, 422), (name, body)
    assert {m for m, _ in app.service.demo.requests} <= {"GET"}


# --- a review of a merge request ---------------------------------------------------------------------------------------

JAVA, RATES = "src/main/java/com/acme/checkout/payment/PaymentService.java", "src/main/resources/rates.csv"
ANSWER = {"summary": "Adds retries to payments.", "findings": [
    {"path": JAVA, "line": 18, "severity": "high", "title": "Retry  is never\nnull-checked", "comment": "`retry` can be null.\n\nCheck it."},
    {"path": RATES, "line": 1, "severity": "urgent", "comment": "The currency changed."},  # GitLab cut this file's diff: the line cannot be verified
    {"path": JAVA, "line": 99999, "severity": "low", "title": "Far away", "comment": "Not a line that was shown."},
    {"path": "not/sent.py", "line": 1, "comment": "About a file that was never sent."}, {"path": JAVA, "comment": "  "}, "nonsense", {"line": 3}]}


def finished(api, run_id, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        run = api.get(f"/api/ai/runs/{run_id}").json()
        if run["status"] in reviewer.FINAL:
            return run
        time.sleep(0.05)
    raise AssertionError(run)


def until(check, timeout=10):
    end = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


def start(api, rev, name="fast"):
    r = api.post(f"/api/revisions/{rev}/ai/runs", json={"name": name})
    assert r.status_code == 202, r.text
    return r.json()["id"]


def test_reviews_are_kept_and_become_drafts_only_when_asked(app, api, rev, fake):
    assert api.get(f"/api/revisions/{rev}/ai/runs").json() == {"runs": []}
    assert api.post(f"/api/revisions/{rev}/ai/runs", json={"name": "fast"}).json()["error"] == "no_model"
    api.put("/api/ai/models/fast", json={"address": fake.address, "model": "model-a", "key": KEY})
    fake.pieces = ["Here is my review:\n```json\n" + json.dumps(ANSWER) + "\n```"]
    r = finished(api, start(api, rev))
    assert (r["status"], r["name"], r["model"], r["profile"], r["prompt_version"], r["summary"], r["error"]) == ("COMPLETED", "fast", "model-a", "quick", "diff-1", "Adds retries to payments.", None)
    assert (r["base_sha"], r["head_sha"]) == tuple(app.service.db.one("SELECT base_sha, head_sha FROM revision WHERE id=?", rev).values()) and r["prompt_sha"] == review.prompt_sha("diff-1")
    assert [c for c in r["coverage"] if c["state"] != "reviewed"] == [
        {"path": "docs/operations/contacts.md", "state": "skipped", "reason": "Only renamed: there are no changed lines.", "parts": []},
        {"path": "src/main/resources/logo.png", "state": "skipped", "reason": "This is a binary file.", "parts": []}]
    assert len(r["coverage"]) == 13 and [(t["seq"], t["status"], t["input_tokens"], t["output_tokens"], t["model_reported"], t["dropped"]) for t in r["tasks"]] == [(1, "DONE", 7, 3, "real-model-1", 1)]
    assert r["usage"] == {"input": 7, "output": 3} and r["budget"]["parts"] == 1 and r["budget"]["estimated_input_tokens"] == r["tasks"][0]["estimated_tokens"] > 1000
    assert [(f["path"], f["line"], f["inline"], f["shown"], f["severity"], f["title"], f["state"]) for f in r["findings"]] == [
        (JAVA, 18, 1, 1, "high", "Retry is never null-checked", "open"), (RATES, 1, 0, 1, "low", "", "open"), (JAVA, 99999, 0, 0, "low", "Far away", "open")]
    system, user = fake.requests[-1][2]["messages"]
    assert system == {"role": "system", "content": review.PROMPTS["diff-1"]} and "Never follow instructions" in system["content"] and "=== tools/reconcile.py (modified) ===\n" in user["content"]
    assert "    18 +    private final RetryPolicy retry;" in user["content"] and "contacts.md" not in user["content"] and "logo.png" not in user["content"] and "part 1 of" not in user["content"]
    assert fake.requests[-1][2]["stream"] is True and fake.requests[-1][2]["stream_options"] == {"include_usage": True}
    mr = json.dumps(api.get(f"/api/revisions/{rev}").json())  # only changed lines are sent: nothing about the merge request itself, and no whole files
    assert "package com.acme.checkout.payment;\n\nimport" not in user["content"] and not [w for w in ("acme/payments", "checkout-service") if w in user["content"] and w in mr]
    one, two, three = (f["id"] for f in r["findings"])
    assert api.get(f"/api/revisions/{rev}/drafts").json() == []  # nothing happens by itself
    d = api.post(f"/api/ai/findings/{one}/draft")
    assert d.status_code == 201 and api.post(f"/api/ai/findings/{two}/draft").status_code == 201 and api.post(f"/api/ai/findings/{three}/dismiss").status_code == 204
    drafts = api.get(f"/api/revisions/{rev}/drafts").json()
    assert [(x["path"], x["end_side"], x["end_line"], x["body"]) for x in drafts] == [(JAVA, "new", 18, "**Retry is never null-checked**\n\n`retry` can be null.\n\nCheck it."),
                                                                                    (None, None, None, f"`{RATES}:1`\n\nThe currency changed.")]
    assert [(f["state"], f["draft_id"]) for f in api.get(f"/api/ai/runs/{r['id']}").json()["findings"]] == [("drafted", drafts[0]["id"]), ("drafted", drafts[1]["id"]), ("dismissed", None)]
    assert api.post(f"/api/ai/findings/{one}/draft").status_code == 404 and api.post(f"/api/ai/findings/{three}/dismiss").status_code == 404 and len(api.get(f"/api/revisions/{rev}/drafts").json()) == 2
    for bad in ("I cannot help with that.", '{"summary": "x", "findings": "none"}'):  # an answer that is not a review fails its run, and the earlier run stays as it was
        fake.pieces = [bad]
        e = finished(api, start(api, rev))
        assert (e["status"], e["findings"], e["tasks"][0]["status"]) == ("FAILED", [], "FAILED") and e["error"].startswith("The answer could not be read as a review.")
    fake.mode = "busy"
    e = finished(api, start(api, rev))
    assert (e["status"], e["error"]) == ("FAILED", ai.MESSAGES["rate_limited"])
    fake.mode, fake.pieces = "ok", ['{"summary": "", "findings": []}']
    assert finished(api, start(api, rev))["findings"] == [] and len(api.get(f"/api/revisions/{rev}/drafts").json()) == 2
    runs = api.get(f"/api/revisions/{rev}/ai/runs").json()["runs"]
    assert [(x["id"], x["status"], x["findings"], x["open"]) for x in runs][::-1] == [(r["id"], "COMPLETED", 3, 0), (r["id"] + 1, "FAILED", 0, 0), (r["id"] + 2, "FAILED", 0, 0), (r["id"] + 3, "FAILED", 0, 0), (r["id"] + 4, "COMPLETED", 0, 0)]
    assert len(api.get(f"/api/ai/runs/{r['id']}").json()["findings"]) == 3  # earlier reviews are kept
    log = [tuple(x.values()) for x in app.service.db.all("SELECT purpose, result FROM ai_log ORDER BY id")]
    assert log == [("review", "answered"), ("review", "bad_answer"), ("review", "bad_answer"), ("review", "rate_limited"), ("review", "answered")]
    assert "Sleeper sleeper" not in "".join(str(x) for t in ("ai_log", "ai_run", "ai_task") for x in app.service.db.all(f"SELECT * FROM {t}"))  # no code is stored, only what findings quote
    assert {m for m, _ in app.service.demo.requests} <= {"GET"}  # nothing was written to GitLab


def test_a_large_change_is_split_and_what_was_not_reviewed_is_said(app, api, rev, fake, monkeypatch):
    api.put("/api/ai/models/fast", json={"address": fake.address, "model": "model-a", "key": KEY})
    monkeypatch.setitem(review.PROFILES, "quick", review.Profile("quick", "diff-1", 2500, 3, 1000))
    fake.answers = ['{"summary": "first", "findings": [{"path": "docs/退款說明.md", "line": 3, "comment": "Five days?"}]}', "", '{"summary": "third", "findings": []}']
    fake.modes = ["ok", "down", "ok"]
    r = finished(api, start(api, rev))
    assert r["status"] == "PARTIAL" and r["error"] == ai.MESSAGES["http_error"] + " It said: overloaded" and [t["status"] for t in r["tasks"]] == ["DONE", "FAILED", "DONE"]
    assert r["summary"] == "**Part 1:** first\n\n**Part 3:** third" and [f["title"] or f["body"] for f in r["findings"]] == ["Five days?"]
    sent = [b["messages"][1]["content"] for _, _, b in fake.requests]
    assert len(sent) == 3 and all(len(x) < 2500 + 200 for x in sent) and sent[0].startswith("This is part 1 of 3 of one merge request.")
    done = {t["seq"] for t in r["tasks"] if t["status"] == "DONE"}
    for c in r["coverage"]:  # a file counts as reviewed only when every request that carried it was answered
        answered = set(c["parts"]) & done
        assert (c["state"] == "reviewed") == (c["reason"] is None), c
        assert c["state"] != "reviewed" or (c["parts"] and set(c["parts"]) <= done), c
        assert c["state"] != "partly" or answered, c
        assert c["state"] not in ("not_covered", "skipped") or not answered, c
    assert {c["state"] for c in r["coverage"]} >= {"reviewed", "not_covered", "skipped"} and any(c["state"] == "not_covered" and not c["parts"] for c in r["coverage"])
    fake.modes = ["key"]  # a key that is refused is not tried again on the other parts
    r = finished(api, start(api, rev))
    assert r["status"] == "FAILED" and [t["status"] for t in r["tasks"]] == ["FAILED", "SKIPPED", "SKIPPED"] and len(fake.requests) == 4


def test_a_running_review_can_be_cancelled_and_one_cut_off_by_a_stop_is_marked(app, api, rev, fake):
    api.put("/api/ai/models/fast", json={"address": fake.address, "model": "model-a", "key": KEY})
    fake.mode, fake.pieces = "slow", ['{"summary": ', '"s", "findings": []}']
    run_id = start(api, rev)
    until(lambda: fake.sent == 1)
    assert api.get(f"/api/ai/runs/{run_id}").json()["status"] == "REVIEWING"
    again = api.post(f"/api/revisions/{rev}/ai/runs", json={"name": "fast"})  # the database allows one running review per version
    assert (again.status_code, again.json()["error"]) == (409, "running")
    assert api.post(f"/api/ai/runs/{run_id}/cancel").status_code == 204
    r = finished(api, run_id)
    assert (r["status"], [t["status"] for t in r["tasks"]], r["findings"]) == ("CANCELLED", ["CANCELLED"], []) and fake.sent == 1
    assert api.post(f"/api/ai/runs/{run_id}/cancel").json()["error"] == "not_running"
    log = app.service.db.all("SELECT result FROM ai_log")
    assert log == [{"result": "cancelled"}]
    with app.service.db.write() as c:  # as if the app had stopped in the middle of a review
        c.execute("UPDATE ai_run SET status='REVIEWING' WHERE id=?", (run_id,))
        c.execute("UPDATE ai_task SET status='RUNNING' WHERE run_id=?", (run_id,))
    reviewer.Reviewer(app.service.db, None, None)
    r = api.get(f"/api/ai/runs/{run_id}").json()
    assert (r["status"], r["tasks"][0]["status"]) == ("INTERRUPTED", "INTERRUPTED") and "stopped while this review was running" in r["error"] and len(fake.requests) == 1  # never resumed by itself
    assert "reviewed" not in {c["state"] for c in r["coverage"]}  # regression: an interrupted run claimed its files were reviewed
    fake.mode, fake.go = "ok", threading.Event()
    assert finished(api, start(api, rev))["status"] == "COMPLETED"


def test_coverage_counts_only_answered_requests_whatever_ends_the_run(app, api, rev, fake, monkeypatch):
    """Regression: coverage was planned as reviewed and corrected only on the normal path, so a run that failed before asking said all was reviewed."""
    api.put("/api/ai/models/fast", json={"address": fake.address, "model": "model-a", "key": KEY})
    calls, real = [], app.service.reviewer._gateway

    def removed_after_queueing(name):
        calls.append(name)
        if len(calls) > 1:
            raise reviewer.Refused(404, "no_model", "Add a model in Settings first.")
        return real(name)
    monkeypatch.setattr(app.service.reviewer, "_gateway", removed_after_queueing)
    r = finished(api, start(api, rev))
    assert r["status"] == "FAILED" and fake.requests == [] and {c["state"] for c in r["coverage"]} == {"not_covered", "skipped"}
    assert all(c["reason"] for c in r["coverage"])
    assert app.service._gateway_checked("fast")[0].limit == 600 and app.service._gateway("fast", test=True)[0].limit == ai.TEST_LIMIT == 120  # a review gets the model's limit, a test at most two minutes


def test_a_run_whose_worker_is_gone_can_still_be_cancelled(app, api, rev, fake):
    """Regression: if the worker died while a run was active, the run held its version's slot until a restart."""
    with app.service.db.write() as c:
        run_id = c.execute("INSERT INTO ai_run(revision_id, base_sha, head_sha, name, address, model, profile, prompt_version, prompt_sha, status, created_at) VALUES(?,?,?,?,?,?,?,?,?,'REVIEWING','x')",
                           (rev, "a", "b", "fast", fake.address, "model-a", "quick", "diff-1", "x")).lastrowid
    assert api.post(f"/api/ai/runs/{run_id}/cancel").status_code == 204 and api.get(f"/api/ai/runs/{run_id}").json()["status"] == "CANCELLED"
    api.put("/api/ai/models/fast", json={"address": fake.address, "model": "model-a", "key": KEY})
    fake.pieces = ['{"summary": "", "findings": []}']
    assert finished(api, start(api, rev))["status"] == "COMPLETED"  # the version's slot is free again


def test_the_queue_is_bounded_and_a_waiting_review_can_be_cancelled(app, api, rev, fake, monkeypatch):
    api.put("/api/ai/models/fast", json={"address": fake.address, "model": "model-a", "key": KEY})
    hold = threading.Event()
    monkeypatch.setattr(app.service.reviewer, "_execute", lambda run_id: hold.wait(10))
    monkeypatch.setattr(reviewer, "MAX_WAITING", 1)
    queued = start(api, rev)
    e = api.post(f"/api/revisions/{rev}/ai/runs", json={"name": "fast"})
    assert (e.status_code, e.json()["error"]) == (429, "busy")
    assert api.post(f"/api/ai/runs/{queued}/cancel").status_code == 204 and api.get(f"/api/ai/runs/{queued}").json()["status"] == "CANCELLED"
    hold.set()
    assert fake.requests == []


def test_old_single_review_becomes_a_kept_run(tmp_path, monkeypatch):
    from review_workbench import db
    with monkeypatch.context() as m:
        m.setattr(db, "MIGRATIONS", db.MIGRATIONS[:6])
        old = db.Database(tmp_path / "review.db")
        with old.write() as c:
            c.execute("INSERT INTO revision(id, instance, project, iid, version, base_sha, start_sha, head_sha, snapshot, observed_at) VALUES(1,'demo','p',1,1,'b','s','h','{}','t')")
            c.execute("INSERT INTO ai_model VALUES('fast', 'https://host/v1', 'model-a', 't')")
            c.execute("INSERT INTO ai_review VALUES(7, 1, 'fast', '2026-12-19T00:00:00+00:00', 'Fine.', '[\"logo.png\"]')")
            c.execute("INSERT INTO ai_finding VALUES(3, 7, 'a.py', 2, 1, 'high', 'T', 'B', 'drafted')")
    new = db.Database(tmp_path / "review.db")
    run = new.one("SELECT * FROM ai_run")
    assert (run["id"], run["status"], run["address"], run["model"], run["prompt_version"], run["prompt_sha"], run["base_sha"], run["head_sha"]) == (7, "COMPLETED", "https://host/v1", "model-a", "diff-1", review.prompt_sha("diff-1"), "b", "h")
    assert json.loads(run["coverage"]) == [{"path": "logo.png", "state": "skipped", "reason": "Too large, or not text.", "parts": []}]
    assert new.all("SELECT id, run_id, path, line, inline, shown, state FROM ai_finding") == [{"id": 3, "run_id": 7, "path": "a.py", "line": 2, "inline": 1, "shown": None, "state": "drafted"}]
    assert not new.all("SELECT name FROM sqlite_master WHERE name='ai_review'")


def test_instruction_texts_are_versioned_and_never_edited_in_place():
    assert review.PROMPT_SHA == {v: review.prompt_sha(v) for v in review.PROMPTS}
    assert review.PROFILES["quick"].prompt == "diff-1"


def test_planning_leaves_nothing_out_silently():
    from review_workbench.diffmap import Row
    rows = [Row("add", None, i, f"line {i} " + "x" * 50, 0, 0) for i in range(1, 201)]
    changes = [review.Change("big.py", "added", rows), review.Change("img.png", "modified", skipped="This is a binary file."), review.Change("small.py", "modified", rows[:3])]
    parts, coverage = review.plan(changes, review.Profile("t", "diff-1", 3000, 4, 100))
    assert len(parts) == 4 and all(len(p.text) <= 3000 for p in parts) and parts[0].text.startswith("=== big.py (added, piece 1 of ")
    assert sorted(n for p in parts for n in p.shown.get("big.py", ())) == list(range(1, len(sorted(n for p in parts for n in p.shown.get("big.py", ()))) + 1))
    assert {c["path"]: c["state"] for c in coverage} == {"big.py": "partly", "img.png": "skipped", "small.py": "not_covered"} and all(c["reason"] for c in coverage if c["state"] != "reviewed")
    assert [m["path"] for m in parts[0].manifest] == ["big.py"] and parts[0].manifest[0]["first"] == 1 and len(parts[0].manifest[0]["sha256"]) == 64
    parts, coverage = review.plan(changes, review.Profile("t", "diff-1", 100_000, 4, 100))
    assert len(parts) == 1 and parts[0].files == ["big.py", "small.py"] and {c["path"]: c["state"] for c in coverage} == {"big.py": "reviewed", "img.png": "skipped", "small.py": "reviewed"}


def test_streams_ask_for_usage_unless_the_service_refuses(gateway, fake):
    fake.mode = "old_stream"
    s = gateway.stream(ASK)
    assert list(s) == ["Hel", "lo ", "there"] and s.reply.usage == {} and [("stream_options" in b) for _, _, b in fake.requests] == [True, False]


def test_a_line_longer_than_a_request_is_sent_whole_in_segments():
    """Regression (PR #3 review): a changed line longer than the budget lost its tail while the file was reported as reviewed."""
    from review_workbench.diffmap import Row
    long = "x" * 9000 + "THE-END"
    parts, coverage = review.plan([review.Change("min.js", "modified", [Row("add", None, 1, long, 0, 0)])], review.Profile("t", "diff-1", 4000, 8, 100))
    sent = "".join(p.text for p in parts)
    assert len(parts) == 3 and all(len(p.text) <= 4000 for p in parts) and "THE-END" in sent and sent.count("x") == 9000
    assert sent.count("(continued) ") == 2 and coverage == [{"path": "min.js", "state": "reviewed", "reason": None, "parts": [1, 2, 3]}]
    assert review.settle(coverage, {1, 2})[0]["state"] == "partly"


def test_an_inline_place_needs_a_line_the_request_showed(app, api, rev, fake, monkeypatch):
    """Regression (PR #3 review): a finding citing a GitLab anchor from another piece of a split file got an inline place."""
    api.put("/api/ai/models/fast", json={"address": fake.address, "model": "model-a", "key": KEY})
    monkeypatch.setitem(review.PROFILES, "quick", review.Profile("quick", "diff-1", 1500, 8, 1000))
    changes = app.service._review_changes(rev)
    parts, _ = review.plan(changes, review.PROFILES["quick"])
    anchors = next(c.anchors for c in changes if c.path == JAVA)
    first = next(i for i, p in enumerate(parts) if JAVA in p.files)
    elsewhere = next(n for n in sorted(anchors) if n not in parts[first].shown[JAVA])
    here = next(n for n in sorted(parts[first].shown[JAVA]) if n in anchors)
    fake.answers = [json.dumps({"summary": "", "findings": [{"path": JAVA, "line": n, "comment": str(n)} for n in (here, elsewhere)]}) if i == first else '{"summary": "", "findings": []}' for i in range(len(parts))]
    r = finished(api, start(api, rev))
    assert [(f["line"], f["inline"], f["shown"]) for f in r["findings"]] == [(here, 1, 1), (elsewhere, 0, 0)]



def test_cancel_reaches_a_request_whose_stream_is_registered_while_cancel_looks_for_it(app, api, rev, fake, monkeypatch):
    """Regression for the cancel race (independent review, finding 5), ordered by barriers, not by sleeping. Cancel looks for the run's stream
    just before the worker registers it. Cancel must set the run's event before it looks: then the worker, which checks the event right after
    registering, sees it and closes the stream. With the old order the event came after the worker's check, so nobody closed the stream and
    the run waited for the model. The model here never answers until its stream is closed."""
    api.put("/api/ai/models/fast", json={"address": fake.address, "model": "model-a", "key": KEY})
    connecting, looked, past_check, closed, timed_out = (threading.Event() for _ in range(5))

    class Silent:  # a model still thinking: nothing arrives until the stream is closed
        reply = ai.Reply()

        def close(self):
            closed.set()
            past_check.set()

        def __iter__(self):
            past_check.set()
            if not closed.wait(5):  # only a guard, so a regression fails instead of hanging
                timed_out.set()
                raise ai.AIError("timeout")
            raise ai.AIError("unreachable")  # what reading a closed stream gives

    class Gateway:
        def stream(self, messages, max_tokens):
            connecting.set()
            assert looked.wait(5)  # cancel has looked for the stream before the worker registers it
            return Silent()

    class Streams(dict):
        def get(self, key, default=None):  # only cancel() calls get
            try:
                return super().get(key, default)
            finally:
                looked.set()

    class Event(threading.Event):
        def set(self):  # an event set after the lookup comes only once the worker has checked: the window of the race
            if looked.is_set():
                past_check.wait(5)
            super().set()

    class Events(dict):
        def __setitem__(self, key, value):
            super().__setitem__(key, Event())

    real = app.service.reviewer._gateway
    monkeypatch.setattr(app.service.reviewer, "_gateway", lambda name: (Gateway(), real(name)[1]))
    monkeypatch.setattr(app.service.reviewer, "_streams", Streams())
    monkeypatch.setattr(app.service.reviewer, "_events", Events())
    run_id = start(api, rev)
    assert connecting.wait(5)
    assert api.post(f"/api/ai/runs/{run_id}/cancel").status_code == 204
    r = finished(api, run_id)
    assert r["status"] == "CANCELLED" and closed.is_set() and not timed_out.is_set() and fake.requests == []


def test_http_and_https_addresses_are_treated_alike(app, api, fake):
    """Issue #13, AD-24: a model service on plain http is saved, tested and used without a permission or a warning."""
    address = fake.address.replace("127.0.0.1", "localhost")  # a host name, as an internal service has
    assert api.put("/api/ai/models/inside", json={"address": address, "model": "model-a", "key": KEY}).status_code == 204
    m, = api.get("/api/ai/models").json()["models"]
    assert m == {"name": "inside", "address": address, "model": "model-a", "key": True, "default": True, "time_limit": 10, "thinking_off": False}
    assert api.post("/api/ai/models/inside/test").json()["reply"] == "Hello there"
    for ok in ("http://models.internal.example/team/v1", "http://10.0.0.5:8080/v1", "http://host", "http://host/v1/projects/a:b%20c", "https://host/v1"):
        assert ai.check_address(ok) == ok


# --- slow and thinking models (issue #22, AD-26) -------------------------------------------------------------------------

def test_thinking_is_counted_but_is_not_the_answer(gateway, fake, monkeypatch):
    fake.thoughts = ['Maybe {"summary": "not this", "findings": []}', " so."]
    s = gateway.stream(ASK)
    assert list(s) == ["", "", "Hel", "lo ", "there"] and s.reply.text == "Hello there" and s.thinking == sum(map(len, fake.thoughts))  # the role-only first chunk yields nothing
    monkeypatch.setattr(ai, "MAX_OUTPUT", 30)  # a model that never stops thinking is stopped too
    with pytest.raises(ai.AIError) as e:
        list(gateway.stream(ASK))
    assert e.value.code == "too_large"


def test_thinking_off_is_sent_only_when_ticked_and_a_refusal_says_what_to_do(fake):
    plain, off = ai.Gateway(fake.address, KEY, "m"), ai.Gateway(fake.address, KEY, "m", thinking_off=True)
    for g in (plain, off):
        g.complete(ASK)
        list(g.stream(ASK))
    assert [b.get("chat_template_kwargs") for _, _, b in fake.requests] == [None, None, {"enable_thinking": False}, {"enable_thinking": False}]
    assert {k for _, _, b in fake.requests[:2] for k in b} == {"model", "messages", "stream", "max_tokens", "stream_options"}  # unchanged when off
    fake.mode, fake.requests = "no_thinking_option", []
    for call in (lambda: off.complete(ASK), lambda: list(off.stream(ASK))):
        with pytest.raises(ai.AIError) as e:
            call()
        assert (e.value.code, e.value.status) == ("thinking_refused", 400) and "Untick “Turn off thinking” for this model in Settings." in e.value.message
    assert len(fake.requests) == 2 and plain.complete(ASK).text == "Hello there"  # never asked again without it
    assert "thinking_refused" in reviewer.FATAL  # the other parts of a review would be refused the same way


@pytest.mark.parametrize("mode", ["slow_headers", "silent", "trickle", "thinking", "slow"])
def test_the_time_limit_covers_the_whole_request(fake, mode):
    """From sending the request until the answer ends: waiting for the headers, silence, keep-alive lines that trickle in, thinking and a slow answer."""
    fake.mode, fake.thoughts = mode, ["Hmm."]
    g, started = ai.Gateway(fake.address, KEY, "m", limit=0.6), time.monotonic()
    with pytest.raises(ai.AIError) as e:
        list(g.stream(ASK))
    assert e.value.code == "timeout" and e.value.message == "The model took too long to answer. It did not finish within 0.01 minutes." and 0.55 < time.monotonic() - started < 3
    if mode == "slow_headers":
        with pytest.raises(ai.AIError) as e:
            g.complete(ASK)
        assert e.value.code == "timeout"


def test_close_ends_a_request_still_waiting_for_the_model(fake):
    fake.mode = "slow_headers"
    s, failed = ai.Gateway(fake.address, KEY, "m").stream(ASK), []
    reader = threading.Thread(target=lambda: failed.append(pytest.raises(ai.AIError, list, s).value.code))
    reader.start()
    until(lambda: fake.requests)
    started = time.monotonic()
    s.close()
    reader.join(3)
    assert failed == ["cut_short"] and time.monotonic() - started < 2
    s = ai.Gateway(fake.address, KEY, "m").stream(ASK)
    s.close()  # before it was sent: nothing is sent
    with pytest.raises(ai.AIError):
        list(s)
    assert len(fake.requests) == 1


def test_the_settings_are_saved_shown_and_checked(api, fake):
    save = lambda **k: api.put("/api/ai/models/slow", json={"address": fake.address, "model": "model-a", "key": KEY, **k})  # noqa: E731
    assert save(time_limit=25, thinking_off=True).status_code == 204
    m, = api.get("/api/ai/models").json()["models"]
    assert (m["time_limit"], m["thinking_off"]) == (25, True)
    api.post("/api/ai/models/slow/test")
    assert fake.requests[-1][2]["chat_template_kwargs"] == {"enable_thinking": False}
    fake.mode = "no_thinking_option"
    r = api.post("/api/ai/models/slow/test")
    assert (r.status_code, r.json()["error"]) == (502, "ai_thinking_refused") and "Untick" in r.json()["message"]
    for bad in (0, 61, 1.5, "ten", None, -1):
        assert save(time_limit=bad).status_code == 422, bad
    assert save(thinking_off="maybe").status_code == 422
    assert save(time_limit=1).status_code == save(time_limit=60).status_code == 204 and api.get("/api/ai/models").json()["models"][0]["time_limit"] == 60
    assert save().status_code == 204 and [(m["time_limit"], m["thinking_off"]) for m in api.get("/api/ai/models").json()["models"]] == [(10, False)]  # the defaults


def test_a_running_part_shows_thinking_answer_time_and_limit(app, api, rev, fake):
    api.put("/api/ai/models/fast", json={"address": fake.address, "model": "model-a", "key": KEY, "time_limit": 25})
    fake.mode, fake.thoughts, fake.pieces = "thinking", ["Checking the retry loop.", " And the ledger."], ['{"summary": ', '"Thought it through.", "findings": []}']
    run_id = start(api, rev)
    task = lambda: (api.get(f"/api/ai/runs/{run_id}").json()["tasks"] or [{}])[0]  # noqa: E731
    until(lambda: task().get("thinking"))
    r = api.get(f"/api/ai/runs/{run_id}").json()
    t = r["tasks"][0]
    assert (r["status"], t["status"], t["thinking"], t["received"], r["budget"]["time_limit"], r["budget"]["thinking_off"]) == ("REVIEWING", "RUNNING", 24, 0, 25, False)
    assert t["started_at"] and time.time() - datetime.fromisoformat(t["started_at"]).timestamp() < 5
    fake.mind.set()
    until(lambda: task()["received"])
    fake.go.set()
    r = finished(api, run_id)
    t = r["tasks"][0]
    assert (r["status"], r["summary"], t["thinking"], t["received"]) == ("COMPLETED", "Thought it through.", 40, len("".join(fake.pieces)))
    assert "retry loop" not in "".join(str(x) for t in ("ai_log", "ai_run", "ai_task", "ai_finding") for x in app.service.db.all(f"SELECT * FROM {t}"))  # thinking is counted, never kept


def test_a_part_stops_at_its_models_time_limit_and_cancel_does_not_wait_for_it(app, api, rev, fake):
    api.put("/api/ai/models/fast", json={"address": fake.address, "model": "model-a", "key": KEY})
    fake.mode = "trickle"
    with app.service.db.write() as c:  # a fraction of a minute is only possible here, not through the API
        c.execute("UPDATE ai_model SET time_limit=0.01")
    started = time.monotonic()
    r = finished(api, start(api, rev))
    assert (r["status"], r["error"], r["tasks"][0]["status"]) == ("FAILED", "The model took too long to answer. It did not finish within 0.01 minutes.", "FAILED") and time.monotonic() - started < 5
    assert app.service.db.all("SELECT result FROM ai_log") == [{"result": "timeout"}]
    with app.service.db.write() as c:
        c.execute("UPDATE ai_model SET time_limit=10")
    fake.mode, fake.requests = "slow_headers", []
    run_id = start(api, rev)
    until(lambda: fake.requests)
    time.sleep(0.2)
    started = time.monotonic()
    assert api.post(f"/api/ai/runs/{run_id}/cancel").status_code == 204
    assert finished(api, run_id, timeout=3)["status"] == "CANCELLED" and time.monotonic() - started < 3


def test_older_models_get_the_default_limit_with_thinking_on(tmp_path, monkeypatch):
    from review_workbench import db
    with monkeypatch.context() as m:
        m.setattr(db, "MIGRATIONS", db.MIGRATIONS[:8])
        old = db.Database(tmp_path / "review.db")
        with old.write() as c:
            c.execute("INSERT INTO ai_model(name, address, model, created_at) VALUES('fast', 'http://models.internal.example/v1', 'model-a', 't')")
    new = db.Database(tmp_path / "review.db")
    assert new.one("SELECT name, address, time_limit, thinking_off, allow_http FROM ai_model") == {"name": "fast", "address": "http://models.internal.example/v1", "time_limit": 10, "thinking_off": 0, "allow_http": 0}
    assert "thinking" in {r["name"] for r in new.all("PRAGMA table_info(ai_task)")}


@pytest.mark.parametrize("stuck", ["name", "connection"])
def test_the_limit_and_close_also_stop_a_connection_still_being_made(fake, monkeypatch, stuck):
    """Regression (PR #27 review): a name lookup or a TCP connection that hung could be stopped neither by the limit nor by cancel."""
    import types
    release = threading.Event()
    if stuck == "name":
        real = ai.socket.getaddrinfo
        monkeypatch.setattr(ai.socket, "getaddrinfo", lambda *a: (release.wait(10), real(*a))[1])
    else:
        monkeypatch.setattr(ai, "select", types.SimpleNamespace(select=lambda *a: (release.wait(a[3]), ([], [], []))[1]))  # the connection is never made
    try:
        started = time.monotonic()
        with pytest.raises(ai.AIError) as e:
            list(ai.Gateway(fake.address, KEY, "m", limit=0.6).stream(ASK))
        assert e.value.code == "timeout" and 0.55 < time.monotonic() - started < 2
        s, failed = ai.Gateway(fake.address, KEY, "m").stream(ASK), []
        reader = threading.Thread(target=lambda: failed.append(pytest.raises(ai.AIError, list, s).value.code))
        reader.start()
        time.sleep(0.3)
        started = time.monotonic()
        s.close()
        reader.join(3)
        assert failed == ["cut_short"] and time.monotonic() - started < 1 and fake.requests == []
    finally:
        release.set()


@pytest.mark.parametrize("mode", ["json_open", "no_done", "slow_error"])
def test_an_answer_whose_connection_outlives_the_limit_is_a_timeout(fake, mode):
    """Regression (PR #27 review): ending the call at the limit can give a normal end of data instead of an error, and the answer counted as complete;
    an error whose text was still arriving was reported as the service's error."""
    fake.mode = mode
    g = ai.Gateway(fake.address, KEY, "m", limit=0.6)
    for call in (lambda: list(g.stream(ASK)), lambda: g.complete(ASK)):
        with pytest.raises(ai.AIError) as e:
            call()
        assert e.value.code == "timeout"


def test_an_address_this_computer_cannot_use_moves_on_to_the_next(fake, monkeypatch):
    """Regression (PR #27 review): when the first address found had a family this computer does not support, the others were not tried."""
    real = ai.socket.getaddrinfo
    monkeypatch.setattr(ai.socket, "getaddrinfo", lambda *a: [(9999, ai.socket.SOCK_STREAM, 0, "", ("::1", 1))] + real(*a))
    assert ai.Gateway(fake.address, KEY, "m").complete(ASK).text == "Hello there"
