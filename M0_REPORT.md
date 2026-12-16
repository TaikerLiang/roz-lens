# M0 Technical Validation Report
Date: 2026-12-16 · Scope: T0.1–T0.8 only · Status: **awaiting owner acceptance. M1 has not started.**

## 1. Recommendation: CONDITIONAL GO
The architecture is feasible. All 56 synthetic tests pass on the development Mac, with no dependency downloads, model calls or GitLab access. Two things are **not** proven, and both need the owner:

1. **No real GitLab was contacted.** No instance URL, PAT or approval was supplied. Every GitLab statement here is documentation, not observation.
2. **The target is Ubuntu; this host is macOS arm64.** Isolation was proven with a macOS-only mechanism. AI and LSP must stay disabled on Ubuntu until the equivalent sandbox passes there.

Neither blocks starting M1 against fixtures. Both block the M1 *real-use* gate (GitLab) and enabling AI/LSP (sandbox).

Findings that change the design:

| # | Finding | Consequence |
|---|---|---|
| F1 | Monaco's own diff marked different changed lines than git on **20/20** repetitive Java-like files (0/20 on mostly unique lines). | Never derive comment anchors from Monaco. Git's diff can drive Monaco instead: exact on 20/20 files (§4). |
| F2 | JDT LS 1.64 needs **Java 25** to run. JDK 21 makes it hang at `initialize`. | Ship/approve a Java 25 runtime in addition to the project JDK. |
| F3 | With Maven/Gradle import disabled, a `pom.xml` or `build.gradle` drops JDT LS to syntax-only. | Give it a source view without build files. Spring and other library types stay unresolved until an approved jar source exists. |
| F4 | JDT LS tried to reach `services.gradle.org` at startup **even with Gradle disabled**. The sandbox blocked it. | Settings are not an egress control; OS enforcement is mandatory. |
| F5 | Writing comments appears to need the PAT scope `api` (full read/write). | Least privilege must be enforced in our adapter by an endpoint allowlist. |

## 2. Environment (T0.1)
| Item | Expected | Observed | Result |
|---|---|---|---|
| OS | Ubuntu | macOS 26.6.2 arm64, 10 cores, 24 GB | **UNKNOWN** for target |
| Python / uv | 3.12 | 3.12.11 / 0.8.22 | PASS |
| Node / npm / pnpm | present | 22.20.0 / 11.6.1 / 10.28.1 | PASS |
| Git / ripgrep | present | 2.50.1 / 15.2.0 | PASS |
| JDK | for JDT LS | 21.0.9 installed; 25.0.5 only inside the VS Code Java extension | PASS with F2 |
| Browser | Chromium | Chrome for Testing 149 (cached) | PASS |
| Docker | optional | 29.10.1 | PASS |
| Agent CLIs | one approved | Claude Code 2.1.348, Codex 0.46.0, opencode installed | Installed; **approval UNKNOWN** |
| bubblewrap | Linux sandbox | not on this host | **UNKNOWN** on target |
| Package source | company mirror | public npm default; no mirror configured | **UNKNOWN** |
| Keyring | approved store | `keyring` package not cached; not tested | **UNKNOWN** |
| Corporate CA / proxy | per policy | no related variables set on this host | **UNKNOWN** on target |

**Component provenance.** Python packages came from the local uv cache. Monaco and Vite were linked read-only from another local project. JDT LS came from the installed VS Code Java extension, and Pyright from the uv cache. Pylance was present but not used, because its licence ties it to VS Code. These sources suit a spike, not a product install.

## 3. GitLab capability (T0.2)
**Real observations: none. Mock results: none that say anything about GitLab.** The `glab` CLI is installed; its configuration and credentials were not used. "Documented" means current public docs, which may describe a newer version than yours; items marked † came from a summarised rather than verbatim page.

| Capability | Documented hypothesis | Real status |
|---|---|---|
| MR versions (base/start/head SHA) | `/versions`, all tiers | UNKNOWN |
| MR diffs | `/diffs`, paginated†; `/changes` deprecated in 15.7† | UNKNOWN |
| Truncation flags | `collapsed`, `too_large` since 18.4 | UNKNOWN; older versions need another signal |
| Diff limits | Defaults 200 KB/patch, 1,000 files, 50,000 lines; admin-configurable | UNKNOWN |
| Line position | Added: `new_line`. Removed: `old_line`. Unchanged: both† | UNKNOWN (shape tested locally) |
| Multi-line range | `line_range` start/end with `line_code` = SHA1(filename)_old_new† | UNKNOWN; needs a write test |
| Discussions: reply, resolve, edit, delete | All tiers; resolve needs Developer+ or the change's author | UNKNOWN |
| Draft notes with position | All tiers; visible only to the author until published | UNKNOWN |
| Suggestions | All tiers; up to 100 lines above and below | UNKNOWN |
| Approve / unapprove | All tiers including Free; optional `sha`, 409 on mismatch | UNKNOWN; stays feature-gated (BR-11) |
| MR pipelines | `/pipelines`† | UNKNOWN |
| Fork refs | `refs/merge-requests/:iid/head` **not found** in the pages read | UNKNOWN; fetch mechanics tested locally |
| PAT scope | `read_api` for reads; `api` inferred for comments | UNKNOWN |
| Nested namespaces, SSH, pagination | — | UNKNOWN |

## 4. Findings by area
### Git and diff (T0.3) — PASS on fixtures
- Line maps match both file versions exactly for edits, inserts, deletes and renames. Add, delete, binary and missing-final-newline cases are detected.
- **Whitespace toggle:** the same visible line is "added" in the canonical diff but "unchanged" with `-w`. Anchors must always come from the canonical diff.
- **Force-push:** the old revision survives `gc` only if we hold our own ref to it; without one it is lost. Pin every observed revision.
- **Rebase:** viewed state can transfer safely when both the old and new blob IDs match. A plain old-head to new-head diff also includes target-branch changes, so it must be labelled or filtered.
- **Hostile repository:** hooks, symlink escapes, `ext::` URLs, filter attributes and path traversal had no effect. A control run without our flags did run the hook and create the symlink.
- The developer repository was byte- and mtime-identical afterwards.
- Not tested: real SSH, real forks, GitLab's diff matching local git's, very large binaries, submodule fetch.

### UI (T0.4) — PASS
- Side-by-side, unified, full file, gutter clicks and tab state restore work. The build is static (4.0 MB; main JS 950 KB gzipped) and made no external requests under a strict CSP. `style-src` needs `'unsafe-inline'`; no `unsafe-eval`.
- **Git-driven diff:** requires overriding an internal Monaco service, and only works if passed to the *first* editor created. Pin the Monaco version and keep the 20-file regression test.
- **Unified view:** clicking a removed line returns no old line number. We must compute it from the canonical map, or allow comments on removed lines only in side-by-side view.
- React, TanStack Query, Vitest and Markdown sanitising were **not** tested.

### LSP (T0.5) — PASS on macOS, UNKNOWN on Ubuntu
| | Pyright 1.1.414 | JDT LS 1.64 |
|---|---|---|
| Definition, references, hover, outline, symbols, incoming calls | All worked | All worked within project sources |
| Initialise | 0.2 s | 9.3 s |
| Memory after queries | 130 MB | 845 MB (1 GB heap cap) |
| Library types | Standard library only | JDK only; **Spring unresolved** |

No build script ran, nothing was written to the snapshot, and no processes were left behind. The fixtures were 3 files per language, so indexing time on a real repository is **not measured**. On macOS, JDT LS also needs read/execute access to `/usr/libexec/java_home`.

### AI agent (T0.6) — PASS with mock; real provider BLOCKED
- Streaming, cancel, timeout, output cap and schema validation work. Malformed output, nonexistent lines and paths outside the snapshot are rejected.
- All three installed CLIs advertise non-interactive use; Claude Code and Codex also advertise schema-constrained output (`--help` only, never run against a model).
- **Open design problem:** a real CLI needs its model endpoint, while the sandbox denies all network. That needs an allowlisting proxy, which is not built or tested.

### Persistence (T0.7) — PASS
- WAL, foreign keys, rollback of a failed migration, `SIGKILL` recovery and online backup all work. Lease versus cleanup had exactly one winner in 12/12 cross-process races.
- Interrupted submissions become `unknown` and are never retried automatically. Reconciliation against a fake remote created no duplicates.

### Security (T0.8)
| Control | Result |
|---|---|
| Host, Origin, Fetch-Metadata, session, CSRF, WebSocket checks; loopback-only binding | PASS |
| Single-use startup code, HttpOnly + SameSite=Strict cookie | PASS |
| Sandbox: file reads/writes, network, Unix sockets, shell, environment, process-tree kill | PASS on macOS |
| Sandbox memory limit | **FAIL on macOS** (no enforceable mechanism); needs cgroups on Ubuntu |
| Docker fallback: read-only, no network, no capabilities | One manual probe passed; memory limit not exercised |
| Sandbox on Ubuntu | **UNKNOWN** |
| Keyring, TLS/corporate CA, SSH host keys, log redaction, Markdown sanitising | **Not tested** |

macOS `sandbox-exec` is deprecated by Apple, so treat it as development-only. Some Ubuntu releases also restrict the unprivileged namespaces bubblewrap relies on; check this first.

## 5. Performance and proposed gates
Measured on this Mac with synthetic data. Re-baseline on the target before these become release gates.

| Operation | Measured | Proposed gate |
|---|---|---|
| Diff of 100 changed files (5,000-file repo) | 19 ms | 300 ms |
| Read one file at a SHA | 25 ms | 100 ms |
| Create a 5,000-file snapshot | 0.6 s | 3 s |
| Search 1M lines: `git grep` / ripgrep | 40 / 72 ms | 500 ms |
| Diff view ready: 1k / 10k / 50k lines | 34 / 77 / 494 ms | 200 ms / 500 ms / 2 s |
| Scroll frame p95, 50k lines | 12 ms | 33 ms |
| Browser heap with the 50k-line file loaded | 88 MB | 300 MB |
| SQLite commit | 0.1 ms | 20 ms (macOS does not force a full disk flush) |

## 6. Architecture recommendations
1. **One canonical line map, computed by the server from git**, used for display, anchors and evidence. If it disagrees with GitLab's diff for a file, disable inline comments on that file (BR-05).
2. **Read files, history and search from the bare repository by SHA.** Create worktrees only for LSP and agents. This removes most symlink, path and cache risk from M1. *Tradeoff:* departs from "worktree for everything" in the current design; Q4 isolation is unchanged.
3. **Pin every observed revision** with an app-owned ref until retention expires.
4. **Publish through GitLab draft notes if the instance supports them:** create privately, confirm by listing, then publish. An uncertain create is then invisible to others and checkable. Otherwise, post discussions one at a time and reconcile. The user still confirms every publish (BR-04, BR-06).
5. **GitLab adapter with an explicit endpoint allowlist**, so merge and metadata endpoints cannot be called even with an `api` token.
6. **Sandbox self-test at startup.** AI and LSP stay disabled unless it passes on that machine.
7. **JDT LS:** separate Java 25 runtime, build-free source view, lazy start, at most one or two instances.

**Candidate versions (tested here):** FastAPI 0.165.0, Uvicorn 0.55.0, Pydantic 2.14.4, SQLAlchemy 2.1.10, Alembic 1.20.1, pytest 9.2.0, Playwright 1.64.1, Monaco 0.55.1, Vite 7.3.0. **Untested:** React 19, TanStack Query, Vitest, keyring, a Markdown sanitiser.

## 7. Proposed M1 plan — not started
| Task | Covers | Acceptance | Depends on |
|---|---|---|---|
| M1.0 Ubuntu re-run and read-only GitLab probe | T0.1, T0.2, BR-11 | Spike suite result on Ubuntu; capability table filled from observation | Q1, Q2 |
| M1.1 Skeleton: app, migrations, session security, CI tests | FR-18 base, §4 NFR | M0 API and persistence tests pass against real modules | Q3 |
| M1.2 Secrets and setup | FR-01 | PAT absent from browser, logs, DB and process arguments; ephemeral entry if no keyring | M1.1, Q3 |
| M1.3 GitLab read adapter with fixture server | FR-01, FR-03, BR-01 | Nested URLs, pagination, 401/403/404/429/timeouts, redirect and host rejection | M1.1 |
| M1.4 Git store, revisions, canonical map | FR-02, FR-05, BR-02, BR-03 | M0 git tests, SSH host-key failure, fork ref, binary/large/truncated labels | M1.1 |
| M1.5 Workbench UI | FR-04, FR-05, FR-18 base | E2E: open, switch views, tabs, restore, keyboard; git-driven Monaco regression | M1.3, M1.4 |
| M1.6 Tree, quick open, search | FR-06 (M1 part) | Hits open the right line at the pinned SHA; bad regex and limits handled | M1.4, M1.5 |
| M1.7 Discussions and local drafts | FR-07, FR-08, BR-05, BR-07 | Safe Markdown; single and multi-line anchors; drafts survive restart; stale never remapped | M1.3–M1.5 |
| M1.8 Submit, reconcile, gated approval | FR-07, FR-08, BR-04, BR-06, BR-11 | Mixed, timeout and unknown outcomes never duplicate; stale SHA blocks approval; real writes only in the approved test project | M1.7, Q2 |
| M1.9 Gate review and report | All M1 | Full E2E, security suite, no credential leaks | All |

M1.1 and M1.3–M1.7 can proceed on fixtures without GitLab access, given an approved dependency source (Q3).

**M2 outline:**

| Task | Covers | Acceptance | Depends on |
|---|---|---|---|
| M2.1 Revision polling, comparison, viewed transfer | FR-09, BR-07 | Manual switch only; transfer only on matching blobs | M1.4, M1.7 |
| M2.2 History and blame | FR-06 | Commit and author at pinned SHA | M1.4 |
| M2.3 Cache leases and cleanup | FR-10, BR-10 | Never deletes leased snapshots or drafts | M1.4 |
| M2.4 Ubuntu sandbox, egress proxy, mock provider | FR-11 | Escape, egress and memory tests pass on Ubuntu | Q1 |
| M2.5 AI summary, findings to drafts | FR-12, FR-16 basic, BR-08 | Mock E2E; real provider only if approved | M2.4, Q4 |
| M2.6 Session restore, settings, backup, audit | FR-18, FR-19 | Restore verified; no credentials in backups | M1.9 |

**Effort:** about 1–2 hours of agent working time for M1, excluding your reviews and waiting for access or approvals. This is a rough estimate; M0 took under half an hour.

**If blockers persist:** without GitLab access, M1 ends as fixture-verified only. Without an approved dependency source, M1.1 cannot start. Without a working Ubuntu sandbox, M2 AI and M3 LSP stay disabled while manual review is unaffected. Without approved jars, Java navigation covers project and JDK code only.

## 8. Owner questions, most important first
1. **Ubuntu:** can the spike suite run on the target machine? Which release is it? *Recommended before M1.5.*
2. **GitLab:** may I run read-only probes, with a `read_api` token you enter locally? Is there a disposable test project for writes? *Recommended: yes to probes now; writes only at M1.8.*
3. **Dependencies and secrets:** which npm/PyPI source and which secret store are approved? *Needed before M1.1.*
4. **AI:** which CLI and model endpoint does company policy approve, if any? *Needed by M2.*
5. **Java libraries:** is there an approved, pre-downloaded jar source? *Needed by M3.*

## 9. Test evidence
Result: **56 passed in 41 s**, 0 failed, 0 skipped.

| File | Tests | Task |
|---|---|---|
| `test_git.py` | 11 | T0.3 |
| `test_ui.py` | 8 | T0.4 |
| `test_lsp.py` | 2 | T0.5 |
| `test_sandbox.py` | 14 | T0.6, T0.8 |
| `test_store.py` | 8 | T0.7 |
| `test_api.py` | 13 | T0.8 |

```sh
cd spikes/m0
(cd ui && node node_modules/vite/bin/vite.js build)
.work/venv/bin/pytest -v -s -p no:cacheprovider .
```
The environment (`.work/`, `ui/node_modules`) is git-ignored and specific to this machine. Tool paths can be overridden with the `M0_*` variables. On Ubuntu, `sandbox.py` needs a bubblewrap version first, and the JDT LS config directory and ripgrep path are macOS-specific. One test deliberately passes by *demonstrating* the macOS memory-limit gap.

**Corrections made during M0:** early UI timings were discarded because they were read before the diff finished; F1 was re-measured after ruling out stale results.

**Side effects:** files added only under `spikes/m0/` and this report, plus temporary test files in system temp directories. Local Docker images were run without network. Public GitLab documentation pages were fetched, with no project information sent. Nothing was committed.

## 10. Decision requested
Please accept, reject or amend this report, ideally with answers to questions 1–3. **M1 has not started and will not start without your explicit approval.**
