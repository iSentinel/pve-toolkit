"""Run the UPS maintainer scripts in a private sandbox.

Each test copies a script and points its absolute /usr and /run paths at
a temporary folder. systemctl, dpkg-trigger, py3clean, python3 and the
Core refresh command are replaced by small stand-ins that write down
how they were called and fail when a test asks for it. Nothing on the
real system is read or changed, and no package is installed.
"""

import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "addons/ups/pve-toolkit-ups/DEBIAN"
HELPERS = (ROOT / "source/pve9/pve-toolkit-core/usr/share/pve-toolkit"
           / "service_helpers.sh")
# A stand-in command: note the call, print the text in NAME.out and
# exit with the number in NAME.rc (0 when that file is missing).
STUB = """#!/bin/sh
name=$(basename "$0")
[ "$name" = systemctl ] && name="systemctl-$1"
echo "$(basename "$0") $*" >> "$SANDBOX/calls"
[ -f "$SANDBOX/$name.out" ] && cat "$SANDBOX/$name.out"
[ -f "$SANDBOX/$name.rc" ] && exit "$(cat "$SANDBOX/$name.rc")"
exit 0
"""


class Sandbox(unittest.TestCase):
    """A temporary root with stand-in commands for one test."""

    def setUp(self) -> None:
        """Build the folder layout the scripts expect on a PVE node."""
        self.box = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for folder in ("bin", "run/systemd/system", "usr/bin", "usr/sbin",
                       "usr/share/pve-toolkit", "var/lib/pve-toolkit-ups"):
            (self.box / folder).mkdir(parents=True)
        for stub in ("bin/systemctl", "bin/dpkg-trigger", "bin/sleep",
                     "usr/bin/py3clean", "usr/bin/python3",
                     "usr/sbin/pve-toolkit-pve-refresh"):
            self.install(stub, STUB)
        self.install("usr/share/pve-toolkit/service_helpers.sh",
                     self.moved(HELPERS.read_text()))
        self.history = self.box / "var/lib/pve-toolkit-ups/lab.db"
        self.history.write_bytes(b"saved history")

    def moved(self, text: str) -> str:
        """Point absolute system paths in a script at the sandbox."""
        for prefix in ("/usr/", "/run/", "/var/lib/pve-manager/"):
            text = text.replace(prefix, f"{self.box}{prefix}")
        return text

    def install(self, name: str, text: str) -> None:
        """Write an executable file into the sandbox."""
        path = self.box / name
        path.write_text(text)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def answer(self, command: str, code: int = 0, output: str = "") -> None:
        """Set what a stand-in prints and which exit code it returns."""
        (self.box / f"{command}.rc").write_text(str(code))
        (self.box / f"{command}.out").write_text(output)

    def run_script(self, name: str, *args: str) -> tuple[int, str]:
        """Run one maintainer script and return its exit code and errors."""
        self.install(name, self.moved((SCRIPTS / name).read_text()))
        env = {"PATH": f"{self.box}/bin:/usr/bin:/bin",
               "SANDBOX": str(self.box)}
        result = subprocess.run(
            ["/bin/sh", str(self.box / name), *args], env=env, timeout=20,
            capture_output=True, text=True, cwd=self.box)
        return result.returncode, result.stderr

    def calls(self) -> list[str]:
        """Return the stand-in calls in order, without sandbox paths."""
        log = self.box / "calls"
        text = log.read_text() if log.exists() else ""
        return text.replace(str(self.box), "").splitlines()


class InstallTests(Sandbox):
    """preinst and postinst."""

    def test_configure(self) -> None:
        """Install checks the runtime, reloads units and asks for a refresh."""
        status, _ = self.run_script("postinst", "configure")
        self.assertEqual(status, 0)
        self.assertEqual(self.calls(), [
            "py3clean -p pve-toolkit-ups",
            "python3 /usr/share/pve-toolkit/runtime_check.py "
            "--package pve-toolkit-ups",
            "systemctl daemon-reload",
            "dpkg-trigger --no-await pve-toolkit-pve-refresh",
        ])

    def test_upgrade_is_the_same(self) -> None:
        """An upgrade (old version given) runs the same steps."""
        status, _ = self.run_script("postinst", "configure", "0.1.0-1+pve9")
        self.assertEqual(status, 0)
        self.assertEqual(len(self.calls()), 4)

    def test_no_collector_started(self) -> None:
        """Installing never enables or starts a collector."""
        self.run_script("postinst", "configure")
        for call in self.calls():
            self.assertNotRegex(call, r"systemctl (enable|start|restart)")

    def test_failed_runtime_check_stops_install(self) -> None:
        """A failed runtime check fails the install before any refresh."""
        self.answer("python3", 1)
        status, _ = self.run_script("postinst", "configure")
        self.assertNotEqual(status, 0)
        self.assertNotIn("dpkg-trigger --no-await pve-toolkit-pve-refresh",
                         self.calls())

    def test_failed_refresh_request_fails_install(self) -> None:
        """Install does not report success when the refresh is not queued."""
        self.answer("dpkg-trigger", 1)
        status, _ = self.run_script("postinst", "configure")
        self.assertNotEqual(status, 0)

    def test_other_postinst_calls_do_nothing(self) -> None:
        """Abort calls from dpkg change nothing."""
        for action in ("abort-remove", "abort-upgrade", "abort-deconfigure"):
            with self.subTest(action=action):
                self.assertEqual(self.run_script("postinst", action)[0], 0)
        self.assertEqual(self.calls(), [])

    def test_preinst_removes_only_bytecode(self) -> None:
        """Old bytecode goes; sources and histories stay."""
        module = self.box / "usr/lib/python3/dist-packages/pve_toolkit_ups"
        (module / "__pycache__").mkdir(parents=True)
        (module / "__pycache__/ups_api.cpython-313.pyc").write_bytes(b"x")
        (module / "old.pyc").write_bytes(b"x")
        (module / "ups_api.py").write_text("")
        for action in ("install", "upgrade"):
            self.assertEqual(self.run_script("preinst", action)[0], 0)
        self.assertEqual([path.name for path in module.iterdir()],
                         ["ups_api.py"])
        self.assertEqual(self.history.read_bytes(), b"saved history")


class RemoveTests(Sandbox):
    """prerm and postrm, including commands that fail."""

    STOP_TIMERS = "systemctl stop pve-toolkit-ups-collect@*.timer"
    BUSY = ("systemctl list-units --plain --no-legend "
            "--state=active,activating,deactivating "
            "pve-toolkit-ups-collect@*.service "
            "pve-toolkit-ups-notify@*.service")
    STOP = ("systemctl stop pve-toolkit-ups-collect@*.timer "
            "pve-toolkit-ups-collect@*.service")
    STOP_NOTIFIERS = "systemctl stop pve-toolkit-ups-notify@*.service"
    LIST = ("systemctl list-units --plain --no-legend "
            "--state=active,activating,deactivating "
            "pve-toolkit-ups-collect@*.timer "
            "pve-toolkit-ups-collect@*.service "
            "pve-toolkit-ups-notify@*.service")
    RESET = ("systemctl reset-failed pve-toolkit-ups-collect@*.timer "
             "pve-toolkit-ups-collect@*.service "
             "pve-toolkit-ups-notify@*.service")
    ORDER = [STOP_TIMERS, BUSY, STOP, STOP_NOTIFIERS, LIST, RESET]
    DISABLE = "systemctl disable --quiet pve-toolkit-ups-collect@.timer"
    # The timer instance for a UPS named "lab".
    TIMER = "pve-toolkit-ups-collect@" + "lab" + ".timer"
    UNIT = TIMER + " loaded active waiting\n"

    def test_remove_stops_collectors(self) -> None:
        """Removal stops collectors, checks that and clears the schedule."""
        self.assertEqual(self.run_script("prerm", "remove")[0], 0)
        self.assertEqual(self.calls(), [*self.ORDER, self.DISABLE])

    def test_deconfigure_keeps_the_schedule(self) -> None:
        """The package stays, so collection returns with the next boot."""
        self.assertEqual(self.run_script("prerm", "deconfigure")[0], 0)
        self.assertEqual(self.calls(), self.ORDER)

    def test_running_reading_may_finish(self) -> None:
        """Only the timers are stopped while a collector still runs."""
        self.answer("systemctl-list-units", 0, self.UNIT)
        # The reading ends during the third pause.
        self.install("bin/sleep", STUB.replace(
            "exit 0", '[ "$(grep -c ^sleep "$SANDBOX/calls")" -lt 3 ] || '
            'rm -f "$SANDBOX/systemctl-list-units.out"\nexit 0'))
        self.assertEqual(self.run_script("prerm", "remove")[0], 0)
        self.assertEqual(self.calls(), [
            self.STOP_TIMERS, *[self.BUSY, "sleep 1"] * 3, *self.ORDER[1:],
            self.DISABLE])

    def test_wait_is_limited(self) -> None:
        """A collector that never ends is stopped after 20 seconds."""
        self.answer("systemctl-list-units", 0, self.UNIT)
        self.assertEqual(self.run_script("prerm", "remove")[0], 1)
        self.assertEqual(self.calls().count("sleep 1"), 20)
        self.assertEqual(self.calls()[-3:],
                         [self.STOP, self.STOP_NOTIFIERS, self.LIST])

    def queue(self, name: str, text: str) -> None:
        """Put a file into the notification queue of Proxmox VE."""
        folder = self.box / "var/lib/pve-manager/notifications/queue"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"notification-{name}").write_text(text)

    def test_queued_message_is_delivered_first(self) -> None:
        """Removal keeps the templates while a message waits for them."""
        self.queue("1.attempt-1", '{"template-name":"pve-toolkit-ups"}')
        # The message is delivered during the third pause.
        self.install("bin/sleep", STUB.replace(
            "exit 0", '[ "$(grep -c ^sleep "$SANDBOX/calls")" -lt 3 ] || '
            'rm -f "$SANDBOX"/var/lib/pve-manager/notifications/queue/*\n'
            'exit 0'))
        self.assertEqual(self.run_script("prerm", "remove")[0], 0)
        self.assertEqual(self.calls(), [*self.ORDER, self.DISABLE,
                                        *["sleep 1"] * 3])

    def test_wait_for_queue_is_limited(self) -> None:
        """With a stopped PVE service, removal goes on and says so."""
        self.queue("1", '{"template-name":"pve-toolkit-ups"}')
        status, errors = self.run_script("prerm", "remove")
        self.assertEqual(status, 0)
        self.assertIn("They are lost now", errors)
        self.assertIn("pve-notify-worker", errors)
        self.assertEqual(self.calls().count("sleep 1"), 15)

    def test_other_queue_files_do_not_matter(self) -> None:
        """Messages of PVE and broken files cause no wait."""
        self.queue("1", '{"template-name":"vzdump"}')
        self.queue("2.broken", '{"template-name":"pve-toolkit-ups"}')
        self.assertEqual(self.run_script("prerm", "remove"), (0, ""))
        self.assertNotIn("sleep 1", self.calls())

    def test_failed_disable_blocks_removal(self) -> None:
        """No boot link may silently point to a removed timer."""
        self.answer("systemctl-disable", 1)
        status, errors = self.run_script("prerm", "remove")
        self.assertEqual(status, 1)
        self.assertIn("cannot switch off scheduled collection", errors)

    def test_collector_still_running_blocks_removal(self) -> None:
        """A collector that survives the stop fails the removal."""
        self.answer("systemctl-stop", 1)
        self.answer("systemctl-list-units", 0, self.UNIT)
        status, errors = self.run_script("prerm", "remove")
        self.assertEqual(status, 1)
        self.assertIn(self.TIMER, errors)
        self.assertIn("systemctl stop UNIT", errors)

    def test_stop_reported_ok_but_unit_left(self) -> None:
        """The check does not trust a stop that only claims success."""
        self.answer("systemctl-list-units", 0, self.UNIT)
        self.assertEqual(self.run_script("prerm", "remove")[0], 1)

    def test_failed_stop_with_nothing_left_is_fine(self) -> None:
        """A stop error does not block removal when nothing runs."""
        self.answer("systemctl-stop", 1)
        self.assertEqual(self.run_script("prerm", "remove")[0], 0)

    def test_unknown_state_blocks_removal(self) -> None:
        """If systemd cannot list units, removal does not claim success."""
        self.answer("systemctl-list-units", 1)
        status, errors = self.run_script("prerm", "remove")
        self.assertEqual(status, 1)
        self.assertIn("cannot ask systemd", errors)

    def test_upgrade_keeps_collectors(self) -> None:
        """An upgrade, or a system without systemd, stops nothing."""
        self.assertEqual(self.run_script("prerm", "upgrade")[0], 0)
        (self.box / "run/systemd/system").rmdir()
        self.assertEqual(self.run_script("prerm", "remove")[0], 0)
        self.assertEqual(self.calls(), [])

    def test_postrm_requests_refresh(self) -> None:
        """Removal reloads units and queues one Core refresh."""
        self.assertEqual(self.run_script("postrm", "remove")[0], 0)
        self.assertEqual(self.calls(), [
            "systemctl daemon-reload",
            "dpkg-trigger --no-await pve-toolkit-pve-refresh"])

    def test_failed_trigger_refreshes_directly(self) -> None:
        """If the request cannot be queued, Core is refreshed at once."""
        self.answer("dpkg-trigger", 2)
        self.assertEqual(self.run_script("postrm", "remove")[0], 0)
        self.assertEqual(self.calls()[-1], "pve-toolkit-pve-refresh ")

    def test_failed_refresh_fails_removal(self) -> None:
        """A stale API registration is reported, not hidden."""
        self.answer("dpkg-trigger", 2)
        self.answer("pve-toolkit-pve-refresh", 1)
        status, errors = self.run_script("postrm", "remove")
        self.assertEqual(status, 1)
        self.assertIn("PVE API was not refreshed", errors)
        self.assertIn("pve-toolkit-pve-refresh", errors)

    def test_no_core_means_nothing_to_refresh(self) -> None:
        """Without Core, removal succeeds without any refresh."""
        (self.box / "usr/sbin/pve-toolkit-pve-refresh").unlink()
        self.answer("dpkg-trigger", 2)
        self.assertEqual(self.run_script("postrm", "remove")[0], 0)
        self.assertEqual(self.calls(), ["systemctl daemon-reload"])

    def test_failed_daemon_reload_is_reported(self) -> None:
        """A failed unit reload is said aloud; the refresh still runs."""
        self.answer("systemctl-daemon-reload", 1)
        status, errors = self.run_script("postrm", "remove")
        self.assertEqual(status, 0)
        self.assertIn("systemctl daemon-reload", errors)
        self.assertIn("dpkg-trigger --no-await pve-toolkit-pve-refresh",
                      self.calls())

    def test_purge_keeps_histories(self) -> None:
        """Purge asks for no refresh and never deletes saved histories."""
        for action in ("remove", "purge"):
            self.assertEqual(self.run_script("postrm", action)[0], 0)
        self.assertEqual(self.calls().count(
            "dpkg-trigger --no-await pve-toolkit-pve-refresh"), 1)
        self.assertEqual(self.history.read_bytes(), b"saved history")

    def test_other_postrm_calls_do_nothing(self) -> None:
        """Upgrade and abort calls from dpkg change nothing."""
        for action in ("upgrade", "failed-upgrade", "abort-install",
                       "abort-upgrade", "disappear"):
            with self.subTest(action=action):
                self.assertEqual(self.run_script("postrm", action)[0], 0)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
