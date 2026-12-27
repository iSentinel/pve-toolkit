"""Check the answers about a shutdown by NUT, without NUT and PVE.

The settings file is a temporary one. The programs upsc, systemctl and
the PVE reader are replaced by stand-ins, except in the tests of the Perl
program itself, which use stand-ins for the PVE modules.
"""

import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools.ups_runtime import ups_api, ups_shutdown, ups_upsmon
from tools.ups_runtime import ups_observation as ups

ROOT = Path(__file__).resolve().parents[1]
FACTS = (ROOT / "addons/ups/pve-toolkit-ups/usr/lib/pve-toolkit-ups"
         / "shutdown-facts")
SETTINGS = """# a comment
MONITOR lab@localhost 1 "monitor user" "secret word" primary
MINSUPPLIES 1
SHUTDOWNCMD "/sbin/shutdown -h +0"
POLLFREQALERT 5
HOSTSYNC 15
FINALDELAY 5
"""
SYSTEMD = "ActiveState={}\nUnitFileState=enabled\n" \
          "ActiveEnterTimestamp={}\n\n" \
          "ActiveState=active\nUnitFileState={}\n"


def guest(vmid: int, **changes: object) -> dict:
    """Describe a running guest without own settings."""
    return {"vmid": vmid, "ha": False, "order": None, "down": 180,
            "locked": False, **changes}


def facts(*guests: dict, **changes: object) -> dict:
    """Describe a single node with default settings."""
    return {"nodes": 1, "policy": "conditional", "disarm": None,
            "workers": 3, "ha_workers": 4, "guests": list(guests), **changes}


class SettingsTests(unittest.TestCase):
    """The settings file is read like upsmon reads it."""

    def test_values(self) -> None:
        """Names, roles and times are kept; user and password are not."""
        found = ups_upsmon.parse(SETTINGS)
        self.assertEqual(found.monitors, [
            ups_upsmon.Monitor("lab@localhost", "lab", True, True, 1)])
        self.assertEqual(found.command, "/sbin/shutdown -h +0")
        self.assertEqual(found.notice_seconds, 25)
        self.assertNotIn("secret", repr(found))
        self.assertNotIn("monitor user", repr(found))

    def test_defaults(self) -> None:
        """An empty file means the values that are built into upsmon."""
        self.assertEqual(ups_upsmon.parse(""),
                         ups_upsmon.Settings([], 1, "", 25))

    def test_lines(self) -> None:
        """Old role names, ports, comments and duplicates are understood."""
        found = ups_upsmon.parse(
            "MONITOR a 1 u p master # local\n"
            "MONITOR b@192.0.2.7:3493 2 u p slave\n"
            "MONITOR b@192.0.2.7:3493 1 u p primary\n"
            "MONITOR c@[2001:db8::1] 1 u p SECONDARY\n"
            "MONITOR watched@localhost 0 u p secondary\n")
        self.assertEqual([(m.name, m.local, m.primary)
                          for m in found.monitors],
                         [("a", True, True), ("b", False, False),
                          ("c", False, False)])

    def test_unusable_lines(self) -> None:
        """A bad line is left out, and the log never shows its text."""
        with patch.object(ups_upsmon.logger, "warning") as log:
            found = ups_upsmon.parse(
                'MONITOR lab@localhost 1 u "secret\n'
                "MONITOR -c 1 u secret primary\n"
                "MONITOR lab@host;id 1 u secret primary\n"
                "MONITOR lab@localhost 1 secret primary\n")
        self.assertEqual(found.monitors, [])
        self.assertEqual(log.call_count, 4)
        self.assertNotIn("secret", str(log.call_args_list))

    def test_own_addresses(self) -> None:
        """Names and addresses of this node count as local."""
        with patch.object(socket, "gethostname", return_value="pve1.lab"):
            for host in (None, "localhost", "PVE1", "pve1.lab", "127.0.0.1"):
                self.assertTrue(ups_upsmon.is_local(host), host)
            for host in ("nas", "192.0.2.7", "[2001:db8::1]"):
                self.assertFalse(ups_upsmon.is_local(host), host)

    def test_loopback_without_sockets(self) -> None:
        """A denied probe must not hide a local upsmon or trust a peer."""
        with patch.object(socket, "socket", side_effect=PermissionError) as probe:
            for host in ("127.0.0.1", "[::1]", "0:0:0:0:0:0:0:1"):
                self.assertTrue(ups_upsmon.is_local(host), host)
            probe.assert_not_called()
            for host in ("192.0.2.1", "[2001:db8::1]", "127.0.0.1.example"):
                self.assertFalse(ups_upsmon.is_local(host), host)
            self.assertEqual(probe.call_count, 2)

    def test_size_limit(self) -> None:
        """A huge file is refused."""
        with tempfile.NamedTemporaryFile() as stream:
            stream.write(b"#" * (ups.LIMIT + 1))
            stream.flush()
            with patch.object(ups_upsmon, "CONFIG", Path(stream.name)), \
                    self.assertRaises(ValueError):
                ups_upsmon.settings()


class DurationTests(unittest.TestCase):
    """The worst case follows the order in which PVE stops guests."""

    def seconds(self, *guests: dict, **changes: object) -> int:
        """Return the time for the guests without the waiting for a kill."""
        with patch.object(ups_shutdown, "KILL_SECONDS", 0):
            return ups_shutdown.guest_seconds(facts(*guests, **changes))

    def test_no_guests(self) -> None:
        """An empty node needs no time for guests."""
        self.assertEqual(self.seconds(), 0)

    def test_workers(self) -> None:
        """Only some guests of one order stop at the same time."""
        guests = [guest(vmid) for vmid in range(100, 104)]
        self.assertEqual(self.seconds(*guests[:3]), 180)
        self.assertEqual(self.seconds(*guests), 360)

    def test_free_place(self) -> None:
        """The next guest takes the place that is free first."""
        guests = [guest(103, down=100), guest(102, down=10),
                  guest(101, down=50)]
        self.assertEqual(self.seconds(*guests, workers=2), 100)

    def test_orders(self) -> None:
        """One order after the other; the slowest guest of each counts."""
        self.assertEqual(self.seconds(
            guest(100, order=1, down=30), guest(101, order=1, down=60),
            guest(102, order=2, down=20), guest(103, down=5)), 85)

    def test_ha_guests(self) -> None:
        """HA stops its guests afterwards and ignores their own time."""
        managed = [guest(vmid, ha=True, down=999) for vmid in range(200, 205)]
        self.assertEqual(self.seconds(guest(100), *managed), 180 + 120)

    def test_kill(self) -> None:
        """A guest that does not stop needs some seconds more."""
        self.assertEqual(ups_shutdown.guest_seconds(facts(guest(100))), 190)


class BatteryTests(unittest.TestCase):
    """The time left at a low battery counts, not the time left now."""

    def answer(self, needed: int = 300, **values: float) -> tuple:
        """Return the code and the time that is available."""
        names = {"runtime": "battery.runtime", "low": "battery.runtime.low",
                 "charge": "battery.charge",
                 "charge_low": "battery.charge.low"}
        row = ups_shutdown.battery_check(
            "lab", {names[key]: value for key, value in values.items()},
            needed)
        return row["code"], row.get("available_seconds")

    def test_reported(self) -> None:
        """The UPS says how much time is left at a low battery."""
        self.assertEqual(self.answer(runtime=2700, low=300),
                         ("battery_enough", 300))
        self.assertEqual(self.answer(runtime=2700, low=120),
                         ("battery_short", 120))

    def test_empty_battery(self) -> None:
        """Less time now than at a low battery is never enough."""
        self.assertEqual(self.answer(runtime=100, low=600),
                         ("battery_short", 100))

    def test_estimated(self) -> None:
        """Without this time it is estimated from the charge."""
        self.assertEqual(self.answer(runtime=3000, charge=100, charge_low=20),
                         ("battery_estimate", 600))
        self.assertEqual(self.answer(runtime=1000, charge=100, charge_low=20),
                         ("battery_short", 200))

    def test_unknown(self) -> None:
        """Nothing is guessed, but a short time now is already too little."""
        self.assertEqual(self.answer(), ("battery_unknown", None))
        self.assertEqual(self.answer(runtime=2700, charge=100),
                         ("battery_unknown", None))
        self.assertEqual(self.answer(runtime=2700, low=0),
                         ("battery_unknown", None))
        self.assertEqual(self.answer(runtime=60), ("battery_short", 60))


class HaTests(unittest.TestCase):
    """What HA does with its guests decides."""

    def codes(self, *guests: dict, **changes: object) -> list[str]:
        """Return the codes of the checks about guests."""
        rows = ups_shutdown.guest_checks(facts(*guests, **changes))
        return [row["code"] for row in rows]

    def test_policies(self) -> None:
        """Only some policies suit a power cut of the whole cluster."""
        for changes, expected in (
                ({}, "ha_stops"),
                ({"nodes": 3}, "ha_restarts"),
                ({"nodes": 3, "policy": "failover"}, "ha_restarts"),
                ({"nodes": 3, "policy": "freeze"}, "ha_stops"),
                ({"policy": "migrate"}, "ha_migrates"),
                ({"nodes": 3, "disarm": "freeze"}, "ha_frozen")):
            with self.subTest(changes=changes):
                self.assertEqual(self.codes(guest(100, ha=True), **changes),
                                 ["duration_ok", expected])

    def test_other_guests(self) -> None:
        """Without HA guests the policy does not matter."""
        self.assertEqual(self.codes(guest(100), nodes=3, policy="migrate"),
                         ["duration_ok", "ha_none"])

    def test_limit_and_locks(self) -> None:
        """Too long shutdowns and locked guests are named."""
        slow = [guest(vmid, order=vmid, down=600, locked=vmid == 1)
                for vmid in range(1, 4)]
        self.assertEqual(self.codes(*slow),
                         ["duration_long", "guests_locked", "ha_none"])


class ReportTests(unittest.TestCase):
    """The whole report, with stand-ins for all programs."""

    def setUp(self) -> None:
        """Set up a node that is ready."""
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.config = Path(work.name) / "upsmon.conf"
        self.config.write_text(SETTINGS)
        self.enterContext(patch.object(ups_upsmon, "CONFIG", self.config))
        self.enterContext(patch.object(socket, "gethostname",
                                       return_value="pve1.lab"))
        self.active, self.boot = "active", "enabled"
        self.started = f"@{int(time.time()) + 60}"
        self.signed_in = b"127.0.0.1\n192.0.2.8\n"
        self.values = (b"battery.runtime: 2700\nbattery.runtime.low: 900\n"
                       b"device.serial: SECRET\n")
        self.facts = facts(guest(100))
        self.enterContext(patch.object(ups, "run_client", self.client))
        self.enterContext(patch.object(subprocess, "run", self.program))

    def client(self, args: list[str], _end: float) -> bytes:
        """Answer like upsc."""
        self.assertRegex(args[-1], r"^lab@(localhost|127\.0\.0\.1|"
                         r"(192\.0\.2|203\.0\.113)\.\d)$")
        return self.signed_in if "-c" in args else self.values

    def program(self, args: list[str], **_: object) \
            -> subprocess.CompletedProcess:
        """Answer like systemctl and the PVE reader."""
        text = SYSTEMD.format(self.active, self.started, self.boot)
        if args == [ups_shutdown.FACTS]:
            text = json.dumps(self.facts)
        return subprocess.CompletedProcess(args, 0 if text else 1, text, "")

    def report(self, *enrolled: str) -> tuple[str, list[str]]:
        """Return the result and the codes of all checks."""
        data = ups_shutdown.report("pve1", enrolled,
                                   ups_shutdown.guest_facts())
        self.assertNotIn("SECRET", json.dumps(data))
        return data["result"], [row["code"] for row in data["checks"]]

    def test_ready(self) -> None:
        """Everything is fine, and the numbers are in the report."""
        self.assertEqual(self.report("lab"), ("ready", [
            "upsmon_running", "command_usual", "role_primary",
            "battery_enough", "duration_ok", "ha_none"]))
        rows = ups_shutdown.report("pve1", [], self.facts)["checks"][1:]
        self.assertEqual(rows[1]["others"], 1)
        # 25 s for upsmon, 190 s for the guest and 60 s for the system.
        self.assertEqual(rows[2]["needed_seconds"], 275)
        self.assertEqual(rows[3]["seconds"], 250)

    def test_service(self) -> None:
        """A stopped service is worse than one that does not start later."""
        self.boot = "disabled"
        self.assertEqual(self.report()[0], "attention")
        self.assertIn("upsmon_not_at_boot", self.report()[1])
        self.active = "inactive"
        result, codes = self.report()
        self.assertEqual((result, codes[0]), ("not_ready", "upsmon_stopped"))

    def test_other_port(self) -> None:
        """A UPS of the same name on another port is a different one."""
        line = "MONITOR {} 1 user secret primary\n"
        others = SETTINGS.split("\n", 2)[2]
        for systems, found in (
                (("lab@localhost:3494",), False),
                (("lab@127.0.0.1:3494",), False), (("lab@[::1]:3494",), False),
                (("lab@192.0.2.1:3493",), False),
                (("lab@localhost:3493",), True), (("lab@[::1]",), True),
                (("lab@localhost:3494", "lab@localhost"), True)):
            with self.subTest(systems):
                self.config.write_text(
                    others + "".join(map(line.format, systems)))
                with patch.object(ups, "run_client", self.any_client):
                    result, codes = self.report("lab")
                self.assertEqual("ups_not_watched" not in codes, found)
                if systems == ("lab@localhost:3494",):
                    self.assertEqual(result, "attention")

    def any_client(self, args: list[str], _end: float) -> bytes:
        """Answer like upsc on any server."""
        return self.signed_in if "-c" in args else self.values

    def test_newer_settings(self) -> None:
        """upsmon works with old settings if the file is newer."""
        os.utime(self.config, (1000, 1000.5))
        self.started = "@1000"
        self.assertEqual(self.report()[0], "ready")
        self.started = "@999"
        result, codes = self.report()
        self.assertEqual((result, codes[1]),
                         ("attention", "settings_changed"))
        self.active, self.started = "inactive", ""
        self.assertNotIn("settings_changed", self.report()[1])

    def test_missing_settings(self) -> None:
        """Without the settings file the guests are still checked."""
        self.config.unlink()
        self.assertEqual(self.report("lab"), ("not_ready", [
            "upsmon_missing", "duration_ok", "ha_none"]))

    def test_useless_settings(self) -> None:
        """Settings under which upsmon never shuts the node down."""
        self.config.write_text("MINSUPPLIES 0\n")
        self.assertEqual(self.report("lab"), ("not_ready", [
            "upsmon_running", "no_shutdown_command", "never_shuts_down",
            "no_monitor", "ups_not_watched", "duration_ok", "ha_none"]))

    def test_supplies(self) -> None:
        """upsmon ends if MINSUPPLIES is more than all UPSes provide."""
        two = SETTINGS + 'MONITOR lab@192.0.2.1 1 u p secondary\n'
        for text, enough in (
                (SETTINGS, True),
                (SETTINGS.replace("SUPPLIES 1", "SUPPLIES 2"), False),
                (two.replace("SUPPLIES 1", "SUPPLIES 2"), True),
                (two.replace("SUPPLIES 1", "SUPPLIES 3"), False)):
            self.config.write_text(text)
            result, codes = self.report()
            self.assertEqual("supplies_too_few" not in codes, enough, text)
            self.assertEqual(result == "not_ready", not enough, text)

    def test_spare_supplies(self) -> None:
        """With several UPSes the node says how many of them may fail."""
        for minimum, powers, spare in (
                (1, (1, 1), 1), (2, (1, 1), 0), (1, (1, 1, 1), 2),
                (2, (2, 1), 0), (2, (2, 1, 1), 1), (1, (3, 1), 1)):
            with self.subTest(minimum=minimum, powers=powers):
                self.config.write_text(SETTINGS.replace(
                    "SUPPLIES 1", f"SUPPLIES {minimum}").replace(
                    "MONITOR lab@localhost 1",
                    f"MONITOR lab@localhost {powers[0]}") + "".join(
                    f"MONITOR lab@203.0.113.{number} {power} u p secondary\n"
                    for number, power in enumerate(powers[1:], 1)))
                rows = [row for row in ups_shutdown.report(
                    "pve1", [], facts())["checks"]
                    if row["code"].startswith("supplies")]
                expected = {"code": "supplies_spare", "state": "ok",
                            "supplies": len(powers), "spare": spare}
                if not spare:
                    expected["code"] = "supplies_all_needed"
                    del expected["spare"]
                self.assertEqual(rows, [expected])

    def test_one_ups_with_two_names(self) -> None:
        """Two names of the same NUT server are not two UPSes."""
        self.config.write_text(
            SETTINGS + "MONITOR lab@127.0.0.1 1 u p primary\n")
        codes = [row["code"] for row in ups_shutdown.report(
            "pve1", [], facts())["checks"]]
        self.assertEqual([code for code in codes
                          if code.startswith("supplies")], [])
        self.assertEqual(len(ups_upsmon.power_sources(
            "pve1", ups_upsmon.settings().monitors)), 1)

    def test_commands(self) -> None:
        """Only a usual shutdown command that exists counts as one."""
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(ups_shutdown, "SERVICE_PATH", folder):
            for name in ("shutdown", "systemctl"):
                (Path(folder) / name).symlink_to("/bin/true")
            for command, code in (
                    ("shutdown -h now", "command_usual"),
                    ("shutdown -h +0", "command_usual"),
                    ("systemctl poweroff", "command_usual"),
                    ("poweroff", "command_missing"),
                    ("/nonexistent/shutdown -h +0", "command_missing"),
                    ("/etc/passwd", "command_missing"),
                    ("/usr", "command_missing"),
                    ("/bin/true", "command_unverified"),
                    ("shutdwn -h now", "command_unverified"),
                    ("shutdown -c", "command_unverified"),
                    ("shutdown -r now", "command_unverified"),
                    ("shutdown -h +0; true", "command_unverified"),
                    ("", "no_shutdown_command")):
                self.assertEqual(ups_shutdown.command_check(command)["code"],
                                 code, command)

    def test_silent_server(self) -> None:
        """A server that does not answer takes no time from the others."""
        def client(args: list[str], end: float) -> bytes:
            """Wait until the end for the first UPS."""
            if args[-1] == "lab@localhost":
                time.sleep(max(0, end - time.monotonic()))
                raise TimeoutError
            ups.remaining(end)
            return self.signed_in if "-c" in args else self.values

        self.config.write_text(
            SETTINGS + "MONITOR lab@192.0.2.1 1 u p secondary\n")
        with patch.object(ups, "run_client", client), \
                patch.object(ups_shutdown, "NUT_SECONDS", 0.2):
            codes = self.report()[1]
        self.assertEqual(codes[3:6],
                         ["ups_no_answer", "role_secondary", "battery_enough"])

    def test_sign_in(self) -> None:
        """A wrong password shows as a missing sign-in."""
        for clients in (b"", b"192.0.2.8\n"):
            self.signed_in = clients
            self.assertIn("not_signed_in", self.report()[1])

    def test_sign_in_of_others(self) -> None:
        """The sign-in of another system does not count for this node."""
        self.config.write_text(SETTINGS.replace("localhost", "192.0.2.1"))
        self.signed_in = b"192.0.2.1\n"
        result, codes = self.report()
        self.assertEqual(result, "attention")
        self.assertIn("sign_in_unclear", codes)
        self.signed_in = b""
        self.assertIn("not_signed_in", self.report()[1])

    def test_roles(self) -> None:
        """The node of the NUT server must be the primary, no other one."""
        text = SETTINGS.replace("primary", "secondary")
        self.config.write_text(text)
        self.assertIn("should_be_primary", self.report()[1])
        self.config.write_text(text.replace("localhost", "192.0.2.1"))
        self.assertIn("role_secondary", self.report()[1])
        self.config.write_text(SETTINGS.replace("localhost", "192.0.2.1"))
        self.assertIn("should_be_secondary", self.report()[1])

    def test_changed_display(self) -> None:
        """An override that the driver does not use is no answer."""
        self.values += b"driver.parameter.override.battery.runtime.low: 900\n"
        self.assertIn("battery_unknown", self.report()[1])
        self.values += b"driver.flag.ignorelb: enabled\n"
        self.assertIn("battery_enough", self.report()[1])

    def test_no_answer(self) -> None:
        """A silent NUT server is a failure."""
        with patch.object(ups, "run_client", side_effect=TimeoutError):
            self.assertEqual(self.report(), ("not_ready", [
                "upsmon_running", "command_usual", "ups_no_answer",
                "duration_ok", "ha_none"]))

    def test_unknown_guests(self) -> None:
        """Without the guests the needed time is not known."""
        with patch.object(ups_shutdown, "guest_facts", return_value=None):
            self.assertEqual(self.report(), ("attention", [
                "upsmon_running", "command_usual", "role_primary",
                "guests_unknown"]))

    def test_command(self) -> None:
        """The command prints one line and refuses another node."""
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(ups_api, "DIRECTORY", Path(folder) / "none"):
            for options, status, result in (
                    ((), 0, "ready"), (("--node", "pve1"), 0, "ready"),
                    (("--node", "pve2"), 1, "FAIL")):
                output = io.StringIO()
                with patch.object(sys, "argv", ["check", *options]), \
                        redirect_stdout(output):
                    self.assertEqual(ups_shutdown.main(), status)
                self.assertEqual(json.loads(output.getvalue())["result"],
                                 result)


# Stand-ins for the PVE modules that the reader uses.
MODULES = {
    "Cluster": """sub cfs_update { die "no cluster files\\n" if $ENV{FAIL} }
sub cfs_read_file { return $ENV{PLAIN} ? {} : {
    max_workers => 2, ha => { shutdown_policy => 'freeze' } } }
sub get_nodelist { return $ENV{PLAIN} ? [] : ['pve1', 'pve2'] }
sub get_vmlist { return $ENV{PLAIN} ? { version => 1 } : { ids => {
    100 => { node => 'pve1', type => 'qemu' },
    101 => { node => 'pve1', type => 'lxc' },
    102 => { node => 'pve1', type => 'qemu' },
    103 => { node => 'pve2', type => 'qemu' } } } }
sub get_guest_config_properties { return {
    100 => { startup => 'order=2,down=30', lock => 'backup' },
    101 => { startup => 'bad' } } }""",
    "DataCenterConfig": "",
    "HA/Config": """sub vm_is_ha_managed { return $_[0] == 101 }
sub read_manager_status { return $ENV{PLAIN} ? {}
    : { disarm => { mode => 'ignore' } } }""",
    # Only this module makes the HA resource types known.
    "HA/Env/PVE2": """use PVE::HA::Resources;
PVE::HA::Resources::types('vm') if !$ENV{NO_TYPES};""",
    "HA/Resources": """my @types;
sub types { push @types, @_ }
sub lookup_types { return [@types] }""",
    "INotify": "sub nodename { return 'pve1' }",
    "JSONSchema": """sub pve_parse_startup_order {
    return $_[0] =~ /order=(\\d+),down=(\\d+)/
        ? { order => $1, down => $2 } : undef }""",
    "LXC": "sub check_running { return 1 }",
    "ProcFSTools": "sub read_cpuinfo { return { cpus => 4 } }",
    "QemuServer/Helpers": "sub vm_running_locally { return $_[0] == 100 }",
}


class FactsTests(unittest.TestCase):
    """The Perl program that reads the guests from PVE."""

    def run_facts(self, **env: str) -> subprocess.CompletedProcess:
        """Run the program with stand-ins for the PVE modules."""
        with tempfile.TemporaryDirectory() as folder:
            for name, body in MODULES.items():
                path = Path(folder) / f"PVE/{name}.pm"
                path.parent.mkdir(parents=True, exist_ok=True)
                package = "PVE::" + name.replace("/", "::")
                path.write_text(f"package {package};\n{body}\n1;\n")
            return subprocess.run(
                ["/usr/bin/perl", f"-I{folder}", str(FACTS)],
                env={**os.environ, **env}, capture_output=True, text=True,
                timeout=10)

    def test_guests(self) -> None:
        """Only running guests of this node are listed."""
        done = self.run_facts()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {
            "nodes": 2, "policy": "freeze", "disarm": "ignore",
            "workers": 2, "ha_workers": 2, "guests": [
                guest(100, order=2, down=30, locked=True),
                guest(101, ha=True)]})

    def test_defaults(self) -> None:
        """A single node without settings uses the values of PVE."""
        done = self.run_facts(PLAIN="1")
        self.assertEqual(json.loads(done.stdout), facts())

    def test_failure(self) -> None:
        """Files or HA types that cannot be read are an error, not empty."""
        for name in ("FAIL", "NO_TYPES"):
            done = self.run_facts(**{name: "1"})
            self.assertEqual((done.returncode, done.stdout), (1, ""))


if __name__ == "__main__":
    unittest.main()
