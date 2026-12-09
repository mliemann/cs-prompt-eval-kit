# Releasing

Two repositories, one history:

| Repository | Role |
|---|---|
| Private working repo (organisation) | All work: branches, pull requests, reviews, the self-hosted CI runners. `main` here is the source of truth. |
| `github.com/mliemann/cs-prompt-eval-kit` | The public release copy readers see. It only ever receives fast-forwards of the working repo's `main`. Nobody commits to it directly. |

The same `.github/workflows/ci.yml` runs in both. When the repository owner is the organisation,
every job runs on its self-hosted runners (`ci-linux`, `ci-windows`, `ci-macos`) and fork pull requests
are skipped; anywhere else, including the release copy, every job runs on GitHub-hosted runners
(`ubuntu-latest`, `windows-latest`, `macos-latest`).

## Publishing a release

From an up-to-date clone of the working repo, on any OS:

```
git switch main
git pull --ff-only
python tools/publish_release.py            # dry run: checks everything, pushes nothing
python tools/publish_release.py --push     # push main to the release copy
```

To publish a tag as well, create it on `main` first and pass it along:

```
git tag v0.1.0 main
python tools/publish_release.py --push --tag v0.1.0
```

Set `PRIVACY_TERMS_FILE` to the personal-terms list (kept outside the repository), or pass `--terms`.
The target defaults to `https://github.com/mliemann/cs-prompt-eval-kit.git`; pass another URL as the
first argument to use SSH or a different copy.

### What the script checks before anything is pushed

1. It fetches `origin/main`. The local `main` must equal it exactly, and the working tree must be clean.
2. It runs the full-history privacy scan (`tools/privacy_scan.py --history --require-terms`), so a
   missing terms list also refuses.
3. Every commit's author and committer email on `main` must be the owner's GitHub no-reply address
   or `noreply@github.com` (GitHub's committer for merges made in the web UI). Override with
   `--allow-email` (repeatable).
4. The release copy's `main` must be an ancestor of the local `main` (or not exist yet, for the first
   push), so the push is a fast-forward. If the copy has diverged, the script stops and says so.
5. A tag passed with `--tag` must point at `main`.

It never force-pushes. Exit codes: `0` ok (pushed, up to date, or dry run), `1` refused or a git step
failed (the reason is printed), `2` usage error.

## After publishing

- Check that CI on the release copy's `main` is green on all jobs (all jobs there run on GitHub-hosted runners).
- The owner reviews the README on the release copy. Changing its visibility is the owner's step.

## Live demo on GitHub Pages

`.github/workflows/pages.yml` publishes the read-only review app to
<https://mliemann.github.io/cs-prompt-eval-kit/>. It runs only in the release copy (the working repo
skips it), on pushes to `main` and on manual dispatch:

1. It runs `cspek demo` (synthetic seed, mock backend) and records one illustrative review as
   "Demo reviewer", so the page shows every gate state: passed, pending review and blocked.
2. It runs `cspek snapshot --out _site`, a static page with relative asset paths and the run's
   state embedded, so it works under `/cs-prompt-eval-kit/` and can be embedded in another site.
   Read-only mode shows a "Demo on synthetic data, read-only" banner.
3. It deploys with `actions/upload-pages-artifact` and `actions/deploy-pages`.

**Pages is turned on only after the release copy is public**: Settings > Pages > Source: GitHub
Actions. Until then the workflow builds the demo, notes that Pages is off, and skips the deploy, so
the run stays green. After turning Pages on, sync once more (or run the workflow by hand) to deploy.
