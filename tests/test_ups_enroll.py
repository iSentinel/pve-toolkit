"""Check enrollment, device identity, the shared write lock and clock data.

All files live in a temporary private folder. The NUT client is replaced
by fixed answers, so no host service is contacted.
"""

import io
import json
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, closing, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tools.ups_runtime import ups_api, ups_collect, ups_enroll, ups_reader
from tools.ups_runtime import ups_database, ups_timeline
from tools.ups_runtime import ups_history as history
from tools.ups_runtime import ups_observation as ups
from tools.ups_runtime.ups_report import render

FIRST = b"device.mfr: Maker\ndevice.model: M1\ndevice.serial: SN-0001\n"
SECOND = b"device.mfr: Maker\ndevice.model: M1\ndevice.serial: SN-0002\n"
START = datetime(2026, 1, 1, tzinfo=timezone.utc)

# Only this child process stops. Its private history has a committed
# pending check and the collector still holds the write lock.
_STOP_IN_QUERY = """
import os, signal, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from tools.ups_runtime import ups_api, ups_collect, ups_observation

def stop(name):
    os.kill(os.getpid(), signal.SIGKILL)

ups_api.DIRECTORY = Path(sys.argv[2])
ups_observation.query = stop
ups_collect.collect("lab")
"""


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
    """Enrollment creates a history and names its owner."""

    def test_new_history(self) -> None:
        """A new history is private, owned and ready for the collector."""
        self.assertEqual(self.enroll(), (0, {"result": "PASS",
                                             "enrolled": "lab"}))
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

    def test_serial_required(self) -> None:
        """Without a serial number, enrollment needs an explicit choice."""
        self.query.return_value = answer(b"device.model: M1\n")
        self.assertEqual(self.enroll()[0], 1)
        status, _ = run(ups_enroll.main, "--ups", "lab",
                        "--accept-unverified")
        self.assertEqual(status, 0)
        with patch.object(ups_api.socket, "gethostname",
                          return_value="pve1"):
            report = ups_api.response("pve1", "lab")
        self.assertIn("identity_unverified",
                      report["diagnostics"]["findings"])
        # The reading is usable, but the owner is not positively known.
        self.assertTrue(report["recent_sample"])
        self.assertFalse(report["current_reading_withheld"])
        self.assertEqual(report["owner_state"], "unverified")
        self.assertFalse(report["owner_ready"])
        self.assertIn("UPS owner · not verified", render(report))

    def test_conflicting_identity(self) -> None:
        """Repeated or disagreeing identity fields are refused."""
        for extra in (b"device.serial: SN-0001\n",
                      b"ups.serial: SN-0009\n"):
            with self.subTest(extra=extra):
                self.query.return_value = answer(FIRST + extra)
                self.assertEqual(self.enroll()[0], 1)

    def test_old_history_with_journal(self) -> None:
        """Writers refuse a format 0 file before SQLite can recover it."""
        self.folder.mkdir(mode=0o700)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(ups_database.SAMPLES_SQL)
            db.execute(f"PRAGMA application_id = {ups_database.APP_ID}")
        self.path.chmod(0o600)
        journal = self.path.with_name(self.path.name + "-journal")
        journal.write_bytes(b"\0" * 512)
        journal.chmod(0o600)
        original = (self.path.read_bytes(), journal.read_bytes())
        self.assertEqual(self.enroll()[0], 1)
        self.assertEqual(run_history(self.path), 1)
        self.assertEqual((self.path.read_bytes(), journal.read_bytes()),
                         original)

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
        with closing(ups_database.connect(self.path, False)) as db:
            self.assertFalse(db.execute("SELECT * FROM enrollment").fetchall())
            self.assertFalse(ups_timeline.timeline(db))
        self.query.side_effect = None
        self.assertEqual(self.enroll(), (0, {"result": "PASS",
                                             "enrolled": "lab"}))

    def test_old_history_stays_read_only(self) -> None:
        """A format 0 history is never enrolled or written again."""
        self.folder.mkdir(mode=0o700)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(ups_database.SAMPLES_SQL)
            db.execute(f"PRAGMA application_id = {ups_database.APP_ID}")
            db.execute("INSERT INTO samples VALUES (?, 'nut:lab', NULL)",
                       (history.utc_text(START),))
        self.path.chmod(0o600)
        original = self.path.read_bytes()
        self.assertEqual(self.enroll()[0], 1)
        self.assertEqual(run_history(self.path), 1)
        self.assertEqual(self.path.read_bytes(), original)
        with closing(ups_database.connect(self.path, False)) as db:
            self.assertEqual(len(ups_timeline.timeline(db)), 1)

    def test_refuse_foreign_history(self) -> None:
        """A history that already holds samples is never taken over."""
        self.folder.mkdir(mode=0o700)
        with closing(ups_database.connect(self.path, True)) as db:
            history.append(db, "simulator", START, None)
        self.assertEqual(self.enroll()[0], 1)

    def test_old_history_not_collected(self) -> None:
        """The collector leaves a history without an owner unchanged."""
        self.folder.mkdir(mode=0o700)
        with closing(ups_database.connect(self.path, True)) as db:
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

    def rows(self) -> list[dict]:
        """Read the saved samples without writing."""
        with closing(ups_database.connect(self.path, False)) as db:
            return ups_timeline.timeline(db)

    def test_other_ups(self) -> None:
        """A new UPS under the same name saves no sample and blocks."""
        before = self.rows()
        for identity in (SECOND, b""):
            with self.subTest(identity=identity):
                self.query.return_value = answer(identity)
                self.assertEqual(self.collect(), (
                    1, {"result": "DEVICE_CHANGED", "recorded": False}))
                self.assertEqual(self.rows(), before)

    def test_block_lasts(self) -> None:
        """After a change, even the first UPS is no longer recorded."""
        self.query.return_value = answer(SECOND)
        self.collect()
        self.query.reset_mock()
        self.query.return_value = answer()
        self.assertEqual(self.collect(), (
            1, {"result": "DEVICE_CHANGED", "recorded": False}))
        self.query.assert_not_called()
        with patch.object(ups_api.socket, "gethostname",
                          return_value="pve1"):
            report = ups_api.response("pve1", "lab")
        self.assertIn("device_changed", report["diagnostics"]["findings"])

    def resume(self) -> tuple[int, dict]:
        """Run "enroll --ups lab --resume"."""
        return run(ups_enroll.main, "--ups", "lab", "--resume")

    def interrupt(self) -> None:
        """Stop an open check without letting the collector close it."""
        with patch.object(history, "record", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.collect()
        self.query.reset_mock()

    def test_killed_collector(self) -> None:
        """After SIGKILL the next reading checks the UPS and goes on."""
        before = self.rows()
        root = Path(__file__).resolve().parents[1]
        done = subprocess.run(
            [sys.executable, "-IB", "-c", _STOP_IN_QUERY, str(root),
             str(self.folder)], capture_output=True, timeout=10)
        self.assertEqual(done.returncode, -signal.SIGKILL, done.stderr)
        self.query.reset_mock()
        report = ups_reader.read_window(self.path, "pve1", "lab")
        self.assertTrue(report["current_reading_withheld"])
        self.assertEqual(report["owner_state"], "unconfirmed")
        self.assertEqual(self.collect(), (0, {"result": "PASS",
                                              "recorded": True}))
        self.query.assert_called_once_with("lab")
        self.assertEqual(self.rows()[:-1], before)
        report = ups_reader.read_window(self.path, "pve1", "lab")
        self.assertEqual(report["owner_state"], "confirmed")
        self.assertFalse(report["current_reading_withheld"])

    def test_other_ups_after_an_interruption(self) -> None:
        """The next reading blocks the history if the UPS was swapped."""
        self.interrupt()
        before = self.rows()
        self.query.return_value = answer(SECOND)
        self.assertEqual(self.collect()[1]["result"], "DEVICE_CHANGED")
        self.query.return_value = answer()
        self.assertEqual(self.collect()[1]["result"], "DEVICE_CHANGED")
        self.assertEqual(self.rows(), before)

    def test_driver_starts_after_an_interruption(self) -> None:
        """After a loss of power the driver may need longer than the node."""
        self.interrupt()
        self.query.return_value = b"ups.status: WAIT\n"
        self.assertEqual(self.collect(), (
            1, {"result": "UNAVAILABLE", "recorded": True}))
        self.query.return_value = answer()
        self.assertEqual(self.collect()[0], 0)

    def test_resume_needs_a_reading(self) -> None:
        """A missing or stale answer neither confirms nor replaces the UPS."""
        self.interrupt()
        before = self.rows()
        for raw in (b"", FIRST, b"ups.status: WAIT\n",
                    b"device.model: M1\nups.status: WAIT\n",
                    FIRST + b"ups.status: STALE\n",
                    FIRST + b"ups.status: WAIT\n",
                    FIRST + b"ups.status: OL OB\n"):
            with self.subTest(size=len(raw)):
                self.query.return_value = raw
                self.assertEqual(self.resume()[0], 1)
                self.assertEqual(history.pending_finding(self.path),
                                 "owner_unconfirmed")
                self.assertEqual(self.rows(), before)
        self.query.return_value = answer()
        self.assertEqual(self.resume()[0], 0)

    def test_resume_changed_serial_while_starting(self) -> None:
        """An explicit serial change still blocks a starting driver."""
        self.interrupt()
        self.query.return_value = SECOND + b"ups.status: WAIT\n"
        self.assertEqual(self.resume()[0], 1)
        self.query.return_value = answer()
        self.assertEqual(self.collect()[1]["result"], "DEVICE_CHANGED")

    def test_resume_without_identity_needs_a_reading(self) -> None:
        """An empty reply cannot confirm a driver with no identity fields."""
        self.path.unlink()
        self.query.return_value = answer(b"")
        status, _ = run(ups_enroll.main, "--ups", "lab",
                        "--accept-unverified")
        self.assertEqual(status, 0)
        self.interrupt()
        self.query.return_value = b""
        self.assertEqual(self.resume()[0], 1)
        self.query.return_value = answer(b"")
        self.assertEqual(self.resume()[0], 0)
        report = ups_reader.read_window(self.path, "pve1", "lab")
        self.assertEqual(report["owner_state"], "unverified")
        self.assertFalse(report["owner_ready"])

    def test_resume_refuses_damaged_owner(self) -> None:
        """Bad owner data fails before any NUT call and stays pending."""
        self.interrupt()
        for bad in ("broken", b"not text"):
            with closing(ups_database.connect(self.path, True)) as db, db:
                db.execute("UPDATE enrollment SET fingerprint = ?", (bad,))
            original = self.path.read_bytes()
            status, result = self.resume()
            self.assertEqual((status, result["result"]), (1, "FAIL"))
            self.assertEqual(self.collect()[1]["result"], "FAIL")
            self.query.assert_not_called()
            self.assertEqual(self.path.read_bytes(), original)

    def test_resume_refuses_mixed_sources(self) -> None:
        """A foreign source prevents confirmation before contacting NUT."""
        self.interrupt()
        with closing(ups_database.connect(self.path, True)) as db, db:
            db.execute("UPDATE samples SET source = 'nut:another'")
        original = self.path.read_bytes()
        self.assertEqual(self.resume()[0], 1)
        self.query.assert_not_called()
        self.assertEqual(self.path.read_bytes(), original)

    def test_resume_missing_identity_blocks_valid_reading(self) -> None:
        """A working driver that lost the enrolled identity still blocks."""
        self.interrupt()
        self.query.return_value = answer(b"")
        self.assertEqual(self.resume()[0], 1)
        self.query.reset_mock()
        self.query.return_value = answer()
        self.assertEqual(self.resume()[0], 1)
        self.assertEqual(self.collect()[1]["result"], "DEVICE_CHANGED")
        self.query.assert_not_called()

    def fail_block(self) -> list[dict]:
        """Let another UPS answer while the block cannot be saved."""
        before = self.rows()
        self.query.return_value = answer(SECOND)
        with patch.object(history, "block",
                          side_effect=sqlite3.OperationalError("disk full")):
            self.assertEqual(self.collect()[1]["result"], "FAIL")
        self.assertEqual(self.rows(), before)
        self.assertEqual(history.pending_finding(self.path),
                         "owner_unconfirmed")
        return before

    def test_first_ups_returns_after_a_failed_block(self) -> None:
        """Recording goes on, without any reading of the other UPS."""
        before = self.fail_block()
        self.query.return_value = answer()
        self.assertEqual(self.collect(), (0, {"result": "PASS",
                                              "recorded": True}))
        self.assertEqual(self.rows()[:-1], before)
        self.assertEqual(len(self.rows()), len(before) + 1)

    def test_failed_block(self) -> None:
        """If saving the block fails, the next reading decides again."""
        before = self.fail_block()
        self.assertEqual(self.collect()[1]["result"], "DEVICE_CHANGED")
        self.assertEqual(self.rows(), before)

    def test_resume_same_ups(self) -> None:
        """Resume with the enrolled UPS lets collection continue."""
        self.interrupt()
        self.assertEqual(self.resume(), (0, {"result": "PASS",
                                             "resumed": "lab"}))
        self.assertEqual(self.collect(), (0, {"result": "PASS",
                                              "recorded": True}))
        self.assertEqual(self.resume()[0], 1)

    def test_resume_other_ups(self) -> None:
        """Resume with a different UPS blocks the history."""
        self.interrupt()
        self.query.return_value = answer(SECOND)
        self.assertEqual(self.resume()[0], 1)
        self.query.return_value = answer()
        self.assertEqual(self.collect()[1]["result"], "DEVICE_CHANGED")

    def test_manual_append_refused(self) -> None:
        """The history command never writes an enrolled history."""
        self.query.return_value = answer(SECOND)
        original = self.path.read_bytes()
        argv = ["history", str(self.path), "--ups", "lab"]
        with patch.object(sys, "argv", argv), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(history.main(), 1)
        self.assertEqual(self.path.read_bytes(), original)

    def test_same_ups(self) -> None:
        """The enrolled UPS keeps recording, also in other field names."""
        old_names = FIRST.replace(b"device.", b"ups.")
        self.query.return_value = answer(old_names, "battery")
        with patch.object(ups_collect, "read_again_soon") as schedule:
            self.assertEqual(self.collect(), (0, {"result": "PASS",
                                                  "recorded": True}))
        schedule.assert_called_once_with("lab")

    def test_starting_driver_is_not_a_swap(self) -> None:
        """WAIT and STALE may arrive before the identity is available."""
        for code, reason in ((b"WAIT", "driver_starting"),
                             (b"STALE", "driver_stale")):
            with self.subTest(code=code):
                self.query.return_value = b"ups.status: " + code + b"\n"
                self.assertEqual(self.collect(), (
                    1, {"result": "UNAVAILABLE", "recorded": True}))
                self.assertEqual(self.rows()[-1]["error"], reason)
                self.assertIsNone(self.rows()[-1]["snapshot"])
                self.query.return_value = answer()
                self.assertEqual(self.collect()[0], 0)

    def test_collect_changed_serial_while_starting(self) -> None:
        """A different serial still blocks even in an incomplete reply."""
        before = self.rows()
        self.query.return_value = SECOND + b"ups.status: WAIT\n"
        self.assertEqual(self.collect()[1]["result"], "DEVICE_CHANGED")
        self.query.return_value = answer()
        self.assertEqual(self.collect()[1]["result"], "DEVICE_CHANGED")
        self.assertEqual(self.rows(), before)

    def test_unavailable_is_still_recorded(self) -> None:
        """A missing reading cannot be checked and is saved as missing."""
        self.query.side_effect = ups.DriverUnavailable("driver_stale")
        self.assertEqual(self.collect(), (1, {"result": "UNAVAILABLE",
                                              "recorded": True}))


class OwnerReadinessTests(FolderTest):
    """A reading whose owner is lost or unconfirmed is not current."""

    def setUp(self) -> None:
        """Enroll the first UPS, which saves one recent reading."""
        super().setUp()
        self.enroll()

    def read(self) -> dict:
        """Read the report the way the node API does."""
        return ups_reader.read_window(self.path, "pve1", "lab")

    def set_pending(self) -> None:
        """Leave an owner check open, as an interrupted collector would."""
        with closing(ups_database.connect(self.path, True,
                                          create=False)) as db:
            history.set_owner_state(db, "pending",
                                    datetime.now(timezone.utc))

    def assert_withheld(self, report: dict, finding: str,
                        state: str) -> None:
        """The history is kept, but nothing is shown as current."""
        findings = report["diagnostics"]["findings"]
        self.assertFalse(report["recent_sample"])
        self.assertTrue(report["current_reading_withheld"])
        self.assertEqual(report["owner_state"], state)
        self.assertFalse(report["owner_ready"])
        self.assertIn(finding, findings)
        self.assertIn("current_reading_withheld", findings)
        self.assertNotIn("stale_or_future_sample", findings)
        self.assertIsNotNone(report["samples"][-1]["snapshot"])
        page = render(report)
        self.assertIn("Current reading withheld", page)
        self.assertIn("<article>Charge<strong>—</strong>", page)

    def test_confirmed(self) -> None:
        """An enrolled UPS with a new reading is current."""
        report = self.read()
        self.assertTrue(report["recent_sample"])
        self.assertFalse(report["current_reading_withheld"])
        self.assertEqual(report["owner_state"], "confirmed")
        self.assertTrue(report["owner_ready"])

    def test_not_enrolled(self) -> None:
        """A format 1 history without an owner is usable but not ready."""
        self.path.unlink()
        with closing(ups_database.connect(self.path, True)) as db:
            history.append(db, "nut:lab", datetime.now(timezone.utc),
                           ups.snapshot(ups.simulate("online")))
        self.assert_unknown(self.read())

    def test_old_format(self) -> None:
        """A format 0 history has no owner record at all."""
        self.path.unlink()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(ups_database.SAMPLES_SQL)
            db.execute(f"PRAGMA application_id = {ups_database.APP_ID}")
            db.execute("INSERT INTO samples VALUES (?, 'nut:lab', ?)", (
                history.utc_text(datetime.now(timezone.utc)),
                json.dumps(ups.snapshot(ups.simulate("online")))))
        self.path.chmod(0o600)
        self.assert_unknown(self.read())

    def assert_unknown(self, report: dict) -> None:
        """Unknown ownership is stated, and the reading is still shown."""
        self.assertTrue(report["recent_sample"])
        self.assertFalse(report["current_reading_withheld"])
        self.assertEqual(report["owner_state"], "unknown")
        self.assertFalse(report["owner_ready"])
        self.assertIn("owner_unknown", report["diagnostics"]["findings"])
        self.assertIn("UPS owner · unknown", render(report))

    def test_device_changed(self) -> None:
        """After a different UPS answered, the last reading is withheld."""
        self.query.return_value = answer(SECOND)
        self.collect()
        self.assert_withheld(self.read(), "device_changed", "changed")

    def test_unfinished_check(self) -> None:
        """An open check with no writer running was interrupted."""
        self.set_pending()
        self.assert_withheld(self.read(), "owner_unconfirmed",
                             "unconfirmed")

    def test_check_running(self) -> None:
        """An open check while the collector runs is named as running."""
        self.set_pending()
        with ups_database.locked(self.path):
            report = self.read()
        self.assert_withheld(report, "owner_check_running",
                             "check_running")
        self.assertNotIn("owner_unconfirmed",
                         report["diagnostics"]["findings"])

    def test_check_closed_meanwhile(self) -> None:
        """A check that closed after the first look is not unconfirmed."""
        self.assertEqual(history.pending_finding(self.path),
                         "owner_check_running")
        self.set_pending()
        self.assertEqual(history.pending_finding(self.path),
                         "owner_unconfirmed")


class ClockRecoveryTests(FolderTest):
    """Recording stops while the clock is behind and resumes by itself."""

    def at(self, seconds: float, boot: str, steady: float):
        """Pretend the wall clock, boot and steady clock have these values.

        seconds is the wall clock relative to START.
        """
        moment = START + timedelta(seconds=seconds)

        class Clock(datetime):
            """A datetime whose now() is fixed for one command."""

            @classmethod
            def now(cls, tz=None):
                return moment

        stack = self.enterContext(ExitStack())
        for module in (history, ups_collect, ups_enroll):
            stack.enter_context(patch.object(module, "datetime", Clock))
        stack.enter_context(patch.object(history, "acquisition",
                                         return_value=(boot, steady)))
        return stack

    def rows(self) -> list[dict]:
        """Read the saved samples without writing."""
        with closing(ups_database.connect(self.path, False)) as db:
            return ups_timeline.timeline(db)

    def test_clock_set_back_then_caught_up(self) -> None:
        """Nothing is saved while behind; the next later poll is saved."""
        with self.at(0, BOOT_A, 100.0):
            self.assertEqual(self.enroll()[0], 0)
        saved = self.rows()
        with self.at(-600, BOOT_A, 160.0):
            self.assertEqual(self.collect(), (1, {
                "result": "CLOCK_BEHIND", "clock": "clock_set_back",
                "recorded": False}))
        self.assertEqual(self.rows(), saved)
        with self.at(60, BOOT_A, 820.0):
            self.assertEqual(self.collect()[1]["result"], "PASS")
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        # The saved pair shows that the wall clock was moved.
        self.assertIn("clock_jump", rows[-1]["events"])
        self.assertIsNone(rows[-1]["steady_seconds"])

    def test_reboot_with_clock_behind(self) -> None:
        """After a reboot with a late clock, recording resumes later."""
        with self.at(0, BOOT_A, 100.0):
            self.enroll()
        with self.at(-600, BOOT_B, 5.0):
            self.assertEqual(self.collect()[1], {
                "result": "CLOCK_BEHIND", "clock": "after_reboot",
                "recorded": False})
        self.assertEqual(len(self.rows()), 1)
        with self.at(30, BOOT_B, 635.0):
            self.assertEqual(self.collect()[1]["result"], "PASS")
        self.assertIn("reboot", self.rows()[-1]["events"])

    def test_owner_stays_confirmed(self) -> None:
        """A refused poll leaves no open owner check behind."""
        with self.at(0, BOOT_A, 100.0):
            self.enroll()
        with self.at(-600, BOOT_A, 160.0):
            self.collect()
        with closing(ups_database.connect(self.path, False)) as db:
            self.assertEqual(history.owner_findings(db), [])

    def test_sample_from_the_future(self) -> None:
        """A sample saved with a clock far ahead is left by moving aside."""
        with self.at(86400, BOOT_A, 100.0):
            self.enroll()
        with self.at(0, BOOT_A, 200.0):
            self.assertEqual(self.collect()[1]["result"], "CLOCK_BEHIND")
            # Documented way out: keep the file under another name and
            # start a new history.
            kept = self.path.with_name("lab.db.clock-ahead")
            original = self.path.read_bytes()
            self.path.rename(kept)
            self.assertEqual(self.enroll()[0], 0)
        with self.at(60, BOOT_A, 260.0):
            self.assertEqual(self.collect()[1]["result"], "PASS")
        self.assertEqual(kept.read_bytes(), original)


class LockTests(unittest.TestCase):
    """All writers share one lock per history."""

    def test_history_command_waits_for_no_one(self) -> None:
        """The manual history command fails while another writer runs."""
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = work / "demo.db"
        with ups_database.locked(path, create=True):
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
        self.db = ups_database.connect(work / "lab.db", True)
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
        events = [row["events"] for row in ups_timeline.timeline(self.db)]
        self.assertNotIn("clock_jump", events[1])
        self.assertIn("clock_jump", events[2])
        self.assertIn("reboot", events[3])

    def test_battery_time_breaks(self) -> None:
        """Battery time is never added across a reboot or a clock jump."""
        battery = ups.snapshot(ups.simulate("battery"))
        for seconds, boot, steady in ((60, BOOT_A, 160.0),
                                      (120, BOOT_B, 5.0),
                                      (180, BOOT_B, 100.0)):
            history.append(self.db, "nut:lab",
                           START + timedelta(seconds=seconds),
                           battery, None, (boot, steady))
        summary = ups_timeline.battery_summary(ups_timeline.timeline(self.db))
        self.assertEqual((summary["periods"], summary["samples"]), (3, 3))
        self.assertIsNone(summary["observed_seconds"])

    def test_no_comparison_across_reboot(self) -> None:
        """A warning that ended before a reboot is not reported as cleared."""
        history.append(self.db, "nut:lab", START + timedelta(seconds=60),
                       ups.snapshot(ups.simulate("low")), None,
                       (BOOT_A, 160.0))
        history.append(self.db, "nut:lab", START + timedelta(seconds=120),
                       ups.snapshot(ups.simulate("battery")), None,
                       (BOOT_B, 5.0))
        events = ups_timeline.timeline(self.db)[-1]["events"]
        self.assertIn("reboot", events)
        self.assertNotIn("low_battery_cleared", events)

    def test_unknown_clock_edge(self) -> None:
        """A sample without boot data next to one with it is a break."""
        battery = ups.snapshot(ups.simulate("battery"))
        history.append(self.db, "nut:lab", START + timedelta(seconds=60),
                       battery, None, (BOOT_A, 160.0))
        history.append(self.db, "nut:lab", START + timedelta(seconds=120),
                       battery, None, None)
        rows = ups_timeline.timeline(self.db)
        self.assertIn("clock_unknown", rows[-1]["events"])
        self.assertFalse(rows[-1]["clock_known"])
        self.assertIsNone(
            ups_timeline.battery_summary(rows)["observed_seconds"])

    def battery(self, *samples: tuple) -> list[dict]:
        """Add battery readings as (seconds, clock data) and read them."""
        battery = ups.snapshot(ups.simulate("battery"))
        for seconds, acquired in samples:
            history.append(self.db, "nut:lab",
                           START + timedelta(seconds=seconds),
                           battery, None, acquired)
        return ups_timeline.timeline(self.db)

    def test_verified_battery_time(self) -> None:
        """Battery time within one boot comes from the steady clock."""
        rows = self.battery((60, (BOOT_A, 160.0)), (120, (BOOT_A, 220.0)))
        summary = ups_timeline.battery_summary(rows)
        self.assertEqual(summary["observed_seconds"], 60)
        self.assertEqual(summary["observed_time_basis"], "steady_clock")

    def test_small_wall_clock_correction(self) -> None:
        """A small wall clock step is no jump, and is not counted."""
        rows = self.battery((60, (BOOT_A, 160.0)), (120, (BOOT_A, 210.0)))
        self.assertEqual(rows[-1]["events"], [])
        self.assertEqual(rows[-1]["steady_seconds"], 50)
        summary = ups_timeline.battery_summary(rows)
        self.assertEqual(summary["observed_seconds"], 50)
        self.assertEqual(summary["observed_time_basis"], "steady_clock")

    def test_steady_clock_not_moving(self) -> None:
        """A steady clock that stands still or goes back is a break."""
        for steady in (160.0, 150.0):
            with self.subTest(steady=steady):
                self.setUp()
                rows = self.battery((60, (BOOT_A, 160.0)),
                                    (120, (BOOT_A, steady)))
                self.assertIn("clock_unknown", rows[-1]["events"])
                self.assertIsNone(rows[-1]["steady_seconds"])
                self.assertIsNone(
                    ups_timeline.battery_summary(rows)["observed_seconds"])

    def test_both_missing_in_new_format(self) -> None:
        """Two samples without boot data break a format 1 history."""
        rows = self.battery((60, None), (120, None))
        self.assertIn("clock_unknown", rows[-1]["events"])
        summary = ups_timeline.battery_summary(rows)
        self.assertEqual((summary["periods"], summary["samples"]), (2, 2))
        self.assertIsNone(summary["observed_seconds"])
        self.assertIsNone(summary["observed_time_basis"])

    def test_old_format_is_an_estimate(self) -> None:
        """Format 0 never had boot data: its time is a wall estimate."""
        self.db.execute("PRAGMA user_version = 0")
        rows = self.battery((60, None), (120, None))
        self.assertEqual(rows[-1]["events"], [])
        summary = ups_timeline.battery_summary(rows)
        self.assertEqual(summary["observed_seconds"], 60)
        self.assertEqual(summary["observed_time_basis"],
                         "wall_clock_estimate")

    def test_long_steady_interval_is_a_gap(self) -> None:
        """A gap seen only by the steady clock still breaks the stream."""
        # 170 s of wall time, but 200 s of steady time: the wall clock
        # was corrected back by 30 s, within the allowed difference.
        rows = self.battery((60, (BOOT_A, 160.0)), (230, (BOOT_A, 360.0)))
        self.assertEqual(rows[-1]["events"], ["sampling_gap"])
        self.assertIsNone(rows[-1]["steady_seconds"])
        summary = ups_timeline.battery_summary(rows)
        self.assertEqual(summary["periods"], 2)
        self.assertIsNone(summary["observed_seconds"])
        # At exactly the limit the interval still counts.
        self.setUp()
        rows = self.battery((60, (BOOT_A, 160.0)), (230, (BOOT_A, 340.0)))
        self.assertEqual(rows[-1]["events"], [])
        self.assertEqual(
            ups_timeline.battery_summary(rows)["observed_seconds"], 180)

    def test_not_exposed(self) -> None:
        """Boot ids and steady clock values never leave the history."""
        self.add(60, BOOT_A, 160.0)
        text = json.dumps(ups_timeline.timeline(self.db))
        self.assertNotIn(BOOT_A, text)
        self.assertNotIn("160.0", text)


BOOT_A = "00000000-0000-4000-8000-00000000000a"
BOOT_B = "00000000-0000-4000-8000-00000000000b"


if __name__ == "__main__":
    unittest.main()
