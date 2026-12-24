# Roz Lens 0.2.0

Review Workbench is now called **Roz Lens**. This version is quicker to start and gives the code more room.

## Read this first
**There is no access code any more.** Open the address and the app is ready. Anyone else who can log in to the same computer, and any program running on it, can now open the app too: read the code under review, comment on GitLab as you, and use your model keys. **Do not run it on a shared computer.** Other websites and other computers are still kept out.

## Highlights
- **Two commands.** `make setup` installs and builds, `make run` starts. Options go in `ARGS`: `make run ARGS="--demo"`. `./workbench` still works.
- **More room for the code.** The » button on the review panel collapses it to a narrow strip, « opens it again. Your choice is remembered, and text you are writing is kept.
- **`http://` model addresses just work.** There is nothing to tick and no warning. The API key and the code can be read by others on that network.
- **A name and a face.** New icon, favicon and banner. The browser tab shows the merge request and "Roz Lens".
- **Restarts are smoother.** An open page reconnects by itself and saves unsaved text. If the restart interrupted an action, such as sending a comment, press the button again.

The full list is in [CHANGELOG.md](CHANGELOG.md).

## Upgrade from 0.1.0
1. Stop the app and get the new code.
2. `make setup`
3. `make run`

Without `make`, use the commands under "Set up" in the [README](README.md). Drafts, settings, models and saved tokens are kept: the data folder is still `~/.review-workbench`, and the database format has not changed.

To go back to 0.1.0, get the old code and install and build again. It will refuse `http://` models that got their address in 0.2.0 until you tick "Allow plain http for this address".

## Known limits
- **Some messages still say Review Workbench,** mainly those in the terminal.
- **Plain http models:** tested against a local stand-in service.
- **GitLab 17.9.8:** the fix for large merge requests (0.1.0) was tested against a stand-in server.
- **Ubuntu:** navigation has not been verified on a real Ubuntu machine. In our container tests its sandbox could not start, so navigation stayed off, and the browser tests were skipped for lack of a browser.
- **Review quality has not been measured yet,** and reviews see changed lines only, so problems that depend on other files can be missed.

## Tests
macOS: 208 passed. Ubuntu 24.04 container: 173 passed, 35 skipped (28 need a browser, 7 need the sandbox).
