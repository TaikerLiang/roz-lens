# Roz Lens 0.3.0

Ask the model about the code while you review, read its findings more easily, and use slow internal models without guessing whether they are stuck.

## Read this first
- **Tokens and keys are now kept in a file**, `~/.roz-lens/secrets.json`, on every computer; the system keychain is no longer used. Only your user account can read the file, but any program you run can. On a computer without a keychain you no longer have to enter them after every restart (AD-27).
- **The data folder is now `~/.roz-lens`.** The first start without `--home` renames `~/.review-workbench` to it and says so. Tokens and keys that earlier versions saved in the macOS Keychain are copied to `secrets.json` once and left in the keychain; the README says how to remove them there.
- **The chat may send more than changed lines.** Whatever you attach (a selection, a whole file, the diff of this version, a finding or a discussion) and the conversation so far go to the model. Every attachment is shown before it is sent, and nothing else is sent. Use only model services your company allows (AD-28). Reviews still send changed lines only.

## Highlights
- **Chat with the model during a review.** A Chat tab in the review panel. Select lines and press `a` or **Ask AI**, use **Ask about this** on a finding or a discussion, or just type. Answers stream with **Stop**, code blocks have **Copy**, and an answer can become a local draft. Conversations are kept per merge request on this computer and never go to GitLab.
- **Findings that are easy to scan.** Grouped by file, High first. The severity no longer wraps, the file and line is a chip that jumps to the code, and long texts fold with **Show more**. `inline code` has its own background everywhere, and code blocks show their language and **Copy**.
- **Slow and thinking models.** A review shows whether the model is waiting, thinking or answering, and how long it has taken out of its time limit. Each model has its own time limit (10 minutes unless you set 1 to 60), and **Turn off thinking** can make models such as Qwen3 much faster.
- **Wider code, your way.** Drag the line between the two sides of the side-by-side diff; double-click to go back to half and half.
- **Fixes.** Selected code now shows on added and removed lines. Brackets are no longer coloured at random.

The full list is in [CHANGELOG.md](CHANGELOG.md).

## Upgrade from 0.2.0
1. **Before updating**, back up with the version you have now: `./workbench --backup ~/roz-lens-backup.db`
2. Stop the app and get the new code.
3. `make setup`
4. `make run`. The first start renames the data folder, copies any keychain entries, and upgrades the database. Drafts, settings, models and earlier AI reviews are kept.

An older version cannot open the upgraded database. To go back, restore the backup over `review.db` in the data folder, and rename `~/.roz-lens` back to `~/.review-workbench`. The evaluation cache moved to `~/.roz-lens-evals`: rename the old one, or fetch again.

## Known limits
- **Go to definition on Ubuntu** has not been verified on a real Ubuntu machine and is being looked at in #26.
- **Review quality has not been measured yet,** and reviews see changed lines only, so problems that depend on other files can be missed. In the chat, attach the files the model needs.
- **The chat and Turn off thinking** were tested against a local stand-in model service.
- **GitLab 17.9.8:** the fix for large merge requests (0.1.0) was tested against a stand-in server.

## Tests
macOS: 261 passed. Ubuntu 24.04 container: 217 passed, 44 skipped (37 need a browser, 7 need the sandbox).
