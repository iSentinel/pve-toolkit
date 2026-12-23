"""Check the diskless guest test without running QEMU or a host service."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import ups_systemd_lab as lab


def result() -> dict:
    """Return a synthetic first failure and subsequent healthy sample."""
    flags = dict(no_new_privileges=True, no_capabilities=True,
                 system_read_only=True, private_devices=True,
                 private_mask=True)
    return {
        "checks": [dict(flags, seconds=10), dict(flags, seconds=73)],
        "samples": 3, "serial_visible_outside": True,
        "error": "driver_disconnected", "restored": True,
        "reading": {"input_volts": 230, "load_percent": 35, "mode": "online"},
    }


class TimerTests(unittest.TestCase):
    """Reject incomplete service observations and unsafe emulator options."""

    def test_guest(self) -> None:
        """No real disk, network, shared directory or host console."""
        command = lab.command(Path("kernel"), Path("guest.cpio"))
        for flag in ("-nodefaults", "-no-user-config", "-no-reboot"):
            self.assertIn(flag, command)
        for flag in ("-drive", "-virtfs", "-netdev", "-device", "-hda"):
            self.assertNotIn(flag, command)
        for flag, value in (("-nic", "none"), ("-serial", "stdio"),
                            ("-monitor", "none"), ("-display", "none")):
            self.assertEqual(command[command.index(flag) + 1], value)

    def test_dry_run(self) -> None:
        """Print the test plan without resolving paths or launching QEMU."""
        args = ["lab", "--kernel", "k", "--console", "log", "--dry-run"]
        with (patch.object(sys, "argv", args), patch.object(lab, "run") as run,
              patch("builtins.print") as output):
            self.assertEqual(lab.main(), 0)
            run.assert_not_called()
            self.assertEqual(json.loads(output.call_args.args[0])["timer"],
                             lab.TIMER)

    def test_sandbox(self) -> None:
        """Require each restriction during both attempts."""
        lab.verify(result())
        for index in (0, 1):
            for key in result()["checks"][index]:
                data = result()
                data["checks"][index][key] = False
                with self.assertRaises(ValueError):
                    lab.verify(data)

    def test_recovery(self) -> None:
        """A missing interval or failed second poll cannot pass."""
        for key, value in (("samples", 2), ("error", "driver_stale"),
                           ("serial_visible_outside", False),
                           ("restored", False)):
            with self.assertRaises(ValueError):
                lab.verify({**result(), key: value})
