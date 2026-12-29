"""Assemble and exercise a Rockchip SD image from temporary partition files."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import uuid

import uboot

sys.path.insert(0, str(Path("image").resolve()))
import h68k_grow as sd

MIB = 1024 * 1024
SIZE = 3584 * MIB
ROOT_SIZE = SIZE - sd.ROOT_LBA * sd.SECTOR - MIB
BOOT_SIZE = sd.BOOT_SECTORS * sd.SECTOR
OUT = Path("output")
ARCHIVE = OUT / "debian-13-h68k-arm64-rootfs.tar.xz"


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def create_gpt(image):
    with image.open("xb") as f:
        f.truncate(SIZE)
    spec = f"""label: gpt
unit: sectors

start={sd.BOOT_LBA}, size={sd.BOOT_SECTORS}, type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7, name="BOOT", attrs="LegacyBIOSBootable"
start={sd.ROOT_LBA}, size={ROOT_SIZE // sd.SECTOR}, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="rootfs"
"""
    run("sfdisk", "--no-reread", image, input=spec, text=True)
    pt = sd.table(image)
    boot, root = pt["partitions"]
    sd.require("LegacyBIOSBootable" in boot["attrs"], "boot flag not set")
    marker = dict(disk=pt["id"], boot=boot["uuid"], root=root["uuid"],
                  initial_size=ROOT_SIZE // sd.SECTOR)
    sd.validate(pt, marker, SIZE // sd.SECTOR)
    return marker


def prepare_root(root, marker, root_id, fat_id):
    root.mkdir()
    run("tar", "--numeric-owner", "--acls", "--xattrs", "--xattrs-include=*",
        "--exclude=./dev/*", "-xJf", ARCHIVE, "-C", root)
    fstype = marker["fstype"]
    (root / "etc/fstab").write_text(
        f"UUID={root_id} / {fstype} defaults,noatime 0 {int(fstype == 'ext4')}\n"
        f"UUID={fat_id} /boot/firmware vfat defaults,umask=0077 0 2\n")
    (root / "etc/h68k/boot.conf").write_text(f"{root_id}\n{fat_id}\n")
    (root / "var/lib/h68k/grow-root.json").write_text(json.dumps(marker) + "\n")
    service = "h68k-grow-root.service"
    units = root / "etc/systemd/system"
    shutil.copyfile("image/h68k_grow.py", root / "usr/local/sbin/h68k-grow-root")
    (root / "usr/local/sbin/h68k-grow-root").chmod(0o755)
    shutil.copyfile(Path("image") / service, units / service)
    wants = units / "multi-user.target.wants"
    wants.mkdir(exist_ok=True)
    (wants / service).symlink_to("../" + service)
    for command in ("growpart", "resize2fs", "xfs_growfs", "sfdisk", "partx"):
        sd.require(any((root / d / command).is_file() for d in ("usr/bin", "usr/sbin")),
                   f"missing growth tool: {command}")
    # Use the same script generator as the installed APT hooks. No chroot or mount.
    source = Path("packages/h68k-bsp/update_boot.py")
    sd.require(sha(source) == sha(root / "usr/sbin/h68k-update-boot"), "rebuild BSP and rootfs")
    runpy.run_path(str(source))["update"](root, root_id, fs=fstype)


def prepare_admin(root):
    name = os.environ.get("H68K_USERNAME", "")
    keys = os.environ.get("H68K_AUTHORIZED_KEYS", "")
    if not name and not keys:
        return False
    source = Path("rootfs/overlay/usr/local/sbin/h68k-provision")
    sd.require(source.read_bytes() == (root / "usr/local/sbin/h68k-provision").read_bytes(),
               "rebuild rootfs")
    admin = runpy.run_path(str(source))
    name, keys = admin["parse"](name, keys)
    for file in ("passwd", "group"):
        entries = (root / "etc" / file).read_text().splitlines()
        sd.require(not any(line.startswith(name + ":") for line in entries),
                   f"administrator name already in {file}")
    fw = root / "boot/firmware"
    (fw / admin["USERFILE"]).write_text(name + "\n")
    (fw / admin["KEYFILE"]).write_text(keys)
    return True


@contextmanager
def mount_xfs(partition, mode="rw"):
    # Keep the mount outside the recursively cleaned build tree.
    target = Path(tempfile.mkdtemp(prefix="h68k-xfs-"))
    try:
        run("mount", "-t", "xfs", "-o", f"loop,nodev,nosuid,noexec,{mode}", partition, target)
        try:
            yield target
        finally:
            run("umount", target)
    finally:
        if not target.is_mount():
            target.rmdir()


def make_filesystems(tmp, root, root_id, fat_id, fstype):
    fat, partition = tmp / "boot.fat", tmp / f"root.{fstype}"
    fw = root / "boot/firmware"
    with fat.open("xb") as f:
        f.truncate(BOOT_SIZE)
    run("mkfs.vfat", "-F", "32", "-n", "BOOT", "-i", fat_id.replace("-", ""), fat)
    run("mcopy", "-i", fat, "-s", *sorted(fw.iterdir()), "::/")
    # Keep an empty mount point in the root filesystem, with no stale second script.
    fw.rename(tmp / "firmware")
    fw.mkdir()
    with partition.open("xb") as f:
        f.truncate(ROOT_SIZE)
    if fstype == "xfs":
        run("mkfs.xfs", "-q", "-L", "rootfs", "-m", f"uuid={root_id}", partition)
        with mount_xfs(partition) as target:
            run("cp", "-a", str(root) + "/.", target)
    else:
        run("mkfs.ext4", "-q", "-m", "1", "-L", "rootfs", "-U", root_id, "-d", root, partition)
    return fat, partition


def insert(image, fat, partition):
    sd.require(uboot.LOCK["first_partition_lba"] == sd.BOOT_LBA, "inconsistent boot LBA")
    with image.open("r+b") as disk:
        for name, info in uboot.LOCK["files"].items():
            disk.seek(info["lba"] * sd.SECTOR)
            disk.write((uboot.OUT / name).read_bytes())
        for lba, fs, size in ((sd.BOOT_LBA, fat, BOOT_SIZE), (sd.ROOT_LBA, partition, ROOT_SIZE)):
            sd.require(fs.stat().st_size == size, "partition length mismatch")
            disk.seek(lba * sd.SECTOR)
            with fs.open("rb") as src:
                shutil.copyfileobj(src, disk, MIB)
        disk.flush()
        os.fsync(disk.fileno())


def check_loaders(image):
    with image.open("rb") as disk:
        for name, info in uboot.LOCK["files"].items():
            disk.seek(info["lba"] * sd.SECTOR)
            data = disk.read((uboot.OUT / name).stat().st_size)
            sd.require(hashlib.sha256(data).hexdigest() == info["sha256"], f"bad {name}")


def check_filesystems(tmp, root, fat, partition, root_id, fat_id, fstype):
    for fs, expected in ((fat, fat_id), (partition, root_id)):
        sd.require(sd.read("blkid", "-p", "-s", "UUID", "-o", "value", fs) == expected,
                   f"wrong UUID on {fs}")
    run("fsck.fat", "-n", fat)
    sd.require(sd.read("blkid", "-p", "-s", "TYPE", "-o", "value", partition) == fstype,
               "wrong root filesystem type")
    if fstype == "xfs":
        run("xfs_repair", "-n", "-f", partition)
    else:
        run("e2fsck", "-fn", partition)
    fw = tmp / "firmware"
    bsp = runpy.run_path("packages/h68k-bsp/update_boot.py")
    slots = bsp["read_slots"]((fw / "boot.scr").read_bytes(), root_id, fstype)
    bsp["verify_helper"](root, fw, slots, root_id, fstype)
    sd.require(bsp["FIT_SHA256"] == uboot.LOCK["files"]["u-boot.itb"]["sha256"], "unexpected KASLR loader")
    sd.require(len(slots) == 1 and not (fw / "extlinux/extlinux.conf").exists(),
               "unexpected boot configuration")
    for abi, tag in slots.items():
        bsp["verify_slot"](fw / "h68k", abi, tag)
        slot = fw / "h68k" / tag[:8]
        sd.require(sha(slot / "Image") == sha(root / f"boot/vmlinuz-{abi}") and
                   sha(slot / "board.dtb") == sha(root / "usr/lib/h68k-bsp/dtb/current" / bsp["DTB"])
                   and (slot / "uInitrd").read_bytes() ==
                   bsp["legacy"]((root / f"boot/initrd.img-{abi}").read_bytes(), 3),
                   "wrong boot payload")
    for src in fw.rglob("*"):
        if src.is_file():
            copy = tmp / "readback"
            run("mcopy", "-o", "-i", fat, "::/" + str(src.relative_to(fw)), copy)
            sd.require(sha(copy) == sha(src), f"bad FAT data: {src}")
    paths = ("etc/fstab", "etc/h68k/boot.conf", "var/lib/h68k/grow-root.json",
             "usr/local/sbin/h68k-grow-root", "etc/systemd/system/h68k-grow-root.service")
    if fstype == "xfs":
        with mount_xfs(partition, "ro") as target:
            for path in paths:
                run("cmp", target / path, root / path)
    else:
        for path in paths:
            data = subprocess.check_output(["debugfs", "-R", "cat /" + path, partition])
            sd.require(data == (root / path).read_bytes(), f"bad ext4 data: {path}")


def simulate_growth(image, partition, marker):
    # Only run on the disposable uncompressed file after the release is sealed.
    larger = SIZE + 512 * MIB
    with image.open("r+b") as disk:
        disk.truncate(larger)
    sectors = larger // sd.SECTOR
    count = sd.grow_partition(image, marker, sectors, online=False)
    sd.require(count > marker["initial_size"], "partition did not grow")
    sd.require(sd.grow_partition(image, marker, sectors, online=False) == count,
               "second run changed geometry")
    run("sfdisk", "--verify", image)
    check_loaders(image)
    with partition.open("r+b") as f:
        f.truncate(count * sd.SECTOR)
    if marker["fstype"] == "xfs":
        with mount_xfs(partition) as target:
            before = os.statvfs(target).f_blocks
            run(*sd.resize_command("xfs", None, target))
            stats = os.statvfs(target)
            sd.require(stats.f_blocks > before and stats.f_blocks * stats.f_frsize > ROOT_SIZE,
                       "XFS did not grow")
        run("xfs_repair", "-n", "-f", partition)
        return
    run("e2fsck", "-fp", partition)
    run("resize2fs", partition)
    run("e2fsck", "-fn", partition)
    stats = sd.read("dumpe2fs", "-h", partition)
    values = dict(line.split(":", 1) for line in stats.splitlines() if ":" in line)
    block = int(values["Block size"])
    used = block * int(values["Block count"])
    sd.require(0 <= count * sd.SECTOR - used < block, "ext4 did not fill partition")
    print("SD growth simulation passed", flush=True)


def build(fstype):
    image_name = f"debian-13-h68k-arm64-{fstype}.img"
    sd.require(os.geteuid() == 0 and sys.platform == "linux", "use a Linux build host as root")
    os.environ["LC_ALL"] = "C"
    Path("work").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir="work") as directory:
        tmp = Path(directory).resolve()
        root, image = tmp / "root", tmp / image_name
        marker = create_gpt(image)
        marker["fstype"] = fstype
        root_id = str(uuid.uuid4())
        serial = uuid.uuid4().hex[:8].upper()
        fat_id = serial[:4] + "-" + serial[4:]
        prepare_root(root, marker, root_id, fat_id)
        personal = prepare_admin(root)
        fat, partition = make_filesystems(tmp, root, root_id, fat_id, fstype)
        check_filesystems(tmp, root, fat, partition, root_id, fat_id, fstype)
        insert(image, fat, partition)
        run("sfdisk", "--verify", image)
        check_loaders(image)
        for lba, fs in ((sd.BOOT_LBA, fat), (sd.ROOT_LBA, partition)):
            run("cmp", "-n", str(fs.stat().st_size), fs, image, "0", str(lba * sd.SECTOR))
        xz = tmp / (image_name + ".xz")
        with xz.open("xb") as stream:
            run("xz", "-T2", "-3", "-c", image, stdout=stream)
        with subprocess.Popen(["xz", "-dc", xz], stdout=subprocess.PIPE) as proc:
            sd.require(hashlib.file_digest(proc.stdout, "sha256").hexdigest() == sha(image)
                       and proc.wait() == 0, "compressed image mismatch")
        manifest = tmp / (image_name + ".json")
        manifest.write_text(json.dumps({
            "generated_at": int(xz.stat().st_mtime),
            "source": os.getenv("GITHUB_SHA", "local"),
            "fstype": fstype, "personalized": personal, "image_bytes": SIZE, "root_uuid": root_id, "fat_uuid": fat_id,
            "partition_table": marker, "uboot": uboot.LOCK, "rootfs_sha256": sha(ARCHIVE),
            "kernel": next((root / "boot").glob("vmlinuz-*")).name,
            "boot_script": (tmp / "firmware/boot.scr").read_bytes()[72:].decode(),
        }, indent=2) + "\n")
        simulate_growth(image, partition, marker)
        checksum = tmp / (xz.name + ".sha256")
        checksum.write_text(f"{sha(xz)}  {xz.name}\n")
        for path in (xz, checksum, manifest):
            path.replace(OUT / path.name)
        print(f"Verified {xz.name}: {SIZE // MIB} MiB raw, root UUID {root_id}")


if __name__ == "__main__":
    for variant in ("ext4", "xfs"):
        build(variant)
