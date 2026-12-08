#!/usr/bin/env bash
# Builds, checks, signs and stages one release of this fork for the JetKVM
# Mini W (board variant wifi, SKU jetkvm-mini-wireless).
# .github/workflows/fork-release.yml runs it; it also runs on a Mac or a Linux
# machine with docker, node 22, python3 and gpg.
#
#   tools/fork/build_release.sh <version> <feed URL> <output directory>
#
# <feed URL> is where the update feed will be served, the URL a Mini's
# update server setting names (JETKVM_OTA_DEFAULT_API_URL). The output:
#
#   <out>/feed/releases                       what a Mini's update check reads
#   <out>/feed/keyserver/<fingerprint>        the public release key
#   <out>/feed/<version>/jetkvm-mini.bin      the over-the-air image, with
#                       jetkvm-mini.bin.sig   its detached signature and
#                       jetkvm-mini.bin.sha256  its hash
#   <out>/github/                             the GitHub release's files
#
# The image is signed with the key whose fingerprint
# components/jetkvm_ota/include/jetkvm_ota_signature.h names as
# JETKVM_OTA_FIRMWARE_KEY_FINGERPRINT; its signing subkey must be in the GnuPG
# keyring. UNSIGNED=1 builds and stages without a signature, for a trial run;
# a Mini refuses such a feed.
set -euo pipefail

fail() {
    echo "error: $*" >&2
    exit 1
}

[[ $# -eq 3 ]] || fail "usage: $0 <version> <feed URL> <output directory>"
version="$1"
feed_url="${2%/}"
out="$3"
unsigned="${UNSIGNED:-0}"

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
idf_image=espressif/idf:v6.0.2
variant=wifi
sku=jetkvm-mini-wireless
build_dir="$repo_root/build-fork-release"
ui_dir="$repo_root/frontend/jetkvm-ui"

# esp_app_desc_t holds the version in 32 bytes, its NUL included.
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]] || fail "'$version' is not a version"
(( ${#version} <= 31 )) || fail "'$version' is longer than 31 characters"
[[ "$feed_url" =~ ^https://[^?#@\ ]+$ ]] || fail "'$feed_url' is not an https URL without a query"

fpr=$(sed -n 's/^#define JETKVM_OTA_FIRMWARE_KEY_FINGERPRINT "\([0-9A-F]\{40\}\)"$/\1/p' \
    "$repo_root/components/jetkvm_ota/include/jetkvm_ota_signature.h")
[[ -n "$fpr" ]] || fail "jetkvm_ota_signature.h names no JETKVM_OTA_FIRMWARE_KEY_FINGERPRINT"
if [[ "$unsigned" != 1 ]]; then
    [[ "$fpr" != 0000000000000000000000000000000000000000 ]] \
        || fail "JETKVM_OTA_FIRMWARE_KEY_FINGERPRINT is still the placeholder; run tools/fork/make_signing_key.sh"
    gpg --list-secret-keys "$fpr" >/dev/null 2>&1 \
        || fail "the GnuPG keyring has no secret key for $fpr"
fi

# --- build ------------------------------------------------------------------

# The container sees the repository at its host path, so that a git worktree
# can resolve its .git file back to the main checkout.
git_common=$(cd "$repo_root" && git rev-parse --path-format=absolute --git-common-dir)
main_checkout=$(cd "$git_common/.." && pwd)
mounts=(-v "$repo_root:$repo_root")
[[ "$main_checkout" == "$repo_root" ]] || mounts+=(-v "$main_checkout:$main_checkout")

in_idf() {
    docker run --rm "${mounts[@]}" -w "$repo_root" -e HOME=/tmp \
        -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0='*' \
        "$idf_image" "$@"
}

# The release build's flags (tools/release_r2.sh idf_build). An existing
# sdkconfig wins over the defaults files, so the build directory starts empty.
idf_build() {
    in_idf idf.py -B "$build_dir" -DSDKCONFIG="$build_dir/sdkconfig" \
        -DJETKVM_BOARD_VARIANT="$variant" -DPROJECT_VER="$version" \
        -DJETKVM_WIFI_SETUP_LOG_CODE=0 -DJETKVM_MOCK_CLOUD_JWKS_URL= reconfigure build
}

echo ">> building the web UI"
if [[ ! -d "$ui_dir/node_modules" ]]; then
    (cd "$ui_dir" && HUSKY=0 npm ci)
fi
(cd "$ui_dir" && npm run build:device -- --outDir dist-p4)

echo ">> building $variant ($sku) at $version"
in_idf rm -rf "$build_dir"
mkdir -p "$build_dir"
log="$build_dir/release-build.log"
if ! idf_build 2>&1 | tee "$log"; then
    # A fresh build directory generates its sdkconfig before the TinyUSB
    # patch applies; CMake removes that sdkconfig and asks for one more run.
    grep -q "Run the build again" "$log" || fail "the firmware build failed"
    echo ">> configure regenerated sdkconfig; building again"
    idf_build 2>&1 | tee "$log" || fail "the firmware build failed"
fi

# --- checks -----------------------------------------------------------------

image="$build_dir/jetkvm-mini.bin"
full_image="$build_dir/jetkvm-mini-full.bin"
[[ -f "$image" && -f "$full_image" ]] || fail "the build made no jetkvm-mini.bin or jetkvm-mini-full.bin"

differences=$(python3 "$repo_root/tools/release_config.py" "$repo_root" "$build_dir" "$variant" wifi ethernet) \
    || fail "$build_dir does not hold the release configuration:"$'\n'"$differences"

app_slot_size=$(awk -F'[ ,]+' '$1 == "ota_0" {print $5}' "$repo_root/partitions.csv")
image_size=$(wc -c < "$image" | tr -d ' ')
(( image_size <= app_slot_size )) || fail "the image is $image_size bytes; an app slot holds $((app_slot_size))"

read -r built_version built_sku < <(python3 "$repo_root/tools/mini_image.py" "$image")
[[ "$built_version" == "$version" && "$built_sku" == "$sku" ]] \
    || fail "the image is '$built_version' for '$built_sku'; expected '$version' for '$sku'"

grep -aqF "$fpr" "$image" || fail "the image does not name the release key $fpr"
! grep -aqF "Wi-Fi setup code: %s" "$image" || fail "the image logs the Wi-Fi setup code (a bench build)"
! grep -aqF "JetKVM Mini e2e mock cloud test CA" "$image" || fail "the image trusts the e2e test CA (a bench build)"

# --- stage ------------------------------------------------------------------

sha256() {
    if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi \
        | awk '{print $1}'
}

# Signs $1 into $1.sig (binary, as a Mini reads it) and checks the signature
# against the release key.
sign() {
    gpg --batch --yes --no-armor --detach-sign --local-user "$fpr" --output "$1.sig" "$1"
    gpg --batch --status-fd 1 --verify "$1.sig" "$1" 2>/dev/null \
        | awk -v key="$fpr" '$2 == "VALIDSIG" && $NF == key {found = 1} END {exit !found}' \
        || fail "the signature of $1 does not check against $fpr"
}

rm -rf "$out"
feed="$out/feed"
release="$feed/$version"
github="$out/github"
mkdir -p "$release" "$feed/keyserver" "$github"

cp "$image" "$release/jetkvm-mini.bin"
hash=$(sha256 "$release/jetkvm-mini.bin")
echo "$hash" > "$release/jetkvm-mini.bin.sha256"
cp "$image" "$github/$sku-$version.bin"
cp "$full_image" "$github/$sku-$version-full.bin"

sig_url=""
if [[ "$unsigned" != 1 ]]; then
    sign "$release/jetkvm-mini.bin"
    sign "$github/$sku-$version-full.bin"
    cp "$release/jetkvm-mini.bin.sig" "$github/$sku-$version.bin.sig"
    gpg --armor --export "$fpr" > "$feed/keyserver/$fpr"
    cp "$feed/keyserver/$fpr" "$github/release-key.asc"
    sig_url="$feed_url/$version/jetkvm-mini.bin.sig"
fi
(cd "$github" && for f in *.bin; do echo "$(sha256 "$f")  $f"; done > SHA256SUMS)

VERSION="$version" URL="$feed_url/$version/jetkvm-mini.bin" HASH="$hash" SIG_URL="$sig_url" \
    python3 -c 'import json, os
print(json.dumps({
    "systemVersion": os.environ["VERSION"],
    "systemUrl": os.environ["URL"],
    "systemHash": os.environ["HASH"],
    "systemSigUrl": os.environ["SIG_URL"],
}, indent=2))' > "$feed/releases"

cat > "$feed/README.md" <<EOF
# Update feed

The firmware update feed of this fork, written by tools/fork/build_release.sh
on the main branch. A JetKVM Mini whose update server is

    $feed_url

reads \`releases\` for the latest version ($version), downloads its image, and
checks its signature against the key in \`keyserver/\`. Each release replaces
this branch.
EOF

echo ">> staged $version in $out"
cat "$feed/releases"
