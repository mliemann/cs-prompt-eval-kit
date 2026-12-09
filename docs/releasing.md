# Releasing

Two repositories, one history:

| Repository | Role |
|---|---|
| Private working repo (organisation) | All work: branches, pull requests, reviews, the self-hosted macOS runner. `main` here is the source of truth. |
| `github.com/mliemann/cs-prompt-eval-kit` | The public release copy readers see. It only ever receives fast-forwards of the working repo's `main`. Nobody commits to it directly. |

The same `.github/workflows/ci.yml` runs in both. The macOS job uses the organisation's self-hosted
runner only when the repository owner is that organisation; anywhere else it runs on GitHub-hosted
`macos-latest`. Linux and Windows always run on GitHub-hosted runners.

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

- Check that CI on the release copy's `main` is green on all jobs (macOS there runs on `macos-latest`).
- The owner reviews the README on the release copy. Changing its visibility is the owner's step.

## Planned: a live demo on GitHub Pages (not enabled)

The review app has a read-only mode that needs no server, which suits Pages:

1. A Pages workflow on the release copy runs `cspek demo` and then `cspek snapshot --out site`.
   That makes synthetic data only, and the snapshot embeds the run's state.
2. It uploads `site/` with `actions/upload-pages-artifact` and deploys with `actions/deploy-pages`.
3. The owner turns Pages on (Settings > Pages > Source: GitHub Actions) once the copy is public.

This is a plan only; no Pages workflow or setting exists yet.
