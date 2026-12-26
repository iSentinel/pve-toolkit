"""Check scheduled UPS observations using private temporary databases."""

import fcntl
import io
import json
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tools.ups_runtime import ups_api, ups_collect
from tools.ups_runtime import ups_database, ups_timeline
from tools.ups_runtime import ups_history as history
from tools.ups_runtime import ups_observation as ups


class CollectTests(unittest.TestCase):
    """Use a synthetic local client. No host path or system timer is used."""

    def setUp(self) -> None:
        """Limit all operations to a new private directory."""
        work = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = Path(work)
        self.path = self.folder / "lab.db"
        self.enterContext(patch.object(ups_api, "DIRECTORY", self.folder))
        self.query = self.enterContext(patch.object(
            ups, "query", return_value=ups.simulate("battery"),
        ))
        self.enterContext(patch.object(ups_collect, "read_again_soon"))

    def seed(self, name: str = "lab") -> None:
        """Enroll a history the way the enroll command does.

        Simulated readings report no maker, model or serial number, so
        the owner is "unverified:none".
        """
        path = self.folder / f"{name}.db"
        with closing(ups_database.connect(path, True)) as db:
            history.enroll(db, name, "unverified:none",
                           datetime.now(timezone.utc),
                           ups.snapshot(ups.simulate("online")), None)

    def invoke(self, *args: str) -> tuple[int, dict]:
        """Read the journal summary independently of any diagnostic logs."""
        output = io.StringIO()
        argv = ["collect", "--ups", "lab", *args]
        with patch.object(sys, "argv", argv), redirect_stdout(output):
            status = ups_collect.main()
        return status, json.loads(output.getvalue())

    def test_dry_run(self) -> None:
        """Show the planned query without looking up any history."""
        with patch.object(ups_api, "inventory") as listing:
            status, plan = self.invoke("--dry-run")
            listing.assert_not_called()
        self.assertEqual(status, 0)
        self.assertTrue(plan["dry_run"])
        self.query.assert_not_called()

    def test_missing(self) -> None:
        """Never register a device, create a file or accept a remote host."""
        self.assertEqual(self.invoke(), (1, {"result": "FAIL",
                                             "recorded": False}))
        for name in ("lab@other", "../lab", "-l", "x" * 65):
            with self.assertRaises(ValueError):
                ups_collect.collect(name)
        self.query.assert_not_called()
        self.assertFalse(list(self.folder.iterdir()))

    def test_empty_file(self) -> None:
        """An empty file must not acquire a schema or a first sample."""
        self.path.touch(mode=0o600)
        with self.assertRaises(ValueError):
            ups_collect.collect("lab")
        self.assertEqual(self.path.stat().st_size, 0)
        self.query.assert_not_called()

    def test_no_samples(self) -> None:
        """Even a known database needs a pre-existing stream."""
        ups_database.connect(self.path, True).close()
        with self.assertRaises(ValueError):
            ups_collect.collect("lab")
        self.query.assert_not_called()

    def test_foreign(self) -> None:
        """Check the entire stream, including a foreign middle row."""
        self.seed()
        with closing(ups_database.connect(self.path, True)) as db, db:
            for stamp, source in (("2", "simulator"), ("3", "nut:lab")):
                db.execute("INSERT INTO samples VALUES (?, ?, NULL)",
                           (stamp, source))
        with self.assertRaises(ValueError):
            ups_collect.collect("lab")
        self.query.assert_not_called()

    def test_unsafe(self) -> None:
        """Refuse an exposed file or redirected path before a query."""
        self.seed()
        self.path.chmod(0o640)
        with self.assertRaises(PermissionError):
            ups_collect.collect("lab")
        self.path.chmod(0o600)
        (self.folder / "alias.db").symlink_to(self.path)
        with self.assertRaises(PermissionError):
            ups_collect.collect("alias")
        self.query.assert_not_called()

    def test_contention(self) -> None:
        """A busy UPS cannot block collection from a different device."""
        self.seed()
        self.seed("other")
        with self.path.open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                ups_collect.collect("lab")
            self.assertTrue(ups_collect.collect("other"))
            self.query.assert_called_once_with("other")
        self.assertTrue(ups_collect.collect("lab"))

    def test_disconnected(self) -> None:
        """Keep a broken driver connection distinct from stale data."""
        self.seed()
        self.query.side_effect = [ups.DriverUnavailable("driver_stale"),
                                  ups.DriverUnavailable("driver_disconnected")]
        self.assertFalse(ups_collect.collect("lab"))
        self.assertFalse(ups_collect.collect("lab"))
        with patch.object(ups_api.socket, "gethostname", return_value="pve1"):
            report = ups_api.response("pve1", "lab")
        last = report["samples"][-1]
        self.assertIsNone(last["snapshot"])
        self.assertEqual(last["events"], ["driver_disconnected"])
        self.assertIn("driver_disconnected", report["diagnostics"]["findings"])
        self.assertFalse(report["recent_sample"])

    def test_clock_behind(self) -> None:
        """A clock set back saves nothing and keeps the history."""
        self.seed()
        future = datetime.now(timezone.utc) + timedelta(hours=1)
        with closing(ups_database.connect(self.path, True)) as db:
            history.append(db, "nut:lab", future, None)
        self.assertEqual(self.invoke(), (1, {"result": "CLOCK_BEHIND",
                                             "clock": "unknown",
                                             "recorded": False}))
        with closing(ups_database.connect(self.path, False)) as db:
            self.assertEqual(len(ups_timeline.timeline(db)), 2)

    def test_too_many_flags(self) -> None:
        """A reading the reader would refuse is saved as unavailable."""
        self.seed()
        flags = " ".join(f"X{index}" for index in range(ups.MAX_FLAGS + 1))
        self.query.return_value = f"ups.status: OL {flags}\n".encode()
        self.assertEqual(self.invoke(), (1, {"result": "UNAVAILABLE",
                                             "recorded": True}))
        with patch.object(ups_api.socket, "gethostname", return_value="pve1"):
            rows = ups_api.response("pve1", "lab")["samples"]
        self.assertIsNone(rows[-1]["snapshot"])

    def test_recovery(self) -> None:
        """A failed query records a gap. GET must show the recovery."""
        self.seed()
        self.query.side_effect = [ups.DriverUnavailable("driver_stale"),
                                  ups.simulate("battery")]
        self.assertEqual(self.invoke(), (1, {"result": "UNAVAILABLE",
                                             "recorded": True}))
        self.assertEqual(self.invoke(), (0, {"result": "PASS",
                                             "recorded": True}))
        with patch.object(ups_api.socket, "gethostname", return_value="pve1"):
            rows = ups_api.response("pve1", "lab")["samples"]
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1]["error"], "driver_stale")
        self.assertIsNone(rows[1]["snapshot"])
        self.assertIn("communication_restored", rows[2]["events"])
        self.assertEqual(rows[2]["snapshot"]["mode"], "battery")
