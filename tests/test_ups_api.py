"""Exercise the UPS GET route with private local fixtures only."""

import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tools.ups_runtime import ups_api as api
from tools.ups_runtime import ups_database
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
        with closing(ups_database.connect(self.path, True)) as db:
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

    def test_battery_summary_window(self) -> None:
        """Exclude old low readings trimmed from the node API window."""
        start = datetime.now(timezone.utc) + timedelta(seconds=1)
        with closing(ups_database.connect(self.path, True)) as db:
            for index in range(121):
                stamp = start + timedelta(seconds=index)
                state = "battery" if index else "low"
                history.append(db, "nut:lab", stamp,
                               ups.snapshot(ups.simulate(state)), None,
                               ("boot-a", 1000.0 + index))
        report = api.response("pve1", "lab")
        self.assertEqual(report["battery_summary"], {
            "periods": 1, "samples": 120, "observed_seconds": 119,
            "observed_time_basis": "steady_clock",
            "minimum_charge_percent": 65,
        })

    def test_malformed_history(self) -> None:
        """A changed history is only counted in the list and never read."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TRIGGER extra AFTER INSERT ON samples "
                       "BEGIN SELECT 1; END")
        original = self.path.read_bytes()
        listing = api.response("pve1", None)
        self.assertEqual((listing["devices"], listing["unavailable"]),
                         ([], 1))
        with self.assertRaises(ValueError):
            api.response("pve1", "lab")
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
        with self.assertRaises(api.UnknownDevice):
            api.response("pve1", "absent")
        self.assertFalse((self.folder / "absent.db").exists())

    def test_unknown_exit_code(self) -> None:
        """An unknown name has its own exit code and prints nothing."""
        output = io.StringIO()
        for device, expected in (("absent", api.UNKNOWN_DEVICE), ("lab", 0)):
            argv = ["ups_api", "--node", "pve1", "--device", device]
            with patch.object(sys, "argv", argv), redirect_stdout(output):
                self.assertEqual(api.main(), expected)
            if expected:
                self.assertEqual(output.getvalue(), "")
        self.assertEqual(api.UNKNOWN_DEVICE, 4)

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

    def add_device(self, name: str, count: int = 3) -> Path:
        """Create another private history with a few good samples."""
        path = self.folder / f"{name}.db"
        start = datetime.now(timezone.utc) - timedelta(minutes=count)
        reading = ups.snapshot(ups.simulate("online"))
        with closing(ups_database.connect(path, True)) as db:
            for minute in range(count):
                history.append(db, f"nut:{name}",
                               start + timedelta(minutes=minute), reading)
        return path

    def damage(self, path: Path, value: str, newest: int = 0) -> None:
        """Replace the stored reading of one sample, counted from newest."""
        with closing(sqlite3.connect(path)) as db, db:
            stamp = db.execute("SELECT stamp FROM samples ORDER BY stamp "
                               "DESC LIMIT 1 OFFSET ?", (newest,)).fetchone()
            db.execute("UPDATE samples SET reading = ? WHERE stamp = ?",
                       (value, stamp[0]))

    def assert_only_lab(self, unavailable: int, *broken: str,
                        state: str = "unreadable") -> None:
        """The list keeps the good device and reads of the rest fail."""
        listing = api.response("pve1", None)
        self.assertEqual(listing["devices"], ["lab"])
        self.assertEqual(listing["unavailable"], unavailable)
        states = {row["device"]: row["state"] for row in listing["states"]}
        self.assertEqual(states.pop("lab"), "ok")
        self.assertEqual(len(states), unavailable)
        self.assertEqual(set(states.values()), {state} if states else set())
        for name in broken:
            with self.assertRaises(api.UNREADABLE):
                api.response("pve1", name)

    def test_damaged_device_keeps_others(self) -> None:
        """One empty or damaged history must not hide the other devices."""
        empty = self.folder / "empty.db"
        with closing(ups_database.connect(empty, True)):
            pass
        broken = self.folder / "broken.db"
        broken.write_bytes(b"not a database")
        broken.chmod(0o600)
        self.assertEqual(api.response("pve1", None)["unavailable"], 2)
        self.assert_only_lab(2, "empty", "broken")

    def test_oversized_number_keeps_others(self) -> None:
        """A number too large to check hides only its own device."""
        path = self.add_device("huge")
        reading = ups.snapshot(ups.simulate("online"))
        reading["charge_percent"] = 10 ** 351
        self.damage(path, json.dumps(reading))
        self.assert_only_lab(1, "huge")
        with self.assertRaises(OverflowError):
            api.response("pve1", "huge")

    def test_damage_inside_window(self) -> None:
        """Listing checks the whole window, not only the newest sample."""
        path = self.add_device("older")
        self.damage(path, "{not json", newest=1)
        self.assert_only_lab(1, "older")

    def test_busy_devices_keep_others(self) -> None:
        """Locked histories are skipped quickly, within the time budget."""
        locks = []
        for name in ("busy-a", "busy-b", "busy-c"):
            db = sqlite3.connect(self.add_device(name),
                                 isolation_level=None)
            db.execute("BEGIN EXCLUSIVE")
            locks.append(db)
            self.addCleanup(db.close)
        started = time.monotonic()
        self.assert_only_lab(3, state="busy")
        self.assertLess(time.monotonic() - started, api.LIST_BUDGET + 1)

    def test_busy_devices_before_last(self) -> None:
        """With 16 devices, a good one sorted last is still listed."""
        self.path.rename(self.folder / "zz.db")
        with closing(sqlite3.connect(self.folder / "zz.db")) as db, db:
            db.execute("UPDATE samples SET source = 'nut:zz'")
        for number in range(api.MAX_DEVICES - 1):
            db = sqlite3.connect(self.add_device(f"busy-{number:02}"),
                                 isolation_level=None)
            db.execute("BEGIN EXCLUSIVE")
            self.addCleanup(db.close)
        started = time.monotonic()
        listing = api.response("pve1", None)
        self.assertLess(time.monotonic() - started, api.LIST_BUDGET + 1)
        self.assertEqual(listing["devices"], ["zz"])
        self.assertEqual(listing["unavailable"], api.MAX_DEVICES - 1)

    def test_time_budget(self) -> None:
        """Devices not checked before the budget ends count as unavailable."""
        self.add_device("later")
        with patch.object(api, "LIST_BUDGET", 0):
            listing = api.response("pve1", None)
        self.assertEqual(listing["devices"], [])
        self.assertEqual(listing["unavailable"], 2)
        self.assertEqual({row["state"] for row in listing["states"]},
                         {"not_checked"})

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
        # With real PVE modules the checks of the stand-in helper are left out.
        plan = "1..65" if modules else "1..88"
        self.assertIn(plan, result.stdout.splitlines())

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
