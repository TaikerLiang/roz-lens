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

## Provisional choices and clarification
- Working name: Personal Code Review Workbench / review-workbench; changeable.
- Python 3.12 + uv and React/TS/Vite/Monaco are selected direction; candidate SQLAlchemy/Alembic, TanStack Query, ripgrep, pytest/Vitest/Playwright, JDT LS/Pyright, SSE/WS and exact versions need environment validation.
- Defaults: 60s polling, 7d idle worktree, 15min LSP idle, 20GB cache, port 8765. Resource budgets, retention, performance targets and shortcut bindings require verification/configuration.
- English-first desktop UI, no mobile, read-only code editing, human gates and no mandatory additional services were recommended details carried forward; confirm if user wants variations.
- GitLab installed version, license tier behavior, actual endpoints/approval support, PAT scope, fork ref access, diff limits, approved CLI/model, sandbox, keyring, build resolution, package mirrors all unknown until M0.
- GitLab capability uncertainty overrides desire for an action: disable unsupported rather than fabricate support. Security boundary overrides feature scope.
- Some later tasks may require narrower decisions on data schema, rule merge precedence, retention, performance thresholds, language-specific capabilities, and provider-specific behavior. Use explicit owner confirmation for material changes, do not silently change spec.
