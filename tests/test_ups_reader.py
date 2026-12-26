"""Exercise the local read boundary with a disposable history and fake ACL."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, call, patch

from tools.ups_runtime import ups_database
from tools.ups_runtime import ups_history as history
from tools.ups_runtime import ups_observation as ups
from tools.ups_runtime import ups_reader as reader


class LocalReaderTests(unittest.TestCase):
    """No PVE privilege, ticket, token or installed role is used."""

    def setUp(self) -> None:
        """Prepare a fixed mapping and an explicit permission decision."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "private.db"
        self.db = ups_database.connect(self.path, True)
        self.addCleanup(self.db.close)
        self.acl = Mock(return_value=True)
        self.reader = reader.LocalReader("pve1", {"lab": self.path}, self.acl)
        self.now = datetime.now(timezone.utc)
        self.row = ups.snapshot(ups.simulate("online"))

    def test_local_read(self) -> None:
        """Bound results, recheck permission and exclude local paths."""
        for seconds in (2, 1, 0):
            stamp = self.now - timedelta(seconds=seconds)
            history.append(self.db, "nut:lab", stamp, self.row)
        with patch.object(reader, "WINDOW", 2):
            report = self.reader.read("pve1", "lab")
        self.assertEqual(len(report["samples"]), 2)
        self.assertNotIn(str(self.path), str(report))
        self.assertEqual(report["node"], "pve1")
        self.assertEqual(self.acl.call_args_list,
                         [call("/nodes/pve1", "Sys.Audit")] * 2)

    def test_denied(self) -> None:
        """Never open history without an explicit boolean grant."""
        with patch.object(ups_database, "connect") as connect:
            for answer in (None, False, 1, "yes"):
                self.acl.return_value = answer
                with self.assertRaises(PermissionError):
                    self.reader.read("pve1", "lab")
            connect.assert_not_called()

    def test_revoked(self) -> None:
        """Refuse a response when access changed during the read."""
        history.append(self.db, "nut:lab", self.now, self.row)
        self.acl.side_effect = [True, False]
        with self.assertRaises(PermissionError):
            self.reader.read("pve1", "lab")

    def test_bad_target(self) -> None:
        """Never read another node or accept paths as device names."""
        with patch.object(ups_database, "connect") as connect:
            with self.assertRaises(PermissionError):
                self.reader.read("pve2", "lab")
            for name in ("../lab", "lab@remote", "unknown"):
                with self.assertRaises(ValueError):
                    self.reader.read("pve1", name)
            connect.assert_not_called()

    def test_unexpected_fields(self) -> None:
        """Never forward stored identifiers outside the report schema."""
        self.row["serial"] = "private"
        history.append(self.db, "nut:lab", self.now, self.row)
        with self.assertRaises(ValueError):
            self.reader.read("pve1", "lab")

    def test_simulator(self) -> None:
        """Keep simulated observations out of the local NUT view."""
        history.append(self.db, "simulator", self.now, self.row)
        with self.assertRaises(ValueError):
            self.reader.read("pve1", "lab")

    def test_legacy_wait(self) -> None:
        """Treat a legacy startup record as missing without rewriting it."""
        self.row.update(mode="unknown", flags=["WAIT"])
        history.append(self.db, "nut:lab", self.now, self.row)
        result = self.reader.read("pve1", "lab")
        self.assertFalse(result["recent_sample"])
        self.assertIsNone(result["samples"][0]["snapshot"])
        self.assertIn("driver_starting", result["diagnostics"]["findings"])
        raw = self.db.execute("SELECT reading FROM samples").fetchone()[0]
        self.assertIn("WAIT", raw)

    def test_size_limit(self) -> None:
        """Do not deliver a partial report."""
        history.append(self.db, "nut:lab", self.now, self.row)
        with patch.object(reader, "MAX_BYTES", 10):
            with self.assertRaises(ValueError):
                self.reader.read("pve1", "lab")
