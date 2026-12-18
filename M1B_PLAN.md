# M1b — GitLab Write Integration
Status: **comment writes built and fixture-verified** (AD-13, AD-14, see `M1B_REPORT.md`): reply, send a draft, resolve, reopen, edit and delete own comment. Not built: approve, GitLab draft notes, suggestions as a feature. Stage 2 on a real project is pending. Needs M1a accepted and your separate authorization. Real writes also need an approved disposable GitLab project.

**Outcome:** publish reviewed drafts and take part in discussions from the workbench, with every remote change confirmed by you.

## Allowed operations
| Allowed | Never included |
|---|---|
| Create a discussion or general comment; reply | Merge, rebase, close or edit an MR |
| Edit or delete your own comment | Apply suggestions |
| Resolve or reopen a thread | Reset approvals; bulk publish |
| Create, edit, delete or publish one GitLab draft note | Any repository, project, user or admin change |
| Approve with the head SHA; revoke approval, where supported | |

Changing this list needs your approval.

## Tasks
| # | Task | Covers | Done when | Needs |
|---|---|---|---|---|
| M1b-1 | Write client, separate token, off by default | BR-13, AD-4 | Nothing outside the list can be sent; reads keep using the read token; turning writes off discards the write token | Authorization |
| M1b-2 | Confirmation and pre-write checks | BR-04, BR-05 | Exact target, text and revision shown; stale revision or unverified position blocks the write | 1 |
| M1b-3 | Publish drafts and reconcile | FR-08, BR-06 | Each draft has its own result; timeout becomes `unknown`; nothing is retried blindly | 2 |
| M1b-4 | Reply, edit, delete, resolve, reopen | FR-07 | Forbidden and unsupported actions are disabled with a reason | 2 |
| M1b-5 | Suggestions as comments | FR-07 | Correct single- and multi-line syntax; never applied by the tool | 3 |
| M1b-6 | Approve and revoke | FR-07, BR-11 | Hidden unless detected; head SHA always sent; changed MR refused | 2 |
| M1b-7 | Local audit log of writes | FR-19 (part) | Action, target, result and time recorded; no comment text or credentials | 3, 4, 6 |
| M1b-8 | Real-project validation and report | All | Stage 2 below | Disposable project |

**Publishing method:** GitLab draft notes if the instance supports them, because an uncertain request can be checked before others see it. Otherwise post discussions one at a time. The GitLab probe informs the choice and M1b-8 confirms it.

## Acceptance
### Stage 1: fake server
1. All M1a acceptance checks still pass, and with writes off the app sends no write requests.
2. Every write follows an explicit user action; tests confirm none occur on load, refresh, restart or retry.
3. Success, rejection, timeout-but-saved and timeout-and-lost give correct results with no duplicates.
4. A crash during publishing recovers to `unknown`, never to automatic resend.
5. A new revision between preview and confirmation blocks publishing and approval.
6. Operations outside the list are impossible to request from the browser or API.

### Stage 2: approved disposable project
7. Added, removed, unchanged and multi-line comments appear on exactly the intended lines in GitLab, including a renamed file.
8. Unchanged lines outside GitLab's diff sections are tested. They stay disabled unless this passes.
9. Reply, edit, delete, resolve, reopen and suggestions behave as shown in the tool.
10. Approve, revoke and approval with an old SHA are tested, or recorded as unavailable.
11. The project's final state contains only the expected changes.

No write goes to any other project until you accept Stage 2 and approve wider use.

## Needed from you, when M1b begins
1. Written authorization for M1b.
2. A disposable project with a test MR, and confirmation that company policy permits it.
3. A token able to write comments, entered locally. GitLab's documentation suggests this needs the broad `api` scope; limiting it to the disposable project, if your GitLab offers that, is safer.
