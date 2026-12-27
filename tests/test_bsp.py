"""Exercise the actual installed BSP files without mounting or writing devices."""
import hashlib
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
        self.menu = self.fat / "extlinux/extlinux.conf"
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
        paths = re.findall(r"^    FDT /(.+)$", self.menu.read_text(), re.M)
        return [self.fat / path for path in paths]

    def test_installed_hooks_and_noop(self):
        for hook in ("kernel/postinst.d", "kernel/postrm.d", "initramfs/post-update.d"):
            self.assertTrue(os.access(self.root / "etc" / hook / "zz-h68k-boot", os.X_OK))
        before = self.menu.stat().st_ino
        self.sync()
        self.assertEqual(before, self.menu.stat().st_ino)
        self.assertIn("root=UUID=" + UUID, self.menu.read_text())
        self.assertEqual(self.dtbs()[0].read_bytes(), self.dtb.read_bytes())

    def test_upgrade_and_fallback(self):
        first = self.dtbs()[0]
        self.kernel(NEW)
        self.kernel("6.18.1-arm64")
        self.sync()
        current, fallback = self.dtbs()
        self.assertEqual(fallback, first)
        self.assertIn(NEW, str(current))
        self.assertNotIn("6.18", self.menu.read_text())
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
        self.assertEqual(self.dtbs()[0].with_name("initrd").read_bytes(), b"updated")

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
        with patch.object(self.bsp, "mount_uuid", side_effect=[UUID, "1234-ABCD"]):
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
