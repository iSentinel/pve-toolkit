"""Synthetic journal replay, without systemd, NUT or a physical device."""

import io
import json
import unittest

from tools.ups_runtime import ups_events as events

SYSTEM = "lab@localhost"
ON = f"UPS {SYSTEM} on line power"
OFF = f"UPS {SYSTEM} on battery"


def entry(second: int, message: str, **extra: str) -> dict:
    """Make a journal entry with independent real and steady clocks."""
    row = {"_BOOT_ID": "a" * 32, "_SYSTEMD_INVOCATION_ID": "b" * 32,
           "_COMM": "upsmon", "_SYSTEMD_UNIT": "nut-monitor.service",
           "__MONOTONIC_TIMESTAMP": str(second * 1000000),
           "__REALTIME_TIMESTAMP": str(1700000000000000 + second * 1000000),
           "MESSAGE": message}
    return {**row, **extra}


def report(*rows: dict) -> dict:
    """Serialize like journalctl -o json."""
    data = "\n".join(map(json.dumps, rows)).encode()
    return events.replay(io.BytesIO(data), SYSTEM)


class EventTests(unittest.TestCase):
    """Treat incomplete evidence conservatively."""

    def test_short(self) -> None:
        """An eight-second switch survives reorder, replay and clock jump."""
        start = entry(2, OFF)
        end = entry(10, ON, __REALTIME_TIMESTAMP="1")
        data = report(start, end)
        self.assertEqual(report(end, start, start), data)
        self.assertEqual(data["matched"], 2)
        self.assertEqual(data["events"][0]["elapsed_us"], 8000000)
        self.assertEqual(data["coverage"], "unknown")

    def test_boundary(self) -> None:
        """No time spans across boots or service restarts."""
        for field in ("_BOOT_ID", "_SYSTEMD_INVOCATION_ID"):
            end = entry(4, ON, **{field: "d" * 32})
            row = report(entry(1, OFF), end)["events"][0]
            self.assertIsNone(row["elapsed_us"])
            self.assertEqual(row["status"], "open")

    def test_gap(self) -> None:
        """Lost communications break the pair."""
        gap = entry(3, f"Communications with UPS {SYSTEM} lost")
        row = report(entry(1, OFF), gap, entry(4, ON))["events"][0]
        self.assertEqual(row["status"], "gap")
        self.assertIsNone(row["elapsed_us"])

    def test_repeat(self) -> None:
        """A distinct battery event can indicate a lost return."""
        rows = report(entry(1, OFF), entry(2, OFF), entry(4, ON))["events"]
        self.assertEqual(rows[0]["status"], "missing_return")
        self.assertIsNone(rows[0]["elapsed_us"])
        self.assertNotEqual(rows[0]["id"], rows[1]["id"])
        self.assertEqual(rows[1]["elapsed_us"], 2000000)

    def test_calibration(self) -> None:
        """Battery tests do not create outage candidates."""
        cal = entry(1, f"UPS {SYSTEM}: calibration in progress")
        done = entry(4, f"UPS {SYSTEM}: calibration finished")
        self.assertEqual(report(cal, entry(2, OFF), done)["events"], [])

    def test_scope(self) -> None:
        """Ignore unrelated names, units, programs and unpaired returns."""
        data = report(entry(1, OFF, _COMM="other"), entry(2, ON),
                      entry(3, OFF, _SYSTEMD_UNIT="other.service"),
                      entry(4, OFF.replace("localhost", "other")))
        self.assertEqual(data["matched"], 1)
        self.assertEqual(data["events"], [])

    def test_invalid(self) -> None:
        """Reject ambiguous or oversized exports."""
        with self.assertRaises(ValueError):
            report(entry(1, OFF), entry(1, ON))
        with self.assertRaises(ValueError):
            report(entry(1, OFF, _BOOT_ID=""))
        for raw in (b"{", b"{}\n" * 4097, b"x" * (events.MAX_BYTES + 1)):
            with self.assertRaises(ValueError):
                events.replay(io.BytesIO(raw), SYSTEM)
