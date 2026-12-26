"""Check the command that turns regular collection on or off.

systemctl is replaced by a fixed answer, except for one test that runs it
on a temporary folder only. No real timer is started or changed.
"""

import shutil
import subprocess
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from tests.test_ups_enroll import SECOND, FolderTest, answer, run
from tools.ups_runtime import ups_database, ups_history, ups_schedule

ROOT = Path(__file__).resolve().parents[1]
UNITS = "usr/lib/systemd/system"
PACKAGE = ROOT / "addons/ups/pve-toolkit-ups"


def call(action: str) -> list[str]:
    """Return the systemctl call expected for the device "lab"."""
    return ["/usr/bin/systemctl", action, "--now",
            ups_schedule.TIMER.format("lab")]


class FakeSystemd:
    """Remember the boot link and the timer like systemd does.

    "breaks" says what goes wrong with a change: None, "start" (the link
    is changed, then starting or stopping fails), "slow" (the same, but
    the command times out), "late" (it times out after doing everything)
    or "refused" (nothing is changed).
    """

    def __init__(self) -> None:
        """Begin with collection turned off."""
        self.on = {"is-enabled": False, "is-active": False}
        self.breaks = None
        self.silent = False
        self.changes = []

    def run(self, args: list[str], **_) -> subprocess.CompletedProcess:
        """Answer one systemctl call."""
        if args[1] in self.on:
            return self.answer(args)
        self.changes.append(args)
        wanted = args[1] == "enable"
        if self.breaks != "refused":
            self.on["is-enabled"] = wanted
        if self.breaks in (None, "late"):
            self.on["is-active"] = wanted
        if self.breaks in ("slow", "late"):
            raise subprocess.TimeoutExpired(args, 1)
        return subprocess.CompletedProcess(
            args, int(self.breaks is not None), "", "Job failed.")

    def answer(self, args: list[str]) -> subprocess.CompletedProcess:
        """Report the state in systemd's words and exit codes."""
        if self.silent:
            raise subprocess.TimeoutExpired(args, 1)
        words = {"is-enabled": ("disabled", "enabled"),
                 "is-active": ("inactive", "active")}[args[1]]
        on = self.on[args[1]]
        return subprocess.CompletedProcess(args, 0 if on else 3,
                                           words[on] + "\n", "")


class ScheduleTests(FolderTest):
    """Run the command against a private history folder."""

    def setUp(self) -> None:
        """Send systemctl calls to the stand-in."""
        super().setUp()
        self.systemd = FakeSystemd()
        self.enterContext(patch.object(subprocess, "run", self.systemd.run))

    def schedule(self, *options: str) -> tuple[int, dict]:
        """Run the schedule command for the device "lab"."""
        return run(ups_schedule.main, "--ups", "lab", *options)

    def test_enable_twice(self) -> None:
        """An enrolled UPS is scheduled; repeating it changes nothing."""
        self.enroll()
        before = self.path.read_bytes()
        for _ in range(2):
            self.assertEqual(self.schedule("--enable"), (
                0, {"result": "PASS", "ups": "lab", "boot": "enabled",
                    "timer": "active"}))
        self.assertEqual(self.systemd.changes, [call("enable")] * 2)
        self.assertEqual(self.path.read_bytes(), before)

    def test_disable_needs_no_history(self) -> None:
        """Turning collection off works even when the history is gone."""
        self.systemd.on = {"is-enabled": True, "is-active": True}
        self.assertEqual(self.schedule("--disable"), (
            0, {"result": "PASS", "ups": "lab", "boot": "disabled",
                "timer": "inactive"}))
        self.assertEqual(self.systemd.changes, [call("disable")])

    def test_half_done_is_reported(self) -> None:
        """A changed boot link with a failed start or stop is a failure."""
        self.enroll()
        for breaks in ("start", "slow"):
            for action, boot, timer in (("--enable", "enabled", "inactive"),
                                        ("--disable", "disabled", "active")):
                with self.subTest(breaks=breaks, action=action):
                    running = timer == "active"
                    self.systemd.on = dict.fromkeys(self.systemd.on, running)
                    self.systemd.breaks = breaks
                    status, result = self.schedule(action)
                    self.assertEqual(status, 1)
                    self.assertEqual((result["boot"], result["timer"]),
                                     (boot, timer))
                    # Repeating the command finishes the change.
                    self.systemd.breaks = None
                    self.assertEqual(self.schedule(action)[0], 0)

    def test_state_decides(self) -> None:
        """A late success counts, a refusal and a silent systemd do not."""
        self.enroll()
        self.systemd.breaks = "late"
        self.assertEqual(self.schedule("--enable")[0], 0)
        self.systemd.breaks = "refused"
        status, result = self.schedule("--disable")
        self.assertEqual((status, result["boot"], result["timer"]),
                         (1, "enabled", "active"))
        self.systemd.breaks, self.systemd.silent = None, True
        status, result = self.schedule("--enable")
        self.assertEqual((status, result["boot"], result["timer"]),
                         (1, "unknown", "unknown"))

    def test_missing_systemctl(self) -> None:
        """Without systemctl nothing is changed and the command fails."""
        with patch.object(subprocess, "run", side_effect=FileNotFoundError):
            status, result = self.schedule("--disable")
        self.assertEqual((status, result["result"]), (1, "FAIL"))

    def test_not_enrolled(self) -> None:
        """A UPS that cannot be recorded is refused with the next step."""
        status, result = self.schedule("--enable")
        self.assertEqual(status, 1)
        self.assertIn("enroll --ups lab", result["error"])
        self.assertEqual(self.systemd.changes, [])

    def test_blocked_history(self) -> None:
        """A history blocked by another UPS is not scheduled."""
        self.enroll()
        self.query.return_value = answer(SECOND)
        self.collect()
        status, result = self.schedule("--enable")
        self.assertEqual(status, 1)
        self.assertIn("different UPS", result["error"])
        self.assertEqual(self.systemd.changes, [])

    def test_open_check(self) -> None:
        """A running check is accepted, an interrupted one is explained."""
        self.enroll()
        with closing(ups_database.connect(self.path, True)) as db:
            ups_history.set_owner_state(db, "pending",
                                        datetime.now(timezone.utc))
        with ups_database.locked(self.path):  # a collector is at work
            self.assertEqual(self.schedule("--enable")[0], 0)
        self.systemd.changes.clear()
        status, result = self.schedule("--enable")
        self.assertEqual(status, 1)
        self.assertIn("enroll --ups lab --resume", result["error"])
        self.assertEqual(self.systemd.changes, [])

    def test_dry_run_and_names(self) -> None:
        """A dry run only shows the call; bad names never reach systemd."""
        status, result = self.schedule("--enable", "--dry-run")
        self.assertEqual((status, result), (
            0, {"command": call("enable"), "dry_run": True}))
        for name in ("", "../lab", "lab@host", "*"):
            status, _ = run(ups_schedule.main, f"--ups={name}", "--enable")
            self.assertEqual(status, 1)
        self.assertEqual(self.systemd.changes, [])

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
