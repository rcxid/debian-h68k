"""Exercise the actual installed BSP files without mounting or writing devices."""
import hashlib
import contextlib
import io
import runpy
import struct
import zlib
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

UUID = "11111111-2222-3333-4444-555555555555"
OLD = "6.12.99+deb13-arm64"
NEW = "6.12.122+deb13-arm64"


class BootPackage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        control = Path("packages/h68k-bsp/control").read_text()
        version = re.search(r"^Version: (.+)$", control, re.M)[1]
        pkg = Path(f"output/h68k-bsp_{version}_arm64.deb")
        subprocess.run(["dpkg-deb", "-x", pkg, self.root], check=True)
        loader = importlib.machinery.SourceFileLoader(
            "bsp", str(self.root / "usr/sbin/h68k-update-boot"))
        spec = importlib.util.spec_from_loader("bsp", loader)
        self.bsp = importlib.util.module_from_spec(spec)
        loader.exec_module(self.bsp)
        self.boot = self.root / "boot"
        self.fat = self.boot / "firmware"
        self.fat.mkdir(parents=True)
        self.apt = self.root / "etc/apt/apt.conf.d/99h68k-kernels"
        self.apt.parent.mkdir(parents=True)
        self.menu = self.fat / "boot.scr"
        self.dtb = self.root / "usr/lib/h68k-bsp/dtb/current" / self.bsp.DTB
        self.kernel(OLD)
        self.sync()

    def kernel(self, abi):
        modules = self.root / "lib/modules" / abi
        modules.mkdir(parents=True)
        (modules / "modules.dep").touch()
        (self.boot / f"vmlinuz-{abi}").write_bytes(bytes(56) + b"ARM\x64" + bytes(4))
        (self.boot / f"initrd.img-{abi}").write_bytes(abi.encode())

    def sync(self):
        self.bsp.update(self.root, UUID)

    def dtbs(self):
        slots = self.bsp.read_slots(self.menu.read_bytes(), UUID)
        return [self.fat / "h68k" / tag[:8] / "board.dtb" for tag in slots.values()]

    def payload(self, path, kind):
        data = path.read_bytes()
        magic, crc, _, size, _, _, checksum, osid, arch, typ, comp = struct.unpack(
            ">7I4B", data[:32])
        self.assertEqual((magic, osid, arch, typ, comp),
                         (0x27051956, 5, 2 if kind == 6 else 22, kind, 0))
        self.assertEqual(crc, zlib.crc32(data[:4] + bytes(4) + data[8:64]))
        self.assertEqual(size, len(data) - 64)
        self.assertEqual(checksum, zlib.crc32(data[64:]))
        if kind == 6:
            self.assertEqual(struct.unpack(">II", data[64:72]), (size - 8, 0))
            return data[72:].decode()
        return data[64:]

    def test_kaslr_parser(self):
        exe = self.root / "parser"
        subprocess.run(["cc", "-Wall", "-Werror", "tests/kaslr.c", "-o", exe], check=True)
        for pad in ("a", "an unrelated property that moves the chosen node"):
            tree = f'/dts-v1/; / {{ model = "{pad}"; chosen {{ kaslr-seed = <0 0>; }}; }};'
            data = subprocess.check_output(["dtc", "-I", "dts", "-O", "dtb"], input=tree.encode())
            subprocess.run([exe], input=data, check=True)

    def test_seed_legacy_and_rollback(self):
        slots = self.bsp.read_slots(self.menu.read_bytes(), UUID)
        self.menu.write_bytes(self.bsp.script(UUID, slots))
        self.sync()
        self.bsp.verify_helper(self.root, self.fat, slots, UUID, "ext4")
        self.kernel(NEW)
        self.sync()
        script = self.payload(self.menu, 6)
        self.assertEqual(script.count("go 0x08200000"), 3)
        self.assertEqual(script.count("fdt set /chosen kaslr-seed"), 3)
        self.assertEqual(script.count("no-kaslr.txt"), 3)
        self.assertEqual(script.count("crc32 "), 3)
        self.assertEqual(script.count("booti "), 3)
        self.assertNotIn("kaslr-seed", self.dtbs()[0].read_bytes().decode(errors="ignore"))

    def test_boot_paths(self):
        # Execute generated branch logic with stand-ins for U-Boot commands.
        # This checks ordering and fallback, not the Hush parser or MMIO.
        self.kernel(NEW)
        self.sync()
        current, previous = [p.parent.name for p in self.dtbs()]
        script = self.payload(self.menu, 6)
        size = self.bsp.helper(self.root)[1][1]
        stub = """
setenv() { :; }
load() {
    case "$4" in
        rollback.txt) [ "$mode" = rollback ];;
        */uInitrd) slot=$4; [ "$mode" != failfirst ] || [ "$4" != "h68k/$latest/uInitrd" ];;
        *.bin) filesize=$expected; [ "$mode" != missing ];;
        *) return 0;;
    esac
}
crc32() { :; }
mw() { :; }
cmpword() { [ "$mode" != corrupt ]; }
fdt() { [ "$mode" != nofdt ]; }
go() { echo called; [ "$mode" != timeout ]; }
booti() { echo "$slot"; exit 0; }
"""
        # Our test shell only accepts identifiers as function names.
        script = script.replace("test -e " + self.bsp.DEVICE, "test -e")
        script = script.replace("mw.l ", "mw ").replace("cmp.l ", "cmpword ")
        for mode in ("normal", "rollback", "failfirst", "missing", "corrupt", "nofdt", "timeout", "skip"):
            with self.subTest(mode=mode):
                if mode == "skip":
                    (self.fat / "no-kaslr.txt").touch()
                result = subprocess.check_output(["sh", "-c", stub + script], cwd=self.fat,
                    env=dict(mode=mode, latest=current, expected=hex(size), devtype="mmc",
                             devnum="1", distro_bootpart="1", ramdisk_addr_r="0xa200000",
                             kernel_addr_r="0x280000"), text=True)
                selected = previous if mode in ("rollback", "failfirst") else current
                self.assertEqual(result.splitlines()[-1], f"h68k/{selected}/uInitrd")
                self.assertEqual("called" in result, mode in ("normal", "rollback", "failfirst", "timeout"))

    def test_seed_repair(self):
        self.prepare_board()
        target = next((self.fat / "h68k").glob("kaslr-*.bin"))
        target.write_bytes(b"bad")
        self.assertEqual(self.diagnostics()[0], 2)
        self.sync()
        self.assertEqual(self.diagnostics()[0], 0)
        (self.fat / "no-kaslr.txt").touch()
        self.assertEqual(self.diagnostics()[0], 1)
        original = self.menu.read_bytes()
        (self.root / "usr/lib/h68k-bsp/kaslr.bin").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "invalid KASLR"):
            self.sync()
        self.assertEqual(original, self.menu.read_bytes())

    def test_loglevel_migration(self):
        slots = self.bsp.read_slots(self.menu.read_bytes(), UUID)
        current = self.menu.read_bytes()
        self.assertIn("loglevel=4", self.payload(self.menu, 6))
        self.menu.write_bytes(self.bsp.script(UUID, slots, loglevel=7))
        self.sync()
        self.assertEqual(current, self.menu.read_bytes())
        self.menu.write_bytes(self.bsp.script(UUID, slots, loglevel=3))
        with self.assertRaises(ValueError):
            self.sync()

    def test_kernel_log(self):
        check = runpy.run_path(str(self.root / "usr/sbin/h68k-check"))["check_log"]
        for fs, fault in (("ext4", "EXT4-fs error (device mmcblk1p2): bad inode"),
                          ("xfs", "XFS (mmcblk1p2): Metadata corruption detected"),
                          ("xfs", "I/O error, dev mmcblk1, sector 123")):
            events = []
            check("KASLR disabled due to lack of seed\n" + fault, fs, "mmcblk1p2",
                  lambda level, msg: events.append(level))
            self.assertEqual(events, ["WARN", "FAIL"])
        events = []
        check("KASLR enabled\nXFS (mmcblk1p2): Ending clean mount\nI/O error, dev mmcblk10",
              "xfs", "mmcblk1p2", lambda level, msg: events.append(level))
        self.assertEqual(events, ["OK", "OK"])

    def test_sd_health(self):
        check = runpy.run_path(str(self.root / "usr/sbin/h68k-check"))["sd_counters"]
        disk = self.root / "sys/devices/mmc_host/mmc2/mmc2:0001/block/mmcblk7"
        (disk / "device").mkdir(parents=True)
        (disk / "device/type").write_text("SD")
        link = self.root / "sys/class/block/mmcblk7p2"
        link.parent.mkdir(parents=True)
        link.symlink_to(disk / link.name)
        stats = self.root / "sys/kernel/debug/mmc2/err_stats"
        stats.parent.mkdir(parents=True)
        events = []
        report = lambda level, msg: events.append((level, msg))
        check(self.root, link.name, report)
        self.assertTrue(all(level == "WARN" for level, _ in events))
        stats.write_text("# Data CRC Errors Occurred: 2\n# Request Timedout: 1\n")
        check(self.root, link.name, report)
        self.assertEqual(events[-1], ("WARN", "SD mmc2 CRC=2, timeout=1"))

    def test_pcie_and_ntp(self):
        check = runpy.run_path(str(self.root / "usr/sbin/h68k-check"))["check_runtime"]
        for port in (1, 2):
            dev = self.root / f"sys/bus/pci/devices/000{port}:01:00.0"
            dev.mkdir(parents=True)
            (dev / "current_link_speed").write_text("5.0 GT/s PCIe" if port == 1 else "2.5 GT/s PCIe")
            (dev / "current_link_width").write_text("1")
        events = []
        with patch.dict(check.__globals__, command=lambda *args: "no"):
            check(self.root, "xfs", lambda level, msg: events.append(level))
        self.assertEqual(events, ["OK", "WARN", "WARN", "WARN"])

    def test_migrate(self):
        ext = self.fat / "extlinux/extlinux.conf"
        ext.parent.mkdir()
        ext.write_text(self.bsp.HEADER + "DEFAULT current\n")
        self.menu.write_bytes(b"test probe")
        with patch.object(self.bsp, "PROBE", self.bsp.digest(self.menu)):
            self.bsp.update(self.root, "9580a134-4dec-49ed-a68a-fd32fde53c2a")
        self.assertFalse(ext.exists())
        self.assertTrue(ext.with_suffix(".old").exists())
        self.assertEqual((self.fat / "sd71.scr").read_bytes(), b"test probe")
        self.assertNotIn("fatwrite", self.payload(self.menu, 6))

    def test_sd_only(self):
        disk = self.root / "disk"
        (disk / "device").mkdir(parents=True)
        for i in ("1", "2"):
            (disk / i).mkdir()
            (disk / i / "partition").write_text(i)
        with patch.object(subprocess, "check_output", side_effect=["2", "1"] * 2):
            (disk / "device/type").write_text("SD")
            self.bsp.check_sd(disk)
            (disk / "device/type").write_text("MMC")
            with self.assertRaisesRegex(ValueError, "same SD"):
                self.bsp.check_sd(disk)

    def diagnostics(self, fs="ext4", failed=""):
        path = self.root / "usr/sbin/h68k-check"
        self.assertTrue(os.access(path, os.X_OK))
        check = runpy.run_path(str(path))["check"]
        out = io.StringIO()
        with patch.dict(check.__globals__, mount_type=lambda: fs, network=lambda: 4,
                        mesa_version=lambda: "not installed (optional)",
                        check_runtime=lambda *args: None,
                        command=lambda *args: failed), patch.object(
                check.__globals__["boot"], "check_mounts", return_value=UUID), \
                contextlib.redirect_stdout(out):
            status = check(self.root, OLD)
        return status, out.getvalue()

    def prepare_board(self, fs="ext4"):
        for device in ("fe8a0000.usb2phy", "fe8b0000.usb2phy", "fd000000.usb"):
            (self.root / "sys/bus/platform/devices" / device / "driver").mkdir(parents=True)
        gpu = self.root / "sys/bus/platform/devices/fde60000.gpu"
        (gpu / "drm/renderD129").mkdir(parents=True)
        (gpu / "panfrost").mkdir()
        (gpu / "driver").symlink_to("panfrost")
        (self.root / "dev/dri").mkdir(parents=True)
        (self.root / "dev/dri/renderD129").symlink_to("/dev/null")
        cfg = self.root / "etc/h68k/boot.conf"
        cfg.parent.mkdir(exist_ok=True)
        cfg.write_text(UUID + "\n1234-ABCD\n")
        tree = self.root / "proc/device-tree"
        tree.mkdir(parents=True)
        (tree / "compatible").write_bytes(b"hinlink,h68k\0rockchip,rk3568\0")
        modules = self.root / "lib/modules" / OLD
        names = [fs, "dw_mmc-rockchip", "dwmac-rk", "r8169"]
        for name in names:
            (modules / (name + ".ko.xz")).touch()
        (modules / "modules.dep").write_text("".join(n + ".ko.xz:\n" for n in names))

    def test_optional_mesa(self):
        version = runpy.run_path(str(self.root / "usr/sbin/h68k-info"))["mesa_version"]
        with patch.object(subprocess, "run") as query:
            query.return_value = subprocess.CompletedProcess([], 1, "")
            self.assertEqual(version(), "not installed (optional)")
            query.return_value = subprocess.CompletedProcess([], 0, "installed 25.0.7")
            self.assertEqual(version(), "25.0.7")

    def test_gpu_minimal(self):
        self.prepare_board()
        status, output = self.diagnostics()
        self.assertEqual(status, 0)
        self.assertIn("renderD129", output)
        self.assertIn("not installed (optional)", output)
        gpu = self.root / "sys/bus/platform/devices/fde60000.gpu"
        (gpu / "driver").unlink()
        self.assertEqual(self.diagnostics()[0], 1)
        (gpu / "driver").symlink_to("panfrost")
        (self.root / "dev/dri/renderD129").unlink()
        self.assertEqual(self.diagnostics()[0], 1)

    def test_diagnostic_status(self):
        self.prepare_board()
        self.assertEqual(self.diagnostics()[0], 0)
        self.assertEqual(self.diagnostics(failed="broken.service")[0], 1)
        (self.fat / "rollback.txt").write_text("1")
        self.assertEqual(self.diagnostics()[0], 1)
        self.dtbs()[0].write_bytes(b"bad")
        self.assertEqual(self.diagnostics()[0], 2)
        self.assertEqual(self.dtbs()[0].read_bytes(), b"bad")

    def test_diagnostic_xfs_modules(self):
        self.menu.unlink()
        self.bsp.update(self.root, UUID, fs="xfs")
        self.prepare_board("xfs")
        self.assertEqual(self.diagnostics("xfs")[0], 0)
        (self.root / "lib/modules" / OLD / "xfs.ko.xz").unlink()
        status, report = self.diagnostics("xfs")
        self.assertEqual(status, 2)
        self.assertIn("missing modules: xfs", report)

    def test_diagnostic_stale_initrd_and_script(self):
        self.prepare_board()
        (self.boot / f"initrd.img-{OLD}").write_bytes(b"stale")
        self.assertIn("stale uInitrd", self.diagnostics()[1])
        self.menu.write_bytes(b"broken")
        self.assertEqual(self.diagnostics()[0], 2)

    def test_installed_hooks_and_noop(self):
        for hook in ("kernel/postinst.d", "kernel/postrm.d", "initramfs/post-update.d"):
            self.assertTrue(os.access(self.root / "etc" / hook / "zz-h68k-boot", os.X_OK))
        before = self.menu.stat().st_ino
        self.sync()
        self.assertEqual(before, self.menu.stat().st_ino)
        self.assertIn("root=UUID=" + UUID, self.payload(self.menu, 6))
        self.assertEqual(self.dtbs()[0].read_bytes(), self.dtb.read_bytes())

    def test_xfs_upgrade(self):
        self.menu.unlink()
        self.bsp.update(self.root, UUID, fs="xfs")
        self.kernel(NEW)
        self.bsp.update(self.root, UUID, NEW, fs="xfs")
        self.assertIn("rootfstype=xfs ", self.payload(self.menu, 6))
        slots = self.bsp.read_slots(self.menu.read_bytes(), UUID, "xfs")
        self.assertEqual(list(slots), [NEW, OLD])
        with self.assertRaises(ValueError):
            self.sync()
        with self.assertRaises(ValueError):
            self.bsp.update(self.root, UUID, fs="invalid")

    def test_upgrade_and_fallback(self):
        first = self.dtbs()[0]
        self.kernel(NEW)
        self.kernel("6.18.1-arm64")
        self.sync()
        current, fallback = self.dtbs()
        self.assertEqual(fallback, first)
        cmd = self.payload(self.menu, 6)
        self.assertIn(NEW, cmd)
        self.assertIn("rollback.txt 1", cmd)
        self.assertLess(cmd.index(fallback.parent.name + "/Image"),
                        cmd.index(current.parent.name + "/Image"))
        self.assertNotIn("6.18", self.payload(self.menu, 6))
        self.assertEqual(current.read_bytes(), fallback.read_bytes())
        self.assertEqual(self.apt.read_text().count("linux-image-"), 2)
        (self.boot / f"vmlinuz-{NEW}").unlink()
        self.sync()
        self.assertEqual(self.dtbs(), [first])
        self.assertFalse(current.exists())

    def test_bsp_update_keeps_previous_dtb(self):
        self.kernel(NEW)
        self.sync()
        original = self.dtb.read_bytes()
        changed = original + b"test"
        self.dtb.write_bytes(changed)
        self.dtb.with_name("SHA256SUMS").write_text(
            f"{hashlib.sha256(changed).hexdigest()}  {self.dtb.name}\n")
        self.sync()
        a, b = self.dtbs()
        self.assertEqual(a.read_bytes(), changed)
        self.assertEqual(b.read_bytes(), original)

    def test_initramfs_only(self):
        prior = self.dtbs()[0]
        (self.boot / f"initrd.img-{OLD}").write_bytes(b"updated")
        self.sync()
        self.assertFalse(prior.exists())
        self.assertEqual(self.payload(self.dtbs()[0].with_name("uInitrd"), 3), b"updated")

    def test_bad_inputs_preserve_menu(self):
        before = self.menu.read_bytes()
        self.kernel(NEW)
        for file in (self.dtb, self.boot / f"initrd.img-{NEW}", self.boot / f"vmlinuz-{NEW}",
                     self.root / "lib/modules" / NEW / "modules.dep"):
            with self.subTest(file=file):
                original = file.read_bytes()
                file.unlink()
                with self.assertRaises((ValueError, OSError)):
                    self.bsp.update(self.root, UUID, NEW)
                file.write_bytes(original)
                self.assertEqual(self.menu.read_bytes(), before)
        self.dtb.write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.sync()
        self.assertEqual(self.menu.read_bytes(), before)

    def test_failed_copy_and_full_volume(self):
        self.kernel(NEW)
        before = self.menu.read_bytes()
        with patch.object(shutil, "copyfileobj", side_effect=OSError("write failure")):
            with self.assertRaises(OSError):
                self.sync()
        with patch.object(shutil, "disk_usage") as usage:
            usage.return_value.free = 1
            with self.assertRaisesRegex(ValueError, "full"):
                self.sync()
        self.assertEqual(self.menu.read_bytes(), before)
        self.assertTrue(self.dtbs()[0].exists())

    def test_mount_validation(self):
        cfg = self.root / "boot.conf"
        cfg.write_text(UUID + "\n1234-ABCD\n")
        with patch.object(self.bsp, "mount_uuid", side_effect=[UUID, "1234-ABCD"]), patch.object(self.bsp, "check_sd"):
            self.assertEqual(self.bsp.check_mounts(cfg), UUID)
        for mounts in ([UUID, ""], [UUID, "AAAA-BBBB"], ["wrong-root"]):
            with patch.object(self.bsp, "mount_uuid", side_effect=mounts):
                with self.assertRaises(ValueError):
                    self.bsp.check_mounts(cfg)

    def test_unsupported_upgrade(self):
        self.kernel("6.18.1-arm64")
        before = self.menu.read_bytes()
        with self.assertRaisesRegex(ValueError, "unsupported kernel"):
            self.bsp.update(self.root, UUID, "6.18.1-arm64")
        self.assertEqual(before, self.menu.read_bytes())

    def test_invalid_image(self):
        (self.boot / f"vmlinuz-{OLD}").write_bytes(b"compressed")
        with self.assertRaisesRegex(ValueError, "ARM64 Image"):
            self.sync()

    def test_unmanaged_menu(self):
        self.menu.write_text("DEFAULT rescue\n")
        with self.assertRaisesRegex(ValueError, "unmanaged"):
            self.sync()
        self.assertEqual(self.menu.read_text(), "DEFAULT rescue\n")
