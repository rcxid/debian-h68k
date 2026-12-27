"""Test the same public key parser used by image assembly and first boot."""
import importlib.machinery
import importlib.util
from pathlib import Path
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

loader = importlib.machinery.SourceFileLoader("provision", "rootfs/overlay/usr/local/sbin/h68k-provision")
spec = importlib.util.spec_from_loader("provision", loader)
provision = importlib.util.module_from_spec(spec)
loader.exec_module(provision)


class Provision(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.boot = Path(tmp.name)
        self.flag = self.boot / "initial-password"
        self.flag.touch()
        self.keys = self.boot / "authorized_keys"
        self.user = self.boot / "username.txt"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test",
                        "-f", str(self.boot / "temporary")], check=True)
        self.pub = (self.boot / "temporary.pub").read_text()

    def test_custom_name_and_multiple_keys(self):
        name, keys = provision.parse("alice-1\r\n", "# laptop\r\n" + self.pub * 2)
        self.assertEqual(name, "alice-1")
        self.assertEqual(keys, self.pub.replace(" test", "") * 2)

    def test_image_inputs(self):
        with patch.object(sys, "path", ["scripts", *sys.path]):
            prepare = runpy.run_path("scripts/build-image.py")["prepare_admin"]
        root = self.boot / "root"
        fw = root / "boot/firmware"
        fw.mkdir(parents=True)
        shutil.copytree("rootfs/overlay/usr", root / "usr")
        (root / "etc").mkdir()
        for filename in ("passwd", "group"):
            (root / "etc" / filename).write_text("reserved:x:123:\n")
        with patch.dict(os.environ, H68K_USERNAME="", H68K_AUTHORIZED_KEYS=""):
            self.assertFalse(prepare(root))
            self.assertFalse(list(fw.iterdir()))
            os.environ["H68K_USERNAME"] = "reserved"
            os.environ["H68K_AUTHORIZED_KEYS"] = self.pub
            with self.assertRaises(ValueError):
                prepare(root)
            os.environ["H68K_USERNAME"] = "alice"
            self.assertTrue(prepare(root))
            self.assertEqual((fw / "username.txt").read_text(), "alice\n")
            self.assertEqual((fw / "authorized_keys").read_text(), self.pub.replace(" test", ""))

    def test_invalid_input(self):
        for name in ("root", "-o", "../alice", "a b", "a\nb", "a;id"):
            with self.assertRaises(ValueError):
                provision.parse(name, self.pub)
        for value in ("", "# comment", "ssh-ed25519 fake", "-----BEGIN OPENSSH PRIVATE KEY-----",
                      "command=whoami " + self.pub, self.pub + "garbage"):
            with self.assertRaises(ValueError):
                provision.parse("alice", value)

    def test_once_only(self):
        self.keys.write_text(self.pub)
        with patch.object(provision, "install_user") as add, patch.object(provision.os, "sync", create=True):
            provision.provision(self.boot, self.flag)
            self.assertFalse(self.flag.exists())
            self.assertFalse(self.keys.exists())
            self.keys.write_text(self.pub)
            provision.provision(self.boot, self.flag)
            add.assert_called_once_with("h68k", self.pub.replace(" test", ""))

    def test_no_key_or_install_failure(self):
        with patch.object(provision, "install_user", side_effect=OSError) as add:
            provision.provision(self.boot, self.flag)
            add.assert_not_called()
            self.assertTrue(self.flag.exists())
            self.user.write_text("alice")
            self.keys.write_text(self.pub)
            with self.assertRaises(OSError):
                provision.provision(self.boot, self.flag)
            self.assertTrue(self.keys.exists())
            self.assertTrue(self.flag.exists())
