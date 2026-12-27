"""Inspect the final tar stream without extracting it or executing target code."""
import hashlib
from pathlib import Path
import re
import tarfile

BASE = Path("output/debian-13-h68k-arm64-rootfs")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_defaults(files, zone):
    require(files["etc/localtime"].linkname == "/usr/share/zoneinfo/" + zone,
            "incorrect timezone")
    require(files["etc/systemd/system/default.target"].linkname.split("/")[-1]
            == "multi-user.target", "expected console boot")
    # deb-systemd-helper records matching basenames under /var/lib, outside
    # the system unit search path. Those records survive systemctl disable.
    unit_dirs = ("etc/systemd/system/", "run/systemd/system/",
                 "usr/local/lib/systemd/system/", "usr/lib/systemd/system/", "lib/systemd/system/")
    for path in files:
        if path.startswith(unit_dirs) and path.endswith((".wants/wpa_supplicant.service",
                                                        ".requires/wpa_supplicant.service")):
            raise ValueError(f"unexpected global Wi-Fi autostart: {path}")
    require(files["etc/machine-id"].isfile() and files["etc/machine-id"].size == 0,
            "shared machine ID")
    require(files["var/lib/dbus/machine-id"].linkname == "/etc/machine-id",
            "independent D-Bus machine ID")
    require("var/lib/systemd/random-seed" not in files, "shared random seed")


def verify():
    packages = {}
    for line in BASE.with_suffix(".packages").read_text().splitlines():
        pkg, version, arch = line.split("\t")
        require(arch in ("arm64", "all"), f"unexpected architecture: {pkg}")
        packages[pkg] = version
    for pkg in Path("rootfs/packages.list").read_text().split() + ["h68k-bsp"]:
        require(pkg in packages, f"missing package: {pkg}")
    require(packages["linux-image-arm64"].startswith("6.12."), "unverified kernel series")
    dtb_dir = f"usr/lib/h68k-bsp/dtb/{packages['h68k-bsp']}"
    dtb = dtb_dir + "/rk3568-hinlink-h68k.dtb"
    overlay = Path("rootfs/overlay")
    expected = {str(p.relative_to(overlay)): p.read_bytes()
                for p in overlay.rglob("*") if p.is_file()}
    for directory, name in (("keyrings", "h68k.asc"), ("sources.list.d", "h68k.sources"),
                            ("preferences.d", "h68k.pref")):
        expected[f"etc/apt/{directory}/{name}"] = (Path("apt") / name).read_bytes()
    files = {}
    contents = {}
    with tarfile.open(BASE.with_suffix(".tar.xz"), "r|xz") as tar:
        for member in tar:
            name = member.name.removeprefix("./")
            files[name] = member
            if name.startswith("boot/vmlinuz-"):
                require(tar.extractfile(member).read(64)[56:60] == b"ARM\x64",
                        "expected an uncompressed ARM64 Image")
            if (name in expected or name in (dtb, dtb_dir + "/SHA256SUMS", "etc/shadow",
                                             "etc/apt/sources.list", "etc/debian_version")
                    or (name.startswith("etc/apt/sources.list.d/") and name.endswith(".list"))):
                contents[name] = tar.extractfile(member).read()
            require(not name.startswith("etc/ssh/ssh_host_"), "shared host key in archive")
    for name, data in expected.items():
        require(contents[name] == data and files[name].uid == 0, f"bad overlay: {name}")
    require(files["etc/default/locale"].linkname == "../locale.conf",
            "PAM locale configuration does not point to locale.conf")
    require(files["usr/sbin/h68k-info"].mode & 0o111 and
            files["usr/sbin/h68k-check"].linkname == "h68k-info", "missing BSP diagnostics")
    require(files["usr/local/sbin/h68k-first-login"].mode & 0o111, "non-executable setup")
    require(files["usr/local/sbin/h68k-provision"].mode & 0o111, "non-executable SSH setup")
    require(contents["etc/debian_version"].startswith(b"13"), "expected Debian 13")
    verify_defaults(files, Path("rootfs/timezone").read_text().strip())
    require(re.search(rb"^root:!:", contents["etc/shadow"], re.M), "root is not locked")
    require(files["etc/resolv.conf"].linkname == "/run/systemd/resolve/stub-resolv.conf",
            "invalid DNS configuration")
    sources = b"\n".join(data for name, data in contents.items() if name.startswith("etc/apt/"))
    for suite in ("trixie", "trixie-updates", "trixie-security"):
        require(f"{suite} main non-free-firmware".encode() in sources,
                f"missing APT suite: {suite}")
    for unit in ("systemd-networkd", "systemd-resolved", "systemd-timesyncd",
                 "serial-getty@ttyS2", "ssh"):
        require(any(p.startswith("etc/systemd/system/") and
                    p.endswith(f".wants/{unit}.service") and entry.issym()
                    for p, entry in files.items()), f"disabled unit: {unit}")
    images = [p for p in files if p.startswith("boot/vmlinuz-")]
    require(len(images) == 1, "expected one kernel")
    abi = images[0].split("vmlinuz-")[1]
    require(f"linux-image-{abi}" in packages, "kernel package missing")
    for name in (f"boot/initrd.img-{abi}", f"usr/lib/modules/{abi}/modules.dep",
                 "usr/sbin/h68k-network-init", "usr/lib/systemd/system/h68k-network-init.service",
                 "usr/lib/systemd/system/systemd-networkd.service.d/50-h68k.conf",
                 "usr/sbin/h68k-update-boot", "usr/lib/firmware/rtl_nic/rtl8125b-2.fw",
                 "usr/lib/firmware/mediatek/WIFI_RAM_CODE_MT7961_1.bin",
                 "usr/lib/firmware/mediatek/WIFI_MT7961_patch_mcu_1_2_hdr.bin",
                 "usr/lib/firmware/regulatory.db-debian",
                 "usr/lib/firmware/regulatory.db.p7s-debian"):
        require(name in files and files[name].size, f"missing or empty: {name}")
    require(hashlib.sha256(contents[dtb]).hexdigest() == contents[dtb_dir + "/SHA256SUMS"].decode().split()[0],
            "BSP DTB checksum mismatch")
    require("var/lib/h68k/initial-password" in files, "missing first-login marker")
    for name in ("etc/h68k/boot.conf", "boot/firmware/extlinux/extlinux.conf", "boot/firmware/boot.scr",
                 "root/.ssh/authorized_keys", "usr/sbin/policy-rc.d"):
        require(name not in files, f"unexpected build-time file: {name}")
    print(f"Verified Debian 13 arm64, {len(packages)} packages, {abi}, BSP {packages['h68k-bsp']}")


if __name__ == "__main__":
    verify()
