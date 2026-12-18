# M1b report: comment writes
Date: 2026-12-18. Status: **fixture-verified, not accepted.** Nothing here has been sent to a real GitLab by the tests. The first real writes are yours to make on `TaikerLiang/tk-mentor` !1 (Stage 2 of `M1B_PLAN.md`).

## What you can do now
With a token that has the `api` scope:

| Action | Where |
|---|---|
| Reply to a discussion | Reply, under any discussion |
| Send a draft as a comment: one line, a range, or general | Send to GitLab, in the draft editor, on a draft, or in My drafts |
| Resolve or reopen a discussion | Under the discussion |
| Edit or delete your own comment | Next to your name. Delete asks first, because it cannot be undone |

With a `read_api` token none of these controls appear and the server refuses the requests.

## Rules the code enforces
- **Only on your click.** Each write is one request. Nothing is sent on load, refresh or restart, and nothing is retried.
- **Unconfirmed is not resent.** If GitLab does not answer clearly, a draft is kept and marked, and you decide after checking the discussions. The same applies if the app stops while sending.
- **Stale drafts stay local.** An inline draft is sent only while the merge request still has the version it was written on.
- **Fixed list.** The write client has five operations, all on comments and discussions. A test fails if another one, or another write route, is added.
- **Local log.** Action, target, result and time are recorded, never the text.

## Results
| Check | Result |
|---|---|
| Whole suite, Mac | 128 passed |
| Whole suite, Ubuntu 24.04 container | 110 passed, 18 browser tests skipped because it has no browser |
| No write without a user action (M1b acceptance 1, 2, 6) | Passed: every other route was called and the fake GitLab saw only GET |
| Success, rejection, unconfirmed, stopped while sending (3, 4) | Passed |
| New version between writing and sending (5) | Passed: refused, draft kept |

## Not verified, and what could go wrong
- **Line positions on real GitLab.** The fake server checks positions the way GitLab is understood to. Real GitLab may reject a position (the draft is kept and you see the reason) or store it on another line (you get a warning). Please test added, removed, unchanged and multi-line comments, and a renamed file, on the test MR.
- **Who "you" are.** Your own comments are recognised by the user id GitLab reports for the token. If your GitLab does not report it, Edit and Delete do not appear.
- **Scope of use.** You approved real writes only for `tk-mentor` !1. The code does not restrict the project.

## Different from the plan
- One token for reading and writing, instead of a separate write token that is off by default (AD-13).
- No confirmation step before sending, except for delete (owner decision).
- Comments are posted directly, not through GitLab draft notes.
- Not built: approve and revoke, suggestions as a feature.
