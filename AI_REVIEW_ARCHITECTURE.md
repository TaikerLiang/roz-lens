# AI review: assessment, gap analysis and architecture

Status: AI-1 and AI-2 built on branches `ai-1-review-runs` and `ai-2-evaluation`, not owner-accepted. AI-3 to AI-7 are proposals.
Related: [AI_REVIEW_ROADMAP.md](AI_REVIEW_ROADMAP.md) (milestones, tasks, acceptance criteria, open questions), [AI_REVIEW_EVALUATION.md](AI_REVIEW_EVALUATION.md) (evaluation method and data), [AI1_AI2_REPORT.md](AI1_AI2_REPORT.md) (what was built and tested). Requirements stay in PRODUCT_SPEC.md (FR-11 to FR-17); decisions in DECISIONS.md.

## 1. Assessment of the implementation before AI-1 (commit 607212a)

| Part | File | What it did |
|---|---|---|
| Model gateway | `review_workbench/ai.py` | OpenAI-compatible `/chat/completions`, stdlib HTTP only. https (http only on loopback), no redirects, bearer key, whole or streamed answers, size and time limits, named errors that never repeat the key. Kept unchanged except for stream usage (below). |
| Model settings | `service.py`, `Ai.tsx` | Several named models (address, model name), keys in `secrets.json` in the data folder or memory (AD-16, AD-27). A connection test sends one fixed sentence. |
| Review | `review.py`, `service.run_ai_review` | On a button press: changed lines of the MR with 3 lines around each change, one request, at most 200,000 characters (files beyond that left out and listed), one built-in instruction text. The answer is parsed as JSON (summary, findings). |
| Validation | `service.run_ai_review` | A finding was kept only if its file was sent; it got an inline place only if its line was an anchor of GitLab's verified diff. |
| Storage | `db.py` migration 6 | `ai_review` (one per version: a new review deleted the old one) and `ai_finding` (state open / drafted / dismissed). `ai_log` records model, purpose, result, tokens, time; never text. |
| UI | `Ai.tsx` | AI tab: run, summary, findings, jump to line, make a draft, dismiss. |
| Tests | `tests/test_ai.py` | Functional tests against a local stand-in service. No measure of review quality. |

What was reusable as is: the gateway, model and key handling, the canonical diff (`diffmap.FileDiff`, GitLab anchor verification), drafts and their write path, the GitLab read and write clients, Git access by SHA, search, history, blame, and the sandboxed language servers (M3) for later context retrieval.

### Documentation that no longer matches the code
- PRODUCT_SPEC FR-11 says providers are "initially approved CLI"; the owner chose an OpenAI-compatible API (AD-16).
- PRODUCT_SPEC BR-14 says AI stays disabled until the isolation suite passes on the Ubuntu machine. AI is enabled on this Mac today. With an API provider nothing runs locally, so the sandbox the rule protects against is not involved, but the rule as written is not met. **Resolved 2026-12-20 (AD-20): BR-14 now requires isolation for CLI agents and LSP only.**
- ARCHITECTURE.md: "Worktrees are created only for AI and LSP" and a "Sandboxed agent provider": AI uses no worktree and no subprocess. SECURITY_SPEC "Real sandbox for AI/LSP" has the same assumption.
- README (before this change) said only the latest review of a version is kept. AI-1 changes that; README is updated.

## 2. Gap analysis (verified against 607212a)

| # | Limitation | Verified? | Missing | Technical risk | Security risk | Improvement | Depends on |
|---|---|---|---|---|---|---|---|
| 1 | Only changed lines with little context | Yes: `CONTEXT = 3` | Enclosing functions, callers, tests, definitions | More context costs tokens and can add noise | More code leaves the computer | AI-3 retrieval with manifest and preview | AI-2 baseline, owner approval of scope |
| 2 | One model call per MR | Yes | Splitting, per-part failure | A split loses cross-file view inside one call | None new | **AI-1: planner splits into parts** | — |
| 3 | Large MRs exceed the limit | Partly: files past 200,000 characters were left out and named | Splitting files, coverage per file | Long files split mid-function | None | **AI-1: pieces, coverage, request limit** | — |
| 4 | No cross-file or semantic context | Yes | Retrieval from Git, search, LSP | LSP incomplete for Java without dependencies | Source to the model | AI-3 | AI-2 |
| 5 | Validation checks location only | Yes | Quote check, evidence, semantic verification | A verifier model can be wrong too | None | AI-1 records `shown`; AI-4 adds evidence and CONFIRMED / UNCERTAIN / REJECTED | AI-2 to measure |
| 6 | Re-running replaces results | Yes: `DELETE FROM ai_review` | History of runs | — | — | **AI-1: runs are kept** | — |
| 7 | Feedback too thin | Yes: drafted / dismissed only | Reasons, links to run and prompt version | — | — | AI-7 | AI-1 metadata |
| 8 | Tests check function, not quality | Yes | Labeled cases, metrics, baseline | Small datasets mislead | Live runs send code | **AI-2** | AI-1 |
| 9 | No job lifecycle | Yes: one HTTP request held up to 600 s | Background run, progress, cancel, recovery | Threads and SQLite contention | — | **AI-1** | — |
| 10 | No incremental review | Yes | Finding identity across versions | Code moves; unchanged file ≠ unchanged finding | — | AI-6 | AI-1, AI-4 |

## 3. Target architecture

```
MR version (instance, project, iid, base/start/head SHA)
  -> Orchestrator (reviewer.py: run lifecycle, queue, cancel, recovery)            AI-1
  -> Change analysis (diffmap + git: changed files, rows, GitLab anchors)           exists
  -> Planner (review.plan: parts within budget, coverage for every file)           AI-1
  -> Context retrieval (enclosing code, definitions, callers, tests; manifest)       AI-3
  -> Review engine (one bounded call per part, versioned instructions, profile)    AI-1 / AI-5
  -> Candidate findings (typed, validated JSON)                                     AI-1
  -> Evidence validation (deterministic: file, revision, line shown, quote, anchor) AI-1 partly, AI-4
  -> Semantic verification (bounded second call: CONFIRMED / UNCERTAIN / REJECTED)  AI-4
  -> Deduplication and ranking                                                      AI-4
  -> Verified findings -> human -> local draft (existing, AD-13) / feedback         AI-7
```

Principles: a fixed pipeline with a known number of calls per run, not an autonomous agent; the model gets text and returns data, it never gets tools, shell, network or GitLab; the existing modular monolith, SQLite and local Git; no vector database, Redis, Celery, external SaaS or agent framework. The same pure functions (`review.py`) serve the app and the evaluation, so what is measured is what runs.

### What AI-1 built
- `review.py` (pure): `PROMPTS` with frozen `diff-1` and its pinned SHA-256; `PROFILES` with `quick` (200,000 characters per request, at most 8 requests, 16,000 answer tokens); `plan()` splits by file and, for a large file, between lines, and returns a coverage entry for every changed file (`reviewed`, `partly`, `not_covered`, `skipped` with a reason); a manifest per request (path, first and last line, SHA-256 of the text sent).
- `reviewer.py`: runs on one daemon thread. States QUEUED, PLANNING, REVIEWING, COMPLETED, PARTIAL, FAILED, CANCELLED, INTERRUPTED (COLLECTING_CONTEXT and VERIFYING are reserved for AI-3 and AI-4; no state is shown for a stage that does not exist). Transitions are compare-and-set updates. One running review per version is enforced by a partial unique index; at most 4 waiting in total. Cancel sets an event and shuts the socket of the answer being read; a run with no live worker is ended at once. Each request may take up to the model's time limit, from sending it until the answer ends (10 minutes by default, 1 to 60; the connection test at most 2 minutes; AD-26). A failed part keeps the others' findings (PARTIAL); a refused key or address stops the remaining parts. At start-up any run still in a running state becomes INTERRUPTED and is never resumed by itself.

  **What cancel does and does not do.** Cancelling is local: the run stops asking, the answer being read is cut off by closing its connection, and the run is CANCELLED. It does not reach the provider's computation or billing. The service may keep generating after the connection closes and may bill input and output tokens for the request; streamed usage arrives only at the end of an answer, so a cancelled request's usage is unknown: it is recorded as missing, never as zero, and the run's token total covers answered requests only. A request still waiting for the first byte is stopped the same way, at once (AD-26). The OpenAI-compatible API used here has no call to cancel a chat completion; a provider-side cancel would need a provider-specific API and is not built.
- Coverage is planned before asking and settled when the run is read: once a run has ended, however it ended, a file counts as reviewed only if every request that carried it was answered (`review.settle`, shared with the evaluation).
- `ai.py`: streams ask for usage (`stream_options.include_usage`) and drop the option once if a service refuses it; `Stream.close()` also ends a read in progress.
- Each run records base and head SHA, model name, address, model, profile, instruction version and hash, budget and estimate; each request records files, manifest, size, estimate, reported model, usage, finish reason, time, and error. No prompt text or code is stored by the app; summary and findings are.

## 4. Data model

Built (migration 7):

| Table | Key fields | Notes |
|---|---|---|
| `ai_run` | revision_id → revision, base_sha, head_sha, name, address, model, profile, prompt_version, prompt_sha, status, cancel, created/started/finished_at, summary, coverage (JSON), budget (JSON), error | Unique partial index: one row per revision in a running state. Runs are never deleted by the app. |
| `ai_task` | run_id → ai_run (cascade), seq (unique per run), kind, files, manifest, chars, estimated_tokens, status, received, model_reported, input/output_tokens, finish, dropped, ms, error | One request. |
| `ai_finding` | run_id → ai_run (cascade), task_id → ai_task, path, line, inline, shown, category, severity, title, body, state, draft_id | `shown`: the line was among those sent. `draft_id` links to the local draft made from it; drafts keep their own lifecycle (BR-08). |
| `ai_log` | unchanged | Every request, never text. |

Proposed later: `ai_finding_evidence` and `ai_finding_verification` (AI-4), `ai_review_profile` and `ai_review_rule` with versions (AI-5), finding identity across versions (AI-6), `ai_finding_feedback` with reasons (AI-7). Retention: runs and findings are kept with their revision; a cleanup option that deletes runs older than N days (not drafts) is proposed (Q5).

## 5. Security and read-only testing strategy
- Model calls only on a user action in the app, or `evaluate run --live` with a request limit and a typed confirmation of the address. Default tests use local stand-in services only.
- The model receives text and returns JSON that is validated and shown; it is never executed and grants nothing. Instruction text tells the model that code is data; injection cases measure whether it obeys planted instructions (AI-2).
- No key in prompts, database, logs or evaluation results; the gateway redacts key-like text from provider errors.
- No remote writes from any AI or evaluation code: `reviewer.py` and `evaluate.py` contain no GitLab, GitHub, draft-sending or subprocess code (enforced by `tests/test_security.py` and `tests/test_evaluate.py`). A finding becomes a local draft only by a click; a draft reaches GitLab only through the existing send button (AD-13).
- Public pull requests are read without credentials: `evals/fetch_public.py` sends only GET to `api.github.com` and runs only `git init`, `fetch`, `cat-file`, with credential helpers removed and tokens stripped from the environment (tested). Nothing is posted, pushed or created on GitHub. Human review comments are stored in the cache apart from code and are never read by `evaluate.py`.
- Third-party code is not committed: only the manifest (repository, PR, SHAs, licence) is.
