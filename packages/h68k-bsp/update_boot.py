#!/usr/bin/python3 -I
"""Publish Debian 6.12 kernels to the H68K SD boot partition."""
import fcntl
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from functools import cmp_to_key

DTB = "rk3568-hinlink-h68k.dtb"
ABI = r"6\.12\.[0-9]+[+a-z0-9.~-]*-arm64"
SLOT = rf"({ABI})-([0-9a-f]{{24}})"
HEADER = "# Managed by h68k-bsp\n"
FILES = ("Image", "initrd", DTB)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def compare(a, b):
    result = subprocess.run(["dpkg", "--compare-versions", a, "gt", b])
    require(result.returncode in (0, 1), "dpkg version comparison failed")
    return -1 if result.returncode == 0 else 1


def mount_uuid(path, fs):
    return subprocess.check_output(
        ["findmnt", "-rn", "-M", path, "-t", fs, "-O", "rw", "-o", "UUID"],
        text=True).strip()


def check_mounts(config):
    lines = config.read_text().splitlines()
    require(len(lines) == 2, "expected root UUID and FAT UUID on separate lines")
    root, fat = lines
    require(re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", root),
            "invalid root UUID")
    require(re.fullmatch(r"[0-9A-F]{4}-[0-9A-F]{4}", fat), "invalid FAT UUID")
    require(mount_uuid("/", "ext4") == root, "wrong root filesystem")
    require(mount_uuid("/boot/firmware", "vfat") == fat, "wrong boot filesystem")
    return root


def sync_dir(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(path, text):
    if path.exists() and path.read_text() == text:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as stream:
        tmp = Path(stream.name)
        try:
            if path.name == "99h68k-kernels":
                os.fchmod(stream.fileno(), 0o644)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            tmp.replace(path)
            sync_dir(path.parent)
        finally:
            tmp.unlink(missing_ok=True)


def slot_name(abi, inputs):
    hashes = [digest(p) for p in inputs]
    tag = hashlib.sha256("".join(hashes).encode()).hexdigest()[:24]
    return f"{abi}-{tag}"


def stage(base, abi, inputs):
    name = slot_name(abi, inputs)
    slot = base / name
    if slot.exists():
        require(slot_name(abi, [slot / f for f in FILES]) == name, "damaged existing slot")
        return name
    size = sum(p.stat().st_size for p in inputs)
    require(shutil.disk_usage(base).free >= size + 1024 * 1024, "boot partition full")
    tmp = Path(tempfile.mkdtemp(dir=base, prefix=".staging-"))
    try:
        for source, filename in zip(inputs, FILES):
            with source.open("rb") as src, (tmp / filename).open("wb") as dst:
                shutil.copyfileobj(src, dst)
                dst.flush()
                os.fsync(dst.fileno())
        require(slot_name(abi, [tmp / f for f in FILES]) == name, "boot copy mismatch")
        sync_dir(tmp)
        tmp.rename(slot)
        sync_dir(base)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)
    return name


def menu_entry(label, abi, name, uuid):
    prefix = "/h68k/" + name
    return (f"LABEL {label}\n    MENU LABEL Debian {abi}\n"
            f"    LINUX {prefix}/Image\n    INITRD {prefix}/initrd\n"
            f"    FDT {prefix}/{DTB}\n"
            f"    APPEND root=UUID={uuid} rootwait rw console=ttyS2,1500000n8\n")


def update(root, uuid, expected=None):
    boot = root / "boot"
    base = boot / "firmware/h68k"
    menu = boot / "firmware/extlinux/extlinux.conf"
    dtb = root / "usr/lib/h68k-bsp/dtb/current" / DTB
    require((dtb.parent / "SHA256SUMS").read_text().strip() == f"{digest(dtb)}  {DTB}",
            "BSP DTB checksum mismatch")
    old = {}
    if menu.exists():
        text = menu.read_text()
        require(text.startswith(HEADER), "refusing to replace unmanaged extlinux.conf")
        for match in re.finditer(rf"^    LINUX /h68k/{SLOT}/Image$", text, re.M):
            old[match[1]] = base / f"{match[1]}-{match[2]}"

    versions = [p.name[8:] for p in boot.glob("vmlinuz-*")
                if re.fullmatch(ABI, p.name[8:])]
    if expected:
        require(expected in versions, f"missing or unsupported kernel: {expected}")
    require(versions, "no supported Debian 6.12 arm64 kernel")
    versions = sorted(versions, key=cmp_to_key(compare))[:2]
    entries = HEADER + "DEFAULT current\nPROMPT 1\nTIMEOUT 30\n"
    keep = set()
    base.mkdir(exist_ok=True)
    menu.parent.mkdir(exist_ok=True)
    for label, abi in zip(("current", "previous"), versions):
        image, initrd = boot / f"vmlinuz-{abi}", boot / f"initrd.img-{abi}"
        require((root / "lib/modules" / abi / "modules.dep").is_file(), f"missing modules: {abi}")
        require(initrd.stat().st_size > 0, f"empty initramfs: {abi}")
        with image.open("rb") as stream:
            require(stream.read(64)[56:60] == b"ARM\x64", f"not an ARM64 Image: {abi}")
        selected = dtb
        if abi in old and (label == "previous" or abi != next(iter(old))):
            prior = old[abi]
            require(slot_name(abi, [prior / f for f in FILES]) == prior.name,
                    "damaged fallback slot")
            selected = prior / DTB
        name = stage(base, abi, [image, initrd, selected])
        keep.add(name)
        entries += menu_entry(label, abi, name, uuid)

    # Protect the two matching module packages from future apt autoremove.
    rules = ""
    for version in versions:
        literal = version.replace(".", "[.]").replace("+", "[+]")
        rules += f'  "^linux-image-{literal}$";\n'
    publish(root / "etc/apt/apt.conf.d/99h68k-kernels",
            "APT::NeverAutoRemove {\n" + rules + "};\n")
    publish(menu, entries)
    # Only prune known generations after the new menu has been synced.
    for path in base.iterdir():
        if path.name not in keep and re.fullmatch(SLOT, path.name) and path.is_dir():
            if {p.name for p in path.iterdir()} == set(FILES):
                shutil.rmtree(path)
    print("H68K boot menu:", ", ".join(versions))


def main():
    with open("/run/h68k-update-boot.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        uuid = check_mounts(Path("/etc/h68k/boot.conf"))
        update(Path("/"), uuid, sys.argv[1] if len(sys.argv) > 1 else None)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"h68k-update-boot: {exc}")
