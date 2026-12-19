# Decision register
All Q answers below were explicitly selected by product owner. Detailed implementations and numerical defaults proposed in discussion remain provisional unless independently confirmed.

| Q | Selection | Decision |
|---|---|---|
| 1 | B,C,A,D | MR reading, full review workflow, IDE navigation, AI assistance; no inbox |
| 2 | A | Local web application |
| 3 | A,B | MR URL and repository browser |
| 4 | C | Tool-owned bare repos/worktrees, isolated from developer repo |
| 5 | A,B | PAT for API; SSH for Git |
| 6 | C | Hybrid workbench with changes/tree, editor, discussion/AI |
| 7 | A–H | Side-by-side/unified/full-file diff, inline, viewed, ignore whitespace, incremental, commits; no semantic diff |
| 8 | A–I | Tree, quick open, text search, definition, refs, hover, symbols, blame/history, call hierarchy |
| 9 | A,B | Java/Python first for semantic navigation |
| 10 | A,B,C,D,E,F,H | Comments, discussions, drafts, suggestions, approval if supported, CI; no merge/metadata edit |
| 11 | A–H | Summary, automated/interactive/context review, comments, findings-to-drafts, incremental AI, rules; no autonomous writes |
| 12 | C | Pluggable agent providers, CLI first candidate, internal API extension, mock |
| 13 | D | Configurable Quick/Standard/Deep profiles |
| 14 | A–F | Built-in/personal/repo rules, instruction discovery, custom profiles, feedback |
| 15 | A–G | Inline/dashboard findings, evidence, lifecycle, dedup, comparison, feedback |
| 16 | B | SQLite + filesystem |
| 17 | A | Python + React, modular monolith |
| 18 | C | Native first, optional Docker |
| 19 | C | Managed workspace cache |
| 20 | C | Auto detection/manual revision switching |
| 21 | B | Practical daily-use MVP, M0–M5 staged |
| 22 | A–G | Local-only access, approved destinations, secret isolation, read-only sandbox, human writes, untrusted repo protection, audit/retention |
| 23 | A–H | Unit, integration, E2E, compatibility, security, performance, AI evals, golden regressions |
| 24 | A–I | Keyboard/palette, layout/theme, restore/multi-MR, review navigation, templates, settings UI |
| 25 | C | Spec-driven milestone gates; local agent M0 first |

## Accepted after M0 and M0.1 (owner, 2026-12-16)
| ID | Decision |
|---|---|
| AD-1 | Git diff is the canonical source for alignment and comment positions; Monaco only presents |
| AD-2 | Public Monaco API only: two aligned editors for side-by-side, one combined editor for unified. Replaces M0's internal hook |
| AD-3 | Positions fail closed: an unverified file accepts no inline comments, and shows why |
| AD-4 | GitLab access is a fixed list of named operations, with separate read and write clients and tokens; no generic proxy |
| AD-5 | AI and LSP are off until the isolation suite passes on the company Ubuntu machine (narrowed by AD-20: applies to CLI agents and LSP, not to API-only providers) |
| AD-6 | M1 is split into M1a (read-only, local drafts) and M1b (remote writes). M1b needs separate authorization and a disposable GitLab project |
| AD-7 | AI and LSP blockers must not delay M1a |
| AD-8 | M1a implementation starts only after approved npm and PyPI sources are confirmed. It may use fixtures; final acceptance needs the real company GitLab and Ubuntu |
| AD-9 | Viewed/unviewed tracking moves from M2 to M1a. Transfer across revisions stays in M2 |
| AD-10 | Word-level highlighting and collapsing unchanged code are backlog |
| AD-11 | No plaintext token storage, including as a fallback |
| AD-13 | Replying to an existing discussion from the page is allowed (owner decision 2026-12-18), ahead of the rest of M1b. It is the only GitLab write: one named operation in a separate write client, sent once when the user presses Send (no extra confirmation, owner decision 2026-12-18), never retried, recorded in a local log without the text. It uses the same token, which must have `api`; this replaces the separate write token of AD-4 for replies. Real use is approved only for `TaikerLiang/tk-mentor` !1 on gitlab.com until the owner widens it. Publishing drafts, resolving, approving and every other write stay off |
| AD-14 | The rest of the M1b comment writes are allowed (owner decision 2026-12-18, before M1a Stage 2): send one local draft as a comment (inline, range or general), resolve and reopen a discussion, edit and delete your own comment. Same rules as AD-13. An inline draft is sent only if the merge request still has the revision it was written on and its position was verified; a draft is removed only when GitLab confirms it, and an unconfirmed one is marked instead of resent. Approve, suggestions as a feature, GitLab draft notes and bulk sending stay off |
| AD-12 | A token is accepted when GitLab confirms it has `read_api` (or `api`, which includes it). Other scopes are allowed (owner decision 2026-12-18, replacing "read-only tokens only"). If GitLab cannot report a token's scopes, refuse it and report the limitation. M1a still contains no GitLab write code |
| AD-15 | Code navigation (M3) is built ahead of company validation (owner instruction 2026-12-19: continue to the next stage, verify everything together later). It stays inside AD-5: it is off unless the app is started with `--navigation`; a language server is only ever started inside the sandbox, on a copy of one commit, and only after a sandbox self-test has passed on that computer in that run; if the test fails, navigation is off and the reason is shown. Build files are never given to the Java server, and nothing is imported, built or downloaded. The browser can ask a fixed list of questions (definition, references, hover, callers, outline, symbols); there is no general language-server channel, which replaces the WebSocket proxy in ARCHITECTURE.md. On Ubuntu the sandbox is not yet verified: do not rely on navigation there until the M0.1 isolation suite has passed on the company machine |
| AD-16 | Models are reached through the OpenAI-compatible chat completions API (owner decision 2026-12-19), not through a command-line agent. One module (`ai.py`) talks to a model; nothing runs on this computer, so no sandbox is involved, and a model's answer is data. Several models can be configured, each with a name, address, model name and its own API key. Keys follow AD-11: the secure credential store or memory, never a file or the database, and a saved key is never sent to a changed address. Addresses must be https (plain http only on this computer), redirects are refused, and nothing is retried except a refused request whose only problem is the name of the length limit. A local log records model, purpose, result, size and time, never text. Until review features are approved, the only request the app can make is a connection test that sends one fixed sentence and no code. No real model is contacted by tests or by the developer; the owner enters keys in Settings |
| AD-17 | First version of review by a model (owner go-ahead 2026-12-19, with the recommended defaults). It runs only when the user presses the button in the AI tab of a merge request. What is sent: the changed lines of that version with three lines around each change, and the file paths; at most 200,000 characters, with files that do not fit, binary files and oversized files left out and named to the user. Not sent: whole files, the merge request's title, description, discussions or author. One built-in instruction text; review profiles are not built. The answer is data: findings are shown in the panel, a finding whose line cannot be verified against GitLab's diff gets no inline place, and nothing reaches GitLab unless the user makes a draft and sends it (AD-13). Only the latest review of a version is kept. The developer contacts no real model; the owner tests with their own keys |
| AD-18 | Reviews by a model are kept as runs (AI-1, 2026-12-19). A run is bound to the version's base and head commits and records model, address, profile, instruction version and its SHA-256; a new review never replaces an earlier one. Runs execute on one background thread; one running review per version (database index), at most 4 waiting; cancel stops the answer being read; a run cut off by a stop becomes INTERRUPTED and is not resumed without the user. Large changes are split into requests within a character budget and a request limit; every changed file is reported as reviewed, partly reviewed, not covered or skipped, with the reason. Instruction texts are versioned and never edited in place. The app stores summary and findings, not prompts or raw answers |
| AD-19 | Review quality is measured before the algorithm changes (AI-2). Arm A (diff-only, instructions diff-1) is the frozen baseline; the harness uses the app's own planner and parser. Labels exist only for synthetic cases with problems written in on purpose; public pull requests are pinned read-only references without labels, their code is not committed, and human comments are never given to a reviewer. Development and evaluation cases are separate. Evaluation is offline by default; a live run needs owner approval of endpoint, model and budget, `--live`, a request limit and a typed address |
| AD-20 | Owner decisions on the AI review initiative (2026-12-20). **Q1** BR-14 amended: local process isolation is mandatory for CLI agents and LSP providers; API-only providers need no local execution sandbox but keep approved endpoint enforcement, credential protection, data transmission controls and prompt injection protections. **Q2** Live baseline in stages: first a development pilot (arm A, dev split, one repeat, at most 5 review requests) run by the owner from their terminal after confirming the endpoint; the full baseline (3 repeats on dev, eval and public) only after the pilot is accepted and with separate live approval. **Q3** AI-3 may add function, class, caller, reference, test and configuration context, but wider source transmission stays explicit and user-controlled: a context manifest and a preview naming the destination endpoint come before any live use; wider company-code transmission is never on by default; AI-3 starts only after AI-2.1 is accepted. **Q4** Each AI milestone has its own branch and pull request; nothing is merged or released automatically. **Q5** Review history is kept and every finding belongs to its run; configurable retention and cleanup come later. **Q6** The app stores no raw prompts or raw model answers by default; evaluation runs may keep raw answers when they contain only synthetic or approved public code. **Q7** The initial baseline is judged by a person; human comments on public pull requests are references, not complete ground truth; no model judges findings yet |
| AD-21 | Evaluation validity (AI-2.1). Location matching stays as an automatic **proxy** and is labeled so; quality is judged by a person with CORRECT, PARTIAL, INCORRECT, DUPLICATE or NOVEL_VALID per finding of each review, and CORRECT and PARTIAL name the expected problem whatever line the finding cites. The two kinds of figures are reported apart, and human figures exist only when every finding has a verdict. Each live run records model and the model the service reported, address, engine commit (and uncommitted changes), instruction version and hash, profile, dataset hash, base and head commits and trees, budgets and repeat numbers, with the raw results. Arm A's instructions are unchanged |

Still pending: company registry confirmation, Ubuntu suite results, real GitLab results.

## Provisional choices and clarification
- Working name: Personal Code Review Workbench / review-workbench; changeable.
- Python 3.12 + uv and React/TS/Vite/Monaco are selected direction; candidate SQLAlchemy/Alembic, TanStack Query, ripgrep, pytest/Vitest/Playwright, JDT LS/Pyright, SSE/WS and exact versions need environment validation.
- Defaults: 60s polling, 7d idle worktree, 15min LSP idle, 20GB cache, port 8765. Resource budgets, retention, performance targets and shortcut bindings require verification/configuration.
- English-first desktop UI, no mobile, read-only code editing, human gates and no mandatory additional services were recommended details carried forward; confirm if user wants variations.
- GitLab installed version, license tier behavior, actual endpoints/approval support, PAT scope, fork ref access, diff limits, approved CLI/model, sandbox, keyring, build resolution, package mirrors all unknown until M0.
- GitLab capability uncertainty overrides desire for an action: disable unsupported rather than fabricate support. Security boundary overrides feature scope.
- Some later tasks may require narrower decisions on data schema, rule merge precedence, retention, performance thresholds, language-specific capabilities, and provider-specific behavior. Use explicit owner confirmation for material changes, do not silently change spec.
