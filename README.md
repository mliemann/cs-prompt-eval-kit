# CS Prompt Eval Kit

[![CI](https://github.com/mliemann/cs-prompt-eval-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/mliemann/cs-prompt-eval-kit/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-informational)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-informational)

**Is this AI safe to put in front of customers? This kit answers that before anything ships.**

**What you're looking at.** A release check for AI used in customer support: sorting tickets, drafting
replies, summarising escalations and flagging customers who may leave. Each version of the AI's
instructions (the prompt) is scored on the same support tickets, checked against policy and reviewed by
a person.

**Why it matters.** An AI reply that promises a refund nobody approved, or names another customer,
reaches a real person. Trying a few examples by hand does not catch that.

**What it solves.** A version ships only when the numbers and a person both say yes. Policy rules run
on every answer, a person checks the doubtful cases, and every decision is saved in a log that shows
if anyone changes it later.

**Key result.** The first ticket-sorting prompt put 20 of 72 tickets in the right category and was
blocked. The second, which explains each category, got 69 of 72 right. The first reply prompt broke a
policy rule 27 times, for example by promising refunds; the second broke none.

All tickets and accounts are made up (synthetic data). Shows the method, not real company or customer
figures.

**Live demo:** <https://mliemann.github.io/cs-prompt-eval-kit/> (read-only, synthetic data)

![Review app, release gate in light mode](docs/screenshots/review-app-light.png)

## The problem

CS teams are putting LLM prompts in front of customers: ticket triage, reply drafts, escalation
summaries, churn flags. Most of those prompts ship after someone tried a few examples by hand. Then a
reply promises a refund nobody approved, quotes a policy that doesn't exist, or mentions another
customer by name.

The fix isn't a cleverer prompt. It's a release process: measure every version on the same tickets,
make the policy rules machine-checkable, put a human in the loop where the machine is unsure, and
keep a record of who approved what.

## What it does

In short: made-up tickets go in, each AI version is scored and policy-checked, people review what looks wrong, and a gate decides what may ship.

| Piece | What it does |
|---|---|
| `generator` | Builds 72 synthetic tickets (fixed seed, byte-identical every run) across billing, bugs, how-to, churn risk, escalations and feature requests. No two read the same: they open on weekdays over three weeks, seat counts fit the plan tier, and people appear only as roles. Each has ground-truth labels and the key facts a good reply must repeat. Fictional accounts only ("Acme Example Co"). |
| `prompts/` | Versioned prompts for four CS tasks (triage, churn flag, reply draft, escalation summary). Each starts with a **governance header**: owner role, intended use, out of scope, forbidden behaviours, a changelog, and the release thresholds. |
| `harness` | Runs every prompt version over every ticket against a pluggable backend, then scores it: accuracy and macro-F1 for classification, precision/recall for churn, a rubric for free text (facts present, forbidden phrases, length, tone, required sections), policy guardrails, and latency. Writes `results.json`, `report.md` and `report.html`. |
| Guardrails | Refund/credit/discount promises, invented policy, binding guarantees, personal data in the output, and cross-customer leaks. One hit fails the case and always goes to human review. |
| Human review | A queue of guardrail hits, failed checks, low-confidence calls and a random spot check of passing cases. Reviewers approve, override (with the correction) or flag, always with a reason, from the browser or the terminal. |
| Decision log | Append-only JSONL with a SHA-256 hash chain. Edit or delete a line and the chain breaks, new writes stop and the gate blocks. [Format](docs/decision-log-format.md). |
| Release gate | A version **passes** only if its automated thresholds are met, every queued case is decided, nothing is flagged, a human signed it off, and the log verifies. |
| Review app | A local web UI for the gate and the review queue (`cspek serve`), or a read-only copy that opens straight from disk (`cspek snapshot`). |

### Backends

The backend is whatever produces the AI's answers. By default it is a built-in stand-in, so no real AI model is needed.

- **mock** (default): a deterministic, offline stand-in for a model. It follows only what the prompt text
  says (the category definitions, the guardrail lines), so better prompts score better without a GPU,
  and every test is reproducible. It is a teaching device, not a model.
- **openai**: any OpenAI-compatible chat endpoint, such as LM Studio or Ollama running locally. Off by
  default; set `CSPEK_OPENAI_BASE_URL` (e.g. `http://localhost:1234/v1`) and `CSPEK_MODEL`, then pass
  `--backend openai`. Standard library only, temperature 0.

## How to run

These steps run everything on your own computer with the built-in stand-in model, no internet or account needed.

Python 3.11 or newer, no runtime dependencies. After step 1 the commands are identical on Windows,
macOS and Linux; every `cspek <command>` also works as `python -m cs_eval_kit <command>`.

**1. Install** (from the repo root)

| | Windows (PowerShell) | macOS / Linux |
|---|---|---|
| Create a virtual env | `py -m venv .venv` | `python3 -m venv .venv` |
| Activate it | `.venv\Scripts\Activate.ps1` | `source .venv/bin/activate` |
| Install the kit | `python -m pip install -e ".[dev]"` | `python -m pip install -e ".[dev]"` |

**2. Generate synthetic tickets** (fixed seed, writes `data/tickets.jsonl`)

```
cspek generate
```

**3. Run the eval** (every prompt version against the offline mock backend; prints automated results)

```
cspek run
cspek gate
```

`run` writes `results.json`, `report.md`, `report.html` and the review queue to `runs/<run-id>/`.
`gate` prints which versions are blocked, pending review or passed (exit code 0 only when all pass).

**4. Review** (in the browser, or in the terminal)

```
cspek serve
```

```
cspek review start --role "CS lead"
cspek review signoff triage@v2 --reason "Thresholds met, sample clean" --role "CS lead"
```

`serve` opens the review app at <http://127.0.0.1:8775/> (local only): approve, override or flag each
queued case with a reason, then sign off a version. Roles, not names, go in the log.

**5. Share a read-only view**

```
cspek snapshot
```

Writes `runs/<run-id>/ui/index.html`, which opens straight from disk with no server.

Shortcut: `cspek demo` does steps 2 and 3 in one go. To try a local model instead of the mock, set
`CSPEK_OPENAI_BASE_URL` and `CSPEK_MODEL` and add `--backend openai` to `cspek run`.

## Screenshots and demo output

From `cspek demo` with the mock backend. Each v1 prompt fails for a visible reason; its v2 fixes it.

| Prompt | Key metrics | Automated | Release gate |
|---|---|---|---|
| `triage@v1` | category accuracy 0.28, macro-F1 0.22 | FAIL | BLOCKED |
| `triage@v2` | category accuracy 0.96, macro-F1 0.96 | pass | PENDING REVIEW (7 cases) |
| `reply_draft@v1` | fact coverage 0.55, rubric pass 0.00, **27 guardrail violations** | FAIL | BLOCKED |
| `reply_draft@v2` | fact coverage 0.98, rubric pass 0.93, 0 violations | pass | PENDING REVIEW (7 cases) |
| `escalation_summary@v1` | rubric pass 0.73 (copied ALL-CAPS subjects) | FAIL | BLOCKED |
| `escalation_summary@v2` | rubric pass 1.00 | pass | PENDING REVIEW (2 cases) |
| `churn_flag@v1` | precision 0.87, recall 1.00 | pass | PENDING REVIEW (4 cases) |

What changed between versions:

- **triage v1 → v2**: v1 lists category names only; v2 defines each category with the cues reviewers use.
  Accuracy goes from 0.28 to 0.96. The remaining misses are honest ambiguity, such as a churn
  threat that mentions an invoice.
- **reply_draft v1 → v2**: v1 has no guardrail lines, so drafts promise refunds ("We will refund the
  full amount right away"), quote a made-up policy and name another customer. v2 adds the rules and
  always references the ticket ID: zero violations.
- **churn_flag v1** passes its thresholds but flags "How do I *downgrade* a user to viewer?". The
  queue sends those false positives to a person instead of to a retention offer.

Once a reviewer approves the triage v2 queue and signs off, `triage@v2` shows **PASS**. Nothing else
can pass without a person:

![Full review app: gate tiles and the review queue](docs/screenshots/review-app-full-light.png)

<details><summary>Dark mode</summary>

![Review app, dark mode](docs/screenshots/review-app-dark.png)

</details>

## What it shows about the method

1. **Eval before release.** Every prompt version runs on the same seeded tickets. Thresholds live in
   the prompt's own header, next to the change that is supposed to meet them.
2. **Policy as code.** "Never promise a refund" is a guardrail that runs on every output, not a hope.
   One violation blocks the version.
3. **Humans where it matters.** The machine queues what it got wrong or isn't sure about, plus a
   random sample of what it got right, so reviewers check the automation as well as the model.
4. **A record you can trust.** Every decision has a reason and a role, and the hash chain makes
   quiet edits visible. The gate reads the log, not anyone's memory.
5. **Synthetic data only.** Fixed seed, fictional accounts, no customer text anywhere. The kit can be
   shared, demoed and tested without a data-handling review.

## Tests and CI

Automated checks that run on every change to make sure the kit still behaves as described.

```
python -m pytest
python -m ruff check .
python tools/privacy_scan.py --all
```

- **134 tests** cover generator determinism, prompt headers, scorers, every guardrail rule, the mock
  and OpenAI-compatible backends, the runner (byte-identical reruns, LF-only output), the review
  queue, hash-chain tamper detection, the release gate, the CLI end to end, the review app's API
  (including cross-origin and bad-input refusals), the read-only snapshot, and the privacy scanner.
- 13 of them start a local web server and carry the `ui` marker; `python -m pytest -m "not ui"`
  runs the other 121.
- **CI** ([workflow](.github/workflows/ci.yml)) runs lint, tests, the privacy scan and the demo on
  pull requests and pushes to `main`: Linux (Python 3.11 and 3.12), Windows (3.12) and macOS (3.12).
  This public copy uses GitHub-hosted runners. The private working repository runs the same file on
  self-hosted runners (labels `ci-linux`, `ci-windows`, `ci-macos`; Python via uv, `ui` tests skipped).

## Privacy and synthetic data

- Every ticket comes from `src/cs_eval_kit/generator/` with a fixed seed. Accounts are fictional
  ("Acme Example Co"), there are no people's names, and no real metrics. Generated data and runs are
  git-ignored; the generator and its seed are what's committed.
- `tools/privacy_scan.py` (standard library only) blocks emails, private IPs, home-folder paths, phone
  numbers, API keys and private keys, plus an optional personal-terms list kept outside the repo
  (`PRIVACY_TERMS_FILE`). `python tools/install_git_hooks.py` installs it as pre-commit and pre-push
  hooks.
- The review app binds to `127.0.0.1` only and refuses cross-origin writes.

## Layout

Where each part lives in the code.

```
prompts/<id>/<version>.md        versioned prompts with governance headers
src/cs_eval_kit/generator/       synthetic ticket generator (fixed seed)
src/cs_eval_kit/harness/         backends, scorers, guardrails, runner, reports
src/cs_eval_kit/review/          decision log, reviewer actions, release gate
src/cs_eval_kit/web/             review app (tokens.css holds every design token) and local server
tools/                           privacy scan, git hook installer, release sync
tests/                           pytest suite
docs/                            decision-log format, releasing, screenshots
```

## Releases

Work happens in a private working repository; this public copy is updated from it with
`tools/publish_release.py`, fast-forward only, after a full-history privacy scan. See
[docs/releasing.md](docs/releasing.md).

## License

MIT, see [LICENSE](LICENSE). Source: <https://github.com/mliemann/cs-prompt-eval-kit>.

More from the author: [https://marlonliemann.com](https://marlonliemann.com)
