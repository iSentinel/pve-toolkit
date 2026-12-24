"""Check the log of power cuts and the frequent readings on battery.

The NUT client and systemctl are replaced by stand-ins. Times are fixed
values, so nothing has to wait and no host service is contacted.
"""

import subprocess
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from sqlite3 import Connection
from unittest.mock import patch

from tests.test_ups_enroll import FolderTest, answer, run
from tools.ups_runtime import ups_api, ups_collect, ups_history, ups_outages
from tools.ups_runtime import ups_observation as ups

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


class LogTest(FolderTest):
    """Fill a history with readings at chosen times and update the log."""

    def setUp(self) -> None:
        """Start with an empty history in the private folder."""
        super().setUp()
        self.folder.mkdir(mode=0o700)
        self.db = self.history(self.path)
        self.log = self.folder / "outages/lab.db"

    def history(self, path: Path, enrolled: str = "first") -> Connection:
        """Open a new history that belongs to one enrollment."""
        db = self.enterContext(closing(ups_history.connect(path, True)))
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
        rows = ups_history.timeline(self.db)
        seconds = [(datetime.fromisoformat(row["time"]) - START).seconds
                   for row in rows]
        self.assertEqual(seconds, list(range(0, 601, 60)))
        self.assertEqual(
            ups_history.battery_summary(rows)["observed_seconds"], 600)
        # The log has counted every reading, also the dropped ones.
        self.assertEqual(self.lines(), [(600, None, False, 65)])

    def test_changes_stay(self) -> None:
        """A change, a missing reading and its neighbours are kept."""
        states = ("battery", "low", "battery", None, "battery", "battery")
        for number, scenario in enumerate(states):
            self.reading(number * 10, scenario)
            ups_history.thin(self.db)
        self.assertEqual(len(ups_history.timeline(self.db)), len(states))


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
        status, log = run(ups_api.main, *options, "lab", "--outages")
        self.assertEqual((status, log["schema"], log["node"], log["device"],
                          len(log["outages"])),
                         (0, "ups-outages-v1", "pve1", "lab", 1))
        with self.assertRaises(ups_api.UnknownDevice):
            ups_api.response("pve1", "other", True)


if __name__ == "__main__":
    unittest.main()
