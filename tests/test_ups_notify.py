"""Check which power changes of a UPS are reported, and how.

The sender program is replaced by a list, except in the tests of the
Perl program itself, which use stand-ins for the PVE modules. Nothing is
sent and no host service is contacted.
"""

import json
import os
import re
import subprocess
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tests.test_ups_enroll import SECOND, FolderTest, answer, run
from tools.ups_runtime import ups_collect, ups_database, ups_history
from tools.ups_runtime import ups_notify, ups_timeline
from tools.ups_runtime import ups_observation as ups

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "addons/ups/pve-toolkit-ups"
SENDER = PACKAGE / "usr/lib/pve-toolkit-ups/send-notification"
TEMPLATES = PACKAGE / "usr/share/pve-manager/templates/default"
# Stand-ins for PVE::INotify and PVE::Notify that print what they get.
PVE_MODULES = {
    "INotify": "sub nodename { return 'pve1' }",
    "Notify": """use JSON::PP;
sub notify {
    die "queue is full\\n" if $ENV{FAIL};
    print JSON::PP->new->canonical->encode([@_]);
}""",
}


class NotifyTest(FolderTest):
    """Enroll the device "lab" and collect the messages it causes."""

    def setUp(self) -> None:
        """Catch messages instead of handing them to Proxmox VE."""
        super().setUp()
        self.enroll()
        self.messages = []
        self.enterContext(patch.object(ups_notify, "send",
                                       self.messages.append))
        self.enterContext(patch.object(ups_collect, "read_again_soon"))

    def reading(self, scenario: str = "online", flags: str = "") -> None:
        """Collect one reading from a simulated scenario."""
        data = answer(scenario=scenario)
        if flags:
            data = re.sub(rb"(ups.status: .*)", rb"\1 " + flags.encode(),
                          data)
        self.query.side_effect = None
        self.query.return_value = data
        self.collect()

    def silence(self, seconds: int) -> None:
        """Make every saved sample older, as if nothing came since."""
        with closing(ups_database.connect(self.path, True)) as db, db:
            for stamp, in db.execute(
                    "SELECT stamp FROM samples ORDER BY stamp").fetchall():
                moved = ups_history.utc_text(
                    datetime.fromisoformat(stamp) - timedelta(seconds=seconds))
                db.execute("PRAGMA defer_foreign_keys = ON")
                for table in ("samples", "acquisitions", "driver_errors"):
                    db.execute(f"UPDATE {table} SET stamp = ? "
                               "WHERE stamp = ?", (moved, stamp))

    def notify(self, *options: str) -> list[str]:
        """Run the command and return the events it reports as sent."""
        status, result = run(ups_notify.main, "--ups", "lab", *options)
        self.assertEqual((status, result["result"]), (0, "PASS"))
        return result["would_send" if "--dry-run" in options else "sent"]


class ChangeTests(NotifyTest):
    """Only changes are reported, each of them once."""

    def test_power_cut(self) -> None:
        """Battery, low battery and the return are reported once each."""
        self.assertEqual(self.notify(), [])
        for scenario, events in (
                ("battery", ["on-battery"]), ("battery", []),
                ("low", ["low-battery"]),
                ("recovery", ["on-battery-ended", "low-battery-ended"]),
                ("online", [])):
            with self.subTest(scenario=scenario):
                self.reading(scenario)
                self.assertEqual(self.notify(), events)
        self.assertEqual([m["severity"] for m in self.messages],
                         ["warning", "error", "notice", "notice"])

    def test_calibration_is_no_power_cut(self) -> None:
        """A battery test discharges on purpose."""
        self.reading("calibration")
        self.assertEqual(self.notify(), [])

    def test_unknown_mode_ends_nothing(self) -> None:
        """Only reported mains power ends a power cut."""
        self.reading("battery")
        self.notify()
        self.reading("battery", "OFF")
        self.assertEqual(self.notify(), [])

    def test_replace_battery(self) -> None:
        """A worn battery is reported while mains power is on."""
        self.reading("online", "RB")
        self.assertEqual(self.notify(), ["replace-battery"])

    def test_missed_readings(self) -> None:
        """A short gap is ignored; a long one is reported with a reason."""
        self.reading("battery")
        self.notify()
        self.query.side_effect = ups.DriverUnavailable("driver_stale")
        self.collect()
        self.assertEqual(self.notify(), [])
        self.silence(ups_timeline.GAP_SECONDS + 1)
        self.assertEqual(self.notify(), ["no-data"])
        data = self.messages[-1]["data"]
        self.assertIn("no fresh data", data["reason"])
        self.assertEqual(data["time"], "")
        # The power cut is still open and is not reported again.
        self.reading("battery")
        self.assertEqual(self.notify(), ["no-data-ended"])

    def test_age_of_the_reading(self) -> None:
        """The notifier drops a reading at the same age as the page."""
        now = datetime(2026, 1, 1, 0, 3, tzinfo=timezone.utc)
        for age, usable in ((179, True), (180, False), (181, False),
                            (-1, False)):
            row = {"snapshot": {}, "time": (
                now - timedelta(seconds=age)).isoformat()}
            report = {"current_reading_withheld": False, "samples": [row],
                      "reported_at": now.isoformat()}
            with self.subTest(age=age):
                self.assertEqual(ups_notify.newest_reading(report),
                                 row if usable else None)

    def test_other_ups(self) -> None:
        """A swapped UPS stops the history, which is reported at once."""
        self.query.return_value = answer(SECOND)
        self.collect()
        self.assertEqual(self.notify(), ["no-data"])
        self.assertIn("different UPS", self.messages[0]["data"]["reason"])

    def test_interrupted_check(self) -> None:
        """An interrupted check counts as one missed reading."""
        with closing(ups_database.connect(self.path, True)) as db:
            ups_history.set_owner_state(db, "pending",
                                        datetime.now(timezone.utc))
        self.assertEqual(self.notify(), [])
        # The next readings stay away for too long.
        with patch.object(ups_timeline, "is_fresh", return_value=False):
            self.assertEqual(self.notify(), ["no-data"])
        self.assertIn("journalctl -u pve-toolkit-ups-collect@lab",
                      self.messages[0]["data"]["reason"])

    def test_reading_in_progress(self) -> None:
        """Nothing is decided while the collector works."""
        with closing(ups_database.connect(self.path, True)) as db:
            ups_history.set_owner_state(db, "pending",
                                        datetime.now(timezone.utc))
        with ups_database.locked(self.path):
            self.assertEqual(self.notify(), [])


class CommandTests(NotifyTest):
    """Options, failures and the saved state."""

    def setUp(self) -> None:
        """Start with a power cut that was not reported yet."""
        super().setUp()
        self.reading("battery")
        self.state = self.folder / "alerts/lab.json"

    def test_message(self) -> None:
        """Values are texts for people; missing ones stay empty."""
        self.notify()
        content = self.messages[0]
        self.assertEqual(content["fields"],
                         {"ups": "lab", "event": "on-battery"})
        self.assertLessEqual({"message": "running on battery",
                              "charge": "65 %", "runtime": "20 min",
                              "load": "35 %"}.items(),
                             content["data"].items())
        self.assertEqual(ups_notify.shown(None, "%"), "")

    def test_time_left(self) -> None:
        """Seconds stay visible, and 0 differs from a missing value."""
        for seconds, text in ((None, ""), (0, "0 s"), (1, "1 s"),
                              (59, "59 s"), (60, "1 min"),
                              (90, "1 min 30 s"), (1200, "20 min")):
            with self.subTest(seconds):
                self.assertEqual(ups_notify.shown_time(seconds), text)

    def test_dry_run(self) -> None:
        """Nothing is sent, and no file or folder is made or changed."""

        def files() -> dict:
            """Return every path with its time of change, also of the mode."""
            return {path: path.stat().st_ctime_ns
                    for path in [self.folder, *self.folder.rglob("*")]}

        for state in ("never notified", "notified before"):
            with self.subTest(state=state):
                before = files()
                self.assertEqual(self.notify("--dry-run"), ["on-battery"])
                self.assertEqual(files(), before)
                self.assertEqual(self.messages, [])
                # The second round starts with a saved, different state.
                self.reading("online")
                self.notify()
                self.messages.clear()
                self.reading("battery")

    def test_test_message(self) -> None:
        """A test message leaves the reported state alone."""
        self.assertEqual(self.notify("--test"), ["test"])
        self.assertEqual(self.messages[0]["severity"], "info")
        self.assertFalse(self.state.exists())

    def test_failed_message_is_repeated(self) -> None:
        """Accepted messages are remembered, a refused one is not."""
        self.reading("low")
        with patch.object(ups_notify, "send",
                          side_effect=[None, ValueError("refused")]):
            status, result = run(ups_notify.main, "--ups", "lab")
        self.assertEqual((status, result["error"]), (1, "refused"))
        self.assertEqual(self.notify(), ["low-battery"])

    def test_two_runs_at_once(self) -> None:
        """A second run during the first sends nothing and says why."""
        second = []

        def send(content: dict) -> None:
            """Start another run while this message is being sent."""
            self.messages.append(content)
            second.append(run(ups_notify.main, "--ups", "lab"))

        with patch.object(ups_notify, "send", send):
            self.assertEqual(self.notify(), ["on-battery"])
        self.assertEqual(second, [(1, {
            "result": "FAIL",
            "error": "another run for this UPS is active"})])
        self.assertEqual(self.notify(), [])
        self.assertEqual(len(self.messages), 1)

    def test_state_file(self) -> None:
        """The state is private; a damaged one repeats the message."""
        self.notify()
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.state.parent.stat().st_mode & 0o777, 0o700)
        self.state.write_text('{"on_battery": 1}')
        self.assertEqual(self.notify(), ["on-battery"])
        self.state.chmod(0o644)
        self.assertEqual(run(ups_notify.main, "--ups", "lab")[0], 1)

    def test_unknown_ups(self) -> None:
        """Names without a history are refused, also for a test."""
        for name in ("other", "../lab"):
            for options in ((), ("--test",)):
                self.assertEqual(run(ups_notify.main, f"--ups={name}",
                                     *options)[0], 1)


class SenderTests(unittest.TestCase):
    """The Perl program and the message templates."""

    def setUp(self) -> None:
        """Write the stand-ins for the PVE modules."""
        self.library = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.library / "PVE").mkdir()
        for name, code in PVE_MODULES.items():
            (self.library / f"PVE/{name}.pm").write_text(
                f"package PVE::{name}; use strict; use warnings;\n"
                f"{code}\n1;\n")

    def send(self, text: str, **env: str) -> subprocess.CompletedProcess:
        """Run the sender with one message."""
        return subprocess.run(
            ["/usr/bin/perl", f"-I{self.library}", str(SENDER)], input=text,
            capture_output=True, text=True, timeout=10,
            env={**os.environ, **env})

    def test_call(self) -> None:
        """PVE gets the severity, the template, the data and the fields."""
        done = self.send(json.dumps({
            "severity": "warning", "data": {"ups": "lab"},
            "fields": {"ups": "lab", "event": "on-battery"}}))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), [
            "warning", "pve-toolkit-ups",
            {"hostname": "pve1", "ups": "lab"},
            {"type": "pve-toolkit-ups", "hostname": "pve1", "ups": "lab",
             "event": "on-battery"}])

    def test_refusals(self) -> None:
        """Bad input and errors from PVE end with exit 1."""
        good = json.dumps({"severity": "info", "data": {}, "fields": {}})
        for text, env in (("", {}), ("[", {}), (good, {"FAIL": "1"})):
            with self.subTest(text=text):
                done = self.send(text, **env)
                self.assertEqual(done.returncode, 1)
                self.assertIn("cannot send", done.stderr)

    def test_templates(self) -> None:
        """Templates only use values that every message has."""
        rows = [{"time": "2026-01-01T00:00:00+00:00", "snapshot":
                 ups.snapshot(ups.simulate("battery"))}]
        report = {"current_reading_withheld": False, "samples": rows,
                  "reported_at": rows[0]["time"]}
        data = ups_notify.message("lab", "on_battery", True, report)["data"]
        known = {"hostname", *data}
        report["samples"] = []
        report["diagnostics"] = {"findings": ["unavailable"]}
        empty = ups_notify.message("lab", "no_data", True, report)["data"]
        self.assertEqual(empty.keys(), data.keys())
        files = sorted(TEMPLATES.iterdir())
        self.assertEqual([path.name for path in files], [
            f"pve-toolkit-ups-{part}.hbs"
            for part in ("body.html", "body.txt", "subject.txt")])
        for path in files:
            used = re.findall(r"{{(?:#if )?([a-z]+)}}", path.read_text())
            self.assertLessEqual(set(used), known)


if __name__ == "__main__":
    unittest.main()
