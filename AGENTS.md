# Instructions for local development agents
1. Read PRODUCT_SPEC.md, DECISIONS.md, ARCHITECTURE.md, UI_UX_SPEC.md, SECURITY_SPEC.md, ROADMAP.md and BOOTSTRAP_PROMPT.md.
2. Treat owner-confirmed Q selections and safety rules as requirements. Technical candidates are hypotheses; record actual evidence. If conflict or missing decision materially changes behavior, ask one focused question with recommendation. Do not silently expand scope.
3. Work on current authorized milestone only. Initially M0: isolated, minimal spikes and report, no production app implementation. Do not advance before explicit acceptance.
4. Follow company security policy. Do not send source/secrets to unapproved endpoints or paste them in logs, prompts, reports, commits. No unapproved real LLM calls or GitLab mutation. Use synthetic fixtures. Read-only checks only when authorized by environment/policy; if unsure ask.
5. Use least privilege, argument arrays, safe paths, bounded background jobs, typed interfaces, structured errors. No arbitrary command execution endpoint. No unapproved dependency downloads. No bypass of TLS/SSH verification, no softening sandbox.
6. Keep specs and decisions traceable; each task records FR/BR IDs, acceptance tests, scope, evidence, caveats. Do not equate mock output with real compatibility. Do not claim tests passed unless executed.
7. Default to no live side effects. GitLab publication only by user-confirmed action; real tests require separately approved test project. Never autonomously approve/merge/change code under review, never alter user working tree.
8. Maintain deterministic tests independent of GitLab/LLM; explicit opt-in real environment checks, regression fixtures for found bugs. Record commands/results and blockers, redact sensitive source/credentials.
9. End milestone with report, test matrix, deviations/risks, recommended next steps, and pause. Do not proceed automatically. No mandatory dependency on Roz Gate; owner may choose it later.
