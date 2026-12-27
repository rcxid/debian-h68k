#!/usr/bin/env bash
# Configure only an offline root. No target services are started here.
set -euo pipefail
root=${1:?missing target root}
zone=${2:?missing timezone}
[[ -d $root/etc && ! $root -ef / ]] || exit 1
[[ $zone =~ ^[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*$ ]] || exit 1
file="/usr/share/zoneinfo/$zone"
[[ -f $root$file && $(head -c 4 "$root$file") == TZif ]] || {
    echo "Invalid timezone: $zone" >&2
    exit 1
}
ln -sfn "$file" "$root/etc/localtime"
if [[ -f $root/etc/timezone && ! -L $root/etc/timezone ]]; then
    printf '%s\n' "$zone" > "$root/etc/timezone"
fi
chroot "$root" systemctl --root=/ set-default multi-user.target
# Keep Wi-Fi available on demand without starting a global supplicant at boot.
chroot "$root" systemctl --root=/ disable wpa_supplicant.service
# A disabled unit prints "disabled" and returns a non-zero exit status.
state=$(chroot "$root" systemctl --root=/ is-enabled wpa_supplicant.service || true)
[[ $state == disabled ]] || {
    echo "Expected disabled wpa_supplicant.service, got: $state" >&2
    exit 1
}
