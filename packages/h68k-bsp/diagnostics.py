#!/usr/bin/python3 -I
"""Read-only H68K status and boot integrity checks."""
import argparse
import hashlib
import os
import re
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from types import SimpleNamespace

boot = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("h68k-update-boot"))))
net = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("h68k-network-init"))))
MIB = 1024 * 1024
ERRORS = (OSError, ValueError, subprocess.SubprocessError)


def read(path, default="-"):
    try:
        return Path(path).read_text().strip().rstrip("\0")
    except OSError:
        return default


def command(*args):
    return subprocess.check_output(args, text=True, errors="replace", timeout=10).strip()


def mount_type():
    return command("findmnt", "-rn", "-M", "/", "-o", "FSTYPE")


def layout(root, fs):
    uuid = boot.check_mounts(root / "etc/h68k/boot.conf", fs)
    fw = root / "boot/firmware"
    slots = boot.read_slots((fw / "boot.scr").read_bytes(), uuid, fs)
    return slots, (fw / "rollback.txt").exists()


def mac_source(path):
    mac = read(path / "address")
    for port, (bdf, _) in net.PORTS.items():
        if (path / "device").resolve().name == bdf:
            try:
                if net.permanent(path.name) == mac:
                    return "permanent"
                if net.derive(net.board(Path("/")), port) == mac:
                    return "board serial"
            except ERRORS:
                pass
    return "hardware" if read(path / "addr_assign_type") == "0" else "system/driver"


def check_network(root, report):
    interfaces = root / "sys/class/net"
    if not interfaces.is_dir():
        return
    seen = {}
    for path in interfaces.iterdir():
        if not (path / "device").exists():
            continue
        mac = read(path / "address")
        if mac in seen:
            report("WARN", f"duplicate MAC: {seen[mac]} and {path.name}")
        seen[mac] = path.name
    if not net.stock(root):
        report("OK", "custom network policy; skipping board MAC check")
        return
    try:
        ports = net.pci_ports(root)
        serial = net.board(root)
        for port, name in ports.items():
            expected = net.permanent(name) or net.derive(serial, port)
            match = read(interfaces / name / "address") == expected
            report("OK" if match else "WARN", f"{name} expected MAC {expected}")
        if len(ports) != 2:
            report("WARN", "expected two onboard RTL8125B ports")
    except ERRORS as exc:
        report("WARN", f"MAC policy: {exc}")
    for path in interfaces.iterdir():
        device = (path / "device").resolve().name
        if device not in [item[0] for item in net.PORTS.values()] and "platform-" + device not in net.GMACS:
            continue
        lease = root / "run/systemd/netif/leases" / read(path / "ifindex")
        if lease.is_file():
            client = "clientid=01" + read(path / "address").replace(":", "")
            ok = client in read(lease).lower().splitlines()
            report("OK" if ok else "WARN", f"{path.name} DHCPv4 client ID matches MAC: {ok}")


def network():
    count = 0
    for path in sorted(Path("/sys/class/net").iterdir()):
        if not (path / "device").exists():
            continue
        if read(path / "type") == "1" and not (path / "wireless").exists():
            count += 1
        speed = read(path / "speed")
        rate = f"{speed} Mbps" if speed.isdigit() and int(speed) else "-"
        print(f"  {path.name:14} {read(path / 'operstate'):9} {rate:11} {read(path / 'address')}  {mac_source(path)}")
    return count


def gpu_status(root):
    gpu = root / "sys/bus/platform/devices/fde60000.gpu"
    driver = gpu / "driver"
    name = driver.resolve().name if driver.exists() else "unbound"
    node = next((root / "dev/dri" / p.name for p in (gpu / "drm").glob("renderD[0-9]*")
                 if (root / "dev/dri" / p.name).is_char_device()), None)
    freq = gpu / "devfreq/fde60000.gpu"
    current = read(freq / "cur_freq")
    rates = [int(n) for n in read(freq / "available_frequencies").split() if n.isdigit()]
    clock = f"{int(current) // 1000000} MHz" if current.isdigit() else "unknown"
    if rates:
        clock += f" (max OPP {max(rates) // 1000000} MHz)"
    model = "Mali-G52" if "rockchip,rk3568-mali" in read(gpu / "of_node/compatible").split("\0") else gpu.name
    level = "OK" if name == "panfrost" and node else "WARN"
    return level, f"{model}, driver={name}, {node or 'render node missing'}, {clock}"


def mesa_version():
    try:
        query = subprocess.run(["dpkg-query", "-W", "-f=${db:Status-Status} ${Version}",
                                "mesa-libgallium"], capture_output=True, text=True, timeout=5)
    except ERRORS:
        return "unknown"
    if query.returncode == 1:
        return "not installed (optional)"
    if query.returncode:
        return "unknown"
    return query.stdout.removeprefix("installed ")


def info():
    print("Board      ", read("/proc/device-tree/model"))
    print("SoC        ", read("/proc/device-tree/compatible").split("\0")[-1])
    print("OS         ", "Debian", read("/etc/debian_version"))
    print("Kernel     ", os.uname().release)
    print("BSP        ", command("dpkg-query", "-W", "-f=${Version}", "h68k-bsp"))
    for path in sorted(Path("/sys/class/thermal").glob("thermal_zone*")):
        temp = read(path / "temp")
        if temp.lstrip("-").isdigit():
            print(f"{read(path / 'type'):11} {int(temp) / 1000:.1f} °C")
    for path in ("/", "/boot/firmware"):
        print(path, command("findmnt", "-rn", "-M", path, "-o", "SOURCE,FSTYPE,AVAIL"))
    print("GPU        ", gpu_status(Path("/"))[1])
    print("Mesa       ", mesa_version(), "(mesa-libgallium)")
    print("Network")
    network()
    if os.geteuid():
        print("Run sudo h68k-info for SD boot details.")
        return
    slots, rollback = layout(Path("/"), mount_type())
    abis = list(slots)
    print("SD default ", abis[0])
    print("Previous   ", abis[1] if len(abis) == 2 else "-")
    print("Rollback   ", "requested" if rollback else "disabled")
    print("Next boot  ", abis[-1] if rollback else abis[0])
    print("BSP DTB    ", verify_dtb(Path("/")))


def verify_dtb(root):
    dtb = root / "usr/lib/h68k-bsp/dtb/current" / boot.DTB
    digest = boot.digest(dtb)
    boot.require((dtb.parent / "SHA256SUMS").read_text().strip() == f"{digest}  {boot.DTB}",
                 "BSP DTB checksum mismatch")
    return digest


def verify_kernel(root, abi, tag, current_dtb, fs):
    base = root / "boot/firmware/h68k"
    slot = base / tag[:8]
    boot.verify_slot(base, abi, tag)
    modules = root / "lib/modules" / abi
    required = {fs, "dw_mmc-rockchip", "dwmac-rk", "r8169"}
    for line in (modules / "modules.dep").read_text().splitlines():
        module = modules / line.partition(":")[0]
        name = module.name.partition(".ko")[0]
        if name in required and module.is_file():
            required.remove(name)
    boot.require(not required, "missing modules: " + ", ".join(sorted(required)))
    boot.require(boot.digest(root / "boot" / f"vmlinuz-{abi}") == boot.digest(slot / "Image"),
                 "Image differs from installed kernel")
    if current_dtb:
        boot.require(boot.digest(slot / "board.dtb") == current_dtb, "default DTB differs from BSP")
        with (slot / "uInitrd").open("rb") as ramdisk:
            ramdisk.seek(64)
            sha = hashlib.sha256()
            for chunk in iter(lambda: ramdisk.read(MIB), b""):
                sha.update(chunk)
            boot.require(sha.hexdigest() ==
                         boot.digest(root / "boot" / f"initrd.img-{abi}"), "stale uInitrd")
    return sum((slot / name).stat().st_size for name in boot.FILES)


def sd_counters(root, device, report):
    disk = (root / "sys/class/block" / device).resolve().parent
    host = next((p.name for p in disk.parents if re.fullmatch(r"mmc[0-9]+", p.name)), None)
    if not host or read(disk / "device/type") != "SD":
        report("WARN", "cannot identify SD host")
        return
    stats = read(root / "sys/kernel/debug" / host / "err_stats", "")
    totals = {}
    for category, pattern in (("CRC", "crc"), ("timeout", "timeout|timedout")):
        values = [int(v) for k, v in re.findall(r"^# ([^:]+):\s*(\d+)", stats, re.M)
                  if re.search(pattern, k, re.I)]
        if not values:
            report("WARN", f"{host} {category} counters unavailable")
        else:
            totals[category] = sum(values)
    if totals:
        report("WARN" if any(totals.values()) else "OK",
               f"SD {host} " + ", ".join(f"{k}={v}" for k, v in totals.items()))


def check_pcie(root, report):
    for port, (bdf, _) in net.PORTS.items():
        dev = root / "sys/bus/pci/devices" / bdf
        speed = read(dev / "current_link_speed")
        width = read(dev / "current_link_width")
        rate = re.match(r"^(\d+(?:\.\d+)?) GT/s", speed)
        ok = rate and float(rate[1]) >= 5 and width.isdigit() and int(width) >= 1
        report("OK" if ok else "WARN", f"PCIe port {port} ({bdf}) {speed} x{width}")


def check_log(log, fs, device, report):
    kaslr = next((line[line.index("KASLR"):] for line in log.splitlines()
                  if "KASLR disabled" in line or "KASLR enabled" in line), None)
    report("OK" if kaslr and kaslr.startswith("KASLR enabled") else "WARN",
           kaslr or "KASLR status unknown (no explicit kernel message)")
    disk = re.sub(r"p\d+$", "", device)
    prefix = "XFS" if fs == "xfs" else "EXT4-fs"
    faults = []
    for line in log.splitlines():
        if not re.search(rf"\b{re.escape(device)}\b|\b{re.escape(disk)}\b", line):
            continue
        if (re.search(r"\bI/O error\b", line, re.I) or
                (prefix in line and re.search(
                    r"\berrors?\b|corrupt|shut ?down|metadata failure|read-only|aborting journal",
                    line, re.I))):
            faults.append(line)
    report("FAIL" if faults else "OK",
           f"{fs} {device} kernel log: {len(faults)} faults" +
           (f"; latest: {faults[-1]}" if faults else ""))


def check_runtime(root, fs, report):
    check_pcie(root, report)
    try:
        source = command("findmnt", "-rn", "-M", "/", "-o", "SOURCE")
        device = Path(source).name
        if not re.fullmatch(r"mmcblk\d+p2", device):
            raise ValueError("unknown SD root")
        sd_counters(root, device, report)
        log = command("dmesg", "--color=never")
        if not log:
            raise ValueError("empty kernel log")
        check_log(log, fs, device, report)
    except ERRORS as exc:
        report("WARN", f"SD or kernel log checks incomplete: {exc}")
    try:
        synced = command("timedatectl", "show", "-p", "NTPSynchronized", "--value")
        report("OK" if synced == "yes" else "WARN", f"NTP synchronized: {synced}")
    except ERRORS as exc:
        report("WARN", f"NTP status unavailable: {exc}")


def check(root, running):
    status = 0

    def report(level, message):
        nonlocal status
        status = max(status, {"OK": 0, "WARN": 1, "FAIL": 2}[level])
        print(f"[{level}] {message}")

    def attempt(label, action):
        try:
            result = action()
        except ERRORS as exc:
            report("FAIL", f"{label}: {exc}")
            return None
        report("OK", label)
        return result

    compatible = read(root / "proc/device-tree/compatible").split("\0")
    report("OK" if "hinlink,h68k" in compatible else "FAIL", "H68K compatible")
    dtb = attempt("BSP DTB checksum", lambda: verify_dtb(root))
    fs = mount_type()
    config = attempt("SD mounts, UUIDs and boot.scr", lambda: layout(root, fs))
    if config:
        slots, rollback = config
        fw = root / "boot/firmware"
        if (fw / "no-kaslr.txt").exists():
            report("WARN", "KASLR helper disabled for next boot")
        if b"# kaslr " in (fw / "boot.scr").read_bytes():
            uuid = read(root / "etc/h68k/boot.conf").splitlines()[0]
            attempt("KASLR helper and boot script", lambda: boot.verify_helper(root, fw, slots, uuid, fs))
        else:
            report("WARN", "boot script without KASLR helper")
        for name in ("boot.scr.uimg", "extlinux/extlinux.conf"):
            if (fw / name).exists():
                report("FAIL", f"{name} can override boot.scr")
        if rollback:
            report("WARN", "rollback requested" if len(slots) == 2 else "rollback without backup")
        selected = list(slots)[-1 if rollback else 0]
        if selected != running:
            report("WARN", f"running {running}, next boot {selected}")
        sizes = []
        for index, (abi, tag) in enumerate(slots.items()):
            size = attempt(f"{abi} boot files and modules",
                           lambda: verify_kernel(root, abi, tag, None if index else dtb, fs))
            if size:
                sizes.append(size)
        free = shutil.disk_usage(fw).free
        need = max(sizes, default=0) + MIB
        report("OK" if free >= need else "WARN",
               f"BOOT free {free // MIB} MiB, staging estimate {(need + MIB - 1) // MIB} MiB")
    for name in ("kernel/postinst.d", "kernel/postrm.d", "initramfs/post-update.d"):
        if not os.access(root / "etc" / name / "zz-h68k-boot", os.X_OK):
            report("FAIL", f"missing hook: {name}")
    if (root / "var/lib/h68k/grow-root.json").exists():
        report("WARN", "root growth pending")
    level, gpu = gpu_status(root)
    report(level, f"GPU {gpu}")
    report("OK", f"Optional Mesa (mesa-libgallium): {mesa_version()}")
    check_runtime(root, fs, report)
    check_network(root, report)
    ports = network()
    report("OK" if ports >= 4 else "WARN", f"{ports} physical Ethernet interfaces")
    for device in ("fe8a0000.usb2phy", "fe8b0000.usb2phy", "fd000000.usb"):
        if not (root / "sys/bus/platform/devices" / device / "driver").exists():
            report("WARN", f"USB driver not bound: {device}")
    failed = command("systemctl", "list-units", "--failed", "--no-legend", "--plain", "--no-pager")
    report("WARN" if failed else "OK", failed or "no failed systemd units")
    return status


def main():
    name = Path(sys.argv[0]).name
    argparse.ArgumentParser(prog=name, description=__doc__).parse_args()
    if name == "h68k-info":
        info()
        return 0
    if os.geteuid():
        raise PermissionError("Run sudo h68k-check")
    return check(Path("/"), os.uname().release)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ERRORS as error:
        print(f"[FAIL] {error}", file=sys.stderr)
        sys.exit(2)
