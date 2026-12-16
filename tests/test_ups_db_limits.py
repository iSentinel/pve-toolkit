"""Check size, schema and time limits of UPS history databases.

Each test builds a small disposable file. Nothing on the host is read.
"""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tools.ups_runtime import ups_history as history
from tools.ups_runtime import ups_observation as ups

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


class DatabaseLimitTests(unittest.TestCase):
    """Damaged, foreign or oversized histories are refused clearly."""

    def setUp(self) -> None:
        """Create one valid history with a single sample."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = folder / "lab.db"
        with closing(history.connect(self.path, True)) as db:
            history.append(db, "nut:lab", START, None, "driver_stale")

    def change(self, statement: str) -> None:
        """Alter the file directly, the way a foreign program could."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(statement)

    def assert_refused(self) -> None:
        """Both readers and writers must refuse the file."""
        for writable in (False, True):
            with self.subTest(writable=writable), \
                    self.assertRaises(ValueError):
                history.connect(self.path, writable, create=False).close()

    def test_valid_history_opens(self) -> None:
        """The normal schema, with the optional error table, is accepted."""
        with closing(history.connect(self.path, False)) as db:
            self.assertEqual(len(history.timeline(db)), 1)

    def test_extra_objects(self) -> None:
        """Extra tables, indexes, views and triggers are refused."""
        for statement in (
            "CREATE TABLE extra (x)",
            "CREATE INDEX extra ON samples(source)",
            "CREATE VIEW extra AS SELECT 1",
            "CREATE TRIGGER extra AFTER INSERT ON samples BEGIN SELECT 1; END",
        ):
            with self.subTest(statement=statement):
                self.change(statement)
                self.assert_refused()
                kind = statement.split()[1].lower()
                self.change(f"DROP {kind} extra")

    def test_changed_table(self) -> None:
        """A table with a different definition is refused."""
        self.change("ALTER TABLE samples ADD COLUMN note TEXT")
        self.assert_refused()

    def test_version(self) -> None:
        """A history from a newer format is refused."""
        self.change("PRAGMA user_version = 2")
        self.assert_refused()

    def test_oversized_files(self) -> None:
        """A large history or journal file is refused before it is read."""
        journal = self.path.with_name(self.path.name + "-journal")
        for item in (self.path, journal):
            with self.subTest(file=item.name):
                original = item.read_bytes() if item.exists() else None
                with item.open("ab") as stream:
                    stream.truncate(history.MAX_FILE_BYTES + 1)
                self.assert_refused()
                if original is None:
                    item.unlink()
                else:
                    item.write_bytes(original)

    def test_growth_is_capped(self) -> None:
        """Writes that would grow the file past the limit fail."""
        reading = ups.snapshot(ups.simulate("online"))
        with patch.object(history, "MAX_FILE_BYTES", 8 * 4096), \
                closing(history.connect(self.path, True)) as db, \
                self.assertRaises(sqlite3.OperationalError):
            for second in range(1, history.KEEP):
                history.append(db, "nut:lab",
                               START + timedelta(seconds=second), reading)
        self.assertLessEqual(self.path.stat().st_size, 8 * 4096)

    def test_slow_query_is_stopped(self) -> None:
        """A database operation that runs too long is aborted."""
        endless = ("WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL "
                   "SELECT x + 1 FROM n) SELECT count(*) FROM n")
        with closing(history.connect(self.path, False)) as db:
            history.limit_time(db, 0.05)
            with self.assertRaises(sqlite3.OperationalError):
                db.execute(endless).fetchone()

    def test_each_task_gets_its_own_time(self) -> None:
        """Reading and writing restart the time limit."""
        with closing(history.connect(self.path, True)) as db, \
                patch.object(history, "limit_time") as limit:
            history.timeline(db)
            history.append(db, "nut:lab", START + timedelta(seconds=1), None)
        self.assertEqual(limit.call_count, 2)


if __name__ == "__main__":
    unittest.main()
