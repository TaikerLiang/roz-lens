# Review Workbench 0.1.0

A code review workbench for self-hosted GitLab that runs on your own computer. This is the first version.

## Highlights
- **Review merge requests locally.** Read diffs, discussions, history and blame, write drafts on your computer, and send them to GitLab when you choose.
- **Ask a model for a review.** Connect any OpenAI-compatible service. Reviews run in the background, are all kept, and say which files were not fully reviewed. Findings become drafts only when you ask.
- **Works with internal services that only have http.** Tick "Allow plain http for this address" for that model in Settings.
- **Large merge requests open on GitLab 17.9.** Diffs are fetched in smaller pages, which avoids a server error seen on 17.9.8.
- **Code navigation for Python and Java**, off by default (`--navigation`).

The full list is in [CHANGELOG.md](CHANGELOG.md).

## Upgrade from an earlier checkout
1. **Before updating**, back up with the version you have now: `./workbench --backup ~/review-backup.db`
2. Stop the app and get the new code.
3. Install and build again:
   ```sh
   .venv/bin/python -m pip install --require-hashes -r requirements.lock   # or: uv pip sync --require-hashes requirements.lock
   cd frontend && npm ci && npm run build && cd ..
   ```
4. Start `./workbench`. The database is upgraded at the first start, and earlier AI reviews are kept.

An older version cannot open an upgraded database. To go back, restore the backup over `~/.review-workbench/review.db`.

## Good to know
- **What a model receives:** the changed lines with three lines around each change, and the file paths. Use only services your company allows.
- **With plain http,** the API key and the code can be read by others on that network. These connections do not go through a proxy.
- **Cancel** stops the review on your computer. The provider may still finish and bill the request.

## Known limits
- **Ubuntu:** navigation has not been verified on a real Ubuntu machine. In our container tests its sandbox could not start, so navigation stayed off, and the browser tests were skipped for lack of a browser.
- **GitLab 17.9.8:** the fix for large merge requests was tested against a stand-in server.
- **Plain http models:** tested against a local stand-in service.
- **Review quality has not been measured yet.** The evaluation tool is ready, but this release has no results from a real model.
- **Reviews see changed lines only,** so problems that depend on other files can be missed.

## Tests
macOS: 205 passed. Ubuntu 24.04 container: 172 passed, 33 skipped (26 need a browser, 7 need the sandbox).
