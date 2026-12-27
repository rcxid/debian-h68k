"""Offline checks for the Minimal defaults. Never run a real chroot."""
import os
from pathlib import Path
import runpy
import subprocess
import tarfile
import tempfile
import unittest

verify = runpy.run_path("scripts/verify-rootfs.py")["verify_defaults"]


class Minimal(unittest.TestCase):
    def test_configure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "etc").mkdir()
            (root / "etc/timezone").write_text("UTC\n")
            stub = root / "chroot"
            stub.write_text('#!/bin/sh\necho "$@" >> "$1/calls"\n'
                            'if [ "$4" = is-enabled ]; then echo disabled; exit 1; fi\n')
            stub.chmod(0o755)
            env = dict(os.environ, PATH=tmp + ":" + os.environ["PATH"])
            cmd = ["bash", "scripts/configure-minimal.sh", tmp]
            # Use a nonexistent zone so the host path stays safe even on regression.
            rejected = subprocess.run(cmd[:2] + ["/", "H68K-invalid-zone"], env=env,
                                      capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertFalse(rejected.stderr)
            for zone in ("Asia/Shanghai", "Etc/UTC"):
                path = Path("usr/share/zoneinfo") / zone
                (root / path.parent).mkdir(parents=True)
                (root / path).write_bytes(b"TZif2")
                subprocess.run(cmd + [zone], env=env, check=True)
                self.assertEqual(os.readlink(root / "etc/localtime"), "/" + str(path))
                self.assertEqual((root / "etc/timezone").read_text(), zone + "\n")
            for zone in ("../etc/passwd", "/tmp", "Missing"):
                self.assertNotEqual(subprocess.run(cmd + [zone], env=env,
                                                   capture_output=True).returncode, 0)
            calls = (root / "calls").read_text()
            self.assertEqual(calls.count("set-default multi-user.target"), 2)
            self.assertEqual(calls.count("disable wpa_supplicant.service"), 2)

    def test_archive(self):
        files = {"etc/machine-id": tarfile.TarInfo()}
        for key, target in (("etc/localtime", "/usr/share/zoneinfo/Asia/Shanghai"),
                            ("etc/systemd/system/default.target", "multi-user.target"),
                            ("var/lib/dbus/machine-id", "/etc/machine-id")):
            files[key] = tarfile.TarInfo()
            files[key].type = tarfile.SYMTYPE
            files[key].linkname = target
        # Debian keeps package state even after systemctl disable.
        suffix = "multi-user.target.wants/wpa_supplicant.service"
        files["var/lib/systemd/deb-systemd-helper-enabled/" + suffix] = tarfile.TarInfo()
        verify(files, "Asia/Shanghai")
        for prefix in ("etc", "run", "usr/local/lib", "usr/lib", "lib"):
            path = prefix + "/systemd/system/" + suffix
            link = tarfile.TarInfo()
            link.type = tarfile.SYMTYPE
            link.linkname = "/usr/lib/systemd/system/wpa_supplicant.service"
            with self.assertRaisesRegex(ValueError, path):
                verify({**files, path: link}, "Asia/Shanghai")
        with self.assertRaises(ValueError):
            verify(files, "Etc/UTC")
        for path in ("var/lib/systemd/random-seed",
                     "etc/systemd/system/multi-user.target.wants/wpa_supplicant.service"):
            with self.assertRaises(ValueError):
                verify({**files, path: tarfile.TarInfo()}, "Asia/Shanghai")
        files["etc/machine-id"].size = 32
        with self.assertRaises(ValueError):
            verify(files, "Asia/Shanghai")
