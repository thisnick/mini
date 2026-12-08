# Weekly upstream sync

The procedure that the weekly Claude Code cloud scheduled task follows on
`thisnick/mini`; a person can follow it too. `main` is upstream's main plus
the fork commits ([README.md](README.md)), kept as a straight line of commits
with no merges, so that each sync is a rebase.

## 1. Fetch

The scheduled task has both repositories attached, so that its GitHub proxy
lets it fetch upstream.

```bash
git fetch origin main
git fetch --no-tags https://github.com/jetkvm/mini \
    '+main:refs/remotes/upstream/main' '+refs/tags/release/*:refs/tags/release/*'
old=$(git rev-parse origin/main)
base=$(git merge-base origin/main upstream/main)
```

If `upstream/main` is an ancestor of `origin/main` already
(`git merge-base --is-ancestor upstream/main origin/main`), there is nothing
to do: report that and stop.

List what arrives (`git log --oneline $base..upstream/main`) and the fork
commits (`git log --oneline $base..origin/main`).

## 2. Rebase

```bash
git checkout -B main origin/main
git rebase upstream/main
```

At a conflict, read the upstream commits that changed the file
(`git log -p $base..upstream/main -- <file>`) and the fork commit being
replayed, then resolve so that upstream's behaviour stays as upstream wrote
it and the fork commit still does what its message says. Where upstream now
does what a fork commit did, keep upstream's version and drop the duplicate
part of the fork commit (or the whole commit, if nothing of it is left).
Never drop the fork commits that make releases: `tools/fork/`,
`.github/workflows/fork-release.yml`, and the firmware key and update server
in `components/jetkvm_ota/` (`JETKVM_OTA_FIRMWARE_KEY_FINGERPRINT`,
`JETKVM_OTA_FIRMWARE_KEYSERVER`, `JETKVM_OTA_DEFAULT_API_URL`).

If a conflict needs a decision about how a feature should behave, rather
than how to combine two changes, stop without pushing and report the
conflict and the options.

## 3. Check

- `git diff upstream/main main --stat` lists only the fork's changes.
- `grep -n 'JETKVM_OTA_FIRMWARE' components/jetkvm_ota/include/jetkvm_ota_signature.h components/jetkvm_ota/jetkvm_ota.c`
  still shows the fork key, its keyserver, and `fetch_release_keys` using them.
- The web UI: `cd frontend/jetkvm-ui && HUSKY=0 npm ci && npm run lint &&
  npm run build:device -- --outDir dist-p4` (node 22).
- The firmware's host tests, as the "Host tests" job of
  `.github/workflows/tests.yml` runs them, in a container of the image that
  `.github/ci/Dockerfile` builds (`docker build -t mini-ci .github/ci`,
  then mount the checkout and run that job's script; the real UI bundle from
  the step above can stand in for its placeholder page). Long commands go to
  the background.
- When a conflict touched firmware code, also build the image as
  `tools/fork/build_release.sh` does (`idf.py ... -DJETKVM_BOARD_VARIANT=wifi
  reconfigure build` in `espressif/idf:v6.0.2`), so that a compile error
  shows before the push.

The Tests workflow runs again after the push, and no release is made unless
it passes.

## 4. New upstream workflows

`git diff --name-status $base upstream/main -- .github/workflows` lists the
workflows upstream added or changed. `release-sync.yml` and
`release-notify.yml` are disabled in this repository's Actions settings. A
new workflow that reports to JetKVM's services, posts on issues, or needs
secrets this fork does not have must be disabled too: name it in the report,
so that it can be disabled at github.com/thisnick/mini/actions.

## 5. Push

```bash
git push --force-with-lease=main:$old origin main
```

The lease refuses the push if `main` moved since the fetch; fetch and start
again. Each released commit keeps a `fork-release/<version>` tag, so the
previous stack stays reachable.

## 6. Report

The upstream commits picked up, each conflict and how it was resolved, the
fork commits dropped or changed, the checks run with their results, and any
workflow to disable.
