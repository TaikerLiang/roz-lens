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

## M1 — Core Review Experience
FR-01–08, FR-18 baseline; local secure setup, MR opener, workspace cache, diff/read-only navigation, discussion/draft flows, pipeline read; feature-gated approval. Deliver functional UI and integration fixtures. Gate: core E2E, revision/line-map cases, no credential leakage, no unapproved writes.

## M2 — Daily-use MVP
FR-09–12, basic FR-16, FR-18 productivity baseline, FR-19; finish history/blame, cache lifecycle, session restore, revision polling/comparison and viewed transfer, basic approved/mock AI summary/findings -> draft; settings and backup/cleanup.
Gate: can review permitted real MR entirely in tool (if version capabilities verified); mock E2E for AI and publish; partial/uncertain submit, crash recovery, leases, stale revision tests; security gate. Owner daily-use acceptance. If approved agent unavailable, explicitly mark AI functionality blocked; manual workflow still usable.

## M3 — IDE-grade Navigation
FR-13; Java/Python LSP, definition/references/hover/outline/symbol search/call hierarchy subject to actual capabilities; advanced keyboard navigation. Gate: synthetic and approved project semantic cases; indexing status, failure fallback, process cleanup, sandbox verified.

## M4 — Advanced AI Review
FR-14–16 advanced, profiles Quick/Standard/Deep, rules, interactive assistant, incremental analysis, finding verification and deduplication, comment language assistance. Gate: evidence/schema validation, no auto writes, cancellation/resource limits, approved provider only; initial eval benchmark.

## M5 — Review Intelligence
FR-16 historical comparison, FR-17 feedback/evals/observability, remaining FR-18 customization; rule improvement suggestions only. Gate: versioned eval cases, metrics, reproducible offline analysis, no unsupported claims about quality.

## Test strategy
Deterministic tests default: pytest, frontend tests and browser E2E using fixtures, mock GitLab and mock agent, security/regression, Git edge cases. Separate opt-in real environment tests and performance baseline; no live LLM in default CI. AI eval corpus synthetic/permitted with known findings; track correct/partial/incorrect/missing, false positive, evidence accuracy, precision/recall where gold labels allow, latency/cost when measurable, version and raw redacted records. No fabricated metrics. Coverage of business rules prioritized over arbitrary percentage.
Release: all required deterministic/security/E2E tests pass, no known critical defects, no credential leak, exact canonical position mapping on fixtures, zero unapproved calls. M0 proposes measured performance thresholds and AI baseline; do not invent measured results. Each real incident yields a regression fixture.
