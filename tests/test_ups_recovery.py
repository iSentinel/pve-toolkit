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
        with closing(history.connect(self.path, True)) as db:
            for second in range(history.KEEP):
                stamp = start + timedelta(seconds=second)
                history.append(db, "nut:lab", stamp, reading)

    def read(self) -> list[dict]:
        """Read the history the same way the web route does."""
        with closing(history.connect(self.path, False)) as db:
            return history.timeline(db, 1)

    def test_next_collection_repairs_history(self) -> None:
        """Readers fail cleanly, then the next writer restores old data."""
        subprocess.run([sys.executable, "-I", "-c", _CRASH, str(self.path)],
                       check=False, timeout=30)
        journal = self.path.with_name(self.path.name + "-journal")
        self.assertTrue(journal.exists())
        with self.assertRaises(sqlite3.OperationalError):
            self.read()
        # Opening for writing, as the collector does, undoes the change.
        with closing(history.connect(self.path, True, create=False)) as db:
            history.timeline(db, 1)
        self.assertIsNotNone(self.read()[0]["snapshot"])


if __name__ == "__main__":
    unittest.main()
