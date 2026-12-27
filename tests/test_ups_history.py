"""Verify local UPS history and static reports without opening a socket."""

import io
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tools.ups_runtime import ups_database, ups_timeline
from tools.ups_runtime import ups_history as history
from tools.ups_runtime import ups_observation as ups
from tools.ups_runtime.ups_report import render


class HistoryTests(unittest.TestCase):
    """Use a separate, disposable SQLite file for each test."""

    def setUp(self) -> None:
        """Start at a known UTC time."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.db"
        self.db = ups_database.connect(self.path, True)
        self.addCleanup(self.db.close)
        self.start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def add(self, second: int, scenario: str | None) -> None:
        """Append a sample, or a lost reading, with steady boot data.

        The steady clock runs with the wall clock, as on a normal host.
        """
        value = ups.snapshot(ups.simulate(scenario)) if scenario else None
        stamp = self.start + timedelta(seconds=second)
        history.append(self.db, "simulator", stamp, value,
                       acquired=("boot-a", 1000.0 + second))

    def test_public_samples(self) -> None:
        """Replay numeric fields from the public NUT DDL examples."""
        for load, voltage in (("32.5", "121.6"), ("22.7", "231.8"),
                              ("004.5", "236.1")):
            raw = f"ups.status: OL\nups.load: {load}\ninput.voltage: {voltage}"
            result = ups.snapshot(raw.encode())
            self.assertEqual(result["load_percent"], float(load))
            self.assertEqual(result["input_volts"], float(voltage))

    def test_battery_summary(self) -> None:
        """Count only observed intervals, including the exact gap limit."""
        for second, state in ((0, "online"), (10, "battery"), (190, "low"),
                              (200, "recovery"), (210, "battery"),
                              (215, "battery")):
            self.add(second, state)
        rows = ups_timeline.timeline(self.db)
        report = ups_timeline.report(rows, self.start + timedelta(hours=1))
        self.assertEqual(report["battery_summary"], {
            "periods": 2, "samples": 4, "observed_seconds": 185,
            "observed_time_basis": "steady_clock",
            "minimum_charge_percent": 8,
        })
        page = render(report)
        self.assertIn("Observed time: 185 s", page)
        self.assertIn("Minimum charge: 8 %", page)

    def test_isolated_battery_readings(self) -> None:
        """Do not bridge calibration, missed polls or gaps over 180 s."""
        for second, state in ((0, "battery"), (30, "calibration"),
                              (50, "low"), (60, None), (90, "battery"),
                              (271, "battery")):
            self.add(second, state)
        result = ups_timeline.battery_summary(ups_timeline.timeline(self.db))
        self.assertEqual(result["periods"], 4)
        self.assertEqual(result["samples"], 4)
        self.assertIsNone(result["observed_seconds"])

    def test_battery_charge_zero(self) -> None:
        """A missing charge is unknown, while zero is a real minimum."""
        self.add(0, "low")
        self.add(1, "low")
        rows = ups_timeline.timeline(self.db)
        rows[0]["snapshot"]["charge_percent"] = None
        rows[1]["snapshot"]["charge_percent"] = 0
        key = "minimum_charge_percent"
        self.assertIsNone(ups_timeline.battery_summary(rows[:1])[key])
        self.assertEqual(ups_timeline.battery_summary(rows)[key], 0)

    def test_no_battery_readings(self) -> None:
        """No battery measurements means no measured duration or charge."""
        self.add(0, "online")
        self.add(5, "calibration")
        for rows in ([], ups_timeline.timeline(self.db)):
            self.assertEqual(ups_timeline.battery_summary(rows), {
                "periods": 0, "samples": 0, "observed_seconds": None,
                "observed_time_basis": None,
                "minimum_charge_percent": None,
            })

    def test_sequence(self) -> None:
        """Track recovery and warnings without classifying an outage."""
        states = ("online", "battery", "low", "recovery")
        for index, state in enumerate(states):
            self.add(index, state)
        rows = ups_timeline.timeline(self.db)
        self.assertEqual(rows[1]["events"], ["mode_battery"])
        self.assertEqual(rows[2]["events"], ["low_battery_active"])
        self.assertEqual(rows[3]["events"],
                         ["mode_online", "low_battery_cleared"])

    def test_calibration(self) -> None:
        """Show calibration separately from power mode."""
        self.add(0, "calibration")
        self.add(60, "online")
        first, second = ups_timeline.timeline(self.db)
        self.assertEqual(first["events"], ["calibration_active"])
        self.assertIn("calibration_cleared", second["events"])

    def test_failures(self) -> None:
        """Repeated failures produce one event and no invented recovery."""
        for index, state in enumerate(("low", None, None, "online")):
            self.add(index, state)
        rows = ups_timeline.timeline(self.db)
        self.assertEqual(rows[1]["events"], ["unavailable"])
        self.assertFalse(rows[2]["events"])
        self.assertEqual(rows[3]["events"], ["communication_restored"])

    def test_gap(self) -> None:
        """Do not connect chart lines or compare modes across long gaps."""
        self.add(0, "low")
        self.add(181, "online")
        rows = ups_timeline.timeline(self.db)
        self.assertEqual(rows[-1]["events"], ["sampling_gap"])
        page = render(ups_timeline.report(rows, self.start))
        self.assertIn("M4.000,", page)
        self.assertIn("M996.000,", page)
        self.assertNotIn("L996.000,", page)

    def test_recent(self) -> None:
        """Reject future, failed and stale samples."""
        self.add(0, "online")
        for seconds in (-1, 0, 179, 180, 181):
            now = self.start + timedelta(seconds=seconds)
            result = ups_timeline.report(ups_timeline.timeline(self.db), now)
            self.assertEqual(result["recent_sample"], 0 <= seconds < 180)
        self.add(1, None)
        result = ups_timeline.report(ups_timeline.timeline(self.db), now)
        self.assertFalse(result["recent_sample"])
        self.assertIn("unavailable", render(result))

    def test_keep(self) -> None:
        """Keep only the most recent observations."""
        with patch.object(ups_database, "KEEP", 2):
            for index in range(4):
                self.add(index, "online")
        self.assertEqual(len(ups_timeline.timeline(self.db)), 2)

    def test_conflicts(self) -> None:
        """Refuse replay and device mixing without changing history."""
        self.add(1, "online")
        for second in (0, 1):
            with self.assertRaises(ValueError):
                self.add(second, "low")
        with self.assertRaises(ValueError):
            history.append(self.db, "nut:other",
                           self.start + timedelta(seconds=2), None)
        self.assertEqual(len(ups_timeline.timeline(self.db)), 1)

    def test_clock_behind(self) -> None:
        """A clock set back is reported apart from other conflicts."""
        self.add(10, "online")
        for second in (10, 5):
            with self.subTest(second=second), \
                    self.assertRaises(history.ClockBehind):
                self.add(second, "battery")
        self.add(11, "battery")
        rows = ups_timeline.timeline(self.db)
        self.assertEqual([row["snapshot"]["mode"] for row in rows],
                         ["online", "battery"])

    def test_open(self) -> None:
        """Read existing samples through a read-only SQLite connection."""
        self.add(1, "battery")
        other = ups_database.connect(self.path, False)
        self.addCleanup(other.close)
        self.assertEqual(len(ups_timeline.timeline(other)), 1)
        with self.assertRaises(sqlite3.OperationalError):
            other.execute("DELETE FROM samples")

    def test_foreign_file(self) -> None:
        """Do not initialize or modify an unrelated database."""
        other = self.path.with_name("other.db")
        db = sqlite3.connect(other)
        db.execute("CREATE TABLE unrelated (name TEXT)")
        db.close()
        original = other.read_bytes()
        with self.assertRaises(ValueError):
            ups_database.connect(other, True)
        self.assertEqual(other.read_bytes(), original)

    def test_safe_html(self) -> None:
        """Keep device text inert in the offline report."""
        self.add(0, "online")
        rows = ups_timeline.timeline(self.db)
        rows[0]["source"] = "<script>alert(1)</script>"
        page = render(ups_timeline.report(rows, self.start))
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertEqual(page.count("<svg "), 5)

    def test_cli_failure(self) -> None:
        """Failed polling writes a missing sample and returns failure."""
        args = ["ups", str(self.path), "--ups", "lab"]
        with patch("sys.argv", args), patch.object(ups, "query",
                                                   side_effect=TimeoutError):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(history.main(), 1)
        self.assertIsNone(ups_timeline.timeline(self.db)[0]["snapshot"])

    def test_dry_run(self) -> None:
        """Preview the plan without touching the filesystem or client."""
        args = ["ups", "missing.db", "--ups", "lab", "--dry-run"]
        with patch("sys.argv", args), patch.object(ups, "query") as client:
            with patch.object(ups_database, "connect") as connect:
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(history.main(), 0)
                connect.assert_not_called()
            client.assert_not_called()

    def test_diagnostics(self) -> None:
        """Keep alarms during calibration and reject action permissions."""
        current = ups.snapshot(b"ups.status: OB LB CAL RB FSD")
        info = ups_timeline.diagnostics([{"snapshot": current}], False)
        self.assertFalse(info["maintenance_allowed"])
        self.assertFalse(info["shutdown_allowed"])
        for warning in ("low_battery", "calibration", "replace_battery",
                        "forced_shutdown", "missing_runtime_seconds",
                        "stale_or_future_sample"):
            self.assertIn(warning, info["findings"])

    def test_source_preflight(self) -> None:
        """Do not query another device against a simulator history."""
        self.add(0, "online")
        args = ["ups", str(self.path), "--ups", "lab"]
        with patch("sys.argv", args), patch.object(ups, "query") as query:
            self.assertEqual(history.main(), 1)
            query.assert_not_called()

    def test_stale_recovery(self) -> None:
        """Preserve old records and avoid interpreting recovery as mains."""
        self.add(0, "battery")
        self.assertIsNone(ups_timeline.timeline(self.db)[0]["error"])
        for index in (1, 2):
            history.append(self.db, "simulator",
                           self.start + timedelta(seconds=index),
                           None, "driver_stale", ("boot-a", 1000.0 + index))
        rows = ups_timeline.timeline(self.db)
        info = ups_timeline.report(rows, self.start + timedelta(seconds=3))
        self.assertIn("driver_stale", info["diagnostics"]["findings"])
        self.assertFalse(info["recent_sample"])
        self.assertFalse(info["driver_freshness_verified"])
        self.assertFalse(rows[-1]["events"])
        self.assertIn("driver stale", render(info))
        self.add(4, "online")
        self.assertEqual(ups_timeline.timeline(self.db)[-1]["events"],
                         ["communication_restored"])

    def test_failure_retention(self) -> None:
        """Remove error metadata together with expired samples."""
        history.append(self.db, "simulator", self.start, None,
                       "driver_starting")
        with patch.object(ups_database, "KEEP", 1):
            self.add(1, "online")
        query = "SELECT COUNT(*) FROM driver_errors"
        self.assertEqual(self.db.execute(query).fetchone()[0], 0)

    def test_failure_reason(self) -> None:
        """Reject unrecognized failure text without storing a row."""
        with self.assertRaises(ValueError):
            history.append(self.db, "simulator", self.start, None, "private")
        self.assertFalse(ups_timeline.timeline(self.db))
