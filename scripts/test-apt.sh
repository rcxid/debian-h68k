#!/usr/bin/env bash
# Exercise the published repository with Debian APT, isolated from system sources.
set -euo pipefail
site=$(realpath "$1")
deb=$(realpath "$2")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/lists/partial" "$tmp/cache/archives/partial"
touch "$tmp/status"
cd "$tmp"
sed -e "s|^URIs: .*|URIs: file:$site/|" \
    -e "s|^Signed-By: .*|Signed-By: $site/h68k.asc|" "$site/h68k.sources" > h68k.sources
opts=(-o APT::Architecture=arm64 -o Dir::Etc::sourcelist="$tmp/h68k.sources"
      -o Dir::Etc::sourceparts=- -o Dir::State::lists="$tmp/lists"
      -o Dir::State::status="$tmp/status" -o Dir::Cache="$tmp/cache"
      -o Acquire::Languages=none)
apt-get "${opts[@]}" update --error-on=any
apt-get "${opts[@]}" download "h68k-bsp:arm64=$(dpkg-deb -f "$deb" Version)"
cmp "$deb" "$(basename "$deb")"
# A changed InRelease must be rejected even if the other files are intact.
mkdir tampered
cp -R "$site/dists" tampered/
sed -i 's/^Label: H68K BSP$/Label: Tampered/' tampered/dists/trixie/InRelease
sed -i "s|^URIs: .*|URIs: file:$tmp/tampered/|" h68k.sources
mkdir -p badlists/partial
if apt-get "${opts[@]}" -o Dir::State::lists="$tmp/badlists" update --error-on=any >bad.log 2>&1; then
    echo "Tampered repository accepted" >&2
    exit 1
fi
grep -Eiq 'BADSIG|bad signature|invalid signature|signatures were invalid|signature verification failed|message has been manipulated' bad.log || {
    cat bad.log >&2
    exit 1
}
echo 'APT accepted the matching BSP and rejected the tampered index.'
