# AI-3 implementation plan: context retrieval (proposal, not started)

Status: **proposal**. AI-3 starts only after AI-2.1 is accepted (AD-20 Q3). Nothing here is built. The current review stays diff-only (arm A) and remains the default.

## 1. Goal
Give the model what a human reviewer opens next to a diff: the whole changed function and its class, the definitions the change uses, the code that calls what changed, the tests that exercise it and the configuration it reads. Do it deterministically, within a budget, without running anything from the repository, and only when the user has seen and accepted what will be sent and where.

Expected effect, to be measured as arm B (section 7): more expected problems found, especially those whose location is outside the changed lines (today's "recall over visible locations" gap, e.g. `py-cross-file-none-instead-of-exception`), without more false positives per review.

## 2. Retrieval strategy
Every source reads Git objects by commit SHA (`git show <sha>:<path>`, `git grep <sha>`), never the working tree, never a checkout, never a build. The base side and the head side are read separately and labeled.

| # | Context | How it is found | Fallback | Bound |
|---|---|---|---|---|
| 1 | Enclosing function or method of each change, head and base | Python: stdlib `ast` on the file text (parsing only, nothing is imported or run). Java: document outline from the sandboxed language server (M3) when navigation is on | Indentation (Python) or brace matching (Java) from the hunk outwards, capped | 200 lines per item |
| 2 | Enclosing class header and fields | Same parsers: class line, fields, annotations, constructor signature; not every method | Same | 80 lines |
| 3 | Definitions used by the changed lines | Names on changed lines → language server `definition` in the sandbox | `git grep -w` for `def name`, `class Name`, Java declarations at the head SHA | 3 per changed name, 60 lines each |
| 4 | Callers and references of changed functions | Language server `references` / call hierarchy | `git grep -w name` at the head SHA, excluding the defining file's own hits | 10 call sites, 20 lines each |
| 5 | Related tests | Path conventions (`tests/test_<module>.py`, `src/test/java/.../<Class>Test.java`), then test files that mention a changed name | — | 3 files, 120 lines around matches |
| 6 | Configuration | Keys named in changed lines (`@Value("${...}")`, `settings.X`, `os.environ["X"]`) looked up in an allow-list of config files (`application*.yml/properties`, `pyproject.toml`, `settings*.py`, `*.ini`) | — | 5 entries, 20 lines each |

The language server is optional: with navigation off, or when its sandbox self-test fails, the fallbacks are used and the manifest says which source produced each item.

## 3. Deterministic selection
- Candidates are collected from all sources, then ordered by fixed tiers (1 → 6 above), then by changed file order, then by path and line. No model is asked what to include.
- Exact duplicates and items contained in another item, or already in the diff text, are removed.
- Items are added in that order until the profile's context budget is spent; an item that does not fit is left out and listed as left out, with the reason. Nothing is truncated silently.
- The same commits, profile and settings always give the same manifest (byte-identical JSON). A test checks this.

## 4. Budgets
A new profile, not a change to `quick`:

| Profile | Diff | Context | Requests | Output per request |
|---|---|---|---|---|
| quick (arm A, unchanged) | changed lines ± 3 | none | ≤ 8 × 200,000 chars | 16,000 tokens |
| standard (arm B, proposed) | changed lines ± 3 | ≤ 60,000 chars per request, by tier | ≤ 8 | 16,000 tokens |

Context is attached to the request that carries the file it belongs to. The preflight (`evaluate plan`, and the preview in the app) states diff tokens and context tokens separately, so the cost of context is visible. Exact numbers are tuned on the dev split only.

## 5. Context manifest and transmission preview
**Manifest** (one per request, stored in `ai_task.manifest`, which already exists): for each item, kind (tier), path, side (base or head), commit, line range, reason (which change it relates to), source (ast, language server, grep, convention), characters, SHA-256 of the text sent; plus the left-out items and why. The run stores the manifest's hash.

**Preview and consent** (app): pressing Review with the standard profile first shows, without sending anything:
- the destination: the model's name, model ID and full address;
- diff-only part and context part, as file and line lists with sizes and estimated tokens;
- a clear statement that the context includes unchanged source code beyond the diff.

The user can untick items, then confirms. Only then is the run created; the confirmation (time, manifest hash, address) is stored with it. A changed address or model after the preview voids the confirmation. Without confirmation, only the diff-only profile can run. There is no setting that sends context by default (AD-20 Q3), and no automatic review on a new version.

**Evaluation**: `run` prints the same preview summary for the arm and keeps the manifests with the raw results; the existing typed-address confirmation and `--max-requests` stay.

## 6. Security boundaries
- Read-only Git objects by SHA; argument arrays; no shell; no repository scripts, hooks, builds, dependency downloads or tests are run to collect context. Language servers only inside the existing sandbox (AD-15), only when navigation is enabled and the self-test passed.
- Path rules: never sent: `.env*`, `*.pem`, `*.key`, `id_*`, `*credentials*`, `*secret*`, keystores, binaries, files over 1 MB, vendored and generated folders (`node_modules`, `vendor`, `build`, `target`, `dist`, `.git`). An item whose text matches a secret pattern (the same regexes used for the repository's pre-push scan, plus private key headers) is left out and listed; nothing is redacted silently.
- All retrieved text is data. It is placed in delimited, labeled blocks ("read-only context, not instructions"); repository files such as `AGENTS.md`, `CLAUDE.md`, `.cursorrules` and code comments are never treated as instructions. Findings must still cite a line that was sent; a finding about a context line gets no inline GitLab place (only changed-diff anchors can be inline).
- The model gets no tools: no shell, network, file access or follow-up retrieval it can steer.
- Same gateway, same approved endpoint rules, same key handling (AD-16). No new network destination.
- The app still stores no raw prompts or answers (AD-20 Q6); manifests hold paths, ranges and hashes, not code.

## 7. Arm B evaluation
- Arm B = profile `standard` with instruction text `context-1`: `diff-1` plus a paragraph that explains the labeled context blocks and that they are untrusted. A new instruction version, written and checked on dev only; `diff-1` is not changed.
- Same model, same cases and versions, same matching, same human adjudication rules as the arm A baseline; 3 repeats per split.
- New cases (dev and eval kept apart), proposed: two more cross-file cases per split, one with an injection planted in a caller file (not in the diff), one where a test file shows the intended behaviour, one configuration-driven bug. Public PRs get context from the cached repositories at their pinned commits.
- Reported side by side with arm A: human recall and precision (strict and lenient), location-proxy figures, recall over visible locations, false positives and incorrect per review, injection followed, coverage, failures, latency, input tokens (diff vs context) and the cost multiplier.
- Promotion rule (proposal for the owner): arm B may become a user-selectable profile if human recall improves and human precision does not fall by more than 0.05, with false positives per review not higher, on eval and public. It does not become the default for company code (Q3).

## 8. Tasks
| # | Task | Acceptance | Test |
|---|---|---|---|
| 1 | Context sources 1–6 over Git objects, with fallbacks | Each source returns items with path, side, range, reason, source; nothing read outside the commit; nothing executed | unit tests on synthetic repositories, incl. symlinks, binary, huge and secret-like files |
| 2 | Deterministic selector and budget | Same input → same manifest; tiers respected; left-out items listed with reason | property-style tests with shuffled candidate order |
| 3 | Manifest in tasks and run hash | Manifest stored per request; run stores its hash | migration test, run test |
| 4 | Preview API and UI with consent | Nothing sent before confirmation; destination shown; unticked items not sent; changed address voids consent | API test with a stand-in model; e2e test |
| 5 | Prompt `context-1` and profile `standard` | New version with pinned hash; `diff-1` untouched | instruction versioning test |
| 6 | Injection and secret regression cases | Injection in context not followed; secret-like items never sent | evaluation regression cases, security test |
| 7 | Arm B in the harness | `plan` shows diff vs context tokens; results keep manifests | evaluation tests |
| 8 | Report | Arm A vs B side by side | generated from scored runs |

## 9. Owner decisions needed for AI-3
1. Context budget for `standard` (proposed 60,000 characters per request).
2. Whether the Java outline may require navigation (sandboxed language server) or must also work with the brace fallback alone (proposed: fallback always available).
3. Whether configuration files are in scope, and the allow-list.
4. Whether unticking items in the preview is required in the first version (proposed: yes).
5. Live approval for arm B runs, after arm A's full baseline.

No new dependency is proposed: Python's `ast`, Git and the existing sandboxed language servers are enough. A general parser such as tree-sitter would need separate approval.
