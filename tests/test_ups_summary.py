"""Check the summary of one node for the Datacenter page, without NUT.

The settings of upsmon, the list of cluster nodes and the histories are
temporary files. The state of the service is replaced by a stand-in.
"""

import io
import json
import socket
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tools.ups_runtime import ups_api, ups_summary, ups_upsmon
from tools.ups_runtime import ups_database
from tools.ups_runtime import ups_history as history
from tools.ups_runtime import ups_observation as ups

MEMBERS = {"nodename": "pve1", "nodelist": {
    "pve1": {"id": 1, "online": 1, "ip": "198.51.100.1"},
    "pve2": {"id": 2, "online": 1, "ip": "198.51.100.2"},
    "PVE3": {"id": 3, "online": 0, "ip": "2001:db8::3"},
    "pve4": {"id": 4, "online": 0},
}}


class SummaryTests(unittest.TestCase):
    """Use temporary files and a node name that belongs to no real host."""

    def setUp(self) -> None:
        """Describe node pve1 of a cluster with one enrolled UPS."""
        work = tempfile.TemporaryDirectory(prefix="ups-summary-")
        self.addCleanup(work.cleanup)
        base = Path(work.name)
        self.folder = base / "histories"
        self.folder.mkdir(mode=0o700)
        self.config, self.members = base / "upsmon.conf", base / "members"
        self.members.write_text(json.dumps(MEMBERS))
        self.monitor("lab@localhost")
        for target, name, value in (
                (ups_api, "DIRECTORY", self.folder),
                (ups_upsmon, "CONFIG", self.config),
                (ups_upsmon, "MEMBERS", self.members)):
            self.enterContext(patch.object(target, name, value))
        self.enterContext(patch.object(socket, "gethostname",
                                       return_value="pve1"))
        self.state = self.enterContext(patch.object(
            ups_upsmon, "service", return_value=(True, True, True)))
        self.add("lab", "low", "battery")

    def add(self, name: str, *states: str) -> Path:
        """Create a private history with one simulated reading per state."""
        path = self.folder / f"{name}.db"
        start = datetime.now(timezone.utc) - timedelta(seconds=len(states))
        with closing(ups_database.connect(path, True)) as db:
            for number, state in enumerate(states):
                history.append(db, f"nut:{name}",
                               start + timedelta(seconds=number),
                               ups.snapshot(ups.simulate(state)))
        return path

    def monitor(self, *systems: str) -> None:
        """Let upsmon watch these systems on this node."""
        self.config.write_text("".join(
            f"MONITOR {system} 1 user secret secondary\n"
            for system in systems))

    def sources(self) -> list[tuple]:
        """Return name, node and host of each UPS that powers the node."""
        rows = ups_summary.report("pve1")["powered_by"]
        self.assertEqual({row["port"] for row in rows}, {None})
        return [(row["ups"], row["node"], row["host"]) for row in rows]

    def test_newest_reading(self) -> None:
        """Only the newest reading is sent, as a normal history report."""
        self.add("empty")
        before = (self.folder / "lab.db").read_bytes()
        with patch.object(ups, "query") as client:
            found = ups_summary.report("pve1")
            client.assert_not_called()
        self.assertEqual((found["schema"], found["node"], found["service"]),
                         ("ups-summary-v1", "pve1", "upsmon_running"))
        empty, lab = found["devices"]
        self.assertEqual(empty, {"device": "empty", "state": "unreadable",
                                 "report": None})
        self.assertEqual((lab["device"], lab["state"]), ("lab", "ok"))
        self.assertEqual(lab["report"]["schema"], "ups-history-v1")
        [sample] = lab["report"]["samples"]
        self.assertEqual(sample["snapshot"]["mode"], "battery")
        self.assertNotIn("LB", sample["snapshot"]["flags"])
        self.assertEqual(before, (self.folder / "lab.db").read_bytes())

    def test_no_secrets(self) -> None:
        """User, password and paths never leave the node."""
        text = json.dumps(ups_summary.report("pve1"))
        for private in ("user", "secret", str(self.folder)):
            self.assertNotIn(private, text)

    def test_places(self) -> None:
        """Names and addresses of cluster nodes lead to the same node."""
        self.monitor("lab", "rack@PVE2", "rack@198.51.100.2:3493", "a@pve3",
                     "b@[2001:DB8:0::3]", "c@pve4", "nas@198.51.100.9",
                     "nas@NAS.example.invalid")
        self.assertEqual(self.sources(), [
            ("lab", "pve1", None), ("rack", "pve2", None),
            ("a", "PVE3", None), ("b", "PVE3", None), ("c", "pve4", None),
            ("nas", None, "198.51.100.9"), ("nas", None, "nas.example.invalid"),
        ])

    def test_ports(self) -> None:
        """Two NUT servers of one host can use the same UPS name."""
        self.monitor("lab", "lab@localhost:3493", "lab@localhost:3494",
                     "rack@pve2:3494", "nas@[2001:db8::9]:3495")
        rows = ups_summary.report("pve1")["powered_by"]
        self.assertEqual([tuple(row.values()) for row in rows], [
            ("lab", "pve1", None, None, 2), ("lab", "pve1", None, 3494, 1),
            ("rack", "pve2", None, 3494, 1),
            ("nas", None, "2001:db8::9", 3495, 1)])

    def test_without_cluster(self) -> None:
        """A single node, or no usable list, leaves other hosts as is."""
        self.monitor("lab", "rack@pve2")
        for text in ('{"nodename": "pve1"}', "[]", '{"nodelist": ["pve2"]}',
                     '{"nodelist": {"pve2": 1}}',
                     '{"nodelist": {"pve2": {"ip": 1}}}', "", None):
            if text is None:
                self.members.unlink()
            else:
                self.members.write_text(text)
            self.assertEqual(self.sources(), [("lab", "pve1", None),
                                              ("rack", None, "pve2")])

    def test_service(self) -> None:
        """The answer about upsmon has the codes of the shutdown check."""
        for state, code in (((True, True, True), "upsmon_running"),
                            ((True, True, False), "settings_changed"),
                            ((True, False, True), "upsmon_not_at_boot"),
                            ((False, True, True), "upsmon_stopped")):
            self.state.return_value = state
            self.assertEqual(ups_summary.service("pve1")["service"], code)
        self.state.side_effect = subprocess.TimeoutExpired("systemctl", 1)
        self.assertEqual(ups_summary.service("pve1")["service"],
                         "upsmon_unknown")

    def test_unsafe_supply_settings(self) -> None:
        """A live service cannot establish shutdown readiness by itself."""
        for minimum, code in ((0, "never_shuts_down"),
                              (2, "supplies_too_few"),
                              (1, "upsmon_running")):
            with self.subTest(minimum=minimum):
                self.monitor("lab")
                with self.config.open("a") as stream:
                    stream.write(f"MINSUPPLIES {minimum}\n")
                found = ups_summary.service("pve1")
                self.assertEqual(found["service"], code)
                self.assertEqual(len(found["powered_by"]), 1)
        self.state.return_value = (False, True, False)
        self.assertEqual(ups_summary.service("pve1")["service"],
                         "upsmon_stopped")
        # Such settings are the reason why upsmon does not run.
        with self.config.open("a") as stream:
            stream.write("MINSUPPLIES 2\n")
        self.assertEqual(ups_summary.service("pve1")["service"],
                         "supplies_too_few")

    def test_nothing_watched(self) -> None:
        """Settings without a UPS, broken and missing ones differ."""
        self.monitor()
        self.assertEqual(ups_summary.service("pve1"),
                         {"service": "no_monitor", "minimum_supplies": 1,
                          "powered_by": []})
        self.config.write_bytes(b"#" * (ups.LIMIT + 1))
        self.assertEqual(ups_summary.service("pve1"),
                         {"service": "upsmon_unknown", "minimum_supplies": None,
                          "powered_by": []})
        self.config.unlink()
        self.assertEqual(ups_summary.service("pve1"),
                         {"service": "upsmon_missing", "minimum_supplies": None,
                          "powered_by": []})

    def run_main(self, *args: str) -> tuple[int, dict]:
        """Run the command and return its exit code and its answer."""
        output = io.StringIO()
        with patch.object(sys, "argv", ["summary", *args]), \
                redirect_stdout(output):
            code = ups_summary.main()
        return code, json.loads(output.getvalue())

    def test_command(self) -> None:
        """Another node is refused, and a dry run reads nothing."""
        code, found = self.run_main("--node", "pve1")
        self.assertEqual((code, found["node"]), (0, "pve1"))
        self.assertEqual(self.run_main("--node", "pve2"),
                         (1, {"result": "FAIL"}))
        self.folder.chmod(0o755)
        self.assertEqual(self.run_main(), (1, {"result": "FAIL"}))
        code, plan = self.run_main("--dry-run")
        self.assertEqual((code, plan["dry_run"]), (0, True))


if __name__ == "__main__":
    unittest.main()
