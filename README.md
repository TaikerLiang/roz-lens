![Roz Lens. AI Code Review Workbench. Look closer. Review better.](images/roz-lens-banner.png)

# Roz Lens
A personal code review workbench for self-hosted GitLab. It runs on your computer only and, reads from GitLab. With an `api` token it can also send your comments and replies, resolve discussions, and edit or delete your own comments, each only when you press the button for it. Drafts stay on this machine until you send them.

## Set up
```sh
make setup
```
Run it again after getting new code. It does the following, which you can also do by hand if `make` is not installed.

Needs Python 3.12+, Node 20.19+ or 22.12+, Git and OpenSSH. Packages come from whichever registries pip/uv and npm are configured to use, so a company mirror works without changes.

```sh
# Python packages: with uv ...
uv venv --python 3.12 && uv pip sync --require-hashes requirements.lock
# ... or with pip (on Ubuntu this needs the python3-venv system package)
python3.12 -m venv .venv && .venv/bin/python -m pip install --require-hashes -r requirements.lock

# Interface
cd frontend && npm ci && npm run build && cd ..
```
Use `requirements.lock` rather than `uv sync` with a mirror: `uv.lock` records the addresses it was made from, `requirements.lock` does not.

## Run
```sh
make run                             # your GitLab, with a read_api token
make run ARGS="--demo"               # built-in synthetic data, contacts no server
make run ARGS="--demo-new-revision"  # the same, after a colleague pushed a new commit to !42
```
`make run` starts `./workbench`, which takes the same options directly: `./workbench --demo`.

Open the address it prints. There is no password: anyone who can log in to this computer can open it too, so do not run it on a shared computer. Other websites and other computers cannot. Data is kept in `~/.roz-lens` (change with `--home`). Earlier versions used `~/.review-workbench`: it is renamed the first time the app starts without `--home`, unless it is in use. If both folders exist, `~/.roz-lens` is used and the old one is left alone.

### Saved tokens and keys
A GitLab token or model API key you ask to remember is saved in `secrets.json` in the data folder, as plain text. The file can be read by your user account only (the file is 0600, the folder 0700; wider permissions are tightened), but any program you run can read it, and so can backups of your home folder made by other tools. Without the tick it is kept in memory until the app stops. It is never in the database, in `--backup` copies, in logs or on the page.

- To delete one: **Forget token** in Settings, or remove the model, or enter the token or key again with the box unticked. To delete all: stop the app and delete `~/.roz-lens/secrets.json`; it is not filled again from the keychain.
- Earlier versions kept them in the macOS Keychain (or the Linux Secret Service). They are copied to `secrets.json` once, the first time this version starts, and are left in the keychain, which is not used after that. To remove them there: in Keychain Access, delete the items named `review-workbench`, or run `security delete-generic-password -s review-workbench` until it reports that nothing was found; on Linux, `secret-tool clear service review-workbench`.

## Code navigation (optional, off by default)
```sh
./workbench --navigation                                   # Python, using the language server installed by npm ci
./workbench --navigation --java-server DIR --java-runtime DIR --jdk DIR   # also Java
```
With it on, in a Python or Java file: F12 or Ctrl/Cmd + click goes to the definition, Shift + F12 lists references, Shift + Alt + H lists callers, Alt + ← goes back to where you were before a jump (Alt + → forward again), holding the pointer over a name shows its type, the whole-file view has an Outline, and Search can look for symbols.

- A language server reads the code under review, so it only runs inside a sandbox: it can read a copy of one commit, write to its own folder, and reach no network. The app checks this at start. If the check fails, navigation stays off and the terminal says why.
- macOS uses `sandbox-exec`. Ubuntu needs `bubblewrap` and a systemd user session, and **has not been verified yet**: run the M0.1 isolation suite on the company machine before relying on it.
- Java needs an Eclipse JDT language server (`--java-server`), a Java installation new enough to run it (`--java-runtime`, default `JAVA_HOME`), and optionally the JDK your projects use (`--jdk`). None of these is downloaded by the app. Build files are never read, so types from libraries such as Spring are not resolved.
- The first question in a project takes longer, because the server starts and reads the project. Holding the pointer over a name answers only once a server is running. Servers stop after 15 minutes without use.
- A language server and its runtime must be installed in a folder of their own, not directly in your home folder.

## AI models (optional)
Settings → AI models (its own tab, next to GitLab). Add a model with a name of your own, the address of an OpenAI-compatible API (such as `https://host/v1`), the model's name at that service, and an API key. An `http://` address works too; the key and the code then cross the network unencrypted. Test sends one fixed sentence, and no code, to check that the three work together.

- You can add several models, for example from different providers or through one internal gateway, and choose the default.
- A key you ask to remember is saved in `secrets.json` in the data folder (see [Saved tokens and keys](#saved-tokens-and-keys)), otherwise kept in memory until the app stops. It is never written to the database. If you change a model's address, enter its key again.
- **Time limit**: the longest one request to the model may take, from sending it until the answer ends: 10 minutes unless you choose 1 to 60. A slow model that thinks before it answers may need more. The connection test waits at most 2 minutes.
- **Reviews at once**: how many reviews using this model run at the same time: 2 unless you choose 1 to 8. The others wait in the order they were asked for. Too many may slow the model service down or make it refuse requests. A change applies to reviews that start afterwards; it never stops one that is running.
- **Turn off thinking**: for models such as Qwen3 that think before they answer. Each request then asks for the answer straight away (`"chat_template_kwargs": {"enable_thinking": false}`), which can be much faster. If the service does not accept it, the error says so; untick it.
- Whatever a model is asked, in a review or in the chat, is sent to its address. Add only services your company allows.

### Review by a model
In a merge request, open the **AI** tab on the right and press **Review this version**. The model answers with a short summary and a list of findings.

- What is sent: the changed lines of this version with three lines around each change, and the file paths. Not whole files, and not the merge request's title, description or discussions.
- A large change is sent in parts of up to 200,000 characters, at most 8 per review. The review runs in the background with a **Cancel** button. While a part runs, you see whether the model is still waiting, thinking or answering, how many characters have arrived, and how long the part has taken against the time limit. What a model thinks is counted, never kept or shown. It lists every changed file that was not fully reviewed, and why (binary, too large, over the limit, or its part failed).
- **Parts**: under the status line, a list of every part of the review shown: its number, how many files it carries (hover, or click the row, for their names), whether it is waiting, running, done, failed, skipped or cancelled, and how long it took. A failed part shows its error. The list is open while the review runs and folded once it has finished.
- Reviews of different merge requests run at the same time, as many per model as its **Reviews at once** setting allows; the parts of one review are still sent one after another. At most 20 reviews can be running or waiting.
- **Reviews running and waiting**: while any review runs or waits, the top bar of every page shows how many, for example "2 running · 1 waiting". Click it for the list over all merge requests: the merge request and version, the model, "Running · part 2 of 5" or "Waiting · 2nd in line", when it was asked for, a link that opens that merge request's AI tab, and **Cancel**. In a merge request the list is also the command "Reviews running and waiting" (F1).
- Every review is kept. **Review again** adds a new one; pick earlier ones in the list. A review that was running when the app stopped is marked interrupted and is not restarted by itself.
- A finding shows the file and line. Click it to jump there. **Make a draft** turns it into an ordinary draft on this computer, which you can edit, send or delete. **Dismiss** hides it.
- Nothing is posted to GitLab by a review. Only a draft you send is.
- If a line cannot be matched to GitLab's diff, the finding can only become a general draft.

### Chat with the model
The **Chat** tab on the right lets you ask the model about the code while you review: what a pattern does, whether there is a simpler way, what could break. Select lines in a diff or a file and press **a** (or **Ask AI** above the code), press **Ask about this** on an AI finding or a discussion, or just type. Enter sends, Shift+Enter starts a new line, and the round button stops an answer.

- What is sent: your question, everything shown as a chip above the box, and the conversation so far (earlier questions with their attachments, and the answers), and what the model reads by itself (see below). Nothing else. Remove a chip with ✕ before sending; **+** attaches the changes to the open file, the whole open file, or the diff of this version. Sent questions show their attachments; click one to see exactly what was sent.
- Unlike a review, this can send whole files and anything you attach, not only changed lines (AD-28). It goes to the model you pick under the box, so use only services your company allows.
- One attachment holds at most 200,000 characters, and the selected lines of one question at most 1 MB together (they are sent with it; files, diffs and comments are read by the app). A conversation too long to send at once is refused as a whole, never shortened: start a new chat.
- Conversations are kept on this computer per merge request, with the version each question was asked on, and are included in `--backup`. They are never sent to GitLab and hold no token or key. To delete one, choose it in the list at the top of the tab and press **Delete**; it is removed from the database at once.
- **Make a draft comment** turns an answer into an ordinary local draft (or an inline one, when the question had one selection ending on a line that takes a comment). It is posted only when you send it.
- The answer is shown as text with formatting; nothing in it is run or opened by itself. While it is written you see whether the model is waiting, thinking or answering, and the time against the model's time limit.
- While it answers, the model can read the version under review by itself: read a file, search the code, list a folder, and, when code navigation is on, find a definition or references (AD-29). Each step is a line between your question and the answer, such as "Read src/…/PaymentService.java (lines 1–73)" or "Searched "retry" — 12 matches", shown as it happens and kept with the answer; refusals show too. Click a read or a definition to open that file at that line. There is no approval per read, so what the model reads is sent to its service as well; **Stop** ends the answer at any moment.
- The app carries out every step, only on the commit being reviewed: nothing is run, written or fetched, and nothing outside the repository (or in `.git`) can be read. One answer may use at most 10 steps and read at most 200,000 characters; then the model has to answer. A follow-up question sends each earlier answer with a line naming its steps, not what was read.
- Tool calling must be turned on in the model service. vLLM, for example, needs `--enable-auto-tool-choice --tool-call-parser hermes` for Qwen3 models (other models need other parsers); other servers have their own settings. This depends on the server and the model, so check it with a question that needs a file. If the service refuses tools, the question is answered without them and the answer says so: attach files instead.

### Measuring review quality
`python -m review_workbench.evaluate` scores reviews against cases with known problems. It never contacts a model unless you run `run --live` with a request limit and confirm the address. It reads the model's key from `secrets.json` under `--home` and never prints it. See [AI_REVIEW_EVALUATION.md](AI_REVIEW_EVALUATION.md).

## Back up and clean up
```sh
./workbench --backup ~/review-backup.db      # drafts, progress and settings; safe while the app runs; holds no token
./workbench --cleanup                        # shows which downloaded repositories could be deleted
./workbench --cleanup --older-than 60 --yes  # deletes them; stop the app first
```
Cleanup only removes downloaded repositories. Drafts, viewed marks and settings are never removed, and a repository with drafts written on it is kept. To restore a backup, stop the app and copy the file to `~/.roz-lens/review.db`.

## Test
```sh
.venv/bin/python -m pytest
```
Browser tests use an installed Chrome or Chromium; set `RW_CHROMIUM=/path/to/chrome` if it is not found. They are skipped, and reported as skipped, without one.

## Change dependencies
Edit `pyproject.toml`, then `uv lock` and `uv export --locked --no-header --all-groups --format requirements-txt -o requirements.lock`. For the interface, use `npm install --save-exact`.

What changed: [CHANGELOG.md](CHANGELOG.md).

Specifications: `PRODUCT_SPEC.md`, `ARCHITECTURE.md`, `SECURITY_SPEC.md`, `UI_UX_SPEC.md`, `DECISIONS.md`, `ROADMAP.md`. Current plan: `M1A_PLAN.md`.
