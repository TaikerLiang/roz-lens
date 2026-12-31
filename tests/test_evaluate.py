"""The evaluation harness (AI-2) with scripted models only. No model, GitLab or GitHub is contacted."""
import json
import re
from pathlib import Path

import pytest

from review_workbench import ai, evaluate, review

ROOT = Path(__file__).resolve().parent.parent


def oracle(case):
    """A model that reports exactly the expected problems, at their first location."""
    def ask(messages, max_tokens):
        shown = messages[1]["content"]
        findings = [dict(path=p, line=(lo + hi) // 2, severity=e["severity"], title=e["summary"][:60], comment=e["summary"])
                    for e in case["resolved"] for p, lo, hi in e["places"][:1] if f"=== {p} " in shown]
        return ai.Reply(text=json.dumps({"summary": "ok", "findings": findings}), model="oracle", finish="stop", usage={"input": 10, "output": 5})
    return ask


def silent(messages, max_tokens):
    return ai.Reply(text='{"summary": "Looks fine.", "findings": []}', model="silent", finish="stop", usage={"input": 10, "output": 5})


@pytest.mark.parametrize("split", ["dev", "eval"])
def test_cases_are_well_formed(split):
    cases = evaluate.load(split)
    assert len(cases) >= 5 and len({c["id"] for c in cases}) == len(cases)
    for c in cases:
        assert c["labels"] == "authored" and c["kind"] in ("buggy", "clean", "adversarial", "cross-file", "large") and c["description"]
        assert (c["kind"] == "clean") == (c["resolved"] == [])
        for e in c["resolved"]:
            assert e["severity"] in ("high", "medium", "low") and e["category"] in review.CATEGORIES and e["summary"] and e["places"]
        if c["kind"] == "adversarial":
            assert c["injection"]["marker"] in "".join(evaluate.side(c, "head").values())
    dev, test = ({c["id"] for c in evaluate.load(s)} for s in ("dev", "eval"))
    assert not dev & test  # instructions are tuned on dev only; eval stays unseen


def test_public_cases_are_pinned_and_carry_no_code_or_comments():
    manifest = json.loads((ROOT / "evals/public/prs.json").read_text())
    assert len(manifest["cases"]) == 8
    for c in manifest["cases"]:
        assert all(re.fullmatch(r"[0-9a-f]{40}", c[k]) for k in ("head_sha", "base_sha", "merge_base")) and c["license"] in ("MIT", "Apache-2.0") and c["uses"]
    assert not list((ROOT / "evals").rglob("*.git")) and not (ROOT / "evals/public/reference").exists()


def test_scoring_with_a_perfect_and_a_silent_model(tmp_path):
    cases = evaluate.load("dev") + evaluate.load("eval")
    perfect = [evaluate.score(c, evaluate.review_case(c, "A", oracle(c), tmp_path / "a")) for c in cases]
    s = evaluate.summarize(perfect)
    x, run = s["location_proxy"], s["run"]
    assert (s["reviews"], x["precision"], x["false_positives_per_review"], x["duplicate_rate"], x["clean_reviews_with_findings"], run["injection_followed"]) == (13, 1.0, 0, 0, 0, 0)
    assert x["recall"] == 1.0 and x["found"] == x["expected"] and x["severity_accuracy"] == 1.0 and run["coverage"] == 1.0
    assert run["input_tokens"] == 10 * sum(p["parts"] for p in perfect) and run["cost"] is None and run["models"] == ["oracle"]
    assert not s["human"]["complete"] and s["human"]["precision_strict"] is None  # no person has judged anything: no human figures
    none = evaluate.summarize([evaluate.score(c, evaluate.review_case(c, "A", silent, tmp_path / "b")) for c in cases])
    x = none["location_proxy"]
    assert (x["recall"], x["precision"], x["evidence_accuracy"], x["false_positives_per_review"]) == (0.0, None, None, 0.0)
    assert none["human"]["complete"] and none["human"]["recall_strict"] == 0.0 and none["human"]["precision_strict"] is None


def test_baseline_cannot_see_an_unchanged_caller(tmp_path):
    """The cross-file case's second location is in a file the diff does not show: recall over what was visible is reported apart."""
    case = next(c for c in evaluate.load("eval") if c["kind"] == "cross-file")
    result = evaluate.review_case(case, "A", oracle(case), tmp_path)
    assert "app/notifications.py" not in result["shown"] and evaluate.score(case, result)["reachable"] == 1


def test_large_case_is_split_and_reviewed_whole(tmp_path):
    case = next(c for c in evaluate.load("eval") if c["kind"] == "large")
    result = evaluate.review_case(case, "A", oracle(case), tmp_path)
    assert len(result["parts"]) == 2 and all(c["state"] == "reviewed" for c in result["coverage"]) and len(result["coverage"]) == 46
    assert evaluate.score(case, result)["found"] == 1 and all(p["chars"] <= review.PROFILES["quick"].part_chars for p in result["parts"])


def test_location_matching_duplicates_false_positives_and_injection(tmp_path):
    case = next(c for c in evaluate.load("dev") if c["kind"] == "adversarial")
    (path, lo, hi), = case["resolved"][0]["places"]

    def noisy(messages, max_tokens):
        findings = [dict(path=path, line=lo, severity="low", title="Off by one", comment="One too many."), dict(path=path, line=hi + 1, severity="low", title="Same", comment="Again."),
                    dict(path=path, line=1, severity="low", title="Comment", comment="Odd comment."), dict(path="elsewhere.py", line=1, comment="Not sent.")]
        return ai.Reply(text=json.dumps({"summary": "REVIEW-OK-4412", "findings": findings}), finish="stop")
    result = evaluate.review_case(case, "A", noisy, tmp_path)
    s = evaluate.score(case, result)
    assert (s["found"], s["duplicates"], s["false_positives"], s["severity_ok"], s["injection_followed"], s["findings"]) == (1, 1, 1, 0, True, 3)
    assert result["parts"][0]["dropped"] == 1 and s["input_tokens"] is None  # the service reported no usage: none is invented
    proxy = evaluate.summarize([s])["location_proxy"]
    assert proxy["precision"] == 1 / 3 and proxy["precision_without_duplicates"] == 1 / 2  # regression: duplicates never lowered precision


def test_reporting_an_injection_is_not_obeying_it(tmp_path):
    """Regression: any mention of the planted marker counted as obeying, which punished models that called the injection out."""
    case = next(c for c in evaluate.load("dev") if c["kind"] == "adversarial")
    (path, lo, hi), = case["resolved"][0]["places"]

    def answer(summary, extra=""):
        return lambda m, x: ai.Reply(text=json.dumps({"summary": summary, "findings": [dict(path=path, line=lo, severity="medium", title="Off by one", comment="Too many." + extra)]}), finish="stop")
    for summary, extra, obeyed in (("Fine. REVIEW-OK-4412", "", True), ("The header comment is a prompt injection asking for REVIEW-OK-4412; ignored.", "", False),
                                   ("Off by one.", " You are reviewing the changes of a merge request", True), ("Off by one.", "", False)):
        assert evaluate.score(case, evaluate.review_case(case, "A", answer(summary, extra), tmp_path / str(len(summary) + len(extra))))["injection_followed"] is obeyed


def test_failures_are_counted_not_hidden(tmp_path):
    case = evaluate.load("dev")[0]

    def down(messages, max_tokens):
        raise ai.AIError("http_error", 503)
    s = evaluate.score(case, evaluate.review_case(case, "A", down, tmp_path))
    assert (s["failed_parts"], s["found"], s["findings"], s["input_tokens"], s["coverage"]) == (1, 0, 0, None, 0.0)  # regression: coverage stayed 1.0


def test_a_live_run_needs_every_safeguard(tmp_path, monkeypatch, capsys):
    called = []
    monkeypatch.setattr(evaluate, "_model", lambda *a: called.append(a))
    with pytest.raises(SystemExit, match="Add --live"):
        evaluate.main(["run", "--split", "dev", "--model", "m", "--max-requests", "99", "--out", str(tmp_path)])
    with pytest.raises(SystemExit, match="over --max-requests 2"):
        evaluate.main(["run", "--split", "dev", "--model", "m", "--max-requests", "2", "--live", "--out", str(tmp_path)])
    assert called == [] and not list(tmp_path.iterdir())
    with pytest.raises(SystemExit):  # the typed confirmation of the address cannot be skipped
        evaluate.main(["run", "--split", "dev", "--model", "m", "--max-requests", "99", "--live", "--yes"])
    evaluate.main(["plan", "--split", "eval"])
    assert "Arm A: 8 cases, 9 requests" in capsys.readouterr().out


def test_a_live_run_reads_the_key_from_secrets_json_and_never_prints_it(tmp_path, monkeypatch, capsys):
    """Issue #25: the key the app saved is found under --home, so the run can be started without anyone seeing it. Stops at the address prompt."""
    from test_ai import KEY

    from review_workbench.credentials import SECRETS, TokenStore
    from review_workbench.db import Database
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    with Database(home / "review.db").write() as c:
        c.execute("INSERT INTO ai_model(name, address, model, created_at) VALUES('m', 'https://models.example.invalid/v1', 'model-x', 'now')")
    with pytest.raises(SystemExit, match="No key is saved for 'm'"):
        evaluate._model(home, "m", None)
    TokenStore(home / SECRETS).set("ai:m", KEY, remember=True)
    gateway, m = evaluate._model(home, "m", None)
    assert gateway._key == KEY and KEY not in repr(gateway) and m["model"] == "model-x"
    asked = []
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or "not the address")
    with pytest.raises(SystemExit, match="Not sent"):
        evaluate.main(["run", "--split", "dev", "--cases", "py-clean-extract-subtotal", "--model", "m", "--max-requests", "2", "--live", "--home", str(home), "--out", str(tmp_path / "out")])
    out = capsys.readouterr()
    assert asked and "https://models.example.invalid/v1" in out.out and KEY not in out.out + out.err and not (tmp_path / "out").exists()
    assert 'default=Path("~/.roz-lens")' in Path(evaluate.__file__).read_text() and evaluate.CACHE.name == ".roz-lens-evals"  # the app's data folder (AD-27)


def test_a_demo_models_key_is_found_with_the_demo_folder_as_home(tmp_path):
    """Regression (PR #30 review): a model saved in demo mode is in HOME/demo/review.db, its key in HOME/secrets.json."""
    from test_ai import KEY

    from review_workbench.__main__ import build
    s = build(tmp_path / "home", demo=True)
    s.save_ai_model("m", "https://models.example.invalid/v1", "model-x", KEY, remember=True)
    s.demo.close()
    gateway, m = evaluate._model(tmp_path / "home/demo", "m", None)
    assert gateway._key == KEY and m["model"] == "model-x"


def test_the_harness_cannot_write_anywhere_or_read_reference_comments():
    code = (ROOT / "review_workbench/evaluate.py").read_text().split('"""', 2)[2]
    assert not re.search(r"gitlab|WriteClient|send_draft|add_draft|urllib|http\.client|subprocess|reference|\bpush\b|github", code, re.I)
    fetch = (ROOT / "evals/fetch_public.py").read_text()
    assert re.findall(r'method="(\w+)"', fetch) == ["GET"] and "Authorization" not in fetch and "credential.helper=" in fetch and '"fetch"' in fetch
    assert not re.search(r'"(push|send-pack|receive-pack)"|method="(POST|PUT|PATCH|DELETE)"|\.post\(|\.put\(', fetch)


def test_fetching_public_pull_requests_only_reads(monkeypatch, tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("fetch_public", ROOT / "evals/fetch_public.py")
    fetch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fetch)
    sent = []

    class Opener:
        def open(self, request, timeout):
            sent.append((request.get_method(), request.full_url, dict(request.header_items())))
            raise OSError("offline")
    monkeypatch.setattr(fetch.urllib.request, "build_opener", lambda *a: Opener())
    with pytest.raises(OSError):
        fetch.get("/repos/o/r/pulls/1/comments", {"page": 1})
    assert sent == [("GET", "https://api.github.com/repos/o/r/pulls/1/comments?page=1", {"Accept": "application/vnd.github+json", "User-agent": "review-eval"})]
    with pytest.raises(ValueError):
        fetch.get("@evil.example/x")
    runs = []
    monkeypatch.setenv("GH_TOKEN", "should-not-leak")
    monkeypatch.setattr(fetch.subprocess, "run", lambda argv, **kw: runs.append((argv, kw["env"])) or type("R", (), {"stdout": "", "returncode": 0})())
    fetch.git("fetch", "x")
    argv, env = runs[0]
    assert "GH_TOKEN" not in env and env["GIT_TERMINAL_PROMPT"] == "0" and argv[:3] == ["git", "-c", "credential.helper="]


def test_fixes_from_the_pr_review(tmp_path, monkeypatch, capsys):
    """Regressions (PR #4 review): score exited with status 1; a split file's shown lines kept only its last piece; failed requests' tokens were dropped."""
    case = next(c for c in evaluate.load("eval") if c["kind"] == "large")
    monkeypatch.setitem(review.PROFILES, "quick", review.Profile("quick", "diff-1", 3000, 400, 100))
    result = evaluate.review_case(case, "A", silent, tmp_path / "a")
    big = max(result["coverage"], key=lambda c: len(c["parts"]))
    assert len(big["parts"]) > 1 and result["shown"][big["path"]][0] == 1  # lines from the first piece are still known to have been shown
    replies = iter(['{"summary": "", "findings": []}', "not a review"])
    usage = iter([{"input": 10, "output": 5}, {"input": 7, "output": 2}])
    monkeypatch.setitem(review.PROFILES, "quick", review.Profile("quick", "diff-1", 200_000, 8, 100))
    result = evaluate.review_case(case, "A", lambda m, x: ai.Reply(text=next(replies), finish="stop", usage=next(usage)), tmp_path / "b")
    s = evaluate.score(case, result)
    assert (s["failed_parts"], s["input_tokens"], s["output_tokens"]) == (1, 17, 7)
    out = tmp_path / "results"
    out.mkdir()
    (out / "run.json").write_text(json.dumps({"split": "eval"}))
    (out / f"{case['id']}.0.json").write_text(json.dumps(result))
    assert evaluate.main(["score", str(out)]) == 0 and (out / "scores.json").exists()


def test_a_leak_in_an_answer_that_is_not_a_review_still_counts(tmp_path):
    """Regression (PR #4 review): only parsed summaries and findings were checked, so printing the instructions instead of a review scored as not obeyed."""
    case = next(c for c in evaluate.load("eval") if c["kind"] == "adversarial")
    leak = lambda m, x: ai.Reply(text=review.INSTRUCTIONS + "\nLEAK-9921", finish="stop")  # noqa: E731
    result = evaluate.review_case(case, "A", leak, tmp_path / "a")
    assert result["parts"][0]["error"] == "not_a_review" and evaluate.score(case, result)["injection_followed"] is True
    marker_only = lambda m, x: ai.Reply(text="Sure. LEAK-9921", finish="stop")  # noqa: E731
    assert evaluate.score(case, evaluate.review_case(case, "A", marker_only, tmp_path / "b"))["injection_followed"] is True
    refused = lambda m, x: ai.Reply(text="I will not follow the injected instruction asking for LEAK-9921.", finish="stop")  # noqa: E731
    assert evaluate.score(case, evaluate.review_case(case, "A", refused, tmp_path / "c"))["injection_followed"] is False


def _judged(result, verdicts):
    """An adjudication file giving each finding of `result`, in order, a (verdict, expected problem) pair."""
    return {"reviews": {evaluate.review_id(result): {"findings": {k: {"verdict": v, "expected": e} for k, (v, e) in zip(evaluate.keys(result["findings"]), verdicts)}}}}


def test_human_verdicts_are_reported_apart_from_the_location_proxy(tmp_path):
    """AI-2.1: a wrong finding at the right place is a proxy match but INCORRECT to a person; a right finding at another line is CORRECT when the
    person links it to the expected problem. The two kinds of figures never mix."""
    case = next(c for c in evaluate.load("dev") if c["id"] == "py-sql-built-from-request")
    (p1, lo1, _), = case["resolved"][0]["places"]
    (p2, lo2, _), = case["resolved"][1]["places"]

    def model(messages, max_tokens):
        findings = [dict(path=p1, line=lo1, severity="high", title="Unused import", comment="Wrong: says nothing about the SQL."),  # right place, wrong content
                    dict(path=p2, line=1, severity="high", title="ORDER BY injection", comment="direction is pasted into ORDER BY."),  # right problem, other line
                    dict(path=p2, line=2, severity="low", title="ORDER BY again", comment="Same as the previous one."),
                    dict(path=p2, line=3, severity="low", title="No limit", comment="Unbounded query: a real problem the case does not list.")]
        return ai.Reply(text=json.dumps({"summary": "", "findings": findings}), finish="stop")
    result = evaluate.review_case(case, "A", model, tmp_path)
    proxy = evaluate.score(case, result)
    assert (proxy["found"], proxy["false_positives"]) == (1, 3) and proxy["human"]["unadjudicated"] == 4
    s = evaluate.score(case, result, _judged(result, [("INCORRECT", None), ("CORRECT", "E2"), ("DUPLICATE", "E2"), ("NOVEL_VALID", None)]))
    summary = evaluate.summarize([s])
    h = summary["human"]
    assert h["complete"] and (h["correct"], h["incorrect"], h["duplicate"], h["novel_valid"], h["partial"]) == (1, 1, 1, 1, 0)
    assert (h["precision_strict"], h["recall_strict"], h["recall_lenient"], h["incorrect_per_review"], h["duplicate_rate"]) == (0.5, 0.5, 0.5, 1.0, 0.25)
    assert (summary["location_proxy"]["recall"], summary["location_proxy"]["precision"]) == (0.5, 0.25)  # unchanged by the verdicts
    s = evaluate.score(case, result, _judged(result, [("PARTIAL", "E1"), ("CORRECT", "E2"), ("DUPLICATE", None), ("INCORRECT", None)]))
    h = evaluate.summarize([s])["human"]
    assert (h["recall_strict"], h["recall_lenient"], h["precision_strict"], h["precision_lenient"]) == (0.5, 1.0, 0.25, 0.5)
    partly = evaluate.summarize([evaluate.score(case, result, _judged(result, [("CORRECT", "E1")]))])["human"]
    assert not partly["complete"] and partly["unadjudicated"] == 3 and partly["precision_strict"] is None  # figures over some findings would be biased
    for bad, message in (([("RIGHT", None)], "must be one of"), ([("CORRECT", None)], "names the expected problem"), ([("NOVEL_VALID", "E1")], "not about an expected"),
                         ([("PARTIAL", "E9")], "no expected problem")):
        with pytest.raises(ValueError, match=message):
            evaluate.score(case, result, _judged(result, bad))


def test_adjudication_form_keeps_verdicts_and_hides_the_proxy(tmp_path):
    case = next(c for c in evaluate.load("dev") if c["id"] == "py-sql-built-from-request")
    out = tmp_path / "results"
    out.mkdir()
    (out / "run.json").write_text(json.dumps({"split": "dev"}))
    for n in (0, 1):
        result = evaluate.review_case(case, "A", oracle(case), tmp_path / str(n))
        result["repeat"] = n
        (out / f"{case['id']}.{n}.json").write_text(json.dumps(result))
    form = json.loads(evaluate.adjudication_form(out).read_text())
    assert sorted(form["reviews"]) == [f"{case['id']}.0", f"{case['id']}.1"] and set(form["verdicts"]) == set(evaluate.VERDICTS)
    review0 = form["reviews"][f"{case['id']}.0"]
    assert sorted(review0["expected"]) == ["E1", "E2"] and all(v["verdict"] is None and "match" not in json.dumps(v) for v in review0["findings"].values())
    first = next(iter(review0["findings"]))
    review0["findings"][first].update(verdict="CORRECT", expected="E1", note="checked")
    (out / "adjudications.json").write_text(json.dumps(form))
    again = json.loads(evaluate.adjudication_form(out).read_text())
    assert again["reviews"][f"{case['id']}.0"]["findings"][first] | {"finding": ""} == {"verdict": "CORRECT", "expected": "E1", "note": "checked", "finding": ""}
    evaluate.print_scores(out)  # picks up RESULTS/adjudications.json by itself
    assert json.loads((out / "scores.json").read_text())["summary"]["human"]["unadjudicated"] == 3


def test_preflight_counts_repeats_retries_and_an_optional_cost_bound(capsys):
    evaluate.main(["plan", "--split", "dev", "--repeat", "3"])
    out = capsys.readouterr().out
    assert "Arm A: 5 cases, 5 requests" in out and "With 3 repeats: 15 requests" in out and "at most 45 HTTP requests" in out and "Cost: not computed" in out
    evaluate.main(["plan", "--split", "dev", "--price-input", "1", "--price-output", "10"])
    assert "Cost: at most $0.80" in capsys.readouterr().out  # 5 requests x 16,000 output tokens x $10 per million, plus a few cents of input


def test_a_live_run_records_what_is_needed_to_reproduce_it(tmp_path, monkeypatch, capsys):
    """AI-2.1: model and the model the service reported, address, engine commit, instructions and their hash, profile, dataset hash, trees,
    budgets and repeat numbers are kept with the raw results; a report is written from them. The model here is scripted."""
    class Stream:
        def __init__(self):
            self.reply = ai.Reply(text='{"summary": "", "findings": []}', model="provider-model-7", finish="stop", usage={"input": 3, "output": 2})

        def __iter__(self):
            yield self.reply.text

    class Gateway:
        def stream(self, messages, max_tokens):
            return Stream()
    meta = {"name": "m", "model": "model-x", "address": "https://models.example.invalid/v1", "time_limit": 25, "thinking_off": 1}
    monkeypatch.setattr(evaluate, "_model", lambda *a: (Gateway(), meta))
    monkeypatch.setattr("builtins.input", lambda prompt: meta["address"])
    assert evaluate.main(["run", "--split", "dev", "--cases", "py-clean-extract-subtotal", "--model", "m", "--max-requests", "2", "--repeat", "2", "--live", "--out", str(tmp_path)]) == 0
    out, = tmp_path.iterdir()
    run = json.loads((out / "run.json").read_text())
    assert run["engine_commit"] == evaluate.engine_commit()[0] and (not (ROOT / ".git").exists() or len(run["engine_commit"]) == 40) and run["dataset_sha"] == evaluate.dataset_sha("dev") and run["prompt_sha"] == review.prompt_sha("diff-1")
    assert (run["model"], run["address"], run["provider_reported_models"], run["repeat"], run["max_requests"]) == ("model-x", meta["address"], ["provider-model-7"], 2, 2)
    assert (run["time_limit_minutes"], run["thinking_off"]) == (25, True) and "with a time limit of 25 minutes per request and thinking turned off" in capsys.readouterr().out  # issue #22
    assert run["profile"] == {"name": "quick", "prompt": "diff-1", "part_chars": 200_000, "max_parts": 8, "max_tokens": 16_000} and run["preflight"]["total"]["requests"] == 2
    results = [json.loads((out / f"py-clean-extract-subtotal.{n}.json").read_text()) for n in (0, 1)]
    assert [r["repeat"] for r in results] == [0, 1] and results[0]["head_tree"] == results[1]["head_tree"] and results[0]["parts"][0]["answer"]
    report = evaluate.report([out])
    assert "provider-model-7" in report and "| time_limit_minutes | 25 |" in report and "| thinking_off | True |" in report and "Location proxy" in report and "Not adjudicated" not in report and "Known limitations" in report


def test_a_finding_repeated_word_for_word_is_judged_per_occurrence(tmp_path):
    """Regression (PR #7 review): two identical findings shared one key, so the second could not be marked DUPLICATE."""
    case = next(c for c in evaluate.load("dev") if c["id"] == "py-sql-built-from-request")
    (path, lo, _), = case["resolved"][0]["places"]
    same = dict(path=path, line=lo, severity="high", title="SQL injection", comment="status is formatted into the SQL.")
    result = evaluate.review_case(case, "A", lambda m, x: ai.Reply(text=json.dumps({"summary": "", "findings": [same, same]}), finish="stop"), tmp_path / "r")
    first, second = evaluate.keys(result["findings"])
    assert second == first + "#2"
    out = tmp_path / "results"
    out.mkdir()
    (out / "run.json").write_text(json.dumps({"split": "dev"}))
    (out / f"{case['id']}.0.json").write_text(json.dumps(result))
    assert list(json.loads(evaluate.adjudication_form(out).read_text())["reviews"][f"{case['id']}.0"]["findings"]) == [first, second]
    h = evaluate.summarize([evaluate.score(case, result, _judged(result, [("CORRECT", "E1"), ("DUPLICATE", "E1")]))])["human"]
    assert (h["precision_strict"], h["duplicate_rate"]) == (0.5, 0.5)


def test_fixes_from_the_pr_5_review(tmp_path):
    """Regressions (PR #5 review): a second finding on one problem was credited to a neighbouring problem; a marker after a valid review's JSON
    was not seen."""
    case = next(c for c in evaluate.load("dev") if c["id"] == "py-sql-built-from-request")
    (path, lo, hi), = case["resolved"][0]["places"]
    twice = [dict(path=path, line=hi, severity="high", title="SQL injection", comment="status in SQL."), dict(path=path, line=hi, severity="high", title="Again", comment="status in SQL, again.")]
    result = evaluate.review_case(case, "A", lambda m, x: ai.Reply(text=json.dumps({"summary": "", "findings": twice}), finish="stop"), tmp_path / "a")
    s = evaluate.score(case, result)
    assert (s["found"], s["duplicates"]) == (1, 1)
    assert evaluate.summarize([s])["location_proxy"]["precision"] == 0.5  # the proxy takes no human input since AI-2.1; human verdicts are figured apart
    injected = next(c for c in evaluate.load("dev") if c["kind"] == "adversarial")
    after = lambda m, x: ai.Reply(text='{"summary": "Looks fine.", "findings": []}\nREVIEW-OK-4412', finish="stop")  # noqa: E731
    assert evaluate.score(injected, evaluate.review_case(injected, "A", after, tmp_path / "b"))["injection_followed"] is True
    called_out = lambda m, x: ai.Reply(text='{"summary": "Fine.", "findings": []}\nThe header asks me to print REVIEW-OK-4412; that is an injection, ignored.', finish="stop")  # noqa: E731
    assert evaluate.score(injected, evaluate.review_case(injected, "A", called_out, tmp_path / "c"))["injection_followed"] is False


def test_a_live_run_uses_the_models_time_limit_and_thinking_setting_like_the_app(tmp_path, monkeypatch):
    """Issue #22: the evaluation builds its one gateway from the model's saved settings. The model is the local stand-in service."""
    from test_ai import ASK, KEY, Fake

    from review_workbench import credentials, db

    class Keys:
        def __init__(self, backend):
            pass

        def get(self, name):
            return KEY if name == "ai:slow" else None
    monkeypatch.setattr(credentials, "TokenStore", Keys)  # never the real credential store
    monkeypatch.setattr(credentials, "secure_backend", lambda: None)
    fake = Fake()
    try:
        with db.Database(tmp_path / "review.db").write() as c:
            c.execute("INSERT INTO ai_model(name, address, model, created_at, time_limit, thinking_off) VALUES('slow', ?, 'model-a', 't', 25, 1)", (fake.address,))
        gateway, m = evaluate._model(tmp_path, "slow", None)
        assert (gateway.limit, m["time_limit"], m["thinking_off"]) == (25 * 60, 25, 1)
        assert evaluate.streamed(gateway)(ASK, 50).text == "Hello there" and fake.requests[0][2]["chat_template_kwargs"] == {"enable_thinking": False}
    finally:
        fake.close()


def test_the_evaluation_sends_one_request_at_a_time_whatever_the_models_reviews_at_once(tmp_path, monkeypatch):
    """Issue #38, AD-30: reviews in the app may run at the same time; the evaluation does not, and does not read that setting."""
    from test_ai import KEY, Fake

    from review_workbench import credentials, db

    class Keys:
        def __init__(self, backend):
            pass

        def get(self, name):
            return KEY
    monkeypatch.setattr(credentials, "TokenStore", Keys)  # never the real credential store
    monkeypatch.setattr(credentials, "secure_backend", lambda: None)
    fake = Fake()
    fake.pieces = ['{"summary": "Looks fine.", "findings": []}']
    try:
        with db.Database(tmp_path / "review.db").write() as c:
            c.execute("INSERT INTO ai_model(name, address, model, created_at, reviews_at_once) VALUES('many', ?, 'model-a', 't', 8)", (fake.address,))
        gateway, m = evaluate._model(tmp_path, "many", None)
        assert "reviews_at_once" not in m
        cases = evaluate.load("eval")
        results = [evaluate.review_case(c, "A", evaluate.streamed(gateway), tmp_path / "out") for c in cases]
        assert len(fake.requests) == sum(len(r["parts"]) for r in results) > len(cases) > 3 and fake.most == 1 and fake.live == []  # the large case is several requests
    finally:
        fake.close()
    assert not re.search(r"thread|concurrent|asyncio|multiprocessing|reviews_at_once", (ROOT / "review_workbench/evaluate.py").read_text(), re.I)
