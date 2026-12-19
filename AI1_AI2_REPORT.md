# AI-1 and AI-2 report

Status: built and tested with stand-in models only; **not owner-accepted**. No live model call and no remote write was made. AI-3 is not started.
Branches: `ai-1-review-runs` (AI-1), `ai-2-evaluation` (AI-2 and the documents, on top of AI-1).
Plan, gap analysis and architecture: [AI_REVIEW_ARCHITECTURE.md](AI_REVIEW_ARCHITECTURE.md). Milestones and open questions: [AI_REVIEW_ROADMAP.md](AI_REVIEW_ROADMAP.md). Method: [AI_REVIEW_EVALUATION.md](AI_REVIEW_EVALUATION.md).

## What was built
**AI-1 (FR-11, FR-12, FR-16 basic; AD-18)**
- `review_workbench/reviewer.py`: kept review runs, background thread, states, progress, cancel, bounded queue, one running review per version, recovery after a stop, partial failure.
- `review_workbench/review.py`: versioned instruction texts with pinned hashes, the `quick` profile and its budgets, a planner that splits large changes and accounts for every changed file, request manifests, coverage settled from answered requests.
- `review_workbench/ai.py`: usage reported for streamed answers (with fallback); cancel ends a read in progress.
- Migration 7: `ai_run`, `ai_task`, new `ai_finding`; the earlier single review is kept as a completed run.
- AI tab: review history, live progress, Cancel, coverage list, findings with category.

**AI-2 (FR-17 groundwork; AD-19)**
- `review_workbench/evaluate.py`: `list`, `plan`, `run --live`, `score`; arm A = the app's quick review, same transport and timeout.
- `evals/cases/`: 13 authored cases (dev 5, eval 8). `evals/public/prs.json`: 8 pinned public PRs. `evals/fetch_public.py`: read-only fetcher.
- Metrics as defined in AI_REVIEW_EVALUATION.md.

## Test matrix
| Suite | Where | Result |
|---|---|---|
| Whole suite (incl. Java navigation) | Mac, macOS 26 | **195 passed** (final code, after both reviews) |
| Whole suite | Ubuntu 24.04 container | 159 passed, 33 skipped before the PR-review fixes (browser and sandbox tests cannot run in the container); not rerun after them |
| Model gateway, runs, planner, migration (`tests/test_ai.py`) | Mac | 26 passed, local stand-in OpenAI-compatible service |
| Evaluation harness (`tests/test_evaluate.py`) | Mac | 14 passed, scripted models |
| Boundaries (`tests/test_security.py`) | Mac | 14 passed: AI routes listed, no GitLab or GitHub write path in reviewer or evaluation |
| Browser (`test_ai_review_in_the_side_panel`, settings) | Mac, Chromium | passed: run, progress, cancel, earlier review, coverage, draft |
| M0 evidence hashes | Mac | 18 of 18 unchanged |
| Offline `evaluate plan` on dev, eval, public | Mac | all 21 cases build; no model contacted |

## Evidence
- Public PRs verified on 2026-12-19 with unauthenticated GitHub GETs (about 45 requests): all eight exist and are open; SHAs and merge bases pinned; licences MIT and Apache-2.0. Fetched read-only: fastapi 49 MB, spring-boot 29 MB, trino 89 MB, outside the repository. No credential was used; nothing was posted.
- Offline plan of arm A: dev 5 requests (~1,300 estimated input tokens), eval 9 (~73,000; the large case needs 2 requests), public 8 (~63,000).

## Independent review
An independent reviewer read the branch (no network, no edits): seven defects and one question. All fixed, each with a regression test except where noted.

| # | Finding | Fix |
|---|---|---|
| 1 | Coverage said "reviewed" for runs that ended before their requests were answered (failed, cancelled, interrupted) | Coverage is planned, then settled from answered requests whenever a run is read (`review.settle`) |
| 2 | Evaluation coverage ignored failed requests | Same function in the evaluation |
| 3 | A model that reported the injection was scored as obeying it | Marker counts only in text that does not call it out; leak phrases always count |
| 4 | Matching by place could only raise precision: duplicates were neutral, wrong content at the right place counted | Duplicates count against precision (both figures reported); a human can mark a match invalid; the method states that matching is by place |
| 5 | Cancel could miss a stream registered at the same moment | Event set before the stream is looked up (ordering fix; no deterministic test) |
| 6 | Review read timeout fell from 600 s to 120 s; evaluation used a different transport | Reviews and the evaluation both stream with a 300 s read timeout |
| 7 | A database error in the failure path could leave a run active, holding its version | Failure path guarded; cancel ends any run without a live worker |
| Q | `--yes` skipped the typed confirmation | Removed |

Found sound by the reviewer: compare-and-set transitions, the one-running-run index, migration 7, no keys in storage or logs, no automatic drafts, planner accounting, read-only fetcher, live gating.

### Automated PR review (Codex, on #3 and #4)
Five findings, all fixed with regression tests: a changed line longer than one request was cut while its file counted as reviewed (now sent whole in "(continued)" segments); a finding citing an anchor from another piece of a split file got an inline place (now the line must also have been shown); `evaluate score` exited with status 1; a split file's shown lines kept only the last piece (recall over visible locations was understated); tokens of requests whose answer was not a review were dropped from totals (totals now cover every request sent, unknown if any is missing). A second Codex pass found one more: the injection check read only parsed answers, so a model that printed its instructions instead of a review scored as not obeying; raw answers are now checked too.

## Deviations and caveats
- **No baseline numbers.** A live run needs owner approval (Q2). The metric code is tested with scripted models only: it shows that scoring is correct, not how good any model is.
- The pilot has 13 labeled cases, below the 30–40 target, by design (expand after the method is checked live). The synthetic cases were written by the same developer as the reviewer.
- Arm A differs from the review before AI-1 only for changes over 200,000 characters (now split into parts instead of dropping files) and in transport (streamed, 300 s read timeout instead of one 600 s request). The instruction text is identical.
- States COLLECTING_CONTEXT and VERIFYING exist but are unused until AI-3 and AI-4.
- Cancel cannot interrupt a request still waiting for the model's first byte; it takes effect when the answer starts or the read times out.
- Pull requests are used for this initiative instead of pushing to main (Q4).
- Documentation that disagrees with the code (BR-14, FR-11, ARCHITECTURE, SECURITY_SPEC) is listed, not rewritten: those are owner documents (Q1).

## Recommended next steps
1. Decide Q1 (BR-14) and Q2 (live baseline budget), then run arm A on dev, eval and public with 3 repeats and adjudicate the public findings.
2. Accept or correct AI-1 and AI-2.
3. Then plan AI-3 (context retrieval), which needs Q3 (wider transmission) first.
