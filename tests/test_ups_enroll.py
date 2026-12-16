"""Check enrollment, device identity, the shared write lock and clock data.

All files live in a temporary private folder. The NUT client is replaced
by fixed answers, so no host service is contacted.
"""

import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tools.ups_runtime import ups_api, ups_collect, ups_enroll
from tools.ups_runtime import ups_history as history
from tools.ups_runtime import ups_observation as ups

FIRST = b"device.mfr: Maker\ndevice.model: M1\ndevice.serial: SN-0001\n"
SECOND = b"device.mfr: Maker\ndevice.model: M1\ndevice.serial: SN-0002\n"
START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def answer(identity: bytes = FIRST, scenario: str = "online") -> bytes:
    """Build a NUT answer with a reading and the given identity fields."""
    return ups.simulate(scenario) + identity


def run(main, *argv: str) -> tuple[int, dict]:
    """Run a command's main() and read its single JSON line."""
    output = io.StringIO()
    with patch.object(sys, "argv", ["cmd", *argv]), redirect_stdout(output):
        status = main()
    return status, json.loads(output.getvalue())


class FolderTest(unittest.TestCase):
    """Shared setup: a missing private folder and a fixed NUT answer."""

    def setUp(self) -> None:
        """Use a folder below a temporary directory that is not made yet."""
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = work / "ups"
        self.path = self.folder / "lab.db"
        self.enterContext(patch.object(ups_api, "DIRECTORY", self.folder))
        self.query = self.enterContext(patch.object(
            ups, "query", return_value=answer()))

    def enroll(self) -> tuple[int, dict]:
        """Run the enroll command for the device "lab"."""
        return run(ups_enroll.main, "--ups", "lab")

    def collect(self) -> tuple[int, dict]:
        """Run the collector for the device "lab"."""
        return run(ups_collect.main, "--ups", "lab")


class EnrollTests(FolderTest):
    """Enrollment creates or adopts a history and names its owner."""

    def test_new_history(self) -> None:
        """A new history is private, owned and ready for the collector."""
        self.assertEqual(self.enroll(), (0, {"result": "PASS",
                                             "enrolled": "new"}))
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.collect(), (0, {"result": "PASS",
                                              "recorded": True}))

    def test_fingerprint_hides_identity(self) -> None:
        """Only a keyed hash is stored, never maker, model or serial."""
        self.enroll()
        data = self.path.read_bytes()
        for text in (b"SN-0001", b"Maker", b"M1"):
            self.assertNotIn(text, data)
        found = ups.identity(FIRST)
        self.assertNotEqual(ups.fingerprint(found), ups.fingerprint(found))

    def test_enroll_twice(self) -> None:
        """A second enrollment fails and changes nothing."""
        self.enroll()
        original = self.path.read_bytes()
        status, result = self.enroll()
        self.assertEqual((status, result["result"]), (1, "FAIL"))
        self.assertEqual(self.path.read_bytes(), original)

    def test_unreadable_ups(self) -> None:
        """Nothing is enrolled while the UPS cannot be read."""
        self.query.side_effect = ups.DriverUnavailable("driver_stale")
        self.assertEqual(self.enroll()[0], 1)
        with closing(history.connect(self.path, False)) as db:
            self.assertFalse(db.execute("SELECT * FROM enrollment").fetchall())
            self.assertFalse(history.timeline(db))
        self.query.side_effect = None
        self.assertEqual(self.enroll(), (0, {"result": "PASS",
                                             "enrolled": "adopted"}))

    def test_adopt_old_history(self) -> None:
        """A format 0 history keeps its samples and gains an owner."""
        self.folder.mkdir(mode=0o700)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(history.SAMPLES_SQL)
            db.execute(f"PRAGMA application_id = {history.APP_ID}")
            db.execute("INSERT INTO samples VALUES (?, 'nut:lab', NULL)",
                       (history.utc_text(START),))
        self.path.chmod(0o600)
        self.assertEqual(self.enroll(), (0, {"result": "PASS",
                                             "enrolled": "adopted"}))
        with closing(history.connect(self.path, False)) as db:
            self.assertEqual(len(history.timeline(db)), 2)
            version = db.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(version, history.VERSION)

    def test_refuse_foreign_history(self) -> None:
        """A history holding another source cannot be adopted."""
        self.folder.mkdir(mode=0o700)
        with closing(history.connect(self.path, True)) as db:
            history.append(db, "simulator", START, None)
        self.assertEqual(self.enroll()[0], 1)

    def test_old_history_not_collected(self) -> None:
        """The collector leaves a history without an owner unchanged."""
        self.folder.mkdir(mode=0o700)
        with closing(history.connect(self.path, True)) as db:
            history.append(db, "nut:lab", START, None)
        original = self.path.read_bytes()
        self.assertEqual(self.collect(), (1, {"result": "FAIL",
                                              "recorded": False}))
        self.assertEqual(self.path.read_bytes(), original)
        self.query.assert_not_called()


class IdentityTests(FolderTest):
    """Readings from a different UPS are never added to a history."""

    def setUp(self) -> None:
        """Enroll the first UPS."""
        super().setUp()
        self.enroll()

    def test_other_ups(self) -> None:
        """A new UPS under the same name saves nothing."""
        original = self.path.read_bytes()
        for identity in (SECOND, b""):
            with self.subTest(identity=identity):
                self.query.return_value = answer(identity)
                self.assertEqual(self.collect(), (
                    1, {"result": "DEVICE_CHANGED", "recorded": False}))
                self.assertEqual(self.path.read_bytes(), original)

    def test_same_ups(self) -> None:
        """The enrolled UPS keeps recording, also in other field names."""
        old_names = FIRST.replace(b"device.", b"ups.")
        self.query.return_value = answer(old_names, "battery")
        self.assertEqual(self.collect(), (0, {"result": "PASS",
                                              "recorded": True}))

    def test_unavailable_is_still_recorded(self) -> None:
        """A missing reading cannot be checked and is saved as missing."""
        self.query.side_effect = ups.DriverUnavailable("driver_stale")
        self.assertEqual(self.collect(), (1, {"result": "UNAVAILABLE",
                                              "recorded": True}))


class LockTests(unittest.TestCase):
    """All writers share one lock per history."""

    def test_history_command_waits_for_no_one(self) -> None:
        """The manual history command fails while another writer runs."""
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = work / "demo.db"
        with history.locked(path, create=True):
            status = run_history(path)
        self.assertEqual(status, 1)
        self.assertEqual(run_history(path), 0)


def run_history(path: Path) -> int:
    """Run "history PATH --simulate online" and return its exit code."""
    argv = ["history", str(path), "--simulate", "online"]
    with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
        return history.main()


class ClockTests(unittest.TestCase):
    """Boot and steady clock data explain clock changes."""

    def setUp(self) -> None:
        """Start a history with one sample taken in boot "a"."""
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = history.connect(work / "lab.db", True)
        self.addCleanup(self.db.close)
        history.append(self.db, "nut:lab", START, None, None,
                       (BOOT_A, 100.0))

    def add(self, seconds: float, boot: str, steady: float) -> None:
        """Add a sample at START plus seconds with the given clock data."""
        history.append(self.db, "nut:lab", START + timedelta(seconds=seconds),
                       None, None, (boot, steady))

    def test_set_back(self) -> None:
        """Same boot, steady clock went on, wall clock went back."""
        with self.assertRaises(history.ClockBehind) as caught:
            self.add(-60, BOOT_A, 160.0)
        self.assertEqual(caught.exception.kind, "clock_set_back")

    def test_after_reboot(self) -> None:
        """A new boot whose clock is behind is named as such."""
        with self.assertRaises(history.ClockBehind) as caught:
            self.add(-60, BOOT_B, 5.0)
        self.assertEqual(caught.exception.kind, "after_reboot")

    def test_events(self) -> None:
        """Reboots and clock jumps are marked; steady samples are not."""
        self.add(60, BOOT_A, 160.0)
        self.add(120, BOOT_A, 170.0)
        self.add(180, BOOT_B, 5.0)
        events = [row["events"] for row in history.timeline(self.db)]
        self.assertNotIn("clock_jump", events[1])
        self.assertIn("clock_jump", events[2])
        self.assertIn("reboot", events[3])

    def test_not_exposed(self) -> None:
        """Boot ids and steady clock values never leave the history."""
        self.add(60, BOOT_A, 160.0)
        text = json.dumps(history.timeline(self.db))
        self.assertNotIn(BOOT_A, text)
        self.assertNotIn("160.0", text)


BOOT_A = "00000000-0000-4000-8000-00000000000a"
BOOT_B = "00000000-0000-4000-8000-00000000000b"


if __name__ == "__main__":
    unittest.main()
