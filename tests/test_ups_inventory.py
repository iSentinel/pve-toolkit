"""Check local serial mappings with simulated responses and file metadata."""

import stat
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tools.ups_runtime import ups_inventory as inventory

BASE = b"ups.status: OL\ndriver.name: serial\ndriver.parameter.port: "
PORT = BASE + b"/dev/ttyUSB0"
ALIAS = BASE + b"/dev/serial/by-id/private"
ALTERNATE = BASE + b"/dev/ttyUSB1"


class InventoryTests(unittest.TestCase):
    """No real serial port or daemon is required."""

    def compare(self, first: bytes, second: bytes) -> dict:
        """Use matching rounds of two devices and avoid filesystem access."""
        replies = [b"one\ntwo\n", first, second] * 2
        with patch.object(inventory.ups, "query", side_effect=replies):
            return inventory.inspect()

    @patch.object(inventory.Path, "resolve", side_effect=FileNotFoundError)
    def test_duplicate_path(self, resolve) -> None:
        """Identical settings require review even for absent devices."""
        report = self.compare(PORT, PORT)
        self.assertEqual(report["result"], "REVIEW")
        self.assertEqual(report["devices"][0]["state"], "duplicate_mapping")
        self.assertNotIn("/dev/", str(report))

    def test_alias(self) -> None:
        """Detect aliases pointing at the same character device."""
        tty = inventory.Path("/dev/ttyUSB0")
        info = SimpleNamespace(st_mode=stat.S_IFCHR, st_rdev=17)
        with patch.object(inventory.Path, "resolve", return_value=tty):
            with patch.object(inventory.Path, "stat", return_value=info):
                report = self.compare(PORT, ALIAS)
        self.assertEqual(report["devices"][1]["state"], "duplicate_mapping")
        self.assertNotIn("private", str(report))

    def test_distinct(self) -> None:
        """Observed device numbers cannot prove exclusive port ownership."""
        with patch.object(inventory, "endpoint",
                          side_effect=[("device", 1), ("device", 2)] * 2):
            report = self.compare(PORT, ALTERNATE)
        self.assertEqual(report["result"], "PASS")
        self.assertFalse(report["exclusive_ownership_verified"])

    def test_unknown(self) -> None:
        """Do not inspect unrelated filesystem paths or auto-selected USB."""
        with patch.object(inventory.Path, "resolve") as resolve:
            report = self.compare(BASE + b"auto", BASE + b"/etc/private")
            resolve.assert_not_called()
        self.assertEqual(report["result"], "REVIEW")

    def test_missing(self) -> None:
        """Never treat missing status or ambiguous drivers as available."""
        report = self.compare(b"ups.status: WAIT", PORT + b"\ndriver.name: x")
        self.assertEqual([row["state"] for row in report["devices"]],
                         ["unavailable"] * 2)

    def test_change(self) -> None:
        """Refuse a changed device list or driver during inspection."""
        replies = [b"one", BASE + b"auto", b"two", BASE + b"auto"]
        with patch.object(inventory.ups, "query", side_effect=replies):
            with self.assertRaisesRegex(ValueError, "changed"):
                inventory.inspect()

    def test_overflow(self) -> None:
        """Bound the number of queries before polling any devices."""
        names = b"\n".join(str(n).encode() for n in range(17))
        with patch.object(inventory.ups, "query", return_value=names) as read:
            with self.assertRaises(ValueError):
                inventory.inspect()
            self.assertEqual(read.call_count, 1)

    def test_deadline(self) -> None:
        """Refuse to spawn a client after the shared deadline."""
        with patch.object(inventory.subprocess, "Popen") as spawn:
            with self.assertRaises(TimeoutError):
                inventory.ups.query(None, deadline=0)
            spawn.assert_not_called()
