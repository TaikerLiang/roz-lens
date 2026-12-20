"""Downloads the public pull requests listed in evals/public/prs.json into a cache outside the repository, for the evaluation (AI-2).

Read-only by construction: GitHub is reached without any credential, the HTTP helper sends GET to one host only, and Git only fetches.
Nothing is ever posted, pushed or created anywhere. Human review comments are saved apart from the code, as references for adjudication;
the evaluation never gives them to a reviewer.

    python evals/fetch_public.py [--cache DIR] [case id ...]
"""
import argparse
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

MANIFEST = Path(__file__).parent / "public" / "prs.json"
CACHE = Path.home() / ".review-workbench-evals"
API, GIT = "api.github.com", "https://github.com/{repo}.git"
SECRETS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GIT_ASKPASS", "SSH_ASKPASS", "SSH_AUTH_SOCK")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def get(path, query=None):
    """One GET to the GitHub API, without credentials. Nothing else can be sent from here."""
    url = f"https://{API}{path}" + ("?" + urllib.parse.urlencode(query) if query else "")
    if urllib.parse.urlsplit(url).hostname != API:
        raise ValueError("only the GitHub API is read")
    request = urllib.request.Request(url, method="GET", headers={"Accept": "application/vnd.github+json", "User-Agent": "review-eval"})
    with urllib.request.build_opener(_NoRedirect).open(request, timeout=60) as r:
        return json.load(r)


def pages(path):
    out, page = [], 1
    while True:
        batch = get(path, {"per_page": 100, "page": page})
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def git(*args, cwd=None):
    """Git with no credential of any kind and only https; used here to init and fetch."""
    env = {k: v for k, v in os.environ.items() if k not in SECRETS and not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    harden = ["-c", "credential.helper=", "-c", "protocol.allow=never", "-c", "protocol.https.allow=always", "-c", f"core.hooksPath={os.devnull}", "-c", "protocol.version=2"]
    return subprocess.run(["git", *harden, *args], cwd=cwd, env=env, check=True, capture_output=True, text=True, timeout=1800).stdout


def fetch(case, cache):
    repo = cache / "repos" / (case["repo"].replace("/", "__") + ".git")
    if not repo.exists():
        git("init", "--bare", "-q", str(repo))
    wanted = [case["merge_base"], case["head_sha"]]
    missing = [sha for sha in wanted if subprocess.run(["git", "-C", str(repo), "cat-file", "-e", sha + "^{commit}"], capture_output=True).returncode]
    if missing:
        git("-C", str(repo), "fetch", "--no-tags", "--depth=1", "--quiet", GIT.format(repo=case["repo"]), *missing)
    for sha in wanted:
        git("-C", str(repo), "cat-file", "-e", sha + "^{commit}")
    reference = cache / "reference" / (case["id"] + ".json")
    if not reference.exists():
        base = f"/repos/{case['repo']}"
        data = dict(review_comments=pages(f"{base}/pulls/{case['number']}/comments"), reviews=pages(f"{base}/pulls/{case['number']}/reviews"),
                    conversation=pages(f"{base}/issues/{case['number']}/comments"))
        reference.parent.mkdir(parents=True, exist_ok=True)
        reference.write_text(json.dumps(data, indent=1))
    return repo


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--cache", type=Path, default=CACHE)
    p.add_argument("ids", nargs="*")
    a = p.parse_args(argv)
    cases = json.loads(MANIFEST.read_text())["cases"]
    unknown = set(a.ids) - {c["id"] for c in cases}
    if unknown:
        sys.exit(f"Unknown cases: {', '.join(sorted(unknown))}")
    for case in cases:
        if not a.ids or case["id"] in a.ids:
            print(f"{case['id']}: ", end="", flush=True)
            try:
                print(fetch(case, a.cache.expanduser()))
            except (subprocess.CalledProcessError, OSError, ValueError) as e:
                print(f"failed: {getattr(e, 'stderr', '') or e}")


if __name__ == "__main__":
    main()
