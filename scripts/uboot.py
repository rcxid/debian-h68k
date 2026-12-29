"""Prepare the pinned H68K boot files. Never install or execute the deb."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / "bootloader/armbian.json").read_text())
OUT = ROOT / "output/uboot"
PREFIX = "./usr/lib/linux-u-boot-current-hinlink-h68k/"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unpack(package):
    require(digest(package.read_bytes()) == LOCK["sha256"], "wrong Armbian deb SHA256")
    archive = subprocess.check_output(["bsdtar", "-xOf", package, "data.tar.xz"])
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:xz") as tar:
        def read(name):
            member = tar.getmember(PREFIX + name)
            require(member.isfile(), f"not a regular file: {name}")
            return tar.extractfile(member).read()

        require(LOCK["radxa_revision"].encode() in read("u-boot-metadata.sh"),
                "unexpected Radxa revision")
        config = read("u-boot-config-target-1").decode().splitlines()
        for option in ("SPL_LOAD_FIT", "CMD_BOOTI", "CMD_PXE", "CMD_FAT", "CMD_MMC",
                       "CMD_GO", "CMD_FDT", "CMD_CRC32", "CMD_MEMORY", "SHA256"):
            require(f"CONFIG_{option}=y" in config, f"missing {option}")
        sector = LOCK["files"]["u-boot.itb"]["lba"]
        require(f"CONFIG_SYS_MMCSD_RAW_MODE_U_BOOT_SECTOR={sector:#x}" in config,
                "SPL and FIT offsets disagree")
        return {name: read(name) for name in LOCK["files"]}


def prop(path, node, key, fmt="s"):
    return subprocess.check_output(
        ["fdtget", "-t", fmt, path, node, key], text=True).strip()


def check_fit(fit, tmp):
    path = tmp / "fit.itb"
    path.write_bytes(fit)
    conf = "/configurations/" + prop(path, "/configurations", "default")
    names = [prop(path, conf, "firmware"), *prop(path, conf, "loadables").split(),
             prop(path, conf, "fdt")]
    require(names == ["atf-1", "uboot", "atf-2", "atf-3", "atf-4", "atf-5",
                      "atf-6", "fdt"], "unexpected FIT boot chain")
    # Radxa's external FIT payload starts at the next sector after the FDT.
    base = (int.from_bytes(fit[4:8], "big") + 511) & ~511
    images = {}
    for name in names:
        node = "/images/" + name
        start = base + int(prop(path, node, "data-offset", "u"))
        size = int(prop(path, node, "data-size", "u"))
        require(size > 0 and start + size <= len(fit), f"bad FIT extent: {name}")
        data = fit[start:start+size]
        require(prop(path, node + "/hash", "algo") == "sha256", "unexpected FIT hash")
        expected = hashlib.sha256(data).digest()
        actual = bytes(int(v, 16) for v in prop(path, node + "/hash", "value", "bx").split())
        require(actual == expected, f"FIT hash mismatch: {name}")
        images[name] = data
    require(("bl31-v" + LOCK["bl31"]).encode() in b"".join(images.values()),
            "wrong BL31 version")
    control = tmp / "control.dtb"
    control.write_bytes(images["fdt"])
    require(prop(control, "/aliases", "mmc1") == "/dwmmc@fe2b0000", "wrong SD alias")
    order = prop(control, "/chosen", "u-boot,spl-boot-order").split()
    require(order[:2] == ["/dwmmc@fe2b0000", "/sdhci@fe310000"], "wrong SPL boot order")
    env = images["uboot"]
    for token in (b"bootcmd=run distro_bootcmd", b"boot_prefixes=/ /boot/",
                  b"boot_targets=usb0 mmc1 ", b"bootcmd_mmc1=setenv devnum 1", b"run scan_dev_for_extlinux",
                  b"run scan_dev_for_scripts", b"boot_scripts=boot.scr.uimg boot.scr",
                  b"source ${scriptaddr}"):
        require(token in env, f"missing boot environment entry: {token!r}")
    print("FIT: 8 payloads verified, BL31, U-Boot, SD mmc1 and boot.scr present")


def check_layout(files):
    # Model the first 16 MiB in memory. No device or existing disk image is opened.
    sector = LOCK["sector_bytes"]
    require(sector == 512 and LOCK["files"]["idbloader.img"]["lba"] == 64,
            "unexpected Rockchip SD boot offset")
    end = LOCK["first_partition_lba"] * sector
    gap = bytearray(end)
    previous = 34 * sector  # protective MBR, primary GPT and 128 entries
    for name, info in sorted(LOCK["files"].items(), key=lambda item: item[1]["lba"]):
        data = files[name]
        require(digest(data) == info["sha256"], f"wrong SHA256: {name}")
        start = info["lba"] * sector
        stop = start + len(data)
        require(previous <= start and stop <= end, f"unsafe SD offset: {name}")
        gap[start:stop] = data
        previous = stop
        print(f"{name}: LBA {info['lba']}, {len(data)} bytes")
    for name, info in LOCK["files"].items():
        start = info["lba"] * sector
        require(gap[start:start+len(files[name])] == files[name], "layout readback failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--deb", type=Path, help="local pinned deb for offline use")
    modes.add_argument("--verify", action="store_true", help="verify existing output")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        if args.verify:
            files = {name: (OUT / name).read_bytes() for name in LOCK["files"]}
        else:
            package = args.deb or tmp / "uboot.deb"
            if not args.deb:
                subprocess.run(["curl", "-fsSL", "--proto", "=https", "--retry", "3",
                                "--max-time", "120", "-o", package, LOCK["url"]], check=True)
            files = unpack(package)
        check_layout(files)
        loader = files["idbloader.img"]
        require(loader.startswith(b"RKNS") and b"U-Boot SPL" in loader and
                ("ddr-v" + LOCK["ddr"]).encode() in loader, "invalid RK3568 loader")
        check_fit(files["u-boot.itb"], tmp)
        sums = "".join(f"{digest(data)}  {name}\n" for name, data in files.items())
        manifest = json.dumps(LOCK, indent=2) + "\n"
        if args.verify:
            require((OUT / "SHA256SUMS").read_text() == sums, "stale SHA256SUMS")
            require((OUT / "layout.json").read_text() == manifest, "stale layout")
        else:
            OUT.mkdir(parents=True, exist_ok=True)
            for name, data in files.items():
                (OUT / name).write_bytes(data)
            (OUT / "SHA256SUMS").write_text(sums)
            (OUT / "layout.json").write_text(manifest)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, tarfile.TarError, subprocess.CalledProcessError) as exc:
        sys.exit(f"U-Boot: {exc}")
