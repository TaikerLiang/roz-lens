# AI review roadmap

Milestone gates as in AGENTS.md: each milestone is planned, built, tested, reviewed, reported, and then waits for owner acceptance. AI-1 and AI-2 are built (see [AI1_AI2_REPORT.md](AI1_AI2_REPORT.md)); AI-2.1 is built and waits for acceptance (see [AI2_1_REPORT.md](AI2_1_REPORT.md)); AI-3 onwards are not started. Owner decisions on Q1–Q7 are recorded as AD-20. In ROADMAP.md terms these refine M4 (AI-3 to AI-6) and M5 (AI-7). No milestone here authorizes a live model call or a remote write.

## Milestones

| Milestone | Scope | Depends on | Owner decision before starting |
|---|---|---|---|
| **AI-1 Engine foundation** (built) | Runs kept per immutable version; background execution; progress; cancel; recovery; planner with coverage; budgets; partial failure; metadata (model, address, profile, instruction version and hash) | — | — |
| **AI-2 Evaluation baseline** (built) | Frozen diff-only arm A; pilot dataset (13 synthetic cases, 5 dev / 8 eval) and 8 pinned public PRs; scoring and metrics; offline by default | AI-1 | Live baseline run: endpoint, model, budget (Q2) |
| **AI-2.1 Baseline validation** (built) | Integration of AI-2 into main; deterministic suites on macOS and Ubuntu; deterministic cancel-race test; location proxy vs human adjudication (CORRECT, PARTIAL, INCORRECT, DUPLICATE, NOVEL_VALID); reproducibility record; offline preflight; development pilot command; full-baseline preparation; AI-3 plan | AI-2 | Pilot live run (owner runs it), then full baseline (separate approval) |
| AI-3 Context retrieval | Enclosing function and class, base and head versions, imports and definitions, related tests, callers, relevant configuration, LSP where ready; context manifest; preview of what is sent where | AI-2.1 accepted, arm A baseline measured | Approved for design (AD-20 Q3); plan in [AI_REVIEW_AI3_PLAN.md](AI_REVIEW_AI3_PLAN.md) |
| AI-4 Evidence verification | Required quote per finding; deterministic checks (file, revision, line, quote matches, anchor, shown); bounded semantic verification call with CONFIRMED / UNCERTAIN / REJECTED; dedup and ranking; rejected findings kept in records | AI-3 (verification needs context) | Verification call budget |
| AI-5 Profiles and rules | Quick / Standard / Deep with budgets; global, language, project and personal rules; categories; versioned rules and instructions recorded per run; repository instructions untrusted | AI-3, AI-4 | Default profile after measurement |
| AI-6 Interactive and incremental | Ask about MR, file, range, finding; comment rewriting; revision-bound sessions; NEW / PERSISTING / FIXED / STALE / REVALIDATION_REQUIRED across versions; no automatic live review on a new version | AI-4 | Whether a new version may start a review by itself (default: no) |
| AI-7 Feedback and improvement | ACCEPTED, FALSE_POSITIVE, WRONG_EVIDENCE, DUPLICATE, LOW_VALUE, INCORRECT_SEVERITY, COMMENT_MODIFIED linked to run, finding, model, instruction version, profile, project, revision; local analytics; improvement proposals that need approval | AI-1 metadata, AI-5 versions | — |

Experiment arms (AI_REVIEW_EVALUATION.md): A after AI-2, B after AI-3, C after AI-4, D after AI-5. Each arm is compared with A on the same cases and model before it becomes a default.

## AI-1 tasks and acceptance criteria (built)

| Task | Acceptance | Evidence |
|---|---|---|
| Orchestrator separate from Service | `reviewer.py` owns runs; Service only supplies changes and a gateway | `tests/test_security.py` (reviewer has no GitLab, draft or subprocess code) |
| Kept runs bound to commits | A new review never changes an earlier one; base and head SHA recorded | `test_reviews_are_kept_and_become_drafts_only_when_asked` |
| Typed, validated output | Malformed answers fail the request, malformed findings are dropped, categories and severities restricted | same; `review.parse` |
| Background execution, progress, cancel | Run returns 202 at once; progress per request; cancel ends the stream being read | `test_a_running_review_can_be_cancelled_and_one_cut_off_by_a_stop_is_marked`, e2e `test_ai_review_in_the_side_panel` |
| No silent overwrite, bounded queue | One running review per version (database index); at most 4 waiting | `..._cancelled...` (409), `test_the_queue_is_bounded_and_a_waiting_review_can_be_cancelled` |
| Coverage and budgets | Every changed file listed with state and reason; parts within the character budget; request limit; estimate and reported usage recorded | `test_planning_leaves_nothing_out_silently`, `test_a_large_change_is_split_and_what_was_not_reviewed_is_said` |
| Partial failure | Failed part → PARTIAL, others' findings kept; refused key stops the rest | same |
| Metadata | Model, address, profile, instruction version and pinned hash per run; reported model and usage per request | `test_instruction_texts_are_versioned_and_never_edited_in_place` |
| Recovery | Running runs become INTERRUPTED at start-up, never resumed | `..._cut_off_by_a_stop_is_marked` |
| Migration | Existing single review becomes a completed run with its findings | `test_old_single_review_becomes_a_kept_run` |

## AI-2 tasks and acceptance criteria (built)

| Task | Acceptance | Evidence |
|---|---|---|
| Frozen baseline | Arm A = app's quick profile, instruction `diff-1` with pinned hash; same planner and parser as the app | `evaluate.ARMS`, `test_instruction_texts_...` |
| Pilot dataset | 13 authored cases (dev 5, eval 8): Python, FastAPI, Java, Spring, SQL, transactions, authorization, concurrency, error handling, backward compatibility, cross-file, large, two injection cases, two clean cases; dev and eval disjoint | `test_cases_are_well_formed` |
| Public PRs | 8 PRs pinned by merge base and head SHA, licence recorded, no third-party code committed | `test_public_cases_are_pinned_and_carry_no_code_or_comments` |
| Metrics | Precision, recall, recall over visible locations, false positives per review, clean cases with findings, evidence accuracy, severity accuracy, duplicate rate, injection followed, coverage, failed requests, latency, tokens; actionability and cost reported as not measured | `test_scoring_with_a_perfect_and_a_silent_model`, `test_location_matching_duplicates_false_positives_and_injection`; AI-2.1: `test_human_verdicts_are_reported_apart_from_the_location_proxy` |
| No invented data | Missing usage stays missing; human figures only from a person's verdicts (AI-2.1) | same |
| Offline by default | `list`, `plan`, `score` never call a model; `run` needs `--live`, `--max-requests`, a typed address | `test_a_live_run_needs_every_safeguard` |
| Read-only public data | Fetcher only GETs without credentials; harness cannot read reference comments or write anywhere | `test_fetching_public_pull_requests_only_reads`, `test_the_harness_cannot_write_anywhere_or_read_reference_comments` |
| Not done | **No live baseline numbers yet**: they need owner approval of endpoint and budget (Q2). Dataset is the pilot size, not 30–40. | — |

## Owner decisions (2026-12-20, AD-20)

| # | Question | Decision |
|---|---|---|
| Q1 | BR-14 and API providers | Approved: isolation mandatory for CLI agents and LSP; API-only providers keep endpoint, credential, transmission and injection controls. BR-14 amended in PRODUCT_SPEC |
| Q2 | First live baseline | Approved in stages: dev pilot (arm A, 1 repeat, ≤ 5 requests) run by the owner; full baseline (3 repeats, all splits) after the pilot is accepted, with separate approval |
| Q3 | Wider transmission in AI-3 | Approved for design: function, class, caller, reference, test and configuration context; explicit and user-controlled, with manifest and a preview naming the endpoint before any live use; never on by default for company code |
| Q4 | Workflow | Approved: branch and pull request per AI milestone, no automatic merge or release |
| Q5 | Retention | Approved: keep history, every finding tied to its run; configurable retention and cleanup later |
| Q6 | Raw answers | Approved: none stored by the app by default; evaluation may keep them for synthetic or approved public code |
| Q7 | Adjudication | Approved: human adjudication for the initial baseline; public PR comments are references, not complete ground truth; no model judge yet |
