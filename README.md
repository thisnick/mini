# Update feed

The firmware update feed of this fork, written by tools/fork/build_release.sh
on the main branch. A JetKVM Mini whose update server is

    https://raw.githubusercontent.com/thisnick/mini/updates

reads `releases` for the latest version (0.5.26-fork.202612171751), downloads its image, and
checks its signature against the key in `keyserver/`. Each release replaces
this branch.
