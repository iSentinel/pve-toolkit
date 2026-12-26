"""Check the hourly values for the charts of a month and a year.

Times are fixed values, so nothing has to wait and no UPS is contacted.
"""

import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from tests.test_ups_enroll import FolderTest, answer
from tests.test_ups_outages import LogTest
from tools.ups_runtime import ups_api, ups_database, ups_history, ups_reader
from tools.ups_runtime import ups_trends
from tools.ups_runtime import ups_observation as ups

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


class TrendTest(LogTest):
    """Fill a history with readings and read the values back."""

    def load(self, second: float, percent: float | None,
             boot: str = "boot-a") -> None:
        """Save a reading with this load, or a missing one."""
        reading = None
        if percent is not None:
            reading = {**ups.snapshot(ups.simulate("online")),
                       "load_percent": percent}
        ups_history.append(self.db, "nut:lab",
                           START + timedelta(seconds=second), reading,
                           acquired=(boot, 1000.0 + second))

    def update(self) -> None:
        """Take over all new readings."""
        ups_trends.update(self.folder, "lab", self.db)

    def trend(self, period: str = "month", hours: float = 1) -> dict:
        """Read the values some hours after the first reading."""
        return ups_trends.report(self.folder, "lab", period,
                                 START + timedelta(hours=hours))

    def points(self, **options: float) -> list[tuple]:
        """Return (index from the end, low, mean, high, coverage)."""
        found = self.trend(**options)
        load = found["metrics"]["load_percent"]
        rows = zip(load["low"], load["mean"], load["high"],
                   found["coverage_percent"], strict=True)
        return [(index - len(load["low"]), *row)
                for index, row in enumerate(rows) if row[0] is not None]


class ValueTests(TrendTest):
    """What one point of a chart contains."""

    def test_mean_over_time(self) -> None:
        """Frequent readings do not count more than the others."""
        for second in range(0, 601, 60):
            self.load(second, 10)
        for second in range(610, 671, 10):
            self.load(second, 100)
        self.update()
        # 600 seconds with 10 %, 70 seconds with 100 % and the first
        # reading, which stands for one second.
        mean = round((601 * 10 + 70 * 100) / 671, 1)
        self.assertEqual(self.points(hours=0.5), [(-1, 10, mean, 100, 19)])

    def test_gap(self) -> None:
        """An hour without readings has no value, and nothing is added."""
        self.load(0, 20)
        self.load(60, None)
        self.load(120, 40)
        self.load(2 * 3600, 60)
        self.update()
        self.assertEqual(self.points(hours=2.5), [
            (-3, 20, round((20 + 60 * 40) / 61, 1), 40, 2),
            (-1, 60, 60, 60, 0)])

    def test_reboot(self) -> None:
        """Time over a reboot is not known and not counted."""
        self.load(0, 20)
        self.load(60, 40, boot="boot-b")
        self.update()
        self.assertEqual(self.points(hours=0.5), [(-1, 20, 30, 40, 0)])

    def test_repeated_updates(self) -> None:
        """Repeating an update changes nothing; a later one goes on."""
        for second in (0, 60, 120):
            self.load(second, 30)
            self.update()
            self.update()
        before = self.trend()
        self.assertEqual(before["since"], "2026-01-01T00:00:00.000000+00:00")
        self.assertEqual(self.points(), [(-2, 30, 30, 30, 3)])
        with patch.object(ups_trends, "add", side_effect=OSError), \
                self.assertRaises(OSError):
            self.load(180, 90)
            self.update()
        self.assertEqual(self.trend(), before)
        self.update()
        self.assertEqual(self.points()[0][3], 90)

    def test_missing_measurement(self) -> None:
        """A value that the UPS does not report stays empty."""
        reading = {**ups.snapshot(ups.simulate("online")),
                   "output_volts": None}
        ups_history.append(self.db, "nut:lab", START, reading)
        self.update()
        metrics = self.trend()["metrics"]
        self.assertEqual(set(metrics["output_volts"]["mean"]), {None})
        self.assertEqual(metrics["input_volts"]["mean"][-2], 230)

    def test_enrolled_again(self) -> None:
        """The values go on under the same name."""
        self.load(0, 20)
        self.update()
        self.db = self.history(self.folder / "new.db", "second")
        self.load(3600, 40)
        self.update()
        self.assertEqual([row[1] for row in self.points(hours=1.5)],
                         [20, 40])


class PeriodTests(TrendTest):
    """The time spans, the limits and unusable files."""

    def test_month_and_year(self) -> None:
        """A month has one point an hour, a year one for 24 hours."""
        for hour, percent in ((0, 10), (1, 20), (26, 60)):
            self.load(hour * 3600, percent)
        self.update()
        self.assertEqual([row[:4] for row in self.points(hours=26.5)], [
            (-27, 10, 10, 10), (-26, 20, 20, 20), (-1, 60, 60, 60)])
        self.assertEqual([row[:4] for row in self.points(
            period="year", hours=26.5)], [(-2, 10, 15, 20), (-1, 60, 60, 60)])
        month, year = self.trend(hours=26.5), self.trend("year", 26.5)
        self.assertEqual((month["start"], month["step_seconds"]),
                         ("2025-12-03T03:00:00+00:00", 3600))
        self.assertEqual((year["start"], year["step_seconds"]),
                         ("2025-01-02T03:00:00+00:00", 86400))

    def test_old_and_future_hours(self) -> None:
        """Values outside of the time span are left out."""
        self.load(0, 10)
        self.update()
        self.assertEqual(self.points(hours=720), [])
        self.assertEqual(self.points(hours=-1), [])
        self.assertEqual(len(self.points(period="year", hours=720)), 1)

    def test_limit(self) -> None:
        """Only the newest hours stay in the file."""
        with patch.object(ups_trends, "KEEP_HOURS", 2):
            for hour in range(4):
                self.load(hour * 3600, hour)
                self.update()
        self.assertEqual([row[1] for row in self.points(hours=3.5)], [2, 3])

    def test_full_year(self) -> None:
        """A full file stays small, and its report fits into the answer."""
        self.load(0, 10)
        self.update()
        path = self.folder / "trends/lab.db"
        first = int(START.timestamp()) // 3600
        with ups_trends.connect(path, ups_trends.KIND, True) as db:
            db.executemany(
                "INSERT OR REPLACE INTO hours VALUES (?, ?, ?, ?, ?, ?)",
                [(first + hour, name, 9999.9, 9999.9, 9999.9 * 3600, 3600)
                 for hour in range(ups_trends.KEEP_HOURS)
                 for name in ups_trends.METRICS])
        db.close()
        self.load(60, 10)
        self.update()
        self.assertLess(path.stat().st_size, ups_database.MAX_FILE_BYTES // 2)
        for period in ups_trends.PERIODS:
            report = self.trend(period, ups_trends.KEEP_HOURS - 1)
            self.assertLess(len(json.dumps(report)), ups_reader.MAX_BYTES)
            self.assertEqual(set(report["coverage_percent"]), {100})

    def test_files(self) -> None:
        """A missing file has no values; a file of another kind stays."""
        self.assertEqual((self.trend()["since"], self.points()), (None, []))
        path = self.folder / "trends/lab.db"
        path.parent.mkdir(mode=0o700)
        path.write_bytes(self.path.read_bytes())
        path.chmod(0o600)
        before = path.read_bytes()
        self.load(0, 10)
        for action in (self.update, self.trend):
            with self.assertRaises(ValueError):
                action()
        self.assertEqual(path.read_bytes(), before)


class CollectorTests(FolderTest):
    """The collector keeps the hourly values up to date."""

    def test_collected(self) -> None:
        """A broken file for one purpose does not stop the other one."""
        self.enroll()
        self.enterContext(patch.object(ups_api.socket, "gethostname",
                                       return_value="pve1"))
        self.query.return_value = answer(scenario="online")
        (self.folder / "outages").mkdir(mode=0o700)
        (self.folder / "outages/lab.db").write_bytes(b"not a log" * 9)
        self.assertEqual(self.collect()[0], 0)
        found = ups_api.response("pve1", "lab", "month")
        self.assertEqual((found["schema"], found["node"], found["device"]),
                         ("ups-trend-v1", "pve1", "lab"))
        self.assertIsNotNone(found["metrics"]["charge_percent"]["mean"][-1])


if __name__ == "__main__":
    unittest.main()
