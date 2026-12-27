#!/usr/bin/env bash
set -euo pipefail
source config/board.conf
: "${KERNEL_SRC:?Run make source and make dtb}"
rockchip="$KERNEL_SRC/arch/arm64/boot/dts/rockchip"
if [[ ! -f "$rockchip/rk3568.dtsi" ]]; then
    echo 'Missing rk3568.dtsi. Run make source or set KERNEL_SRC.' >&2
    exit 1
fi

mkdir -p work output
tmp=$(mktemp -d work/dtb.XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT
cp "dts/upstream/$BOARD.dts" "$tmp/h68k.dts"
printf '%s  %s\n' "$DTS_SHA256" "$tmp/h68k.dts" | shasum -a 256 -c -
patch -d "$tmp" -p1 -F0 -f < dts/patches/0001-fix-pcie-bus-number.patch
cc -E -nostdinc -undef -D__DTS__ -x assembler-with-cpp \
    -I"$KERNEL_SRC/include" -I"$rockchip" "$tmp/h68k.dts" -o "$tmp/h68k.pp"
dtc -E pci_device_bus_num -I dts -O dtb -o "$tmp/$BOARD.dtb" "$tmp/h68k.pp"
bash scripts/verify-dtb.sh "$tmp/$BOARD.dtb"
(
    cd "$tmp"
    shasum -a 256 "$BOARD.dtb" > SHA256SUMS
    printf 'armbian_dts_commit=%s\n' "$DTS_REV" > manifest.txt
    dtc -v >> manifest.txt
)
mv "$tmp/$BOARD.dtb" "$tmp/SHA256SUMS" "$tmp/manifest.txt" output/
