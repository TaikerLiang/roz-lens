# M2 report: daily-use features (without AI)
Date: 2026-12-19. Status: **fixture-verified, not accepted.** The AI part of M2 is **blocked**: no AI code exists, pending your decision on the provider (CLI or API) and a verified sandbox. Everything else can be used without it.

## What is new
| Feature | Where |
|---|---|
| A new version is noticed within a minute, without moving what you are reading | Banner with "Fetch the new version" |
| New comments from others appear within a minute | Discussions |
| Files that did not change keep their viewed mark in a new version | Automatic |
| See only what changed since an earlier version | Changes → "Since version N" |
| File history, and any earlier commit's diff of that file | Whole-file view → History |
| Blame | Whole-file view → Blame |
| Run any command by name (added 2026-12-19) | Ctrl/Cmd + Shift + P, or F1 |
| Next file not yet viewed, next open discussion (added 2026-12-19) | `u` and `d`; with Shift for the previous one |
| Comment templates you can edit (added 2026-12-19) | "Template…" in the draft and reply editors |
| Backup and cleanup | `./workbench --backup FILE`, `./workbench --cleanup` (see README) |

## Results
| Check | Result |
|---|---|
| Whole suite, Mac | 136 passed |
| Whole suite, Ubuntu 24.04 container | 116 passed, 20 browser tests skipped because it has no browser |
| Stale version | An inline draft is not sent once the merge request has moved; noticing a new version changes nothing stored |
| Crash recovery | A comment being sent when the app stops is marked unconfirmed and never resent |
| Cleanup safety | Refused while the app runs; never touches drafts, progress or settings; keeps repositories that have drafts |

## Limits
- **Viewed marks** carry over only when both sides of a file's diff are byte-for-byte the same. After a rebase that changes the base of a file, it becomes unviewed again.
- **Since an earlier version** is a plain comparison of the two versions. After a rebase it also shows changes from the target branch, and says so.
- **History** follows the file's current name only, not earlier names, and lists at most 200 commits.
- **Blame** shows commit and author beside the line numbers. Commit titles are in History.
- **Checking for news** asks GitLab twice a minute per open merge request while the page is visible.
- **Restore** is a manual file copy (README). There is no restore command.

## Not done
- AI summary and findings (blocked, see above).
- Multiple merge requests in one window (each merge request has its own address, so browser tabs work), and a settings page beyond theme, layout and font size.
- Company environment validation (Stage 2 of M1a and M1b) is still pending and still required for acceptance.
