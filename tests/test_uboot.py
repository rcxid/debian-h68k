"""Run after make uboot. Tests only touch temporary files and in-memory copies."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import uboot


class BootTests(unittest.TestCase):
    def setUp(self):
        self.files = {name: (uboot.OUT / name).read_bytes() for name in uboot.LOCK["files"]}

    def test_reject_untrusted_package_before_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "corrupt.deb"
            package.write_bytes(b"not a deb")
            with self.assertRaisesRegex(ValueError, "deb SHA256"):
                uboot.unpack(package)

    def test_overlapping_partition(self):
        with patch.dict(uboot.LOCK, first_partition_lba=16384):
            with self.assertRaisesRegex(ValueError, "unsafe SD offset"):
                uboot.check_layout(self.files)

    def test_corrupt_payload_inside_fit(self):
        damaged = bytearray(self.files["u-boot.itb"])
        damaged[0x1000] ^= 1
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "FIT hash mismatch: uboot"):
                uboot.check_fit(damaged, Path(tmp))

    def test_corrupt_loader(self):
        self.files["idbloader.img"] = b""
        with self.assertRaisesRegex(ValueError, "wrong SHA256"):
            uboot.check_layout(self.files)
