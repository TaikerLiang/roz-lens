# Changelog

Notable changes to Roz Lens (called Review Workbench in 0.1.0), newest first. Numbers such as #11 are pull requests or issues; AD-n are entries in [DECISIONS.md](DECISIONS.md).

## 0.4.0 (2026-12-31)

Changes up to and including #39.

### Added
- Reviews of different merge requests run at the same time (issue #38, AD-30). Each model has a new setting, **Reviews at once** (1 to 8, 2 unless you change it, in Settings → AI models): that many reviews using the model run at once and the others wait in the order they were asked for. Reviews that use different models do not wait for each other. The parts of one review are still sent one after another. Too many at once may slow the model service down or make it refuse requests. The evaluation command is unchanged: it still sends one request at a time.
- The AI tab lists every part of a review: its files, whether it is waiting, running, done, failed, skipped or cancelled, and how long it took; a failed part shows its error. The list is open while the review runs and folded afterwards (issue #38).
- The top bar of every page shows how many reviews are running and waiting, and opens a list of them over all merge requests: which merge request and version, the model, the part it is at or its place in line, when it was asked for, a link to its AI tab and **Cancel** (issue #38).
- The chat can read the repository by itself while it answers: read a file, search the code, list a folder, and find definitions or references when code navigation is on. Every step is shown as a line between the question and the answer as it happens, kept with the answer and clickable to open the file; there is no approval per read, and Stop works at any moment. Reads come only from the commit being reviewed; nothing is run, written or fetched. At most 10 steps and 200,000 characters per answer. A model service that refuses tool calling gets the question again without tools, with a note in the answer. Tool calling must be turned on in the service, for example `--enable-auto-tool-choice --tool-call-parser hermes` in vLLM for Qwen3. Reviews are unchanged (issue #36, AD-29).

### Changed
- Up to 20 reviews can be running or waiting, instead of 4 (issue #38, AD-30).

## 0.3.0 (2026-12-30)

Changes up to and including #35.

### Added
- A **Chat** tab in the review panel to ask the model about the code during a review. Select lines and press **a** or **Ask AI**, use **Ask about this** on a finding or a discussion, or just type; attach the open file's changes, the whole file or the diff of this version with **+**. Every attachment is shown, and can be removed, before it is sent; only what is shown and the conversation so far are sent. Answers stream with progress and **Stop**, have code blocks with **Copy**, and can become a local draft. Conversations are kept per merge request on this computer (never sent to GitLab) and can be switched and deleted. This widens what may be sent to a model for the chat only; reviews stay diff-only (issue #32, AD-28).
- In the side-by-side diff, drag the line between the two sides to make one wider (arrow keys work too). The ratio is remembered for all files; double-click the line to go back to half and half (issue #23).
- A review in progress shows whether the model is waiting, thinking or answering, how many characters have arrived, how long the part has taken and its time limit, for example "thinking… 12,345 characters · 3 min of 10 min" (issue #22, AD-26). What a model thinks is only counted, never kept.
- **Turn off thinking** for a model in Settings → AI models. Each request then asks the model to answer straight away (`chat_template_kwargs: {"enable_thinking": false}`), which can make models such as Qwen3 much faster. If the service refuses it, the error says to untick it (issue #22, AD-26).

### Changed
- AI findings are easier to read (issue #33). They are grouped by file, in the order of the Changes tab, with High first and then by line within a file. Each card shows the severity as a coloured dot and word that never wraps, the category, and the file and line as a chip that jumps to it; then the title on its own line and the text with more spacing. Long texts show their first lines with **Show more**, and the actions are quiet text buttons. Wherever Markdown is shown (findings, discussions, drafts, the chat, the description), `inline code` has a grey background, and code blocks show their language and a **Copy** button. Only the display changed: the review prompt and the stored findings are the same.
- Each model has its own time limit, 10 minutes unless you set 1 to 60 in Settings. It covers the whole request, from sending it until the answer ends, and replaces the fixed 10 minutes for an answer and 5 minutes of silence. Cancel now also stops a review that is still waiting for the model to start answering. The connection test waits at most 2 minutes (issue #22, AD-26).
- `python -m review_workbench.evaluate run --live` uses the model's time limit and thinking setting, and records both in `run.json` (issue #22).
- A token or model key you ask to remember is saved in `secrets.json` in the data folder, readable by your user account only, on every computer; the system keychain is no longer used. On a computer without a keychain it no longer has to be entered after every restart, and the evaluation command can use a saved key without showing it. Any program running as you can read the file (issue #25, AD-27, replacing AD-11).
- The data folder is `~/.roz-lens`. `~/.review-workbench` is renamed the first time the app starts without `--home` (not while it is in use); if both exist, the old one is left alone.
- Tokens and keys saved in the macOS Keychain by earlier versions are copied to `secrets.json` once and left in the keychain. The README says how to remove them there.
- The evaluation cache is `~/.roz-lens-evals`. Rename `~/.review-workbench-evals` to it, or run `evals/fetch_public.py` again.

### Fixed
- Brackets in the code were sometimes coloured, at random per side, although colouring is meant to be off.
- Selected code was invisible on added, removed and picked lines, so it looked as if code could not be selected there; the selection now shows on every line, in all three layouts (issue #21).

## 0.2.0 (2026-12-25)

Changes up to and including #19.

### Added
- `make setup` installs and builds, `make run` starts the app. `./workbench` still works (#15, issue #14).
- A button on the review panel collapses it to a narrow strip, which leaves more room for the code. The choice is remembered (#19).
- The Roz Lens name, icon, favicon and README banner (#18, issue #17, AD-25). The browser tab shows the merge request and the name.

### Changed
- **The access code at start is gone:** open the address and the app is ready. Anyone else who can log in to the same computer can now open it too, so do not run it on a shared computer (#15, issue #14, AD-23).
- A model address may be `http://` without ticking anything, and is no longer marked or warned about (#16, issue #13, AD-24; replaces AD-22).
- After a restart, an open page reconnects by itself and saves unsaved text (#15).

### Fixed
- Hiding the review panel threw away an edit of an existing comment that was in progress (#19).
- The browser tab kept the title of a merge request after you left it (#18).

## 0.1.0 (2026-12-23)

First version. Changes up to and including #11.

### Added
**Merge requests**
- Open a merge request from a self-hosted GitLab by link: file tree, side-by-side, unified and whole-file diffs computed from Git, commits, pipeline, search and quick open.
- Discussions beside the code, and drafts kept on this computer.
- Send drafts and replies, resolve and reopen discussions, edit and delete your own comments, each only when you press its button (AD-13, AD-14).
- Notice of new versions and comments, version comparison, file history and blame. Viewed marks carry over to a new version when a file's diff is unchanged.
- Command palette, jumps to the next unviewed file and next open discussion, comment templates.
- `--demo` with synthetic data, `--backup` and `--cleanup`.

**Code navigation** (off by default, `--navigation`)
- Definition, references, callers, types, outline and symbols for Python and Java, through language servers that run only in a sandbox (AD-15). Back and forward after a jump.

**Review by a model** (optional)
- Several models through OpenAI-compatible addresses, each with its own key and a connection test (AD-16). Settings is a page of its own, with tabs for GitLab and AI models.
- An AI tab that sends a version's changed lines when you ask, and turns findings into local drafts (AD-17).
- Every review is kept. Reviews run in the background with progress and Cancel; large changes are sent in parts, and every file that was not fully reviewed is listed with the reason (#3, AD-18).
- Plain http for a model service that has no https, allowed per model with a warning. Off by default (#11, issue #9, AD-22).

**Measuring review quality** (for development)
- `python -m review_workbench.evaluate`: 13 synthetic cases, 8 pinned public pull requests, offline by default (#4, #5, AD-19).
- Human verdicts reported apart from automatic location matching, a record for reproducing each run, an estimate before a run, and a report (#7, AD-21).

### Changed
- BR-14: isolation on this computer is required for command-line agents and language servers, not for models reached only through an API (#7, AD-20).
- A model address refused for plain http now says that http is the reason (#10).

### Fixed
- Merge requests with many large diffs could fail to open with "GitLab reported a server error" (seen with GitLab 17.9.8). Diffs are now fetched 20 per page instead of 50 (#10, issue #8).
- A changed line longer than one request was cut while its file counted as reviewed (#3).
- A finding could get an inline place on a line the model was not shown in that request (#3).
- Cancelling at the moment a request started could leave the review waiting for the model (#3; regression test in #7).
- Evaluation scoring: duplicates credited to a neighbouring problem, missed signs of a followed prompt injection, and dropped token counts (#4, #5, #7).

### Security
- The app listens on this computer only and needs an access code. Tokens and keys are kept in the system's credential store or in memory, never in a file or the database (AD-11).
- A saved model key is never sent to a changed address, and redirects are refused.
- A review never posts to GitLab by itself.
