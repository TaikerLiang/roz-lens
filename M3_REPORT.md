# M3 report: code navigation
Date: 2026-12-19. Status: **verified on this Mac with synthetic code, not accepted.** Built ahead of company validation on your instruction (AD-15). It is off by default and has not run on Ubuntu.

## What you can do
Start with `./workbench --navigation` (see README for Java). In a Python or Java file:

| Action | How |
|---|---|
| Go to definition | F12, or Ctrl/Cmd + click |
| Find references | Shift + F12 |
| Find callers | Shift + Alt + H |
| Type and documentation | Hold the pointer over a name |
| Outline of a file | Whole-file view → Outline |
| Find a class, function or method | Search → Python symbols / Java symbols |

Navigation works on the new side of a diff and in the whole-file view. It is not offered on the old side, or in a single-commit diff, because the server reads the latest version of the merge request.

## How it is kept safe
- A language server runs only inside the sandbox: it reads a copy of one commit, writes to its own folder, and has no network.
- At start the app runs a small program in the sandbox that tries to read a file outside, write to the copy and open a network connection. Navigation turns on only if all three fail. A test confirms that the check notices an unconfined program.
- The Java server never receives build files (Maven, Gradle, wrappers), and importing, building and downloading are turned off.
- The copy contains regular files only. Links are left out.
- The browser can ask six fixed questions. It cannot send anything else to a language server.

## Results
| Check | Result |
|---|---|
| Whole suite, Mac | 144 passed, including Python and Java navigation |
| Navigation tests repeated 3 times | 4 passed each time |
| Whole suite, Ubuntu 24.04 container | 118 passed, 26 skipped (22 need a browser, 4 need a sandbox) |
| Hostile project (build scripts, `setup.py`, `conftest.py`, `sitecustomize.py`, a config pointing outside, a link to `/etc/hosts`) | Nothing ran, the copy was not written to, no process was left behind |
| Blocked network | The Java server tried to download Gradle version information and was refused |
| Start-up, small synthetic project | Python 0.3 s, Java about 10 s |

Servers used: Pyright 1.1.414 from npm (pinned, in the lockfile); Eclipse JDT language server from the Java extension already installed on this Mac, with its bundled Java runtime and OpenJDK 21 as the project JDK. Nothing was downloaded outside npm.

## A problem found and fixed
The Python server answered before it had finished reading the project, so the first "find references" returned only part of the list. The app now waits for the server to report that it has found all source files before asking anything. A test covers this.

## Not verified, and limits
- **Ubuntu sandbox.** The bubblewrap path is written but has never run. In the container the self-test failed and navigation stayed off, which is the intended behaviour. This is the main open item.
- **Java libraries.** Without build files, types from Spring and other libraries are unresolved. Navigation inside the project and the JDK works. An approved source of jars would be needed to improve this.
- **Java server and runtime** are not provided by this repository. On the company machine they need an approved source (blocker LSP-B in the M0.1 report).
- **Large repositories.** Measured once on a synthetic Python project of 20,000 small files: first answer 6.5 s (copy, start and reading the project), a second definition under 0.1 s, references across the whole project 5.9 s, server memory about 1.1 GB. Java was not measured at size. Each version and language keeps a full copy of the code on disk until `--cleanup`, and the copy passes through memory once.
- **Long lists** are cut at 500 results, and the list says so.
- **Java results just after start.** For 20 seconds after the Java server reports ready, an empty answer is asked again. After that an empty answer is shown as empty.
- **Memory.** On macOS only the Java heap (1 GB) and the Python server heap (2 GB) are limited. On Ubuntu the sandbox also sets a hard limit.
- Not built: rename, completion, diagnostics, go to implementation or type definition, outgoing calls, and further keyboard navigation.

## Different from the plan
- No WebSocket channel to the language server. The local API offers six named questions instead, in line with "no generic proxy".
- Ahead of AD-5's condition (isolation suite on the company Ubuntu machine). The feature is off by default and checks the sandbox itself, but that check is smaller than the suite.

## Still waiting for you
1. Verify comment writes on `TaikerLiang/tk-mentor` !1 (M1b).
2. Company Ubuntu and GitLab validation (M1a and M1b Stage 2), now also the isolation suite before turning navigation on there.
3. Decide how AI is connected (CLI or API). M2's AI part and M4 depend on it.
