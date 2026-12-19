# Milestone roadmap and verification gates
Q21 selects Practical Review Workbench; Q25 selects Spec-driven + Milestone Gates. All requirements are retained, not all MVP. Each task has ID, spec, acceptance criteria, dependencies, implementation, tests, evidence, risks and owner decision. Human acceptance required to proceed between milestones. No real write/model calls without explicit approval.

## M0 — Technical Validation (first task only)
Deliver a report plus small isolated spikes with synthetic fixtures; do not start product implementation or make irreversible choices.
| Spike | Evidence / exit criterion |
|---|---|
| T0.1 Environment & policy | OS/Python 3.12/uv, Node, package mirrors, Git, rg, JDK, browser, keyring, CA/proxy; availability/version evidence, permitted use and storage/egress constraints; no credentials in report. |
| T0.2 GitLab capability | actual version if obtainable, read-only API/PAT scope, nested namespaces, MR revisions/diffs/pagination/truncation, fork refs/SSH, pipeline/discussion/approval endpoints; verify writes only in approved test repo on explicit approval. Mark unavailable/unknown accurately. |
| T0.3 Git & diff | synthetic add/delete/rename, multiline/unchanged context, canonical anchor mapping, whitespace/large/binary, force-push/rebase, incremental comparison, SHA-pinned isolated tree. Verify developer tree unchanged. |
| T0.4 UI spike | Monaco side-by-side/unified/full file, gutter/line maps, multi-tab, representative large fixture, static build without CDN. Report rendering latency/memory. |
| T0.5 LSP spike | Java/Python candidates JDT LS/Pyright, actual server capabilities incl call hierarchy, JDK/dependency availability, URI/location mapping, sandboxed safe indexing; disable unsupported or unsafe features. |
| T0.6 Agent spike | approved CLI/model availability, mock streaming/cancel/schema, selected read-only isolation + egress, credentials absent; no live model calls without approval. |
| T0.7 Persistence & resources | SQLite migration/transaction/lease prototype, crash recovery, candidate cache limits, representative performance measurements; propose measurable latency/resource gates. |
| T0.8 Security | baseline tests in SECURITY_SPEC.md, especially localhost request protection, sandbox, build execution, path access, egress; documented pass/block. |

M0 output: M0_REPORT.md with matrix PASS / BLOCKED / UNKNOWN / NOT APPLICABLE and evidence commands/results, decision proposals, feasibility/limitations, updated task plan, unresolved questions, estimated effort; redact company identifiers if sharing outside environment. Do not claim pass on mocks for real environment tests. Stop for owner acceptance. If some optional functions blocked, propose degraded scope; never loosen safety.

## Status (2026-12-16)
| Milestone | State |
|---|---|
| M0 | Accepted |
| M0.1 — Environment validation | Tooling and architecture accepted; company results pending |
| M1a — Read-only Review Workbench | Planned. **Waiting for confirmed npm/PyPI sources** |
| M1b — GitLab Write Integration | Planned. Waiting for M1a, separate authorization and a disposable project |
| M2–M5 | Not started |

## M0.1 — Company Environment Validation
Preflight, portable suite and read-only GitLab probe; see M0.1_ENVIRONMENT_VALIDATION.md. Owner runs them on the company machine. Results gate M1a acceptance, not M1a development.

## M1a — Read-only Review Workbench
FR-01–05, FR-06 tree/quick open/search, FR-07 display, FR-08 local drafts, FR-09 viewed tracking within a revision, FR-18 baseline. No remote writes, AI or LSP. Plan: M1A_PLAN.md.
Start: approved package sources confirmed. Gate: deterministic suite, security suite, then real GitLab and Ubuntu validation.

## M1b — GitLab Write Integration
FR-07 writes, FR-08 submit and reconcile, approval where supported. Plan: M1B_PLAN.md.
Start: M1a accepted and separate owner authorization. Gate: fake-server suite, then validation against the approved disposable project.

## M2 — Daily-use MVP
Remaining FR-09, FR-10–12, basic FR-16, FR-18 productivity baseline, FR-19; finish history/blame, cache lifecycle, session restore, revision polling/comparison and viewed transfer, basic approved/mock AI summary/findings -> draft; settings and backup/cleanup.
Gate: can review permitted real MR entirely in tool (requires M1b); mock E2E for AI; crash recovery, leases, stale revision tests; security gate. Owner daily-use acceptance. If approved agent unavailable, explicitly mark AI functionality blocked; manual workflow still usable.

## M3 — IDE-grade Navigation
FR-13; Java/Python LSP, definition/references/hover/outline/symbol search/call hierarchy subject to actual capabilities; advanced keyboard navigation. Gate: synthetic and approved project semantic cases; indexing status, failure fallback, process cleanup, sandbox verified.

## M4 — Advanced AI Review
Refined into milestones AI-1 to AI-7 in AI_REVIEW_ROADMAP.md (AI-3 to AI-6 here, AI-7 in M5).
FR-14–16 advanced, profiles Quick/Standard/Deep, rules, interactive assistant, incremental analysis, finding verification and deduplication, comment language assistance. Gate: evidence/schema validation, no auto writes, cancellation/resource limits, approved provider only; initial eval benchmark.

## M5 — Review Intelligence
FR-16 historical comparison, FR-17 feedback/evals/observability, remaining FR-18 customization; rule improvement suggestions only. Gate: versioned eval cases, metrics, reproducible offline analysis, no unsupported claims about quality.

## Backlog (no milestone assigned)
- Word-level diff highlighting (AD-10)
- Collapsing unchanged code in diffs (AD-10)

## Test strategy
Deterministic tests default: pytest, frontend tests and browser E2E using fixtures, mock GitLab and mock agent, security/regression, Git edge cases. Separate opt-in real environment tests and performance baseline; no live LLM in default CI. AI eval corpus synthetic/permitted with known findings; track correct/partial/incorrect/missing, false positive, evidence accuracy, precision/recall where gold labels allow, latency/cost when measurable, version and raw redacted records. No fabricated metrics. Coverage of business rules prioritized over arbitrary percentage.
Release: all required deterministic/security/E2E tests pass, no known critical defects, no credential leak, exact canonical position mapping on fixtures, zero unapproved calls. M0 proposes measured performance thresholds and AI baseline; do not invent measured results. Each real incident yields a regression fixture.
