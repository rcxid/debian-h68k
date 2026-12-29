#!/usr/bin/env bash
set -euo pipefail
source config/board.conf
src=packages/h68k-bsp
version=$(awk '/^Version:/ {print $2}' "$src/control")
pkg="h68k-bsp_${version}_arm64.deb"
stage=$(mktemp -d work/bsp.XXXXXXXX)
trap 'rm -rf "$stage"' EXIT
chmod 755 "$stage"
dtb="$stage/usr/lib/h68k-bsp/dtb/$version"
(cd output && shasum -a 256 -c SHA256SUMS)
install -d "$stage/DEBIAN" "$stage/usr/sbin" "$dtb"
# Freestanding code runs before Linux. No extra runtime packages on the board.
clang --target=aarch64-none-elf -ffreestanding -fno-stack-protector -mgeneral-regs-only \
    -ffixed-x18 -Wall -Wextra -Werror -Os -c "$src/kaslr.c" -o "$stage/kaslr.o"
ld.lld --oformat=binary -T "$src/kaslr.ld" "$stage/kaslr.o" -o "$stage/usr/lib/h68k-bsp/kaslr.bin"
rm "$stage/kaslr.o"
(cd "$stage/usr/lib/h68k-bsp" && shasum -a 256 kaslr.bin > kaslr.sha256)
install -m644 "$src/control" "$stage/DEBIAN/control"
install -m755 "$src/hook" "$stage/DEBIAN/postinst"
install -m755 "$src/postrm" "$stage/DEBIAN/postrm"
install -m755 "$src/update_boot.py" "$stage/usr/sbin/h68k-update-boot"
install -m755 "$src/network_init.py" "$stage/usr/sbin/h68k-network-init"
units="$stage/usr/lib/systemd/system"
for unit in apt-daily apt-daily-upgrade; do
    install -d "$units/$unit.service.d"
    install -m644 "$src/apt-wait.conf" "$units/$unit.service.d/10-h68k-wait.conf"
done
install -d "$units/systemd-networkd.service.d"
install -m644 "$src/h68k-network-init.service" "$units/"
install -m644 "$src/networkd.conf" "$units/systemd-networkd.service.d/50-h68k.conf"
install -m755 "$src/diagnostics.py" "$stage/usr/sbin/h68k-info"
ln -s h68k-info "$stage/usr/sbin/h68k-check"
install -m644 "output/$BOARD.dtb" output/SHA256SUMS output/manifest.txt "$dtb/"
ln -s "$version" "$stage/usr/lib/h68k-bsp/dtb/current"
for dir in kernel/postinst.d kernel/postrm.d initramfs/post-update.d; do
    install -d "$stage/etc/$dir"
    install -m755 "$src/hook" "$stage/etc/$dir/zz-h68k-boot"
    echo "/etc/$dir/zz-h68k-boot" >> "$stage/DEBIAN/conffiles"
done
dpkg-deb -Zgzip --root-owner-group --build "$stage" "output/$pkg"
dpkg-deb --info "output/$pkg"
