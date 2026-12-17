# M1a report: Read-only Review Workbench
Date: 2026-12-17. Status: **fixture-verified, not accepted.** Final acceptance needs Stage 2 of `M1A_PLAN.md` on the company Ubuntu machine and GitLab. M1b has not been started.

Everything in the M1a scope works against synthetic data. `README.md` has the set-up and launch commands; `./workbench --demo` needs no server.

## Stage 1 results
| # | Check | Result |
|---|---|---|
| 1 | Test suites | Mac: M1a 114 passed; M0.1 `core` 31 + 55 and `ui` 47 passed. Ubuntu 24.04 container (x86-64, emulated): M1a 99 passed, 15 browser tests skipped because it has no browser |
| 2 | End-to-end review, then restart | Passed |
| 3 | Only reads reach GitLab | Passed for the API: the fixture server saw only GET. For Git, checked by source and by an unchanged upstream, not by recording the commands |
| 4 | No GitLab write code or routes | Passed (source and route check) |
| 5 | Diff regression set | Passed |
| 6 | Unverifiable positions offer no inline draft and say why | Passed |
| 7 | Security cases | Passed |
| 8 | Performance | Within every M0 proposed limit, see below |

The 18 M0 evidence hashes are unchanged. `npm audit` reports no known vulnerabilities.

**Package mirror:** a clean install and build succeeded through a stand-in mirror on localhost, with direct internet access blocked.

| Operation (Mac, synthetic) | Measured | Proposed limit |
|---|---|---|
| Open a diff: 1k / 10k / 50k lines | 68 / 100 / 234 ms | 200 ms / 500 ms / 2 s |
| Scroll frame p95, 50k lines | 11 ms | 33 ms |
| Browser memory, 50k lines | 68 MB | 300 MB |
| List 501 changed files, 50k-file repository | 159 ms | 300 ms (for 100 files) |
| Search 50k files | 446 ms, first run 2.4 s | 500 ms (for 1M lines) |

The browser figures were measured before the review fixes below.

## Independent review
A separate reviewer reported 15 findings and no GitLab write path or blocking security issue. The important ones could lose or hide draft text, for example when the server restarted while you were typing. They are fixed, most with a regression test. One part remains: files whose names are not UTF-8 are listed but cannot be opened.

## Choices to know about
- Drafts save while you type. Extending a stored draft to more lines replaces it, because a stored position never changes.
- SQLite is used directly with numbered migrations, without SQLAlchemy and Alembic, to keep dependencies few.
- Replies are links to GitLab. There is no submit control.

## Only the company environment can confirm
- Your GitLab version confirms token scopes. If it cannot, the token is refused and the app cannot be used.
- Positions and diffs match GitLab's own. GitLab's rename threshold is assumed to be 30%; if it differs, affected files only lose inline drafts.
- Old merged or closed merge requests open. GitLab may have removed their Git reference; the app then asks for the commit directly.
- Remembering the token needs a secure credential store. Without one, you enter it at each start.
- SSH access, company certificate and package sources.

## Next
1. Review the interface and report what to change.
2. Run Stage 2 (items 9–12 in `M1A_PLAN.md`).
3. Decide on acceptance. M1b needs separate approval and a disposable GitLab project.
