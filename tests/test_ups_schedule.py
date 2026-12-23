"""Check the command that turns regular collection on or off.

systemctl is replaced by a fixed answer, except for one test that runs it
on a temporary folder only. No real timer is started or changed.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_ups_enroll import SECOND, FolderTest, answer, run
from tools.ups_runtime import ups_history, ups_schedule

ROOT = Path(__file__).resolve().parents[1]
UNITS = "usr/lib/systemd/system"
PACKAGE = ROOT / "addons/ups/pve-toolkit-ups"


def call(action: str) -> list[str]:
    """Return the systemctl call expected for the device "lab"."""
    return ["/usr/bin/systemctl", action, "--now",
            ups_schedule.TIMER.format("lab")]


class ScheduleTests(FolderTest):
    """Run the command against a private history folder."""

    def setUp(self) -> None:
        """Record systemctl calls instead of running them."""
        super().setUp()
        self.systemctl = self.enterContext(patch.object(
            subprocess, "run",
            return_value=subprocess.CompletedProcess([], 0, "", "")))

    def schedule(self, *options: str) -> tuple[int, dict]:
        """Run the schedule command for the device "lab"."""
        return run(ups_schedule.main, "--ups", "lab", *options)

    def test_enable_twice(self) -> None:
        """An enrolled UPS is scheduled; repeating it changes nothing."""
        self.enroll()
        before = self.path.read_bytes()
        for _ in range(2):
            self.assertEqual(self.schedule("--enable"), (
                0, {"result": "PASS", "ups": "lab", "enabled": True}))
            self.assertEqual(self.systemctl.call_args.args[0], call("enable"))
        self.assertEqual(self.path.read_bytes(), before)

    def test_disable_needs_no_history(self) -> None:
        """Turning collection off works even when the history is gone."""
        status, result = self.schedule("--disable")
        self.assertEqual((status, result["enabled"]), (0, False))
        self.assertEqual(self.systemctl.call_args.args[0], call("disable"))

    def test_not_enrolled(self) -> None:
        """A UPS that cannot be recorded is refused with the next step."""
        status, result = self.schedule("--enable")
        self.assertEqual(status, 1)
        self.assertIn("enroll --ups lab", result["error"])
        self.systemctl.assert_not_called()

    def test_blocked_history(self) -> None:
        """A history blocked by another UPS is not scheduled."""
        self.enroll()
        self.query.return_value = answer(SECOND)
        self.collect()
        status, result = self.schedule("--enable")
        self.assertEqual(status, 1)
        self.assertIn("different UPS", result["error"])
        self.systemctl.assert_not_called()

    def test_open_check_is_accepted(self) -> None:
        """The short check of a running collector does not block it."""
        self.enroll()
        with patch.object(ups_schedule.ups_collect, "verify_stream",
                          side_effect=ups_history.OwnerUnconfirmed("open")):
            self.assertEqual(self.schedule("--enable")[0], 0)

    def test_systemd_problems(self) -> None:
        """A refused or late answer from systemd is a failure."""
        self.enroll()
        self.systemctl.return_value.returncode = 1
        self.assertEqual(self.schedule("--enable"), (
            1, {"result": "FAIL", "error": "systemd refused the change"}))
        self.systemctl.side_effect = subprocess.TimeoutExpired("systemctl", 1)
        self.assertEqual(self.schedule("--disable")[0], 1)
        self.systemctl.side_effect = FileNotFoundError
        self.assertEqual(self.schedule("--disable")[0], 1)

    def test_dry_run_and_names(self) -> None:
        """A dry run only shows the call; bad names never reach systemd."""
        status, result = self.schedule("--enable", "--dry-run")
        self.assertEqual((status, result), (
            0, {"command": call("enable"), "dry_run": True}))
        for name in ("", "../lab", "lab@host", "*"):
            status, _ = run(ups_schedule.main, f"--ups={name}", "--enable")
            self.assertEqual(status, 1)
        self.systemctl.assert_not_called()

    def test_one_action_is_required(self) -> None:
        """The command never guesses what to do."""
        for options in ([], ["--enable", "--disable"]):
            with self.assertRaises(SystemExit) as stop:
                self.schedule(*options)
            self.assertEqual(stop.exception.code, 2)


@unittest.skipUnless(shutil.which("systemctl"), "needs systemctl")
class TimerLinkTests(unittest.TestCase):
    """Let the real systemctl create boot links in a temporary folder."""

    def test_enable_and_remove_all(self) -> None:
        """Enabled timers start at boot; removal clears every one."""
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(PACKAGE / UNITS, root / UNITS)
        links = root / "etc/systemd/system/timers.target.wants"

        def systemctl(*args: str) -> None:
            subprocess.run(["systemctl", f"--root={root}", *args],
                           check=True, capture_output=True, timeout=20)

        names = [ups_schedule.TIMER.format(n) for n in ("lab", "a-b.c_d")]
        for name in names * 2:
            systemctl("enable", name)
        self.assertEqual(sorted(path.name for path in links.iterdir()),
                         sorted(names))
        # The package removal script disables the template like this.
        systemctl("disable", ups_schedule.TIMER.format(""))
        self.assertFalse(links.exists() and list(links.iterdir()))


if __name__ == "__main__":
    unittest.main()
