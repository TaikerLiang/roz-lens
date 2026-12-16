# M1a — Read-only Review Workbench
Status: **plan approved, not started.** Starts when approved npm and PyPI sources are confirmed (AD-8). Commits stay local; work stops at M1a for owner acceptance.

**Outcome:** open a merge request, read all of it, search the repository, see existing discussions, track viewed files and keep private draft comments, without changing anything in GitLab.

## Before starting
Besides `preflight.py --check-packages`, these are planned but were not pinned in M0.1. Please confirm each exists in the approved registry; versions are pinned in task 1.
```sh
for p in react react-dom @vitejs/plugin-react typescript @tanstack/react-query vitest marked dompurify; do echo "$p $(npm view "$p" version)"; done
for p in keyring; do python3.12 -m pip index versions "$p" | head -1; done
```

## Build order
**First: a launchable slice.** Minimal parts of tasks 1, 2 and 4–8: one command starts the app, opens a fixture MR and shows its file tree and diff. You can try it from then on. Each later feature is added with its tests and keeps the app launchable.

## Tasks
| # | Task | Covers | Done when | Needs |
|---|---|---|---|---|
| M1a-1 | Project skeleton: lockfiles, FastAPI app, migrations, frontend build, test commands | FR-18 | Clean install from approved sources; build has no external assets | Package sources |
| M1a-2 | Local security: session, Host/Origin/CSRF checks, content policy, redacted logs | §4 NFR | M0 API attack cases pass against the real app | 1 |
| M1a-3 | Setup: GitLab address, token entry, repository list | FR-01, BR-13, AD-11 | Token refused if it has a write scope or its scopes cannot be verified (AD-12); secure store or memory only; no token in disk, logs, browser or arguments | 2 |
| M1a-4 | GitLab read client and fixture server | FR-01, FR-03, AD-4 | Named GETs only; pagination; 401, 403, 404, 429, timeout and redirect shown distinctly | 2 |
| M1a-5 | Git store over SSH: bare repositories, pinned revisions, canonical map | FR-02, FR-05, BR-02, BR-03, AD-1, AD-3 | Fork MR and force-push fixtures; hostile repository cases; developer clone unchanged | 2 |
| M1a-6 | MR opener, repository browser, overview | FR-01, FR-03 | Open by URL or list; metadata, commits and pipeline labelled with their revision | 3, 4 |
| M1a-7 | Diff and file views | FR-04, FR-05, AD-2 | Split, unified and full file; whitespace toggle; single-commit diff; binary, large and truncated states shown | 5, 6 |
| M1a-8 | Changed-files tree, full tree, tabs, layout, basic shortcuts, theme | FR-04, FR-06, FR-18 | Tabs keep position; panels resize; works by keyboard | 7 |
| M1a-9 | Quick open and repository search | FR-06 | Results open the right line at the pinned revision; regex, case and path filters; bad patterns and limits handled; works without ripgrep | 5, 8 |
| M1a-10 | Existing discussions, inline and in a panel | FR-07 display | Threads, replies, resolved and outdated states; hostile Markdown inert; no remote images loaded | 4, 7 |
| M1a-11 | Local drafts: inline, range and general | FR-08, BR-05, BR-07 | Create, edit, delete; survive restart and crash; never silently moved; no submit control | 5, 7 |
| M1a-12 | Viewed/unviewed files and progress | FR-09 | Survives restart; tied to one revision | 8 |
| M1a-13 | Full test pass and report | All | Acceptance below | All |

## Behaviour to note
- **New revisions:** opening or refreshing an MR shows that a newer revision exists; you choose whether to open it. It starts unviewed, and old drafts stay with their original revision. Automatic polling, comparison and transferring viewed state are M2.
- **Inline drafts** are limited to lines inside GitLab's own diff sections, in files whose positions are verified. Elsewhere, only a general draft is offered, with the reason.
- **Whitespace-ignored and single-commit views** are for reading. Drafts always use positions from the full MR diff.
- **AI and LSP:** no panel, dependency or background process ships in M1a.

## Acceptance
### Stage 1: fixtures
1. M0.1 `core` and `ui` suites and the M1a suite pass.
2. An end-to-end browser test covers: open MR, browse, switch views, search, read discussions, create drafts, mark viewed, restart, and find everything restored.
3. The fixture GitLab receives only allowlisted GET requests during that test, and Git runs only `ls-remote` and `fetch` against the remote.
4. A source check confirms there is no GitLab write code and no submit, reply, resolve or approve route.
5. The diff regression set passes: repetitive, multi-line, renamed, added, deleted, Windows line endings and Unicode.
6. Every unverifiable-position case offers no inline draft and gives a reason.
7. Security cases pass: forged requests, hostile repository, hostile Markdown, token leakage.
8. Measured performance is reported against the M0 proposed limits.

### Stage 2: company environment (required for final acceptance)
9. Package sources approved; clean install succeeds on company Ubuntu.
10. Stage 1 suites pass on company Ubuntu.
11. `gitlab_probe.py --ssh` has no `FAIL`, `ERROR` or `MISMATCH`, and position checks are `PASS` rather than `UNKNOWN`.
12. You open a permitted real MR with a `read_api` token and confirm its files, lines and discussions match GitLab's own page.

Passing Stage 1 alone is reported as "fixture-verified, not accepted". A position mismatch in Stage 2 keeps inline drafts disabled until it is resolved.

## Not in M1a
Any GitLab write (M1b); history, blame, polling, revision comparison, backup and cleanup (M2); AI (M2, M4); LSP (M3); word-level highlighting and collapsing unchanged code (backlog).
