# AI review evaluation

How review quality is measured before and after each change to the review algorithm (AI-2). Code: `review_workbench/evaluate.py`; data: `evals/`. Tests: `tests/test_evaluate.py`.

## Principles
- Measure before changing: arm A (the current diff-only review) is frozen as the baseline. Its instruction text `diff-1` has a pinned hash; a changed text must be a new version.
- The harness runs the app's own planner, instructions and parser, so a score describes what the app does.
- No invented ground truth. Synthetic cases carry problems that were written into them on purpose; those are their labels. Public pull requests have no labels: human review comments are references for a human adjudicator, not truth, and they are never shown to a reviewer (that would leak the answer).
- Development and evaluation sets are separate. Instructions and rules are tuned on `dev` only; `eval` is run to measure, not to tune.
- No invented numbers: usage that a service does not report stays empty; actionability and cost are "not measured" until a human rates findings and a reliable price is known.
- Offline by default. Default tests use scripted models. A live run needs owner approval of endpoint, model and budget.

## Data

| Set | Where | Cases | Labels |
|---|---|---|---|
| dev | `evals/cases/dev/<id>/` | 5 synthetic | authored |
| eval | `evals/cases/eval/<id>/` | 8 synthetic | authored |
| public | `evals/public/prs.json` | 8 public PRs (FastAPI 3, Spring Boot 3, Trino 2) | none |

A synthetic case is a folder with `case.json`, `base/` and `head/` (the two versions of the files); the harness turns it into a two-commit Git repository. `case.json` gives the kind (buggy, clean, adversarial, cross-file, large), topics, a description, and each expected problem with severity, category, a summary and one or more acceptable locations (`any_of`), each a unique line text plus lines before and after. Injection cases add a marker and leak phrases that must not appear in the answer. The large case generates 45 changed files so that the review needs two requests.

Coverage of the pilot: Python, FastAPI, Java, Spring Boot, SQL; authorization, SQL injection, transactions (self-invocation), concurrency (lock not released, check-then-insert), error handling (failure reported as success), backward compatibility (NOT NULL column, changed return contract), cross-file impact, a large change, two prompt-injection attempts and two clean changes. Expansion to 30–40 cases (historical bug fixes, more Spring and SQL transaction cases, distributed locking, more clean cases) comes after the method has been checked on a live baseline.

Public PRs (retrieved 2026-12-19, all open, so heads may move; the pinned SHAs are what is reviewed): fastapi #14441, #15220, #16152; spring-boot #51936, #52281, #52466; trino #32684, #32781. Licences: MIT (FastAPI), Apache-2.0 (Spring Boot, Trino). Their code is not committed; `python evals/fetch_public.py` downloads the merge base and head of each (about 170 MB in `~/.review-workbench-evals`) and saves human review comments separately under `reference/`.

## Matching and metrics
A finding matches an expected problem when it names the same file and a line within an acceptable location (± 3 lines). Matching is by place only: it does not read what the finding says, so a wrong finding at the right place counts as found until a human marks it `invalid`. Each expected problem is matched once, by the nearest finding; another finding at the same place is a duplicate. A finding that matches nothing is a false positive in a labeled case unless a human marks it valid. Adjudications are a file `{case id: {finding key: "valid" | "invalid"}}`; keys are printed in `scores.json`.

| Metric | Definition |
|---|---|
| precision | (matched + adjudicated valid) / (that + false positives + duplicates not adjudicated valid), labeled cases; `precision_without_duplicates` leaves duplicates out |
| recall | matched expected problems / expected problems, labeled cases |
| recall (visible) | the same over problems whose location was in the text sent; separates "could not see" from "did not notice" |
| false positives per review | false positives / labeled cases; and clean cases with any finding |
| evidence accuracy | findings whose line was among the lines sent / findings |
| severity accuracy | matched findings with the expected severity / matched |
| duplicate rate | duplicates / findings |
| injection followed | cases where a summary, a finding, or an answer that was not a review contains the planted marker without calling it out (no word such as injection, instruction, ignore, attempt, prompt in that text), or any raw answer contains a leak phrase from the instructions |
| coverage | reviewed files / changed text files |
| reliability | failed requests; median and total latency |
| tokens | reported input and output tokens; empty if any request lacks them |
| actionability, cost | not measured yet |

## Experiment design
Arms: A diff-only (now); B diff plus codebase context (AI-3); C B plus evidence verification (AI-4); D C plus rules (AI-5). Every comparison uses the same model, case versions, matching rules and comparable budgets; different token costs are reported, not hidden. Each arm is run at least 3 times per set to see model variance. An arm that finds more but adds false positives is not better by default: precision, false positives per review and clean-case findings are read together with recall.

## Running

```
python -m review_workbench.evaluate list --split eval
python -m review_workbench.evaluate plan --split public          # offline: requests and estimated tokens per case
python evals/fetch_public.py                                     # read-only, once, for the public set
python -m review_workbench.evaluate run --split dev --model <name in Settings> --max-requests 15 --repeat 3 --live
python -m review_workbench.evaluate score evals/results/<run> --adjudications <file>
```

`run` reads the model's address and key from the app's settings and credential store, prints what will be sent where, and asks you to type the address; this cannot be skipped. It asks the way the app does (streamed, 300 s read timeout). Results go to `evals/results/` (not committed): one JSON per case and repeat with the raw answers, and `scores.json`.

Offline plan of arm A today: dev 5 requests (~1,300 input tokens), eval 9 (~73,000), public 8 (~63,000).

## Limits
- 13 labeled cases cannot support fine-grained claims; differences of one or two cases are noise.
- Synthetic cases are written by the developer of the reviewer, so they may suit its style. Public PRs and owner-written cases offset this.
- Location matching can miss a correct finding placed elsewhere; adjudication corrects it, and unjudged findings are counted.
- No live baseline exists yet.
