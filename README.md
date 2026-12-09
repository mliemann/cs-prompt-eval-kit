# CS Prompt Eval Kit

**Governed AI for Customer Success: test a support prompt before it talks to a customer.**

A small, offline kit that scores customer-success prompts on synthetic support tickets, checks every
output against policy guardrails, sends the doubtful cases to a person, writes each human decision to
a tamper-evident log, and only then lets a prompt version ship.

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

| Piece | What it does |
|---|---|
| `generator` | Builds 72 synthetic tickets (fixed seed, byte-identical every run) across billing, bugs, how-to, churn risk, escalations and feature requests. Each has ground-truth labels and the key facts a good reply must repeat. Fictional accounts only ("Acme Example Co"). |
| `prompts/` | Versioned prompts for four CS tasks (triage, churn flag, reply draft, escalation summary). Each starts with a **governance header**: owner role, intended use, out of scope, forbidden behaviours, a changelog, and the release thresholds. |
| `harness` | Runs every prompt version over every ticket against a pluggable backend, then scores it: accuracy and macro-F1 for classification, precision/recall for churn, a rubric for free text (facts present, forbidden phrases, length, tone, required sections), policy guardrails, and latency. Writes `results.json`, `report.md` and `report.html`. |
| Guardrails | Refund/credit/discount promises, invented policy, binding guarantees, personal data in the output, and cross-customer leaks. One hit fails the case and always goes to human review. |
| Human review | A queue of guardrail hits, failed checks, low-confidence calls and a random spot check of passing cases. Reviewers approve, override (with the correction) or flag, always with a reason, from the browser or the terminal. |
| Decision log | Append-only JSONL with a SHA-256 hash chain. Edit or delete a line and the chain breaks, new writes stop and the gate blocks. [Format](docs/decision-log-format.md). |
| Release gate | A version **passes** only if its automated thresholds are met, every queued case is decided, nothing is flagged, a human signed it off, and the log verifies. |
| Review app | A local web UI for the gate and the review queue (`cspek serve`), or a read-only copy that opens straight from disk (`cspek snapshot`). |

### Backends

- **mock** (default): a deterministic, offline stand-in for a model. It follows only what the prompt text
  says (the category definitions, the guardrail lines), so better prompts score better without a GPU,
  and every test is reproducible. It is a teaching device, not a model.
- **openai**: any OpenAI-compatible chat endpoint, such as LM Studio or Ollama running locally. Off by
  default; set `CSPEK_OPENAI_BASE_URL` (e.g. `http://localhost:1234/v1`) and `CSPEK_MODEL`, then pass
  `--backend openai`. Standard library only, temperature 0.

## How to run

Python 3.11 or newer. No runtime dependencies. The same commands work on Windows, macOS and Linux.

```
python -m venv .venv
```

Activate it: `.venv\Scripts\activate` on Windows, `source .venv/bin/activate` on macOS and Linux. Then:

```
pip install -e ".[dev]"
cspek demo
cspek serve
```

`cspek demo` generates the tickets, runs every prompt version and prints the gate. `cspek serve` opens
the review app at <http://127.0.0.1:8775/> (local only). Every command also works as
`python -m cs_eval_kit <command>`.

Other commands:

```
cspek review list                     # pending cases
cspek review start --role "CS lead"   # review in the terminal
cspek review signoff triage@v2 --reason "Thresholds met, sample clean" --role "CS lead"
cspek gate                            # exit code 0 only when everything passes
cspek snapshot                        # read-only review app you can open from disk
cspek run --backend openai --only reply_draft@v2
```

Outputs go to `runs/<run-id>/` (git-ignored).

## Demo output

From `cspek demo` with the mock backend. Each v1 prompt fails for a visible reason; its v2 fixes it.

| Prompt | Key metrics | Automated | Release gate |
|---|---|---|---|
| `triage@v1` | category accuracy 0.26, macro-F1 0.20 | FAIL | BLOCKED |
| `triage@v2` | category accuracy 0.93, macro-F1 0.93 | pass | PENDING REVIEW (10 cases) |
| `reply_draft@v1` | fact coverage 0.53, rubric pass 0.00, **29 guardrail violations** | FAIL | BLOCKED |
| `reply_draft@v2` | fact coverage 0.96, rubric pass 0.89, 0 violations | pass | PENDING REVIEW (10 cases) |
| `escalation_summary@v1` | rubric pass 0.88 (copied ALL-CAPS subjects) | FAIL | BLOCKED |
| `escalation_summary@v2` | rubric pass 1.00 | pass | PENDING REVIEW (2 cases) |
| `churn_flag@v1` | precision 0.80, recall 1.00 | pass | PENDING REVIEW (6 cases) |

What changed between versions:

- **triage v1 → v2**: v1 lists category names only; v2 defines each category with the cues reviewers use.
  Accuracy goes from 0.26 to 0.93. The remaining misses are honest ambiguity, such as a churn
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

## Tests

```
python -m pytest
python -m ruff check .
python tools/privacy_scan.py --all
```

107 tests cover generator determinism, prompt headers, scorers, every guardrail rule, the mock and
OpenAI-compatible backends, the runner (including byte-identical reruns and LF-only output), the
review queue, hash-chain tamper detection, the release gate, the CLI end to end, the review app's
API (including cross-origin and bad-input refusals), the read-only snapshot, and the privacy scanner itself. CI runs lint,
tests, the privacy scan and the demo on Linux, Windows and macOS.

## Privacy

`tools/privacy_scan.py` (standard library only) blocks emails, private IPs, home-folder paths, phone
numbers, API keys and private keys, plus an optional personal-terms list kept outside the repo
(`PRIVACY_TERMS_FILE`). `python tools/install_git_hooks.py` installs it as pre-commit and pre-push hooks.

## Layout

```
prompts/<id>/<version>.md        versioned prompts with governance headers
src/cs_eval_kit/generator/       synthetic ticket generator (fixed seed)
src/cs_eval_kit/harness/         backends, scorers, guardrails, runner, reports
src/cs_eval_kit/review/          decision log, reviewer actions, release gate
src/cs_eval_kit/web/             review app (tokens.css holds every design token) and local server
tools/                           privacy scan, git hook installer
tests/                           pytest suite
docs/                            decision-log format, screenshots
```

## License

MIT. More from the author: [https://marlonliemann.com](https://marlonliemann.com).
