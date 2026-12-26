"""Check what readers see after a collector stops in the middle of a write.

SQLite keeps a journal file while a write is in progress. If the writer
is killed, the journal stays behind and the next writer must use it to
undo the unfinished change. A read-only reader cannot do that, so the
history is unavailable until the next collection repairs it.
"""

import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tools.ups_runtime import ups_database, ups_timeline
from tools.ups_runtime import ups_history as history
from tools.ups_runtime import ups_observation as ups

# Runs in a child process: start a large change, push it to the database
# file, then exit at once without finishing, like a killed collector.
_CRASH = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA cache_size = 1")
db.execute("BEGIN IMMEDIATE")
db.execute("UPDATE samples SET reading = NULL")
os._exit(9)
"""


class InterruptedWriteTests(unittest.TestCase):
    """Use a disposable history file with enough rows to need a journal."""

    def setUp(self) -> None:
        """Create a history with many readable samples."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "lab.db"
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        reading = ups.snapshot(ups.simulate("online"))
        with closing(ups_database.connect(self.path, True)) as db:
            for second in range(ups_database.KEEP):
                stamp = start + timedelta(seconds=second)
                history.append(db, "nut:lab", stamp, reading)

    def read(self) -> list[dict]:
        """Read the history the same way the web route does."""
        with closing(ups_database.connect(self.path, False)) as db:
            return ups_timeline.timeline(db, 1)

    def test_next_collection_repairs_history(self) -> None:
        """Readers fail cleanly, then the next writer restores old data."""
        subprocess.run([sys.executable, "-I", "-c", _CRASH, str(self.path)],
                       check=False, timeout=30)
        journal = self.path.with_name(self.path.name + "-journal")
        self.assertTrue(journal.exists())
        with self.assertRaises(sqlite3.OperationalError):
            self.read()
        # Opening for writing, as the collector does, undoes the change.
        with closing(ups_database.connect(self.path, True,
                                          create=False)) as db:
            ups_timeline.timeline(db, 1)
        self.assertIsNotNone(self.read()[0]["snapshot"])


class NearLimitRecoveryTests(unittest.TestCase):
    """An interrupted write of a history close to the size limit."""

    def test_full_journal_is_accepted(self) -> None:
        """The journal of a nearly full history stays within its limit.

        The limit is lowered so the test file stays small. The history
        is filled until the next write would not fit, then a writer is
        stopped in the middle of changing every row.
        """
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = folder / "lab.db"
        limit = 64 * 4096
        self.enterContext(patch.object(ups_database, "MAX_FILE_BYTES", limit))
        self.enterContext(patch.object(
            ups_database, "MAX_JOURNAL_BYTES", limit + limit // 64 + 65536))
        fill(path)
        self.assertGreater(path.stat().st_size, limit * 0.9)
        with closing(ups_database.connect(path, False)) as db:
            before = ups_timeline.timeline(db)
        self.assertTrue(before)
        crash = subprocess.run([sys.executable, "-I", "-c", _CRASH,
                                str(path)], check=False, timeout=30)
        self.assertEqual(crash.returncode, 9)
        journal = path.with_name(path.name + "-journal")
        # The interrupted change copied most of the file to the journal.
        self.assertGreater(journal.stat().st_size, limit * 0.9)
        self.assertLessEqual(journal.stat().st_size,
                             ups_database.MAX_JOURNAL_BYTES)
        with closing(ups_database.connect(path, True, create=False)) as db:
            self.assertEqual(ups_timeline.timeline(db), before)


def fill(path: Path) -> None:
    """Add readings until the history reaches its size limit."""
    reading = ups.snapshot(ups.simulate("online"))
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with closing(ups_database.connect(path, True)) as db:
        for second in range(ups_database.KEEP):
            try:
                history.append(db, "nut:lab",
                               start + timedelta(seconds=second), reading)
            except sqlite3.OperationalError:
                return


if __name__ == "__main__":
    unittest.main()
