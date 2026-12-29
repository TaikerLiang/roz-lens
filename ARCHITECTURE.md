# Architecture — proposed design
Updated after M0.1. Accepted decisions AD-1 to AD-5 are in DECISIONS.md and take precedence over older wording here.

Confirmed: Python + React, modular monolith, SQLite + filesystem, native-first with optional Docker; independent Git repositories, pluggable AI/LSP. Candidate packages require M0 validation: Python 3.12/uv, FastAPI, SQLAlchemy/Alembic, React/TypeScript/Vite/Monaco, TanStack Query, Git CLI, ripgrep, pytest/Vitest/Playwright. No external dependencies beyond company-approved sources.

```mermaid
flowchart TD
  UI[React UI + diff adapter / Monaco public API] -->|REST / SSE / WebSocket| API[FastAPI localhost]
  API --> R[Review / Revision service]
  API --> W[Workspace manager]
  API --> A[Agent orchestration]
  API --> L[LSP manager]
  R --> G[GitLab read client]
  R -.->|M1b, off by default| GW[GitLab write client]
  GW -.-> GL
  R --> DB[(SQLite)]
  W --> FS[(Bare repositories / worktrees)]
  A --> P[Sandboxed agent provider]
  L --> S[Sandboxed LSP provider]
  P -->|read-only| FS
  S -->|read-only source| FS
  G --> GL[Approved GitLab]
  P --> MODEL[Approved internal endpoint if needed]
```

## Module boundaries
- API/UI: request validation, settings, rendering, session/CSRF guards, streaming; no PAT in browser.
- Diff adapter (frontend): the only module that imports Monaco, through its public API at an exact pinned version. It renders rows supplied by the server and reports clicks as canonical rows. Monaco's differ is not used.
- GitLab adapter: a read client with named GET operations only (M1a) and a separate write client with its own token and fixed operation list (M1b). Callers cannot pass a method, path or URL. Covers configured origin and capabilities, PAT retrieval, pagination, deadlines, structured errors, rate/backoff, discussion and approval adapters. Distinguish unsupported from forbidden/unreachable.
- Canonical diff map (backend): one full-context git diff per file yields rows of (kind, old line, new line). It is the only source for alignment, anchors and evidence, and must match GitLab's diff before a position is produced. Binary, non-UTF-8, truncated, empty or mismatched diffs produce none.
- Workspace manager: files, tree, search and history are read from the bare repository by SHA. Worktrees are created only for AI and LSP. Every observed revision is pinned by an app-owned ref. It validates repo identity and remote host, resolves refs, pins commit SHAs, manages bare clone and isolated worktrees, read-only access, cross-process locks, lease accounting, safe cleanup. Never runs repo-provided hooks or scripts.
- Review service: revision comparison, file progress, canonical diff mapping, drafts, submission reconciliation; no external writes from agent.
- Agent orchestrator (M2, disabled until isolation passes): provider interface (start/stream/cancel/status, capabilities), run metadata, resource limits, validated schema, evidence checks; sandbox provider must be proven before enabled. Mock for testing. No shell passthrough from browser.
- LSP manager (M3, disabled until isolation passes): explicit provider capabilities, lazy lifecycle, per-snapshot URI mapping, separate writable index cache, allowlisted server executables/arguments, dependency handling; never silently launch untrusted build logic.
- Persistence: migrations, transactions, foreign keys, local job/lease recovery; logs stored under app-managed paths. Single process preferred initially; concurrency correctness must not rely on process-local locks alone.
- Background jobs: bounded local task executor + persisted operation state, cancellation, startup reconciliation, no automatic replay of ambiguous remote writes.

## Data model (logical, not final DDL)
| Entity | Key fields / relationships |
|---|---|
| gitlab_instance | id, origin, credential_ref (not secret), capability snapshot |
| repository | id, instance_id, remote_project_id, canonical path, remote, workspace cache reference |
| merge_request | repository_id, iid, latest_revision_id, latest metadata snapshot |
| mr_revision | mr_id, GitLab diff version ID, base_sha, start_sha, head_sha, observed_at; immutable |
| workspace | repo_id, commit_sha, path, state, size, last_used_at; unique safe snapshot identity |
| workspace_lease | workspace_id, owner/run, heartbeat, expiry, release status |
| review_session | mr_id, pinned_revision_id, status, editor state |
| file_progress | session_id, revision_id, path identity, content fingerprint, viewed_at |
| draft_comment (M1a) | id, session_id, revision_id, old/new path & line/range, anchor side, body, state, finding_id optional |
| submission_attempt (M1b) | draft_id, client correlation, status, remote reference, outcome evidence, time; preserve unknown |
| remote_discussion | MR and remote ID, notes/resolution snapshot, last_synced; GitLab authoritative |
| agent_run | revision_id, profile/version, provider/version, status, input provenance, timestamps, metrics, log ref |
| finding | run_id, revision_id, stable identity, severity/category, status, evidence/rationale/suggested fix |
| finding_link | finding_id, related finding/draft/discussion IDs and relation type |
| feedback | finding_id, action, reason, timestamp |
| review_rule/profile | owner scope, version, content, enabled, approved; runs retain effective version |
| audit_event | actor, operation, target identity, outcome, timestamp; redacted |
| preferences | layout/theme/shortcuts/settings, last active session, non-secret configuration |

Foreign keys, unique constraints (instance/project/MR, remote IDs, version IDs), transactional state changes, migrations, crash recovery, explicit retention. SQLite WAL/busy timeout and locking are candidates to validate. No secret values in DB. Foreign keys and migrations exercised in tests.

## State machines
M1a uses only draft and stale; the remaining draft states arrive with M1b.
Draft: draft -> submitting -> submitted / failed / unknown / stale. Failure can retry only after certainty; unknown requires reconciliation; stale requires confirmed re-anchor. Remote edit/delete separate explicit actions.
Agent run: queued -> running -> succeeded / failed / canceled / interrupted. Recover interrupted jobs explicitly; no auto-resume with stale context.
Finding: pending -> accepted / dismissed; resolved/stale only with evidence/revision status. Draft links remain separate.
Workspace: creating -> ready -> leased -> idle -> cleaning -> removed; error with cleanup retry. Lease acquisition and deletion exclusion transactional. Multiple reviewers/tabs can pin distinct immutable revisions.

## API outline (names provisional)
GET /instances, /repositories, /repositories/{id}/mrs; POST /mrs/open; GET /mrs/{id}/revisions, /revisions/{id}/files, /diff, /tree, /file, /search, /history, /discussions, /pipeline.
POST /review-sessions, /review-sessions/{id}/switch-revision; PATCH /progress; CRUD /drafts (local only). M1b only, absent in M1a: POST /drafts/submit (preview then explicit confirmation); POST discussion actions and approval/revoke.
POST /agent-runs, GET /agent-runs/{id}, GET /agent-runs/{id}/events (SSE), POST cancel; findings/feedback endpoints; WS LSP proxy with bounded validated message types.
Settings/cache/backup/audit endpoints; no arbitrary command or path API. Mutations protected, typed and audited. API contracts specify revision IDs, errors, limits, cursor pagination, operation IDs. Exact schema after M0.

## Storage and deployment
Default app root ~/.roz-lens/ (renamed from ~/.review-workbench/ at start, AD-27) with data/review.db, repositories/, workspaces/, logs/agents/, rules/, config.yaml. Root permissions restricted; separate source read-only agent view and writable bounded temp/index dirs. Tokens and keys are saved in secrets.json in the app root (file 0600, folder 0700, atomic writes) or held in memory for one run (owner decision 2026-12-29, AD-27, replacing the keyring-only rule); the OS keyring is only read once, to copy entries saved by earlier versions. Backup via consistent DB snapshot; credentials excluded.
Native Python 3.12 + built frontend served by FastAPI, candidate command uv run review-workbench serve at 127.0.0.1:8765. No CDN assets or mandatory Docker. Optional Docker for development/test only. Validate installation with company's actual mirrors.
