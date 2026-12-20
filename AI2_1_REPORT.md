# AI-2.1 Baseline validation: plan and report

Status: built and tested offline; **waiting for owner acceptance**. No live model call and no remote write to any evaluated repository was made. AI-3 is not started.
Branch: `ai-2.1-baseline-validation` (from `integrate-ai-2`, see section 2). Decisions: AD-20 (owner decisions Q1–Q7), AD-21 (evaluation validity).

## 1. Plan and acceptance criteria

| # | Task | Acceptance | Evidence |
|---|---|---|---|
| 1 | Repository and branch state | Commit graph verified; safe integration proposed, not merged | Section 2; PR #5 |
| 2 | Deterministic suites on macOS and Ubuntu | Whole suite run on the final code on both; skipped tests listed with reasons | Section 3 |
| 3 | Cancel race | Deterministic test with barriers, no sleeps; fails on the old order, passes on the current one; local cancel vs provider computation documented | `test_cancel_reaches_a_request_whose_stream_is_registered_while_cancel_looks_for_it`; AI_REVIEW_ARCHITECTURE.md §3 |
| 4 | Evaluation validity | Location figures kept and labeled proxy; human verdicts CORRECT, PARTIAL, INCORRECT, DUPLICATE, NOVEL_VALID; a finding can be tied to an expected problem at another line; figures reported apart; arm A prompt unchanged | `test_human_verdicts_are_reported_apart_from_the_location_proxy`, `test_adjudication_form_keeps_verdicts_and_hides_the_proxy`; `diff-1` hash test unchanged |
| 5 | Reproducibility | Run records model, reported model, address, engine commit, instruction version and hash, profile, dataset hash, base and head commits and trees, budgets, repeat numbers, raw results; adjudications and scores beside them; dev and eval separate | `test_a_live_run_records_what_is_needed_to_reproduce_it`, `test_cases_are_well_formed` |
| 6 | Development pilot | Offline preflight only; exact command for a single-repeat, five-request run | Sections 4 and 5 |
| 7 | Full baseline preparation | Preflight for 3 repeats on dev, eval and public; report generator with quality, reliability, coverage, tokens, latency, limitations | Section 6; `evaluate report` |
| 8 | AI-3 plan | Retrieval, deterministic selection, budgets, manifest, security, acceptance, arm B | [AI_REVIEW_AI3_PLAN.md](AI_REVIEW_AI3_PLAN.md) |

## 2. Repository integration assessment
Verified with `git log --graph` and the GitHub API on 2026-12-20:

- PR #3 (`ai-1-review-runs` → `main`) was merged as `4c929ae`. `main` is `4c929ae` and contains AI-1 (`reviewer.py` is on main).
- PR #4 (`ai-2-evaluation` → `ai-1-review-runs`) was merged as `836f81b` **into `ai-1-review-runs`, not into `main`**. PR #4 was stacked on #3, and #3 had already been merged when #4 was merged, so GitHub kept #4's base. `main` therefore lacks AI-2: no `evaluate.py`, no `evals/`, no AI review documents, and none of the PR #4 fixes.
- No commit is lost: `836f81b` holds everything, and its tree is identical to the reviewed AI-2 tip `7cef616`.

Integration: branch `integrate-ai-2` = `main` plus one merge commit of `origin/ai-1-review-runs` (`03a2fa9`). It merged with no conflict, and its tree is identical to `7cef616` (`git diff 7cef616 03a2fa9` is empty), so it adds nothing unreviewed. PR #5 (`integrate-ai-2` → `main`) is open and **not merged**; merge it with a merge commit, not a squash, so the reviewed commits stay in history. To avoid the same thing next time, a stacked PR should be retargeted to `main` before its base PR is merged, or each milestone should branch from `main` once the previous one is merged.

AI-2.1 is branched from `integrate-ai-2`, so its PR is stacked on #5: merge #5 first, then retarget the AI-2.1 PR to `main` before merging it.

## 3. Deterministic test results (final AI-2.1 code)

| Suite | Where | Result |
|---|---|---|
| Whole suite (incl. Java navigation in its sandbox, browser tests) | macOS 26, Apple silicon | **201 passed, 0 skipped** |
| Whole suite | Ubuntu 24.04 container (linux/amd64, unprivileged) | **168 passed, 33 skipped, 0 failed** |
| AI runs, gateway, cancel race (`tests/test_ai.py`) | macOS | 27 passed; the cancel tests were repeated 5 times, all passed |
| Evaluation harness (`tests/test_evaluate.py`) | macOS | 19 passed (after the PR #7 review fix; the whole-suite runs above are before it) |
| Cancel race test against the old cancel order | macOS, the order swapped by hand and then restored | fails as intended (the stream is never closed; the guard times out) |

Skipped on Ubuntu, with the reason pytest reports:

| Tests | Count | Reason | Consequence |
|---|---|---|---|
| `tests/test_e2e.py` (all browser tests) | 26 | "no Chrome or Chromium found; set RW_CHROMIUM": the container has no browser, and downloading Playwright browsers is not approved | The UI is tested on macOS only |
| `tests/test_navigation.py` (language server tests) | 7 | "The sandbox could not be started on this computer.": the unprivileged container does not allow the namespaces the sandbox needs, so navigation fails closed as designed | Navigation on Ubuntu stays unverified until the M0.1 isolation suite runs on the real Ubuntu machine (AD-15) |

The first Ubuntu run of this milestone had 1 failure: the new reproducibility test assumed a Git checkout, and the container gets a copy without `.git`. The test was fixed (the commit is checked only where `.git` exists; the run then records no commit, as designed), and both suites were run again on the final code: the figures above.

No test contacts a model, GitLab or GitHub. The model in every AI test is a local stand-in service or a scripted function.

## 4. Offline preflight
`python -m review_workbench.evaluate plan --split <split> --repeat <n>`, run 2026-12-20. Estimates are characters / 4 and include the instruction text; the service's own counts are recorded after a run.

| Split | Cases | Requests / repeat | Est. input tokens / repeat | Max output tokens / repeat | 3 repeats: requests | 3 repeats: est. input | 3 repeats: max output | Max HTTP requests (3 repeats) |
|---|---|---|---|---|---|---|---|---|
| dev | 5 | 5 | ~2,889 | 80,000 | 15 | ~8,667 | 240,000 | 45 |
| eval | 8 | 9 | ~75,898 | 144,000 | 27 | ~227,694 | 432,000 | 81 |
| public | 8 | 8 | ~65,247 | 128,000 | 24 | ~195,741 | 384,000 | 72 |
| **total** | 21 | 22 | ~144,034 | 352,000 | **66** | **~432,102** | **1,056,000** | 198 |

- **Pilot (dev, 1 repeat):** 5 requests, ~2,889 input tokens, at most 80,000 output tokens, at most 15 HTTP requests.
- **Repeats:** the "per repeat" columns are one repeat; the "3 repeats" columns include all repeats.
- **Retries:** a failed request is never retried. A request the service refuses because it does not support an option (`max_tokens` → `max_completion_tokens`, or `stream_options`) is sent again without it, at most twice; a refused request generates nothing. "Max HTTP requests" counts that worst case. `--max-requests` limits review requests, repeats included.
- **Output tokens** are a ceiling (16,000 per request, the quick profile's limit); real answers are usually far shorter. Reasoning models may count hidden reasoning tokens as output.
- **Cost:** not computed, because no reliable price is known to the harness. With prices, `plan --price-input <USD per million> --price-output <USD per million>` prints an upper bound (all output budgets used).
- The large eval case (`py-large-change-unit-bug`, 45 changed files) needs 2 requests and ~71,500 input tokens per repeat; it is half of the eval estimate.
- Datasets at this commit: dev `dec4976e…`, eval `b0f7550f…`, public `a7c94fc6…` (SHA-256 from `evaluate.dataset_sha`; the run records the full value).

## 5. Development pilot: command for the owner
Run from the repository on branch `ai-2.1-baseline-validation`. It sends the code of the 5 synthetic dev cases (no company code, no public code) to the model you configured in Settings.

```
.venv/bin/python -m review_workbench.evaluate plan --split dev --repeat 1
.venv/bin/python -m review_workbench.evaluate run --split dev --arm A --repeat 1 --max-requests 5 --model <name of the model in Settings> --live
```

`run` prints the model and address, then asks you to type the address; anything else stops it before a request is sent. Results go to `evals/results/<time>-dev-A-<name>/` (not committed). Then:

```
.venv/bin/python -m review_workbench.evaluate adjudicate evals/results/<folder>    # fill in a verdict for every finding
.venv/bin/python -m review_workbench.evaluate score evals/results/<folder>
.venv/bin/python -m review_workbench.evaluate report evals/results/<folder> --out pilot-report.md
```

What to check in the pilot: every request answered (no `not_a_review`, no timeouts), the reported model name, token counts present, the injection case not followed, and whether the verdicts are easy to give. Tuning, if any, happens on dev only and creates a new instruction version; arm A's `diff-1` stays frozen.

## 6. Full arm A baseline (after pilot acceptance and separate live approval)

```
.venv/bin/python -m review_workbench.evaluate run --split dev    --repeat 3 --max-requests 15 --model <name> --live
.venv/bin/python -m review_workbench.evaluate run --split eval   --repeat 3 --max-requests 27 --model <name> --live
python evals/fetch_public.py      # already done on this Mac; read-only, no credentials
.venv/bin/python -m review_workbench.evaluate run --split public --repeat 3 --max-requests 24 --model <name> --live
# for each folder: adjudicate, fill in, score; then
.venv/bin/python -m review_workbench.evaluate report evals/results/<dev> evals/results/<eval> evals/results/<public> --out baseline-report.md
```

The report contains, per split: the reproducibility record; location-proxy quality; human quality (or how many findings still lack a verdict); reliability (failed requests by error, injection followed), coverage, tokens, latency, the range over repeats; and known limitations. Public pull requests have no expected problems: their quality comes from NOVEL_VALID / INCORRECT / DUPLICATE verdicts only, and recall is not measured.

### Automated PR review (Codex)
- PR #5 (integration), three findings, fixed on `integrate-ai-2` and merged into this branch, with a regression test (`test_fixes_from_the_pr_5_review`): a second finding on one problem was credited to a neighbouring problem whose window overlaps (now: nearest problem first, then duplicate if already found); the injection marker after a valid review's JSON was not seen (now checked, with the same call-out exemption); duplicates a human marked valid were left out of precision (fixed in AI-2's format; in AI-2.1 the proxy takes no human input).
- PR #7, one finding: identical findings in one review shared one adjudication key (now one key per occurrence). Codex's second pass found nothing.

## 7. Deviations and caveats
- No live numbers exist yet. Everything is tested with scripted models; the figures show the scoring is correct, not how good a model is.
- The adjudication format changed from AI-2's `{case: {key: valid | invalid}}` to per-review verdicts (AD-21). No AI-2 adjudication file existed, so nothing is migrated. Location-proxy figures no longer take human input; the old "valid / invalid" overrides are replaced by the human figures.
- `summarize` output is grouped (`location_proxy`, `human`, `run`) instead of flat; the AI-2 field `actionability` is gone (the human verdicts replace it).
- Engine commit is recorded with a flag for uncommitted changes in tracked files; a run from a modified tree is reproducible only approximately.
- Cancel remains local: it cannot stop provider-side computation or billing (documented in AI_REVIEW_ARCHITECTURE.md).
- The app's own budget estimate (`Part.estimated_tokens`) still leaves out the instruction text (~310 tokens per request); the evaluation preflight includes it. Not changed here, to keep the app untouched in this milestone.

## 8. Recommended next steps
1. Merge PR #5 (integration), then review the AI-2.1 PR.
2. Run the pilot (section 5) and adjudicate its findings.
3. Accept or correct AI-2.1 and the pilot; then approve the full baseline separately (section 6).
4. Decide the AI-3 questions in AI_REVIEW_AI3_PLAN.md §9 before AI-3 starts.
