#!/usr/bin/python3 -I
"""Publish Debian 6.12 kernels to the H68K SD boot partition."""
import fcntl
import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import zlib
import subprocess
import sys
import tempfile
from functools import cmp_to_key

DTB = "rk3568-hinlink-h68k.dtb"
ABI = r"6\.12\.[0-9]+[+a-z0-9.~-]*-arm64"
PROBE = "a9c007bf6f11998e813f0c43cde5ee2369de296517adf2d6561cc4cdf91055e4"
HEADER = "# Managed by h68k-bsp\n"
FILES = ("Image", "uInitrd", "board.dtb")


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


def check_mounts(config, fs="ext4"):
    require(fs in ("ext4", "xfs"), "unsupported root filesystem")
    lines = config.read_text().splitlines()
    require(len(lines) == 2, "expected root UUID and FAT UUID on separate lines")
    root, fat = lines
    require(re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", root),
            "invalid root UUID")
    require(re.fullmatch(r"[0-9A-F]{4}-[0-9A-F]{4}", fat), "invalid FAT UUID")
    require(mount_uuid("/", fs) == root, "wrong root filesystem")
    require(mount_uuid("/boot/firmware", "vfat") == fat, "wrong boot filesystem")
    check_sd()
    return root


def check_sd(sysfs=Path("/sys/dev/block")):
    devices = []
    for mount in ("/", "/boot/firmware"):
        dev = subprocess.check_output(["findmnt", "-rn", "-M", mount, "-o", "MAJ:MIN"],
                                      text=True).strip()
        devices.append((sysfs / dev).resolve(strict=True))
    disk = devices[0].parent
    require(devices[1].parent == disk and (disk / "device/type").read_text().strip() == "SD"
            and [(d / "partition").read_text().strip() for d in devices] == ["2", "1"],
            "expected root and BOOT on the same SD card")


def sync_dir(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(path, text):
    if isinstance(text, str):
        text = text.encode()
    if path.exists() and path.read_bytes() == text:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="wb") as stream:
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


def legacy(data, kind):
    """U-Boot legacy image, Linux ARM script or ARM64 ramdisk."""
    if kind == 6:
        data = struct.pack(">II", len(data), 0) + data

    def header(crc):
        return struct.pack(">7I4B32s", 0x27051956, crc, 0, len(data), 0, 0,
                           zlib.crc32(data), 5, 2 if kind == 6 else 22, kind, 0,
                           b"H68K SD" if kind == 6 else b"Debian initrd")
    return header(zlib.crc32(header(0))) + data


def fingerprint(abi, hashes):
    return hashlib.sha256((abi + "".join(hashes)).encode()).hexdigest()


def verify_slot(base, abi, tag):
    slot = base / tag[:8]
    require(fingerprint(abi, [digest(slot / f) for f in FILES]) == tag,
            "damaged boot slot or name collision")


def stage(base, abi, image, initrd, dtb):
    ramdisk = legacy(initrd.read_bytes(), 3)
    tag = fingerprint(abi, [digest(image), hashlib.sha256(ramdisk).hexdigest(), digest(dtb)])
    slot = base / tag[:8]
    if slot.exists():
        verify_slot(base, abi, tag)
        return tag
    size = image.stat().st_size + len(ramdisk) + dtb.stat().st_size
    require(shutil.disk_usage(base).free >= size + 1024 * 1024, "boot partition full")
    tmp = Path(tempfile.mkdtemp(dir=base, prefix=".staging-"))
    try:
        for source, filename in zip((image, ramdisk, dtb), FILES):
            with (tmp / filename).open("wb") as dst:
                if isinstance(source, bytes):
                    dst.write(source)
                else:
                    with source.open("rb") as src:
                        shutil.copyfileobj(src, dst)
                dst.flush()
                os.fsync(dst.fileno())
        require(fingerprint(abi, [digest(tmp / f) for f in FILES]) == tag, "boot copy mismatch")
        sync_dir(tmp)
        tmp.rename(slot)
        sync_dir(base)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)
    return tag


DEVICE = '${devtype} ${devnum}:${distro_bootpart}'


# The SD loader is not an ordinary package payload. Never change its sectors.
FIT_SHA256 = "287f6ddb45cc012746b96d09c026388582fb34f50cc019eb96be279331515aee"


def supported_loader():
    dev = subprocess.check_output(
        ["findmnt", "-rn", "-M", "/boot/firmware", "-o", "MAJ:MIN"], text=True).strip()
    disk = (Path("/sys/dev/block") / dev).resolve(strict=True).parent
    if not re.fullmatch(r"mmcblk[0-9]+", disk.name) or (disk / "device/type").read_text().strip() != "SD":
        return False
    with (Path("/dev") / disk.name).open("rb") as stream:
        stream.seek(16384 * 512)
        return hashlib.sha256(stream.read(3251 * 512)).hexdigest() == FIT_SHA256


def helper(root):
    source = root / "usr/lib/h68k-bsp/kaslr.bin"
    data = source.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    require(0 < len(data) <= 65536 and
            source.with_suffix(".sha256").read_text().strip() == f"{sha}  kaslr.bin",
            "invalid KASLR helper")
    return data, (sha, len(data), zlib.crc32(data))


def helper_name(meta):
    return f"kaslr-{meta[0]}.bin"


def seed_commands(meta):
    sha, size, crc = meta
    # crc32 stores the digest in network order; mw.l uses little endian.
    word = int.from_bytes(crc.to_bytes(4, "big"), "little")
    # RK3568's pinned environment reserves 0x08200000 for overlays.
    # Use the in-place DTB so relocation cannot leave a second seed in RAM.
    return (f"if test -e {DEVICE} no-kaslr.txt; then\n"
            "  echo KASLR helper skipped\n"
            "else\n"
            f"  if load {DEVICE} 0x08200000 h68k/{helper_name(meta)} 10001; then\n"
            f'    if test "${{filesize}}" = "0x{size:x}"; then\n'
            f"      if crc32 0x08200000 {size:x} 0x08210000 && mw.l 0x08210008 {word:08x} 1 && cmp.l 0x08210000 0x08210008 1; then\n"
            "        if fdt addr 0x08300000 0x20000 && fdt set /chosen kaslr-seed [00 00 00 00 00 00 00 00]; then\n"
            "          if go 0x08200000; then\n"
            "            setenv fdt_high 0xffffffffffffffff\n"
            "          fi\n"
            "        fi\n"
            "      fi\n"
            "    fi\n"
            "  fi\n"
            "fi\n")


def verify_helper(root, fw, slots, uuid, fs):
    data, meta = helper(root)
    require((fw / "h68k" / helper_name(meta)).read_bytes() == data,
            "KASLR helper mismatch")
    require((fw / "boot.scr").read_bytes() == script(uuid, slots, fs, meta=meta),
            "KASLR boot script mismatch")


def attempt(tag, meta=None):
    path = "h68k/" + tag[:8]
    fdt = "0x08300000" if meta else "${fdt_addr_r}"
    seed = seed_commands(meta) if meta else ""
    return (f"if load {DEVICE} ${{ramdisk_addr_r}} {path}/uInitrd; then\n"
            f"  if load {DEVICE} {fdt} {path}/board.dtb; then\n"
            f"    if load {DEVICE} ${{kernel_addr_r}} {path}/Image; then\n"
            f"{seed}      booti ${{kernel_addr_r}} ${{ramdisk_addr_r}} {fdt}\n"
            "    fi\n  fi\nfi\n")


def script(uuid, slots, fs="ext4", *, loglevel=4, meta=None):
    require(fs in ("ext4", "xfs"), "unsupported root filesystem")
    tags = list(slots.values())
    text = HEADER + "".join(f"# slot {abi} {tag}\n" for abi, tag in slots.items())
    if meta:
        text += f"# kaslr {meta[0]} {meta[1]} {meta[2]:08x}\n"
    text += (f'setenv bootargs "root=UUID={uuid} rootwait rw rootfstype={fs} '
             f'console=tty1 console=ttyS2,1500000n8 loglevel={loglevel}"\n')
    if len(tags) == 2:
        text += f"if load {DEVICE} ${{ramdisk_addr_r}} rollback.txt 1; then\n"
        text += attempt(tags[1], meta) + "fi\n"
    text += "".join(attempt(tag, meta) for tag in tags)
    return legacy(text.encode(), 6)


def read_slots(data, uuid, fs="ext4"):
    text = data[72:].decode("ascii", errors="replace")
    slots = dict(re.findall(rf"^# slot ({ABI}) ([0-9a-f]{{64}})$", text, re.M))
    match = re.search(r"^# kaslr ([0-9a-f]{64}) ([0-9]{1,5}) ([0-9a-f]{8})$", text, re.M)
    meta = (match[1], int(match[2]), int(match[3], 16)) if match else None
    # Accept the exact legacy script during migration, including its CRCs.
    require(1 <= len(slots) <= 2 and
            any(script(uuid, slots, fs, loglevel=n, meta=meta) == data for n in (4, 7)),
            "unmanaged or damaged boot.scr")
    return slots


def update(root, uuid, expected=None, fs="ext4"):
    require(fs in ("ext4", "xfs"), "unsupported root filesystem")
    boot = root / "boot"
    fw = boot / "firmware"
    base = fw / "h68k"
    menu = fw / "boot.scr"
    ext = fw / "extlinux/extlinux.conf"
    require(not (fw / "boot.scr.uimg").exists(), "boot.scr.uimg overrides boot.scr")
    if ext.exists():
        require(ext.read_text().startswith(HEADER) and not ext.with_suffix(".old").exists(),
                "unmanaged extlinux.conf or existing backup")
    dtb = root / "usr/lib/h68k-bsp/dtb/current" / DTB
    require((dtb.parent / "SHA256SUMS").read_text().strip() == f"{digest(dtb)}  {DTB}",
            "BSP DTB checksum mismatch")
    old = {}
    if menu.exists():
        if digest(menu) == PROBE and uuid == "9580a134-4dec-49ed-a68a-fd32fde53c2a":
            backup = fw / "sd71.scr"
            require(not backup.exists() or digest(backup) == PROBE, "sd71.scr already exists")
            publish(backup, menu.read_bytes())
        else:
            old = read_slots(menu.read_bytes(), uuid, fs)

    versions = [p.name[8:] for p in boot.glob("vmlinuz-*")
                if re.fullmatch(ABI, p.name[8:])]
    if expected:
        require(expected in versions, f"missing or unsupported kernel: {expected}")
    require(versions, "no supported Debian 6.12 arm64 kernel")
    versions = sorted(versions, key=cmp_to_key(compare))[:2]
    slots = {}
    base.mkdir(exist_ok=True)
    for abi in versions:
        image, initrd = boot / f"vmlinuz-{abi}", boot / f"initrd.img-{abi}"
        require((root / "lib/modules" / abi / "modules.dep").is_file(), f"missing modules: {abi}")
        require(initrd.stat().st_size > 0, f"empty initramfs: {abi}")
        with image.open("rb") as stream:
            require(stream.read(64)[56:60] == b"ARM\x64", f"not an ARM64 Image: {abi}")
        if abi in old and (abi != versions[0] or abi != next(iter(old))):
            verify_slot(base, abi, old[abi])
            slots[abi] = old[abi]
        else:
            slots[abi] = stage(base, abi, image, initrd, dtb)

    # Protect the two matching module packages from future apt autoremove.
    rules = ""
    for version in versions:
        literal = version.replace(".", "[.]").replace("+", "[+]")
        rules += f'  "^linux-image-{literal}$";\n'
    publish(root / "etc/apt/apt.conf.d/99h68k-kernels",
            "APT::NeverAutoRemove {\n" + rules + "};\n")
    meta = None
    if root != Path("/") or supported_loader():
        data, meta = helper(root)
        target = base / helper_name(meta)
        publish(target, data)
        require(digest(target) == meta[0], "KASLR helper copy mismatch")
    else:
        print("Unknown SD U-Boot: keeping standard boot without KASLR helper", file=sys.stderr)
    publish(menu, script(uuid, slots, fs, meta=meta))
    if ext.exists():
        ext.rename(ext.with_suffix(".old"))
        sync_dir(ext.parent)
    for tag in set(old.values()) - set(slots.values()):
        path = base / tag[:8]
        if path.is_dir() and {p.name for p in path.iterdir()} == set(FILES):
            shutil.rmtree(path)
    print("H68K boot order:", ", ".join(versions))


def main():
    with open("/run/h68k-update-boot.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        fs = subprocess.check_output(["findmnt", "-rn", "-M", "/", "-o", "FSTYPE"],
                                     text=True).strip()
        uuid = check_mounts(Path("/etc/h68k/boot.conf"), fs)
        update(Path("/"), uuid, sys.argv[1] if len(sys.argv) > 1 else None, fs=fs)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"h68k-update-boot: {exc}")
