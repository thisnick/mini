# This fork

`thisnick/mini` is [jetkvm/mini](https://github.com/jetkvm/mini) with a short
stack of fork commits on top of upstream's main:

- an Android mouse mode (a pen) and an iPad mouse mode;
- firmware updates checked against this fork's signing key and read from this
  fork's update feed;
- this directory and `.github/workflows/fork-release.yml`, which build the
  releases.

## Staying current with upstream

Once a week a Claude Code cloud scheduled task rebases the fork commits onto
upstream's main and force-pushes `main`; [SYNC.md](SYNC.md) is its procedure,
which a person can follow too. Each released commit keeps a
`fork-release/<version>` tag, so an earlier stack stays reachable after a
rebase.

## Releases

When the Tests workflow passes on `main`, `fork-release.yml`:

1. names the version: the next patch after the newest upstream release in the
   history, then the build time, as in `0.5.25-fork.202612081530`;
2. builds the Mini W image (board variant `wifi`, SKU `jetkvm-mini-wireless`)
   with [build_release.sh](build_release.sh), checks it and signs it;
3. publishes a GitHub release `fork-release/<version>` with the images;
4. replaces the `updates` branch with the update feed of that release.

Upstream's `release-sync` and `release-notify` workflows report releases to
JetKVM's services and comment on issues; they are disabled in this
repository's Actions settings.

## The update feed

A Mini asks `<update server>/releases?deviceId=…&sku=…` for the latest
version. Here the update server is

    https://raw.githubusercontent.com/thisnick/mini/updates

which serves the `releases` file of the `updates` branch whatever the query
says, and the images straight from the branch: a Mini's downloader follows no
redirect, so GitHub release downloads would not work. The firmware's default
update server is this URL (`JETKVM_OTA_DEFAULT_API_URL`).

A Mini installs a version only with a signature from this fork's key: the key
whose fingerprint `JETKVM_OTA_FIRMWARE_KEY_FINGERPRINT` names, fetched from
`keyserver/<fingerprint>` on the same branch. That holds for a prerelease
version like the fork's as long as the Mini's include-prerelease setting is
off; with it on, the firmware skips the check. OS Services packages are still
checked against the JetKVM release key.

## The signing key

[make_signing_key.sh](make_signing_key.sh) makes it once: an Ed25519 key
that stays in `~/.mini-release-gnupg` on the computer that ran it, and whose
signing subkey becomes the `RELEASE_SIGNING_KEY` Actions secret. A new key
means a new fingerprint in the firmware, which a Mini running the old
firmware will not trust: install that first release over the network.

## Moving a Mini to this fork

Once, over the local network: install a fork release's `jetkvm-mini.bin`,
then set the update server to the feed URL above (`setUpdateApiUrl`; a Mini
that ever saved its update settings keeps the URL it saved, so the new
default alone does not move it) and turn auto-update on. From then on the
Mini checks the feed every hour.
