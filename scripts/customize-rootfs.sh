#!/usr/bin/env bash
# mmdebstrap runs this before tearing down the target's /dev and /proc.
set -euo pipefail
[[ ${MMDEBSTRAP_HOOK:-} == customize && -n ${1:-} && $1 != / ]] || exit 1
root=$1
cd "$(dirname "$0")/.."
export DEBIAN_FRONTEND=noninteractive
target() { chroot "$root" "$@"; }

version=$(awk '/^Version:/ {print $2}' packages/h68k-bsp/control)
install -m644 "output/h68k-bsp_${version}_arm64.deb" "$root/tmp/h68k-bsp.deb"
target dpkg -i /tmp/h68k-bsp.deb
rm "$root/tmp/h68k-bsp.deb"
cp -a --no-preserve=ownership rootfs/overlay/. "$root/"
install -Dm644 apt/h68k.asc "$root/etc/apt/keyrings/h68k.asc"
install -Dm644 apt/h68k.sources "$root/etc/apt/sources.list.d/h68k.sources"
install -Dm644 apt/h68k.pref "$root/etc/apt/preferences.d/h68k.pref"
bash scripts/configure-locale.sh "$root"
bash scripts/configure-minimal.sh "$root" "$(cat rootfs/timezone)"
target env -i LANG=C.UTF-8 locale charmap | grep -Fx UTF-8
install -d "$root/boot/firmware" "$root/etc/h68k" "$root/var/lib/h68k"
touch "$root/var/lib/h68k/initial-password"
echo h68k > "$root/etc/hostname"
cat > "$root/etc/hosts" <<'HOSTS'
127.0.0.1 localhost
127.0.1.1 h68k
::1 localhost ip6-localhost ip6-loopback
HOSTS
ln -sfn /run/systemd/resolve/stub-resolv.conf "$root/etc/resolv.conf"
target usermod -p '!' root
target systemctl --root=/ enable systemd-networkd.service systemd-resolved.service \
    systemd-timesyncd.service serial-getty@ttyS2.service ssh.service
# Debian may generate host keys during installation. Each board needs its own.
rm -f "$root"/etc/ssh/ssh_host_* "$root/var/lib/systemd/random-seed" "$root/var/lib/dbus/machine-id"
install -d "$root/var/lib/dbus"
ln -s /etc/machine-id "$root/var/lib/dbus/machine-id"

images=("$root"/boot/vmlinuz-*)
[[ ${#images[@]} == 1 && -f ${images[0]} ]]
abi=${images[0]##*/vmlinuz-}
[[ $abi == 6.12.*-arm64 ]] || { echo "Unverified ABI: $abi" >&2; exit 1; }
# Do not infer the SD boot path from the CI host's virtual disk.
printf '\n# H68K SD root\n' >> "$root/etc/initramfs-tools/modules"
cat rootfs/modules >> "$root/etc/initramfs-tools/modules"
echo 'RESUME=none' > "$root/etc/initramfs-tools/conf.d/resume"
target update-initramfs -u -k "$abi"
target lsinitramfs "/boot/initrd.img-$abi" > "$root/tmp/initramfs.files"
while read -r module; do
    grep -F "/$module.ko" "$root/tmp/initramfs.files" >/dev/null || {
        echo "Missing SD boot module: $module" >&2; exit 1;
    }
done < rootfs/modules
rm "$root/tmp/initramfs.files"
for driver in dwmac-rk stmmac stmmac-platform realtek phy-rockchip-snps-pcie3 r8169 mt7921e vfat; do
    target modinfo -k "$abi" -F filename "$driver"
done
for tool in curl iw lspci lsusb rfkill vim.tiny wpa_supplicant wpa_cli; do
    [[ -x $root/usr/bin/$tool || -x $root/usr/sbin/$tool ]] || {
        echo "Missing Minimal tool: $tool" >&2
        exit 1
    }
done
target apt-get check
target dpkg --audit > "$root/tmp/dpkg.audit"
if [[ -s "$root/tmp/dpkg.audit" ]]; then
    cat "$root/tmp/dpkg.audit" >&2
    exit 1
fi
rm "$root/tmp/dpkg.audit"
echo "H68K kernel and initramfs verified: $abi"
