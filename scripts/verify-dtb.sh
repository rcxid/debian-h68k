#!/usr/bin/env bash
set -euo pipefail
source config/board.conf
dtb=${1:-output/$BOARD.dtb}

expect() {
    local actual
    actual=$(fdtget -t "$1" "$dtb" "$2" "$3")
    if [[ "$actual" != "$4" ]]; then
        printf '%s %s: expected [%s], got [%s]\n' "$2" "$3" "$4" "$actual" >&2
        exit 1
    fi
}

expect s / compatible 'hinlink,h68k rockchip,rk3568'
expect s /mmc@fe2b0000 status okay
for mac in /ethernet@fe2a0000 /ethernet@fe010000; do
    expect s "$mac" status okay
    expect s "$mac" phy-mode rgmii-id
    if fdtget -p "$dtb" "$mac" | grep -Ex 'tx_delay|rx_delay'; then
        echo "Unexpected MAC delay on $mac" >&2
        exit 1
    fi
done

# Resolve phandles dynamically as they vary across kernel source versions.
pins=()
for pin in sclktx lrcktx sdi0 sdo0; do
    handle=$(fdtget -t x "$dtb" "/pinctrl/i2s1/i2s1m0-$pin" phandle)
    pins+=("$handle")
done
expect x /i2s@fe410000 pinctrl-0 "${pins[*]}"

expect s /phy@fe8c0000 status okay
expect x /phy@fe8c0000 data-lanes '1 2'
check_pcie() {
    local controller=$1 endpoint=$2 root="$1/pcie@0,0"
    expect s "$controller" status okay
    expect x "$controller" num-lanes 1
    expect x "$root" reg '0 0 0 0 0'
    expect s "$root/$endpoint" compatible pci10ec,8125
}
check_pcie /pcie@fe270000 pcie-eth@10,0
check_pcie /pcie@fe280000 pcie-eth@20,0
echo "H68K DTB checks passed: $dtb"
