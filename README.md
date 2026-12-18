# Review Workbench (roz-lens)
A personal code review workbench for self-hosted GitLab. It runs on your computer only and, reads from GitLab. With an `api` token it can also send your comments and replies, resolve discussions, and edit or delete your own comments, each only when you press the button for it. Drafts stay on this machine until you send them.

## Set up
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
./workbench --demo                 # built-in synthetic data, contacts no server
./workbench --demo-new-revision    # the same, after a colleague pushed a new commit to !42
./workbench                        # your GitLab, with a read_api token
```
Open the address it prints and enter the access code from the terminal. Data is kept in `~/.review-workbench` (change with `--home`).

## Back up and clean up
```sh
./workbench --backup ~/review-backup.db      # drafts, progress and settings; safe while the app runs; holds no token
./workbench --cleanup                        # shows which downloaded repositories could be deleted
./workbench --cleanup --older-than 60 --yes  # deletes them; stop the app first
```
Cleanup only removes downloaded repositories. Drafts, viewed marks and settings are never removed, and a repository with drafts written on it is kept. To restore a backup, stop the app and copy the file to `~/.review-workbench/review.db`.

## Test
```sh
.venv/bin/python -m pytest
```
Browser tests use an installed Chrome or Chromium; set `RW_CHROMIUM=/path/to/chrome` if it is not found. They are skipped, and reported as skipped, without one.

## Change dependencies
Edit `pyproject.toml`, then `uv lock` and `uv export --locked --no-header --all-groups --format requirements-txt -o requirements.lock`. For the interface, use `npm install --save-exact`.

Specifications: `PRODUCT_SPEC.md`, `ARCHITECTURE.md`, `SECURITY_SPEC.md`, `UI_UX_SPEC.md`, `DECISIONS.md`, `ROADMAP.md`. Current plan: `M1A_PLAN.md`.
