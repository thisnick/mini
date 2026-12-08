#!/usr/bin/env bash
# Makes the key that signs this fork's firmware releases. The whole key stays
# on this computer; GitHub Actions gets only its signing subkey, as the
# RELEASE_SIGNING_KEY secret of the repository.
#
#   tools/fork/make_signing_key.sh [owner/repo]     (default thisnick/mini)
#
# A Mini accepts an update signed by an Ed25519 signing subkey of the release
# key (components/jetkvm_os_services/include/os_services_pgp.h), so the key is
# an Ed25519 primary key that only certifies, with an Ed25519 subkey that
# signs. Neither expires, and neither has a passphrase: the key lives in its
# own GnuPG home, readable by this user only. Back that directory up; a lost
# key means a new one, and a Mini trusts a new key only after a firmware
# install over the network.
#
# The public key is written to <gnupg home>/public.asc. Its fingerprint goes
# into components/jetkvm_ota/include/jetkvm_ota_signature.h.
set -euo pipefail

repo="${1:-thisnick/mini}"
home="${MINI_RELEASE_GNUPGHOME:-$HOME/.mini-release-gnupg}"
uid="$repo firmware releases"

fail() {
    echo "error: $*" >&2
    exit 1
}

command -v gpg >/dev/null 2>&1 || fail "gpg is not installed (brew install gnupg)"
command -v gh >/dev/null 2>&1 || fail "gh is not installed (brew install gh)"
gh auth status >/dev/null 2>&1 || fail "gh is not signed in (gh auth login)"
gh repo view "$repo" >/dev/null 2>&1 || fail "gh cannot open $repo"
[[ ! -e "$home" ]] || fail "$home exists and holds the key of an earlier run; move it away to make a new key"

mkdir -m 700 "$home"
export GNUPGHOME="$home"
quiet=(--batch --quiet --pinentry-mode loopback --passphrase '')

gpg "${quiet[@]}" --quick-gen-key "$uid" ed25519 cert never
fpr=$(gpg --list-keys --with-colons "$uid" | awk -F: '$1 == "fpr" {print $10; exit}')
[[ "$fpr" =~ ^[0-9A-F]{40}$ ]] || fail "unexpected fingerprint '$fpr'; a Mini reads version 4 keys only"
gpg "${quiet[@]}" --quick-add-key "$fpr" ed25519 sign never

# One subkey: Ed25519 (algorithm 22) and able to sign.
subkeys=$(gpg --list-keys --with-colons "$fpr" | awk -F: '$1 == "sub" && $4 == 22 && $12 ~ /s/' | wc -l)
[[ "$subkeys" -eq 1 ]] || fail "the key has no Ed25519 signing subkey"

gpg --armor --export "$fpr" > "$home/public.asc"
gpg "${quiet[@]}" --armor --export-secret-subkeys "$fpr" \
    | gh secret set RELEASE_SIGNING_KEY --repo "$repo"

echo
echo "Release key fingerprint: $fpr"
echo "Public key:              $home/public.asc"
echo "Whole key (back it up):  $home"
echo "The signing subkey is now the RELEASE_SIGNING_KEY secret of $repo."
