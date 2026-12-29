"""Exercise the packaged generator with synthetic PCI devices and no live links."""
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


class Network(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        version = Path("packages/h68k-bsp/control").read_text().split("Version: ")[1].split()[0]
        subprocess.run(["dpkg-deb", "-x", f"output/h68k-bsp_{version}_arm64.deb",
                        self.root], check=True)
        self.net = runpy.run_path(str(self.root / "usr/sbin/h68k-network-init"))
        self.generate = self.net["generate"]
        self.config = self.root / "etc/systemd/network/20-h68k.network"
        self.config.parent.mkdir(parents=True)
        shutil.copy(Path("rootfs/overlay/etc/systemd/network") / self.config.name, self.config)
        tree = self.root / "proc/device-tree"
        tree.mkdir(parents=True)
        (tree / "compatible").write_bytes(b"hinlink,h68k\0rockchip,rk3568\0")
        (tree / "serial-number").write_bytes(b"0011223344556677\0")
        for port, (pci, _) in self.net["PORTS"].items():
            dev = self.root / "sys/bus/pci/devices" / pci
            (dev / "net" / f"test{port}").mkdir(parents=True)
            (dev / "vendor").write_text("0x10ec")
            (dev / "device").write_text("0x8125")
            (dev / "driver").symlink_to("r8169")

    def test_apt_wait(self):
        for unit in ("apt-daily", "apt-daily-upgrade"):
            conf = self.root / f"usr/lib/systemd/system/{unit}.service.d/10-h68k-wait.conf"
            self.assertIn("ExecStartPre=\nExecStartPre=-/usr/sbin/h68k-network-init --apt-wait",
                          conf.read_text())
        wait = self.net["apt_wait_command"]
        fallback = ["/usr/lib/apt/apt-helper", "wait-online"]
        waiter = "/usr/lib/systemd/systemd-networkd-wait-online"
        (self.root / waiter.lstrip("/")).touch()
        self.assertEqual(wait(self.root), fallback)
        for name, device in (("lan1", "fe010000.ethernet"), ("eth9", "0002:01:00.0"),
                             ("wlan0", "0000:01:00.0")):
            port = self.root / "sys/class/net" / name
            port.mkdir(parents=True)
            (port / "device").symlink_to(device)
        self.assertEqual(wait(self.root), [waiter, "--any", "--timeout=30",
                                          "--interface=eth9:routable", "--interface=lan1:routable"])
        self.config.write_text("custom")
        self.assertEqual(wait(self.root), fallback)

    def test_stable_across_installations(self):
        derive = self.net["derive"]
        mac = derive(b"0011223344556677", 1)
        self.assertEqual(mac, "46:aa:48:3c:8a:8e")
        self.assertNotEqual(mac, derive(b"0011223344556677", 2))
        self.assertNotEqual(mac, derive(b"0011223344556678", 1))
        with patch("subprocess.check_output", return_value="Permanent address: not set"):
            profiles = self.generate(self.root)
            (self.root / "etc/machine-id").write_text("new-machine-id")
            self.assertEqual(profiles, self.generate(self.root))
        self.assertEqual(len(profiles), 3)
        self.assertIn("MACAddress=" + mac, profiles["19-h68k-p1.network"])
        self.assertNotIn("MACAddress=", profiles["19-h68k-gmac.network"])
        for profile in profiles.values():
            self.assertIn("ClientIdentifier=mac", profile)
            self.assertIn("Path=platform-", profile)
            self.assertNotIn("0011223344556677", profile)

    def test_permanent_and_unknown(self):
        with patch("subprocess.check_output", side_effect=[
                "Permanent address: 00:11:22:33:44:55", OSError("probe failed")]):
            profiles = self.generate(self.root)
        self.assertNotIn("MACAddress=", profiles["19-h68k-p1.network"])
        self.assertNotIn("19-h68k-p2.network", profiles)

    def test_invalid_serial_and_board(self):
        for serial in (b"", b"ffffffffffffffff", b"0000000000000000", b"0123456789abcdef"):
            with self.assertRaises(ValueError):
                self.net["derive"](serial, 1)
        (self.root / "proc/device-tree/compatible").write_bytes(b"other\0")
        with self.assertRaises(ValueError):
            self.generate(self.root)

    def test_opt_out(self):
        extra = self.config.parent / "10-custom.network"
        extra.touch()
        self.assertEqual(self.generate(self.root), {})
        extra.unlink()
        marker = self.root / "etc/h68k/disable-network-init"
        marker.parent.mkdir(exist_ok=True)
        marker.touch()
        self.assertEqual(self.generate(self.root), {})
        marker.unlink()
        self.config.write_text("custom")
        self.assertEqual(self.generate(self.root), {})

    def test_unrelated_hardware(self):
        pci = self.root / "sys/bus/pci/devices"
        (pci / "0001:01:00.0/device").write_text("0x9999")
        (pci / "0002:01:00.0/driver").unlink()
        self.assertEqual(self.net["pci_ports"](self.root), {})
