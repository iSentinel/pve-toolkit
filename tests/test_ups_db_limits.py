"""Check size, schema and time limits of UPS history databases.

Each test builds a small disposable file. Nothing on the host is read.
"""

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tools.ups_runtime import ups_database, ups_timeline
from tools.ups_runtime import ups_history as history
from tools.ups_runtime import ups_observation as ups

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


class DatabaseLimitTests(unittest.TestCase):
    """Damaged, foreign or oversized histories are refused clearly."""

    def setUp(self) -> None:
        """Create one valid history with a single sample."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = folder / "lab.db"
        with closing(ups_database.connect(self.path, True)) as db:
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
                ups_database.connect(self.path, writable, create=False).close()

    def test_valid_history_opens(self) -> None:
        """The normal schema, with the optional error table, is accepted."""
        with closing(ups_database.connect(self.path, False)) as db:
            self.assertEqual(len(ups_timeline.timeline(db)), 1)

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

    def test_incomplete_schema(self) -> None:
        """Each table must come with its own primary key index."""
        self.change("DROP TABLE driver_errors")
        self.change("CREATE TABLE driver_errors (stamp TEXT, reason TEXT)")
        self.assert_refused()

    def test_wal_history(self) -> None:
        """A history switched to WAL is refused without being changed.

        Automatic checkpoints are off, so the new sample stays in the
        WAL file, as another program could leave it.
        """
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA wal_autocheckpoint = 0")
        with db:
            db.execute("INSERT INTO samples VALUES ('x', 'nut:lab', NULL)")
        wal = self.path.with_name(self.path.name + "-wal")
        before = (self.path.read_bytes(), wal.read_bytes())
        self.assert_refused()
        self.assertEqual((self.path.read_bytes(), wal.read_bytes()), before)

    def test_wal_header_without_sidecars(self) -> None:
        """The WAL format mark in the file header alone is enough."""
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode = WAL")
        for suffix in ("-wal", "-shm"):
            self.path.with_name(self.path.name + suffix).unlink(
                missing_ok=True)
        self.assert_refused()

    def test_linked_journal(self) -> None:
        """A journal that is a link or not a regular file is refused."""
        journal = self.path.with_name(self.path.name + "-journal")
        with self.subTest(kind="link"):
            journal.symlink_to(self.path)
            self.assert_refused()
            journal.unlink()
        with self.subTest(kind="folder"):
            journal.mkdir()
            self.assert_refused()
            journal.rmdir()

    def test_version(self) -> None:
        """A history from a newer format is refused."""
        self.change("PRAGMA user_version = 2")
        self.assert_refused()

    def make_journal(self, size: int, mode: int = 0o600) -> Path:
        """Leave a journal file of the given size and mode."""
        journal = self.path.with_name(self.path.name + "-journal")
        journal.touch(mode=mode)
        journal.chmod(mode)
        os.truncate(journal, size)
        return journal

    def test_oversized_history(self) -> None:
        """A large history file is refused before it is read."""
        os.truncate(self.path, ups_database.MAX_FILE_BYTES + 1)
        self.assert_refused()

    def test_oversized_journal(self) -> None:
        """A journal above the allowed size is refused and kept."""
        journal = self.make_journal(ups_database.MAX_JOURNAL_BYTES + 1)
        self.assert_refused()
        self.assertEqual(journal.stat().st_size,
                         ups_database.MAX_JOURNAL_BYTES + 1)

    def test_shared_journal(self) -> None:
        """A journal that others may read or write is refused."""
        for mode in (0o640, 0o606):
            with self.subTest(mode=oct(mode)):
                self.make_journal(0, mode)
                self.assert_refused()

    def test_growth_is_capped(self) -> None:
        """Writes that would grow the file past the limit fail."""
        reading = ups.snapshot(ups.simulate("online"))
        with patch.object(ups_database, "MAX_FILE_BYTES", 8 * 4096), \
                closing(ups_database.connect(self.path, True)) as db, \
                self.assertRaises(sqlite3.OperationalError):
            for second in range(1, ups_database.KEEP):
                history.append(db, "nut:lab",
                               START + timedelta(seconds=second), reading)
        self.assertLessEqual(self.path.stat().st_size, 8 * 4096)

    def test_slow_query_is_stopped(self) -> None:
        """A database operation that runs too long is aborted."""
        endless = ("WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL "
                   "SELECT x + 1 FROM n) SELECT count(*) FROM n")
        with closing(ups_database.connect(self.path, False)) as db:
            ups_database.limit_time(db, 0.05)
            with self.assertRaises(sqlite3.OperationalError):
                db.execute(endless).fetchone()

    def test_each_task_gets_its_own_time(self) -> None:
        """Reading and writing restart the time limit."""
        with closing(ups_database.connect(self.path, True)) as db, \
                patch.object(ups_database, "limit_time") as limit:
            ups_timeline.timeline(db)
            history.append(db, "nut:lab", START + timedelta(seconds=1), None)
        self.assertEqual(limit.call_count, 2)


if __name__ == "__main__":
    unittest.main()
