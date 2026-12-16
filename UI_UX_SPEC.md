# UI / UX Specification
Desktop-first, English-first, high information density, visually distinct original design. Chinese and English comments supported. No mobile optimization required.
```text
+--------------------------------------------------------------------------+
| Repository / MR selector | MR title | pinned revision | latest status    |
| MR tab 1 | MR tab 2 | +                                  Settings       |
+--------------------+---------------------------------+-------------------+
| Changes / Files    | Editor / Diff tabs              | Discussion / AI   |
| Search / filters   | Side-by-side | Unified | Full   | Findings filters  |
| Viewed progress    | old line  code | new line code   | Evidence / reply  |
| Changed tree       | Inline comments / markers       | Draft queue       |
| Full tree          |                                 | Ask AI            |
+--------------------+---------------------------------+-------------------+
| Workspace / LSP status | revision | draft count | review action summary  |
+--------------------------------------------------------------------------+
```

## Screens and workflows
- Setup: configurable GitLab instance + PAT credential input to backend, SSH connection test, approved agent availability, repository picker, clear capability diagnostics. Never display saved secret.
- Landing: paste MR URL and list open MRs in favorite repositories. No inbox.
- Main workspace: left Changes/Files toggle, file search, progress counters and file status; center read-only editor tabs with diff controls and context; right Discussion/AI panel. Resizable/collapsible panels, maximize editor. Distinct markers for comments, findings and viewed.
- MR metadata/CI: title/description, source/target, commit history, pipeline/jobs read only. Show external links and revision labels. Unsupported controls disabled.
- Diff: canonical MR diff vs incremental vs commit comparisons clearly marked; show full file context, whitespace toggle and binary/large-file states. Comment gutter may anchor only valid canonical positions; invalid positions offer general note or manual correction. Range selection previews exact old/new anchor.
- Draft flow: compose, edit, delete local drafts; preview selected drafts and submit explicitly, display individual results and uncertain outcome. Preserve stale drafts with warning.
- Update banner: current vs latest SHA, compare revisions and switch only when user requests; no disruptive live switch. Approve action shows MR revision and rechecks current version; unsupported capabilities never simulated.
- AI: start profile, streaming progress/cancel, errors and disabled status; finding severity/category/evidence and code links; accept/dismiss and reason; create local draft, then human publish. Version stamp everything. No automatic invocation or publication.
- Preferences: theme light/dark/system, font controls, shortcuts, layout, agent/rule settings, cache usage/cleanup preview and retention, backups. Restore tabs, scroll/cursor and review progress on relaunch.
- Command palette/shortcuts: quick open (Ctrl+P), search (Ctrl+Shift+F), command palette (Ctrl+Shift+P), definition (F12), next/previous unviewed, unresolved discussion and high finding, review profile and drafts. Browser-reserved keys require configurable alternatives; do not promise interception.
- Multiple MR tabs are isolated sessions and snapshot contexts. Closing one releases only its leases; drafts remain.
- Accessibility: visible focus, labeled buttons, keyboard navigation, contrast, status icons plus text (not color only). Screen-reader-friendly non-editor controls.

Acceptance: Playwright verifies open MR, file/diff switching, valid draft creation, persistence/reload, mixed/unknown submit outcome, manual revision switching, disabled unsupported actions, AI mock findings to draft, keyboard/layout restore. Use fixtures only by default; screenshot checks at representative desktop sizes. No external font/CDN assets.
