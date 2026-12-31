# Roz Lens 0.4.0

The chat can look things up in the repository by itself, and reviews of several merge requests run at the same time.

## Read this first
- **The chat may now send code you did not attach.** While it answers, the model can read files, search the code and list folders of the version you are reviewing, and what it reads goes to the model service. Every read is shown in the conversation as it happens, and **Stop** works at any moment. Use only model services your company allows (AD-29). Reviews still send changed lines only.
- **Your model service must support tool calling** for this. If it does not, the chat answers without reading and says so. With vLLM this usually needs `--enable-auto-tool-choice --tool-call-parser hermes`; check what your server needs.
- **Two reviews now run at once per model.** If your model service gets slow or refuses requests, set **Reviews at once** to 1 in Settings → AI models to get the earlier behaviour.

## Highlights
- **The chat reads the repository.** Ask about code without attaching it: the model can read a file, search, list a folder, and find definitions and references when code navigation is on. Each step is a line between your question and the answer, kept with the answer, and a Read or Definition step opens that file at that line. An answer may take at most 10 reads and 200,000 characters. Reads come only from the commit being reviewed: no commands, no network, no writes.
- **Several reviews at once.** Reviews of different merge requests run at the same time, up to **Reviews at once** per model (1 to 8, 2 unless you change it). The others wait in the order they were asked for. The parts of one review are still sent one after another.
- **See what is running.** The top bar shows how many reviews are running and waiting, and opens a list of them over all merge requests, with the part each is at or its place in line, a link to it and **Cancel**.
- **See every part of a review.** The AI tab lists each part with its files, its state and how long it took; a failed part shows its error.
- Up to 20 reviews can be running or waiting, instead of 4.

The full list is in [CHANGELOG.md](CHANGELOG.md).

## Upgrade from 0.3.0
1. **Before updating**, back up with the version you have now: `./workbench --backup ~/roz-lens-backup.db`
2. Stop the app and get the new code.
3. `make setup`
4. `make run`. The database is upgraded at the first start; drafts, settings, models, chats and earlier reviews are kept.

An older version cannot open the upgraded database. To go back, restore the backup over `review.db` in the data folder.

## Known limits
- **Tool calling and running reviews at once** were tested against a local stand-in model service, not a real one.
- **Go to definition on Ubuntu** has not been verified on a real Ubuntu machine and is being looked at in #26.
- **Review quality has not been measured yet,** and reviews see changed lines only.
- If the review panel is dragged narrow and then wide while a diff is open, the code can cover the panel until the page is reloaded.

## Tests
macOS: 292 passed. Ubuntu 24.04 container: 246 passed, 46 skipped (39 need a browser, 7 need the sandbox).
