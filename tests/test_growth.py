"""Guard checks for the SD-only one-shot service; no real devices required."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from image import h68k_grow as sd


class SDGrowth(unittest.TestCase):
    def setUp(self):
        self.pt = {"label": "gpt", "unit": "sectors", "sectorsize": 512, "id": "disk",
                   "partitions": [
                       {"uuid": "fat", "start": sd.BOOT_LBA, "size": sd.BOOT_SECTORS},
                       {"uuid": "root", "start": sd.ROOT_LBA, "size": 100000}]}
        self.marker = dict(disk="disk", boot="fat", root="root", initial_size=100000)
        self.sectors = sd.ROOT_LBA + 100000 + sd.GPT_TAIL

    def test_only_sd_and_matching_partitions(self):
        self.assertEqual(sd.sd_device("mmcblk12p2", "mmcblk12p1", "SD"), "/dev/mmcblk12")
        for root, boot, card in (("mmcblk0p2", "mmcblk0p1", "MMC"),
                                 ("mmcblk1p2", "mmcblk0p1", "SD"),
                                 ("mmcblk1p1", "mmcblk1p2", "SD"),
                                 ("sda2", "sda1", "SD")):
            with self.assertRaises(ValueError):
                sd.sd_device(root, boot, card)

    def test_foreign_or_modified_disk(self):
        for key in ("disk", "boot", "root"):
            with self.assertRaises(ValueError):
                sd.validate(self.pt, dict(self.marker, **{key: "foreign"}), self.sectors)
        with self.assertRaises(ValueError):
            sd.validate(self.pt, self.marker, self.sectors - 1)
        self.pt["partitions"][1]["start"] -= 1
        with self.assertRaises(ValueError):
            sd.validate(self.pt, self.marker, self.sectors)

    def test_extra_partition_rejected_before_write(self):
        self.pt["partitions"].append({})
        with patch.object(sd, "table", return_value=self.pt), patch("subprocess.run") as run:
            with self.assertRaises(ValueError):
                sd.grow_partition("disk", self.marker, self.sectors + 10000, True)
            run.assert_not_called()

    def test_already_expanded(self):
        with patch.object(sd, "table", return_value=self.pt), patch("subprocess.run") as run:
            self.assertEqual(sd.grow_partition("disk", self.marker, self.sectors, True), 100000)
            run.assert_not_called()

    def test_resize_targets(self):
        self.assertEqual(sd.resize_command("ext4", "/dev/mmcblk1p2"),
                         ["resize2fs", "/dev/mmcblk1p2"])
        self.assertEqual(sd.resize_command("xfs", "/dev/mmcblk1p2"), ["xfs_growfs", "-d", "/"])
        with self.assertRaises(ValueError):
            sd.resize_command("btrfs", "/dev/mmcblk1p2")

    def test_marker_absent(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(sd, "MARKER", Path(directory) / "missing"), patch.object(
                    sd, "mounted_block") as probe:
                sd.main()
                probe.assert_not_called()
