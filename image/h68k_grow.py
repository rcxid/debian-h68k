#!/usr/bin/python3 -I
"""One-shot growth of the H68K image's own SD root partition."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

MARKER = Path("/var/lib/h68k/grow-root.json")
SECTOR = 512
BOOT_LBA = 32768
BOOT_SECTORS = 512 * 2048
ROOT_LBA = BOOT_LBA + BOOT_SECTORS
GPT_TAIL = 33  # 128 GPT entries plus the backup header


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(*args):
    return subprocess.check_output(args, text=True).strip()


def table(disk):
    return json.loads(read("sfdisk", "--json", disk))["partitiontable"]


def validate(pt, marker, sectors):
    require(pt["label"] == "gpt" and pt["unit"] == "sectors" and
            pt["sectorsize"] == SECTOR and pt["id"] == marker["disk"], "wrong GPT")
    require(len(pt["partitions"]) == 2, "unexpected partition count")
    boot, root = pt["partitions"]
    require(boot["uuid"] == marker["boot"] and boot["start"] == BOOT_LBA and
            boot["size"] == BOOT_SECTORS, "unexpected boot partition")
    require(root["uuid"] == marker["root"] and root["start"] == ROOT_LBA and
            root["size"] >= marker["initial_size"], "unexpected root partition")
    gap = sectors - GPT_TAIL - ROOT_LBA - root["size"]
    require(gap >= 0, "root partition exceeds disk")
    return gap


def sd_device(root, boot, card_type):
    require(re.fullmatch(r"mmcblk[0-9]+p2", root) and card_type == "SD",
            "root is not SD partition 2")
    require(boot == root[:-1] + "1", "boot is not on the root SD card")
    return "/dev/" + root[:-2]


def mounted_block(path):
    dev = Path(path).stat().st_dev
    return (Path("/sys/dev/block") / f"{os.major(dev)}:{os.minor(dev)}").resolve(strict=True)


def grow_partition(disk, marker, sectors, online):
    before = table(disk)
    gap = validate(before, marker, sectors)
    if gap >= 2048:
        subprocess.run(["growpart", "--update", "on" if online else "off", disk, "2"],
                       check=True)
    after = table(disk)
    require(validate(after, marker, sectors) < 2048, "unused SD space remains")
    require(after["partitions"][0] == before["partitions"][0], "boot partition changed")
    return after["partitions"][1]["size"]


def resize_command(fs, device, mountpoint="/"):
    require(fs in ("ext4", "xfs"), "unsupported root filesystem")
    return ["xfs_growfs", "-d", mountpoint] if fs == "xfs" else ["resize2fs", device]


def main():
    if not MARKER.exists():
        return
    marker = json.loads(MARKER.read_text())
    root = mounted_block("/")
    boot = mounted_block("/boot/firmware")
    disk = sd_device(root.name, boot.name, (root.parent / "device/type").read_text().strip())
    root_uuid, boot_uuid = Path("/etc/h68k/boot.conf").read_text().splitlines()
    fstype = marker.get("fstype", "ext4")
    command = resize_command(fstype, "/dev/" + root.name)
    for path, fs, uuid in (("/", fstype, root_uuid), ("/boot/firmware", "vfat", boot_uuid)):
        require(read("findmnt", "-rn", "-M", path, "-t", fs, "-O", "rw", "-o", "UUID")
                == uuid, f"wrong mount: {path}")
    pt = table(disk)
    sectors = int((root.parent / "size").read_text())
    validate(pt, marker, sectors)
    for device, part in zip((boot, root), pt["partitions"]):
        require(part["node"] == "/dev/" + device.name and
                int((device / "start").read_text()) == part["start"] and
                int((device / "size").read_text()) == part["size"], "kernel/GPT mismatch")
    size = grow_partition(disk, marker, sectors, online=True)
    require(int((root / "size").read_text()) == size, "partition refresh pending, reboot")
    subprocess.run(command, check=True)
    os.sync()
    MARKER.unlink()
    print(f"H68K: expanded {root.name} to {size} sectors")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(f"h68k-grow-root: {error}")
