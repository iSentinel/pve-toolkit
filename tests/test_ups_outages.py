"""Check the log of power cuts and the frequent readings on battery.

The NUT client and systemctl are replaced by stand-ins. Times are fixed
values, so nothing has to wait and no host service is contacted.
"""

import json
import sqlite3
import subprocess
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from sqlite3 import Connection
from unittest.mock import patch

from tests.test_ups_enroll import FolderTest, answer, run
from tools.ups_runtime import ups_api, ups_collect, ups_database, ups_history
from tools.ups_runtime import ups_outages, ups_store, ups_timeline
from tools.ups_runtime import ups_trends
from tools.ups_runtime import ups_journal, ups_upsmon
from tools.ups_runtime import ups_observation as ups

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def micros(second: float) -> str:
    """Return a time after START the way the journal writes it."""
    return str(int((START + timedelta(seconds=second)).timestamp() * 1e6))


def saved_metrics(reading: dict) -> int:
    """Count the measurements of a reading that the charts keep."""
    return sum(reading[name] is not None for name in ups_trends.METRICS)


class LogTest(FolderTest):
    """Fill a history with readings at chosen times and update the log."""

    def setUp(self) -> None:
        """Start with an empty history in the private folder."""
        super().setUp()
        self.folder.mkdir(mode=0o700)
        self.config = self.folder.parent / "upsmon.conf"
        self.enterContext(patch.object(ups_upsmon, "CONFIG", self.config))
        self.db = self.history(self.path)
        self.log = self.folder / "outages/lab.db"

    def history(self, path: Path, enrolled: str = "first") -> Connection:
        """Open a new history that belongs to one enrollment."""
        db = self.enterContext(closing(ups_database.connect(path, True)))
        with db:
            db.execute("INSERT INTO enrollment VALUES "
                       "('lab', 'unverified:', ?, NULL, NULL)", (enrolled,))
        return db

    def reading(self, second: float, scenario: str | None,
                boot: str = "boot-a", start: datetime = START,
                wall: float = 0) -> None:
        """Save one reading, or a missing one, and update the log.

        wall moves the wall clock by some seconds, the steady one not.
        """
        reading = ups.snapshot(ups.simulate(scenario)) if scenario else None
        ups_history.append(self.db, "nut:lab",
                           start + timedelta(seconds=second + wall), reading,
                           acquired=(boot, 1000.0 + second))
        ups_outages.update(self.folder, "lab", self.db)

    def report(self, days: float = 1) -> dict:
        """Read the log as it is some days after the first reading."""
        return ups_outages.report(self.folder, "lab",
                                  START + timedelta(days=days))

    def lines(self) -> list[tuple]:
        """Return (shortest, longest, ended, lowest charge) for each cut."""
        return [(row["min_seconds"], row["max_seconds"],
                 row["ended"] is not None,
                 row["lowest_charge_percent"])
                for row in self.report()["outages"]]


class PowerCutTests(LogTest):
    """What starts, continues and ends a power cut."""

    def test_measured_cut(self) -> None:
        """The limits come from the readings on battery and around them."""
        for second, scenario in ((0, "online"), (60, "battery"), (70, "low"),
                                 (80, "battery"), (90, "recovery")):
            self.reading(second, scenario)
        report = self.report()
        self.assertEqual(report["outages"], [{
            "started": "2026-01-01T00:01:00.000000+00:00",
            "ended": "2026-01-01T00:01:30.000000+00:00",
            "min_seconds": 20, "max_seconds": 90,
            "lowest_charge_percent": 8, "earlier_enrollment": False}])
        self.assertEqual(report["since"], "2026-01-01T00:00:00.000000+00:00")
        self.assertEqual(report["totals"], [
            {"days": days, "count": 1, "min_seconds": 20, "max_seconds": 90,
             "longest_min_seconds": 20, "longest_max_seconds": 90}
            for days in (30, 365)])

    def test_open_cut(self) -> None:
        """A power cut without an end has no upper limit yet."""
        self.reading(0, "online")
        self.reading(60, "battery")
        self.reading(70, "battery")
        self.assertEqual(self.lines(), [(10, None, False, 65)])
        self.assertIsNone(self.report()["totals"][0]["max_seconds"])

    def test_node_was_off(self) -> None:
        """After a reboot nobody knows how long it was at most."""
        self.reading(0, "online")
        self.reading(60, "battery")
        self.reading(70, "low")
        self.reading(4000, "online", boot="boot-b")
        self.assertEqual(self.lines(), [(10, None, True, 8)])

    def test_missing_readings(self) -> None:
        """Time around a missing reading is not counted as on battery."""
        self.reading(0, "online")
        self.reading(60, "battery")
        self.reading(70, None)
        self.reading(80, "battery")
        self.assertEqual(self.lines(), [(0, None, False, 65)])
        self.reading(90, "battery")
        self.reading(100, None)
        self.reading(110, "online")
        self.assertEqual(self.lines(), [(10, 110, True, 65)])

    def test_missing_around_the_start(self) -> None:
        """The upper limit starts at the last reading on mains power."""
        for second, scenario in ((0, "online"), (60, None), (120, "battery"),
                                 (130, None), (140, "online")):
            self.reading(second, scenario)
        self.assertEqual(self.lines(), [(0, 140, True, 65)])

    def test_long_pause(self) -> None:
        """A pause of more than 3 minutes only widens the limits."""
        for second, scenario in ((0, "online"), (60, "battery"),
                                 (70, "battery"), (500, "battery"),
                                 (510, "online")):
            self.reading(second, scenario)
        self.assertEqual(self.lines(), [(10, 510, True, 65)])

    def test_same_gap_everywhere(self) -> None:
        """History, log and charts agree which pause is too long.

        Either clock may show it, and exactly 3 minutes are still no gap.
        """
        for wall, steady, joined in (
                (179, 179, 1), (180, 180, 1), (181, 181, 0), (175, 185, 0),
                (185, 175, 0), (180, 175, 1), (175, 180, 1)):
            with self.subTest(wall=wall, steady=steady):
                begin, name = START + timedelta(hours=wall + steady), (
                    f"gap-{wall}-{steady}")
                db = self.history(self.folder / f"{name}.db")
                reading = ups.snapshot(ups.simulate("battery"))
                for moment, clock in ((0, 0), (wall, steady)):
                    ups_history.append(
                        db, "nut:lab", begin + timedelta(seconds=moment),
                        reading, acquired=("boot-a", 1000.0 + clock))
                rows = ups_timeline.timeline(db)
                self.assertEqual("sampling_gap" in rows[1]["events"],
                                 not joined)
                self.assertEqual(rows[1]["steady_seconds"],
                                 steady if joined else None)
                before, now = ups_store.saved_samples(db)
                self.assertEqual(ups_store.seconds_between(before, now),
                                 steady * joined)
                for module, table, column in (
                        (ups_outages, "outages", "MAX(min_seconds)"),
                        (ups_trends, "hours", "SUM(seconds)")):
                    module.update(self.folder, name, db)
                    path = self.folder / module.FOLDER / f"{name}.db"
                    with closing(sqlite3.connect(path)) as saved:
                        found = saved.execute(
                            f"SELECT {column} FROM {table}").fetchone()[0]
                    if module is ups_outages:
                        self.assertEqual(found, steady * joined)
                    else:
                        found /= saved_metrics(reading)
                        self.assertEqual(found, 1 + (steady if joined else 1))

    def test_clock_moved(self) -> None:
        """A moved wall clock changes no upper limit and adds no time.

        While the clock is behind, the history refuses readings. So the
        time over such a change is not counted as on battery.
        """
        self.reading(0, "online")
        self.reading(60, "battery")
        with self.assertRaises(ups_history.ClockBehind):
            self.reading(70, "online", wall=-50)
        self.reading(115, "battery", wall=-50)
        self.reading(125, "battery", wall=-50)
        self.reading(135, "online", wall=3600)
        self.assertEqual(self.lines(), [(10, 135, True, 65)])

    def test_unknown_start(self) -> None:
        """A UPS that is on battery at the first reading began earlier."""
        self.reading(0, "battery")
        self.reading(10, "online")
        self.assertEqual(self.lines(), [(0, None, True, 65)])

    def test_battery_test(self) -> None:
        """A calibration is no power cut and does not end one."""
        self.reading(0, "online")
        self.reading(60, "calibration")
        self.assertEqual(self.lines(), [])
        self.reading(120, "battery")
        self.reading(130, "calibration")
        self.reading(140, "battery")
        self.assertEqual(self.lines(), [(0, None, False, 65)])
        self.reading(150, "online")
        self.assertEqual(self.lines(), [(0, 150, True, 65)])

    def test_missed_updates(self) -> None:
        """The log catches up, and repeating an update changes nothing."""
        with patch.object(ups_outages, "update"):
            for second, scenario in ((0, "online"), (60, "battery"),
                                     (70, None), (80, "online"),
                                     (140, "battery")):
                self.reading(second, scenario)
        for _ in range(2):
            ups_outages.update(self.folder, "lab", self.db)
            self.assertEqual(self.lines(), [(0, None, False, 65),
                                            (0, 80, True, 65)])

    def test_older_copy_of_the_history(self) -> None:
        """Readings that are in the log already are not added again."""
        for second, scenario in ((0, "online"), (60, "battery"),
                                 (70, "online")):
            self.reading(second, scenario)
        self.db = self.history(self.folder / "copy.db")
        self.reading(60, "battery")
        self.reading(70, "online")
        self.assertEqual(self.lines(), [(0, 70, True, 65)])
        self.reading(80, "battery")
        self.assertEqual(len(self.lines()), 2)

    def test_enrolled_again(self) -> None:
        """The log goes on under the same name, but no line goes over."""
        self.reading(0, "online")
        self.reading(60, "low")
        self.db = self.history(self.folder / "new.db", "second")
        self.reading(65, "battery")
        self.assertEqual(self.lines(), [(0, None, False, 65),
                                        (0, None, False, 8)])
        self.reading(75, "online")
        report = self.report()
        self.assertEqual(self.lines(), [(0, None, True, 65),
                                        (0, None, False, 8)])
        self.assertEqual([row["earlier_enrollment"]
                          for row in report["outages"]], [False, True])
        self.assertEqual(report["since"], "2026-01-01T00:00:00.000000+00:00")

    def test_open_line_from_the_future(self) -> None:
        """No line gets an end that is before its start."""
        future = START + timedelta(days=9)
        self.reading(0, "online", start=future)
        self.reading(60, "battery", start=future)
        self.db = self.history(self.folder / "new.db", "second")
        for second, scenario in ((0, "online"), (60, "battery"),
                                 (70, "online")):
            self.reading(second, scenario)
        rows = self.report()["outages"]
        self.assertEqual([(row["ended"], row["earlier_enrollment"])
                          for row in rows],
                         [("2026-01-01T00:01:10.000000+00:00", False),
                          (None, True)])
        self.assertLess(rows[0]["started"], rows[0]["ended"])

    def test_enrolled_again_after_a_wrong_clock(self) -> None:
        """A log from the future does not hide what comes after it."""
        future = START + timedelta(days=900)
        self.reading(0, "online", start=future)
        self.reading(60, "battery", start=future)
        self.reading(70, "online", start=future)
        self.db = self.history(self.folder / "new.db", "second")
        self.reading(0, "online", boot="boot-b")
        self.reading(60, "battery", boot="boot-b")
        self.reading(70, "online", boot="boot-b")
        self.assertEqual(self.lines(), [(0, 70, True, 65)] * 2)
        self.assertEqual([row["count"] for row in self.report()["totals"]],
                         [1, 1])


class ShortCutTests(LogTest):
    """Power cuts between two readings, as reported by upsmon."""

    def setUp(self) -> None:
        """Let upsmon watch the UPS and collect its messages in a list."""
        super().setUp()
        self.config.write_text(
            "MONITOR lab@localhost 1 observer secret primary\n")
        self.journal: list[str] = []
        # When the oldest line of the journal was written.
        self.oldest = micros(-3600)
        self.calls = self.enterContext(patch.object(
            ups_journal.subprocess, "run", side_effect=self.journalctl))

    def journalctl(self, command: list[str],
                   **_options: object) -> subprocess.CompletedProcess:
        """Return the messages of the asked time span, like journalctl."""
        if "--lines=+1" in command:
            return subprocess.CompletedProcess(command, 0, json.dumps(
                {"__REALTIME_TIMESTAMP": self.oldest}), "")
        first, last = (
            next(int(part.split("@")[1]) * 1_000_000 for part in command
                 if part.startswith(option))
            for option in ("--since=", "--until="))
        found = [line for line in self.journal if first <= int(
            json.loads(line).get("__REALTIME_TIMESTAMP", first)) <= last]
        found = found[-ups_journal.MAX_LINES:]
        return subprocess.CompletedProcess(command, 0, "\n".join(found), "")

    def say(self, second: float, text: str, boot: str = "boota",
            run: str = "1") -> None:
        """Write one message into the journal, like upsmon does."""
        self.journal.append(json.dumps({
            "MESSAGE": text, "_BOOT_ID": boot,
            "_SYSTEMD_INVOCATION_ID": run,
            "__REALTIME_TIMESTAMP": micros(second),
            "__MONOTONIC_TIMESTAMP": str(int((1000 + second) * 1e6))}))

    def cut(self, first: float, last: float) -> None:
        """Let upsmon report one power cut."""
        self.say(first, "UPS lab@localhost on battery")
        self.say(last, "UPS lab@localhost on line power")

    def test_between_readings(self) -> None:
        """Each short power cut gets a line, and repeating adds none."""
        self.reading(0, "online")
        self.cut(20, 28)
        self.cut(40, 45)
        self.reading(60, "online")
        for _ in range(2):
            ups_outages.update(self.folder, "lab", self.db)
        self.reading(120, "online")
        self.assertEqual(self.lines(), [(0, 17, True, None),
                                        (3, 29, True, None)])
        self.assertEqual(self.report()["outages"][1]["started"],
                         "2026-01-01T00:00:20.000000+00:00")
        self.assertTrue(self.report()["short_cuts_seen"])

    def test_slow_upsmon(self) -> None:
        """Mains power may be back long before upsmon asks again."""
        self.config.write_text(self.config.read_text() + "POLLFREQALERT 20\n")
        self.reading(0, "online")
        self.cut(10, 40)
        self.reading(60, "online")
        self.assertEqual(self.lines(), [(10, 41, True, None)])

    def test_seen_by_a_reading(self) -> None:
        """A power cut that a reading saw is not counted a second time."""
        self.reading(0, "online")
        self.cut(55, 72)
        self.reading(60, "battery")
        self.reading(70, "online")
        self.reading(130, "online")
        self.assertEqual(self.lines(), [(0, 70, True, 65)])

    def test_end_from_the_reading(self) -> None:
        """A reading on mains power ends what upsmon has not ended yet.

        How long the power cut lasted at least is not known then.
        """
        self.reading(0, "online")
        self.cut(55, 62)
        self.reading(60, "online")
        self.reading(120, "online")
        self.assertEqual(self.lines(), [(0, 61, True, None)])

    def test_message_right_before_a_reading(self) -> None:
        """It counts with the next reading, so no line is made too early."""
        self.reading(0, "online")
        self.say(59.9, "UPS lab@localhost on battery")
        self.reading(60, "online")
        self.assertEqual(self.lines(), [])
        self.reading(120, "battery")
        self.reading(130, "online")
        self.assertEqual(self.lines(), [(0, 70, True, 65)])

    def test_start_right_before_a_reading(self) -> None:
        """A start that was left for the next reading is still found then.

        The longest time is not shorter than the time between messages.
        """
        self.reading(0, "online")
        self.cut(59.9, 68)
        self.reading(60, "online")
        self.assertEqual(self.lines(), [])
        self.reading(120, "online")
        self.assertEqual(self.lines(), [(3.1, 9, True, None)])

    def test_upsmon_started_again(self) -> None:
        """Only the time that one run of upsmon has watched counts."""
        self.reading(0, "online")
        self.say(10, "UPS lab@localhost on battery")
        self.say(30, "UPS lab@localhost on battery", run="2")
        self.say(40, "UPS lab@localhost on line power", run="2")
        self.reading(60, "online")
        self.say(70, "UPS lab@localhost on battery", run="2")
        self.say(90, "UPS lab@localhost on line power", run="3")
        self.reading(120, "online")
        self.assertEqual(self.lines(), [(0, 31, True, None),
                                        (5, 41, True, None)])

    def test_unknown_run_of_upsmon(self) -> None:
        """A journal without the run does not rule out a restart."""
        self.reading(0, "online")
        self.say(10, "UPS lab@localhost on battery", run="")
        self.say(30, "UPS lab@localhost on line power", run="")
        self.reading(60, "online")
        self.assertEqual(self.lines(), [(0, 31, True, None)])

    def test_no_contact_with_the_ups(self) -> None:
        """Mains power may have returned while the UPS did not answer."""
        for start, text in ((0, "Communications with UPS lab@localhost lost"),
                            (120, "UPS lab@localhost is unavailable")):
            self.reading(start, "online")
            self.say(start + 10, "UPS lab@localhost on battery")
            self.say(start + 20, text)
            self.say(start + 40, "UPS lab@localhost on line power")
            self.reading(start + 60, "online")
        self.assertEqual(self.lines(), [(0, 41, True, None)] * 2)

    def test_missing_readings_between(self) -> None:
        """upsmon also tells what happened while the readings failed."""
        self.reading(0, "online")
        self.reading(60, None)
        self.cut(70, 170)
        self.reading(180, None)
        self.reading(240, "online")
        self.assertEqual(self.lines(), [(95, 171, True, None)])

    def test_battery_test_between(self) -> None:
        """A calibration starts with the same message as a power cut."""
        self.reading(0, "online")
        self.say(20, "UPS lab@localhost on battery")
        self.say(20, "UPS lab@localhost: calibration in progress")
        self.say(40, "UPS lab@localhost on line power")
        self.reading(60, "online")
        self.assertEqual(self.lines(), [])

    def test_node_went_down(self) -> None:
        """After a reboot only the start and a later reading are known."""
        self.reading(0, "online")
        self.say(20, "UPS lab@localhost on battery")
        self.reading(300, "online", boot="boot-b")
        self.assertEqual(self.lines(), [(0, None, True, None)])

    def test_twice_the_same_message(self) -> None:
        """A repeated or unmatched message changes nothing."""
        self.reading(0, "online")
        self.say(5, "UPS lab@localhost on line power")
        self.say(20, "UPS lab@localhost on battery")
        self.cut(25, 30)
        self.say(31, "UPS lab@localhost on line power")
        self.reading(60, "online")
        self.assertEqual(self.lines(), [(5, 25, True, None)])

    def test_other_messages(self) -> None:
        """Other UPSes, other texts and unreadable text are left out."""
        self.reading(0, "online")
        self.say(10, "UPS desk@localhost on battery")
        self.say(11, "UPS lab@localhost battery is low")
        self.journal.append('{"MESSAGE": [255, 0]}')
        self.reading(60, "online")
        self.assertEqual(self.lines(), [])

    def test_unreadable_journal(self) -> None:
        """Without the journal the readings are logged as usual."""
        self.calls.side_effect = subprocess.TimeoutExpired("journalctl", 3)
        for second, scenario in ((0, "online"), (60, "online"),
                                 (120, "battery"), (130, "online")):
            self.reading(second, scenario)
        self.assertEqual(self.lines(), [(0, 70, True, 65)])

    def set_journal(self, error: Exception | None = None) -> None:
        """Let the journal give no answer, or again the usual one."""
        self.calls.side_effect = error or self.journalctl

    def gaps(self) -> list[tuple]:
        """Return (first, last, lost) in seconds for each gap."""
        return [(*((datetime.fromisoformat(gap[key]) - START).total_seconds()
                   for key in ("first", "last")), gap["lost"])
                for gap in self.report()["gaps"]]

    def test_journal_answers_again(self) -> None:
        """What could not be read is made up for by the next reading."""
        for error in (subprocess.TimeoutExpired("journalctl", 3),
                      subprocess.CalledProcessError(1, "journalctl"),
                      FileNotFoundError("journalctl"),
                      PermissionError()):
            with self.subTest(error=error):
                start = START + timedelta(hours=len(self.lines()))
                offset = (start - START).total_seconds()
                self.reading(offset, "online")
                self.cut(offset + 10, offset + 40)
                self.set_journal(error)
                self.reading(offset + 60, "online")
                self.assertEqual(self.gaps(),
                                 [(offset - 1, offset + 59, False)])
                self.set_journal()
                before = len(self.lines())
                self.reading(offset + 120, "online")
                for _ in range(2):
                    ups_outages.update(self.folder, "lab", self.db)
                self.assertEqual(len(self.lines()), before + 1)
                self.assertEqual(self.lines()[0], (25, 41, True, None))
                self.assertEqual(self.gaps(), [])

    def test_long_failure(self) -> None:
        """Several failures are one gap, also with a power cut inside."""
        self.set_journal(subprocess.TimeoutExpired("journalctl", 3))
        self.cut(10, 40)
        self.cut(310, 340)
        for second, scenario in ((0, "online"), (60, "online"),
                                 (120, "battery"), (180, "online"),
                                 (240, None), (360, "online")):
            self.reading(second, scenario)
        self.assertEqual(self.lines(), [(0, 120, True, 65)])
        self.assertEqual(self.gaps(), [(-1, 359, False)])
        self.set_journal()
        self.reading(420, "online")
        # Before the second one, mains power was last read at 180 seconds.
        self.assertEqual(self.lines(), [(25, 161, True, None),
                                        (0, 120, True, 65),
                                        (25, 41, True, None)])
        self.assertEqual(self.gaps(), [])

    def test_failure_before_a_reboot(self) -> None:
        """The time to try again is saved, so a reboot does not lose it."""
        self.reading(0, "online")
        self.cut(10, 40)
        self.set_journal(subprocess.TimeoutExpired("journalctl", 3))
        self.reading(60, "online")
        self.set_journal()
        self.reading(400, "online", boot="boot-b")
        self.assertEqual(self.lines(), [(25, 41, True, None)])

    def test_removed_messages(self) -> None:
        """If the journal was shortened, the lost time is named for good."""
        self.reading(0, "online")
        self.cut(10, 20)
        self.set_journal(subprocess.TimeoutExpired("journalctl", 3))
        self.reading(60, "online")
        self.set_journal()
        self.oldest = micros(30)
        self.journal.clear()
        self.cut(40, 50)
        for second, scenario in ((120, "online"), (180, "battery"),
                                 (190, "online"), (250, "online")):
            self.reading(second, scenario)
        self.assertEqual(self.lines(), [(0, 70, True, 65),
                                        (5, 51, True, None)])
        self.assertEqual(self.gaps(), [(-1, 30, True)])

    def test_history_too_short(self) -> None:
        """Readings that are gone cannot be compared with messages."""
        self.set_journal(subprocess.TimeoutExpired("journalctl", 3))
        with patch.object(ups_database, "KEEP", 3):
            for second in range(0, 301, 60):
                self.reading(second, "online")
            self.assertEqual(self.gaps(), [(179, 299, False),
                                           (-1, 179, True)])

    def test_too_many_messages(self) -> None:
        """An answer without room for all messages is read in parts."""
        with patch.object(ups_journal, "MAX_LINES", 3):
            self.reading(0, "online")
            self.cut(10, 20)
            self.set_journal(subprocess.TimeoutExpired("journalctl", 3))
            self.reading(60, "online")
            self.cut(70, 80)
            self.reading(120, "online")
            self.cut(130, 140)
            self.reading(180, "online")
            self.set_journal()
            for second, left in ((240, [(-1, 119, False)]),
                                 (300, [(-1, 59, False)]), (360, [])):
                self.reading(second, "online")
                self.assertEqual(self.gaps(), left)
        self.assertEqual(self.lines(), [(5, 21, True, None)] * 3)
        self.assertEqual(self.gaps(), [])

    def test_too_many_messages_between_two_readings(self) -> None:
        """What cannot be split is named as lost and not read forever.

        The newest messages still count, also with equal times.
        """
        with patch.object(ups_journal, "MAX_LINES", 4):
            self.reading(0, "online")
            self.cut(5, 10)
            for _ in range(4):
                self.say(30, "UPS lab@localhost battery is low")
            self.cut(40, 50)
            self.reading(60, "online")
            self.assertEqual(self.lines(), [(5, 51, True, None)])
            self.assertEqual(self.gaps(), [(-1, 30, True)])
            self.calls.reset_mock()
            self.reading(120, "online")
        # Only the new readings: one question for messages, one for the age.
        self.assertEqual(self.calls.call_count, 2)
        self.assertEqual(self.gaps(), [(-1, 30, True)])

    def test_flood_after_a_failure(self) -> None:
        """A flood between the last readings does not hide earlier ones."""
        with patch.object(ups_journal, "MAX_LINES", 4):
            self.reading(0, "online")
            self.cut(10, 20)
            self.set_journal(subprocess.TimeoutExpired("journalctl", 3))
            self.reading(60, "online")
            for _ in range(9):
                self.say(90, "UPS lab@localhost battery is low")
            self.reading(120, "online")
            self.set_journal()
            for second in (180, 240):
                self.reading(second, "online")
        self.assertEqual(self.lines(), [(5, 21, True, None)])
        self.assertEqual(self.gaps(), [(59, 90, True)])

    def test_enrolled_again(self) -> None:
        """What belongs to an earlier enrollment is not tried again."""
        self.reading(0, "online")
        self.set_journal(subprocess.TimeoutExpired("journalctl", 3))
        self.reading(60, "online")
        self.set_journal()
        self.db = self.history(self.folder / "new.db", "second")
        self.cut(10, 40)
        self.reading(120, "online")
        self.reading(180, "online")
        self.assertEqual(self.lines(), [])
        self.assertEqual(self.gaps(), [(-1, 59, True)])

    def test_log_of_the_first_version(self) -> None:
        """An existing log stays readable and gets the new table."""
        self.reading(0, "battery")
        with closing(sqlite3.connect(self.log)) as db, db:
            db.execute("DROP TABLE unread")
            db.execute("PRAGMA user_version = 1")
        self.assertEqual((len(self.lines()), self.gaps()), (1, []))
        self.set_journal(subprocess.TimeoutExpired("journalctl", 3))
        self.reading(60, "online")
        self.reading(120, "online")
        self.assertEqual(self.lines(), [(0, None, True, 65)])
        self.assertEqual(self.gaps(), [(59, 119, False)])

    def test_journal_call(self) -> None:
        """Only messages of the service upsmon since the last reading."""
        self.reading(0, "online")
        self.calls.assert_not_called()
        self.reading(60, "online")
        command = self.calls.call_args_list[0].args[0]
        first = int(START.timestamp()) - 1
        self.assertIn("_SYSTEMD_UNIT=nut-monitor" + ".service", command)
        self.assertIn(f"--since=@{first}", command)
        self.assertIn(f"--until=@{first + 62}", command)

    def test_not_watched(self) -> None:
        """Without upsmon the journal is not read and the report says so."""
        self.config.unlink()
        self.reading(0, "online")
        self.cut(20, 28)
        self.reading(60, "online")
        self.assertEqual(self.lines(), [])
        self.assertFalse(self.report()["short_cuts_seen"])
        self.calls.assert_not_called()


class MessageTests(unittest.TestCase):
    """Which messages of upsmon mean a power cut of a UPS."""

    def messages(self, text: str) -> dict[str, str]:
        """Return the known messages for the given settings."""
        with patch.object(ups_upsmon, "config_text", return_value=text):
            return ups_upsmon.messages("lab")

    def test_usual_texts(self) -> None:
        """The UPS is written as in MONITOR, also with a power value 0."""
        self.assertEqual(
            self.messages("MONITOR lab@127.0.0.1:3493 0 u p secondary\n"
                          "MONITOR other 1 u p primary"),
            {"UPS lab@127.0.0.1:3493 on battery": "ONBATT",
             "UPS lab@127.0.0.1:3493 on line power": "ONLINE",
             "UPS lab@127.0.0.1:3493: calibration in progress": "CAL",
             "Communications with UPS lab@127.0.0.1:3493 lost": "COMMBAD",
             "UPS lab@127.0.0.1:3493 is unavailable": "NOCOMM"})

    def test_own_texts(self) -> None:
        """A changed text is recognized if it names the UPS."""
        own = ('MONITOR lab 1 u p primary\n'
               'NOTIFYMSG onbatt "%s runs on battery"\n')
        self.assertIn("lab runs on battery", self.messages(own))
        self.assertEqual(self.messages(own + "NOTIFYMSG ONLINE back"), {})

    def test_not_in_the_journal(self) -> None:
        """Messages that upsmon does not log cannot be used."""
        own = "MONITOR lab 1 u p primary\nNOTIFYFLAG ONBATT "
        for flags, known in (("SYSLOG+WALL", 5), ("WALL+EXEC", 0),
                             ("IGNORE", 0)):
            with self.subTest(flags=flags):
                self.assertEqual(len(self.messages(own + flags)), known)
        self.assertEqual(len(self.messages(
            "MONITOR lab 1 u p primary\nNOTIFYFLAG CAL IGNORE")), 4)

    def test_other_servers(self) -> None:
        """A UPS of the same name on another server or port is not meant."""
        for system in ("lab@192.0.2.7", "lab@localhost:3500", "other"):
            with self.subTest(system=system):
                self.assertEqual(
                    self.messages(f"MONITOR {system} 1 u p primary"), {})


class ReportTests(LogTest):
    """The report, its limits and unusable files."""

    def cuts(self, count: int) -> None:
        """Save short power cuts, one every two minutes."""
        for number in range(count):
            self.reading(number * 120, "online")
            self.reading(number * 120 + 60, "battery")

    def test_one_year(self) -> None:
        """Older power cuts are left out of the list and the totals."""
        self.cuts(2)
        self.assertEqual([row["count"] for row in self.report(31)["totals"]],
                         [0, 2])
        self.assertEqual(self.report(366)["outages"], [])

    def test_limits(self) -> None:
        """The list is cut at its limit, totals count all, old lines go."""
        with patch.multiple(ups_outages, WINDOW=1, KEEP=2):
            self.cuts(3)
            report = self.report()
        self.assertEqual(len(report["outages"]), 1)
        self.assertEqual(report["totals"][0]["count"], 2)
        self.assertEqual(report["outages"][0]["started"],
                         "2026-01-01T00:05:00.000000+00:00")

    def test_private_files(self) -> None:
        """The log is private, and an open one is refused."""
        self.cuts(1)
        self.assertEqual(self.log.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.log.parent.stat().st_mode & 0o777, 0o700)
        self.log.chmod(0o644)
        with self.assertRaises(PermissionError):
            self.report()

    def test_other_files(self) -> None:
        """A missing log is empty; a file of another kind stays as it is."""
        self.assertEqual((self.report()["since"], self.report()["outages"]),
                         (None, []))
        self.log.parent.mkdir(mode=0o700)
        data = self.path.read_bytes()
        self.log.write_bytes(data)
        self.log.chmod(0o600)
        with self.assertRaises(ValueError):
            self.report()
        with self.assertRaises(ValueError):
            self.reading(0, "online")
        self.assertEqual(self.log.read_bytes(), data)

    def test_interrupted_creation(self) -> None:
        """An empty file from an interrupted first run is completed."""
        self.log.parent.mkdir(mode=0o700)
        self.log.touch(mode=0o600)
        self.cuts(1)
        self.assertEqual(len(self.lines()), 1)


class ThinTests(LogTest):
    """Frequent readings must not push out the rest of the history."""

    def test_one_a_minute(self) -> None:
        """Equal readings end up about a minute apart, the newest stays."""
        for second in range(0, 601, 10):
            self.reading(second, "battery")
            ups_history.thin(self.db)
        rows = ups_timeline.timeline(self.db)
        seconds = [(datetime.fromisoformat(row["time"]) - START).seconds
                   for row in rows]
        self.assertEqual(seconds, list(range(0, 601, 60)))
        self.assertEqual(
            ups_timeline.battery_summary(rows)["observed_seconds"], 600)
        # The log has counted every reading, also the dropped ones.
        self.assertEqual(self.lines(), [(600, None, False, 65)])

    def test_changes_stay(self) -> None:
        """A change, a missing reading and its neighbours are kept."""
        states = ("battery", "low", "battery", None, "battery", "battery")
        for number, scenario in enumerate(states):
            self.reading(number * 10, scenario)
            ups_history.thin(self.db)
        self.assertEqual(len(ups_timeline.timeline(self.db)), len(states))


class CollectorTests(FolderTest):
    """The collector fills the log and asks for the next reading."""

    def setUp(self) -> None:
        """Enroll the device "lab" and note the calls of systemctl."""
        super().setUp()
        self.enroll()
        done = subprocess.CompletedProcess([], 0, "", "")
        self.systemctl = self.enterContext(patch.object(
            ups_collect.subprocess, "run", return_value=done))
        self.recorded = (0, {"result": "PASS", "recorded": True})

    def test_only_on_battery(self) -> None:
        """Only a power cut brings the next reading forward."""
        for scenario, calls in (("online", 0), ("calibration", 0),
                                ("battery", 1), ("low", 2), ("recovery", 2)):
            with self.subTest(scenario=scenario):
                self.query.return_value = answer(scenario=scenario)
                self.assertEqual(self.collect(), self.recorded)
                self.assertEqual(self.systemctl.call_count, calls)
        self.assertEqual(self.systemctl.call_args.args[0], [
            "/usr/bin/systemctl", "restart", "--no-block",
            "pve-toolkit-ups-battery@lab" + ".timer"])
        report = ups_outages.report(self.folder, "lab",
                                    datetime.now(timezone.utc))
        self.assertEqual(report["totals"][0]["count"], 1)

    def test_failures_keep_the_reading(self) -> None:
        """Neither systemd nor a broken log makes a reading fail."""
        self.query.return_value = answer(scenario="battery")
        self.systemctl.side_effect = subprocess.TimeoutExpired("systemctl", 3)
        self.assertEqual(self.collect(), self.recorded)
        self.systemctl.side_effect = None
        (self.folder / "outages/lab.db").write_bytes(b"not a log" * 9)
        self.assertEqual(self.collect(), self.recorded)
        self.assertEqual(self.systemctl.call_count, 2)

    def test_node_answer(self) -> None:
        """The node returns the log only for an enrolled UPS."""
        self.enterContext(patch.object(ups_api.socket, "gethostname",
                                       return_value="pve1"))
        self.query.return_value = answer(scenario="battery")
        self.collect()
        options = ("--node", "pve1", "--device")
        status, log = run(ups_api.main, *options, "lab", "--report",
                          "outages")
        self.assertEqual((status, log["schema"], log["node"], log["device"],
                          len(log["outages"])),
                         (0, "ups-outages-v1", "pve1", "lab", 1))
        with self.assertRaises(ups_api.UnknownDevice):
            ups_api.response("pve1", "other", "outages")


if __name__ == "__main__":
    unittest.main()
