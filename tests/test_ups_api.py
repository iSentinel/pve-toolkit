"""Exercise the UPS GET route with private local fixtures only."""

import json
import os
import socket
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from tools.ups_runtime import ups_api as api
from tools.ups_runtime import ups_history as history
from tools.ups_runtime import ups_observation as ups

ROOT = Path(__file__).resolve().parents[1]


class RouteTests(unittest.TestCase):
    """Use temporary history and a synthetic caller, never real credentials."""

    def setUp(self) -> None:
        """Bind the test-local host and storage, with no persistent writes."""
        work = tempfile.TemporaryDirectory(prefix="ups-route-", dir="/tmp")
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.path = self.folder / "lab.db"
        self.enterContext(patch.object(api, "DIRECTORY", self.folder))
        self.enterContext(patch.object(socket, "gethostname",
                                       return_value="pve1.example"))
        with closing(history.connect(self.path, True)) as db:
            history.append(db, "nut:lab", datetime.now(timezone.utc),
                           ups.snapshot(ups.simulate("online")))

    def test_list_and_read(self) -> None:
        """GET never invokes upsc, exposes paths or modifies a database."""
        original = self.path.read_bytes()
        with patch.object(ups, "query") as client:
            names = api.response("pve1", None)
            report = api.response("pve1", "lab")
            client.assert_not_called()
        self.assertEqual(names["devices"], ["lab"])
        self.assertEqual(report["samples"][0]["source"], "nut:lab")
        self.assertNotIn(str(self.folder), json.dumps([names, report]))
        self.assertEqual(original, self.path.read_bytes())

    def test_refuse_wrong_target(self) -> None:
        """Reject foreign nodes and path-like names before lookup."""
        with patch.object(api, "inventory") as listing:
            for node, name in (("host", None), ("localhost", None),
                               ("pve1", "../lab"), ("pve1", "lab@other")):
                with self.assertRaises(ValueError):
                    api.response(node, name)
            listing.assert_not_called()

    def test_unknown(self) -> None:
        """Never create a missing device database on read."""
        with self.assertRaises(ValueError):
            api.response("pve1", "absent")
        self.assertFalse((self.folder / "absent.db").exists())

    def test_missing_directory(self) -> None:
        """A fresh node has an empty list and no filesystem changes."""
        empty = self.folder / "absent"
        with patch.object(api, "DIRECTORY", empty):
            self.assertEqual(api.response("pve1", None)["devices"], [])
        self.assertFalse(empty.exists())

    def test_private_files(self) -> None:
        """Reject public, linked or aliased database paths."""
        for mode in (0o640, 0o666):
            self.path.chmod(mode)
            with self.assertRaises(PermissionError):
                api.response("pve1", "lab")
        self.path.chmod(0o600)
        (self.folder / "alias.db").symlink_to(self.path)
        with self.assertRaises(PermissionError):
            api.response("pve1", None)

    def test_link_count(self) -> None:
        """Even a private hard link cannot become a second history."""
        (self.folder / "alias").hardlink_to(self.path)
        with self.assertRaises(PermissionError):
            api.response("pve1", None)

    def test_directory_access(self) -> None:
        """Never trust a group-writable history directory."""
        self.folder.chmod(0o770)
        with self.assertRaises(PermissionError):
            api.response("pve1", None)

    def test_wrong_source(self) -> None:
        """A renamed history cannot masquerade as a different device."""
        self.path.rename(self.folder / "other.db")
        self.assertEqual(api.response("pve1", None)["devices"], [])
        with self.assertRaises(ValueError):
            api.response("pve1", "other")

    def test_damaged_device_keeps_others(self) -> None:
        """One empty or damaged history must not hide the other devices."""
        empty = self.folder / "empty.db"
        with closing(history.connect(empty, True)):
            pass
        broken = self.folder / "broken.db"
        broken.write_bytes(b"not a database")
        broken.chmod(0o600)
        self.assertEqual(api.response("pve1", None)["devices"], ["lab"])
        for name in ("empty", "broken"):
            with self.assertRaises((ValueError, sqlite3.Error)):
                api.response("pve1", name)

    def test_handler(self) -> None:
        """Optionally use extracted PVE modules and the real Python helper."""
        command = ["/usr/bin/perl", "-T"]
        modules = os.environ.get("PVE_UPS_TEST_PERL")
        if modules:
            command.append("-I" + modules)
        command.append("tests/ups_route.pl")
        if modules:
            command.extend(["--native", str(self.folder)])
        result = subprocess.run(command, cwd=ROOT, timeout=20,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("1..24" if modules else "1..20", result.stdout)

    @unittest.skipUnless(os.environ.get("PVE_UPS_TEST_PERL"),
                         "requires extracted PVE Perl modules")
    def test_native_acl(self) -> None:
        """Check actual node and token ACL evaluation on synthetic accounts."""
        modules = os.environ["PVE_UPS_TEST_PERL"]
        result = subprocess.run(
            ["/usr/bin/perl", "-T", "-I" + modules, "tests/ups_acl.pl"],
            cwd=ROOT, timeout=15, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("1..46", result.stdout.splitlines())
        self.assertEqual(result.stderr, "")
