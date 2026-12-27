#!/usr/bin/env bash
set -euo pipefail
[[ $(uname -s) == Linux && $(dpkg --print-architecture) == arm64 && $EUID == 0 ]] || {
    echo 'Rootfs creation requires root on an arm64 Linux build host.' >&2
    exit 1
}
mkdir -p work output
tmp=$(mktemp -d "$PWD/work/rootfs.XXXXXXXX")
trap 'rm -rf --one-file-system "$tmp"' EXIT
root=$tmp/root
export DEBIAN_FRONTEND=noninteractive
mmdebstrap --mode=root --variant=minbase --architectures=arm64 --format=directory \
    --include="$(paste -sd, rootfs/packages.list)" \
    --customize-hook="$PWD/scripts/customize-rootfs.sh" \
    trixie "$root" \
    'deb https://deb.debian.org/debian trixie main non-free-firmware' \
    'deb https://deb.debian.org/debian trixie-updates main non-free-firmware' \
    'deb https://deb.debian.org/debian-security trixie-security main non-free-firmware'
name=debian-13-h68k-arm64-rootfs
# shellcheck disable=SC2016 # The fields below are expanded by dpkg-query.
dpkg-query --admindir="$root/var/lib/dpkg" -W -f='${Package}\t${Version}\t${Architecture}\n' > "$tmp/$name.packages"
tar --numeric-owner --xattrs --xattrs-include='*' --acls -C "$root" -cf - . |
    xz -T2 -3 > "$tmp/$name.tar.xz"
(cd "$tmp" && sha256sum "$name.tar.xz" "$name.packages" > "$name.sha256")
mv "$tmp/$name".* output/
