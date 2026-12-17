"""Exercise UPS observations offline without contacting a NUT server."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools.ups_runtime import ups_observation as ups


class SnapshotTests(unittest.TestCase):
    """Verify that uncertain readings are never presented as normal power."""

    def test_scenarios(self) -> None:
        """Cover loss, restoration, low charge and overload."""
        rows = {key: ups.snapshot(ups.simulate(key)) for key in ups.SCENARIOS}
        self.assertEqual(rows["online"]["mode"], "online")
        self.assertEqual(rows["battery"]["input_volts"], 0)
        self.assertTrue(rows["low"]["low_battery"])
        self.assertTrue(rows["calibration"]["calibrating"])
        self.assertIn("CHRG", rows["recovery"]["flags"])
        self.assertGreater(rows["overload"]["load_percent"], 100)

    def test_calibration_preserves_alerts(self) -> None:
        """Do not suppress a low battery warning during calibration."""
        row = ups.snapshot(b"ups.status: OB CAL LB FSD\n")
        self.assertTrue(row["low_battery"])
        self.assertTrue(row["calibrating"])
        self.assertIn("FSD", row["flags"])

    def test_optional_values(self) -> None:
        """Ignore identifiers and distinguish absent fields from zero."""
        row = ups.snapshot(b"ups.status: OL\ndevice.serial: private\n"
                           b"ups.load: 0\ninput.voltage: 229.7\n")
        self.assertNotIn("private", str(row))
        self.assertIsNone(row["runtime_seconds"])
        self.assertEqual(row["load_percent"], 0)
        self.assertEqual(row["input_volts"], 229.7)

    def test_modes(self) -> None:
        """Keep unknown, off and bypass modes distinct."""
        for status, mode in (("ALARM", "unknown"), ("OL OFF", "off"),
                             ("OL BYPASS", "bypass")):
            row = ups.snapshot(f"ups.status: {status}".encode())
            self.assertEqual(row["mode"], mode)

    def test_invalid_status(self) -> None:
        """Reject absent, contradictory or malformed status fields."""
        for raw in (b"", b"ups.status:", b"ups.status: OL OB",
                    b"ups.status: OL\nups.status: OB", b"ups.status: OL OL",
                    b"ups.status: \xff", b"ups.status: OL\ntruncated"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                ups.snapshot(raw)

    def test_flag_limit(self) -> None:
        """Accept as many flags as the history reader, and no more."""
        names = [f"X{index}" for index in range(ups.MAX_FLAGS + 1)]
        allowed = " ".join(names[:-1]).encode()
        row = ups.snapshot(b"ups.status: " + allowed)
        self.assertEqual(len(row["flags"]), ups.MAX_FLAGS)
        with self.assertRaises(ValueError):
            ups.snapshot(b"ups.status: " + " ".join(names).encode())

    def test_invalid_measurements(self) -> None:
        """Reject impossible readings and duplicate measurements."""
        for value in ("-1", "101", "NaN", "inf", "2\nbattery.charge: 3"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                raw = f"ups.status: OL\nbattery.charge: {value}"
                ups.snapshot(raw.encode())


class ClientTests(unittest.TestCase):
    """Use disposable children to test time and size limits."""

    def child(self, code: str) -> bytes:
        """Substitute a Python child for the external client."""
        with patch.object(ups, "command", return_value=[
            sys.executable, "-c", code
        ]):
            return ups.query("lab")

    def test_fixed_commands(self) -> None:
        """Allow only local discovery and single-device reads."""
        self.assertEqual(ups.command(None), ["/usr/bin/upsc", "-l",
                                             "127.0.0.1"])
        self.assertEqual(ups.command("lab-1"), ["/usr/bin/upsc",
                                                "lab-1@127.0.0.1"])

    def test_bad_names(self) -> None:
        """Never dispatch options, remote hosts or invalid device names."""
        with patch.object(subprocess, "Popen") as popen:
            for name in ("", "-l", "a@remote", "a:b", "a b", "x" * 65):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    ups.query(name)
            popen.assert_not_called()

    def test_discovery(self) -> None:
        """Handle empty lists and reject ambiguous entries."""
        self.assertEqual(ups.devices(b""), [])
        self.assertEqual(ups.devices(b"b\na\n"), ["a", "b"])
        for data in (b"a\na", b"remote@host"):
            with self.assertRaises(ValueError):
                ups.devices(data)

    def test_client_capture(self) -> None:
        """Read a complete record from a successful process."""
        self.assertEqual(self.child("print('ups.status: OL')"),
                         b"ups.status: OL\n")

    def test_nonzero(self) -> None:
        """Discard even valid-looking output on client failure."""
        with self.assertRaises(ValueError):
            self.child("print('ups.status: OL'); raise SystemExit(1)")

    def test_oversize(self) -> None:
        """Stop an excessively verbose client."""
        with self.assertRaises(ValueError):
            self.child("print('x' * 1000000)")

    def test_timeout(self) -> None:
        """Stop a stalled client."""
        with patch.object(ups, "TIMEOUT", 0.1):
            with self.assertRaises((TimeoutError, subprocess.TimeoutExpired)):
                self.child("import time; time.sleep(10)")

    def test_offline_cli(self) -> None:
        """Dry runs and simulations must never start a client."""
        with patch.object(ups, "query") as query:
            for args in (["--simulate", "low"], ["--ups", "lab", "--dry-run"]):
                with patch.object(sys, "argv", ["ups", *args]):
                    with redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(ups.main(), 0)
                report = json.loads(output.getvalue())
                self.assertEqual(report["result"], "PASS")
            query.assert_not_called()

    def test_unavailable(self) -> None:
        """Refuse to emit a snapshot or expose private errors on failure."""
        with patch.object(sys, "argv", ["ups", "--ups", "lab"]):
            with patch.object(ups, "query", side_effect=OSError("private")):
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(ups.main(), 1)
        report = json.loads(output.getvalue())
        self.assertEqual(report["result"], "FAIL")
        self.assertNotIn("snapshot", report)
        self.assertNotIn("private", output.getvalue())

    def test_startup_states(self) -> None:
        """WAIT and STALE must not create a fresh observation."""
        for code in ("WAIT", "OL WAIT", "STALE"):
            with self.assertRaises(ups.DriverUnavailable):
                ups.snapshot(f"ups.status: {code}".encode())

    def test_stale(self) -> None:
        """Match the exact diagnostic even after benign SSL notices."""
        with self.assertRaisesRegex(ups.DriverUnavailable, "driver_stale"):
            self.child("import sys; print('ups.status: OL'); "
                       "print('SSL notice', file=sys.stderr); "
                       "print('Error: Data stale', file=sys.stderr); "
                       "raise SystemExit(1)")

    def test_driver_disconnected(self) -> None:
        """Do not use partial stdout or loosely match client diagnostics."""
        with self.assertRaisesRegex(ups.DriverUnavailable,
                                    "^driver_disconnected$"):
            self.child("import sys; print('ups.status: OL'); "
                       "print('Error: Driver not connected', file=sys.stderr);"
                       "raise SystemExit(1)")
        with self.assertRaisesRegex(ValueError, "^local NUT query failed$"):
            self.child("import sys; "
                       "print('Driver not connected', file=sys.stderr); "
                       "raise SystemExit(1)")

    def test_stderr_limit(self) -> None:
        """Never block when a client fills its diagnostic pipe."""
        with self.assertRaisesRegex(ValueError, "limit"):
            self.child("import sys; sys.stderr.write('x' * 1000000)")

    def test_stderr_is_private(self) -> None:
        """Ignore private diagnostic text without reflecting it."""
        with self.assertRaisesRegex(ValueError, "^local NUT query failed$"):
            self.child("import sys; print('private', file=sys.stderr); "
                       "raise SystemExit(1)")

    def test_capture(self) -> None:
        """Read saved measurements without reflecting identifiers."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lab.dev"
            path.write_bytes(b"# note\nups.status: OL\nups.load: 004.5\n"
                             b"device.serial: private\n")
            with patch.object(ups, "query") as query:
                row = ups.replay(path)
                query.assert_not_called()
            self.assertNotIn("private", str(row))
            self.assertEqual(row["load_percent"], 4.5)
            path.write_bytes(b"X" * (ups.LIMIT + 1))
            with self.assertRaises(ValueError):
                ups.replay(path)
