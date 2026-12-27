"""Check that a failed observation of the host clock stays unknown.

All commands are replaced by made-up answers; nothing runs on this computer.
"""
import importlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULES = ROOT / "source/pve9/pve-toolkit-timesync/usr/lib/python3/dist-packages"
sys.path.insert(0, str(MODULES))
HOST = importlib.import_module("pve_toolkit_timesync.host_time")
SYSTEM = importlib.import_module("pve_toolkit_timesync.system")
RUNNING = {"chrony": (0, "active"), "chronyd": (4, "inactive"),
           "timedatectl": (0, "yes"), "chronyc": (0, "^* 192.0.2.1 2 6 377")}


class HostStateTests(unittest.TestCase):
    """Give each command an answer and read the state of the host clock."""

    def inspect(self, **changes: tuple | Exception) -> dict:
        """Return the state for these answers: exit code, output, error."""
        answers = RUNNING | changes

        def run(argv: list[str], *, check: bool = True,
                timeout: int = 15) -> SYSTEM.CommandResult:
            del timeout
            answer = answers[argv[-1] if argv[0] == "systemctl" else argv[0]]
            if isinstance(answer, Exception):
                raise answer
            code, output, *error = answer
            if check and code:
                raise SYSTEM.CommandError(error[0] if error else "failed")
            return SYSTEM.CommandResult(output + "\n", *(error or [""]), code)

        with patch.object(HOST, "run", run):
            return HOST.inspect_host()

    def test_clear_answers(self) -> None:
        """Yes and no stay what they are, and there is nothing to explain."""
        for changes, active, synced in (
                ({}, True, True),
                ({"timedatectl": (0, "no")}, True, False),
                ({"chrony": (4, "inactive"), "chronyd": (0, "active")},
                 True, True),
                ({"chrony": (0, "reloading")}, True, True),
                ({"chrony": (3, "inactive"), "chronyc": (1, "", "506")},
                 False, True),
                ({"chrony": (3, "failed"), "chronyd": (3, "failed")},
                 False, True)):
            with self.subTest(changes=changes):
                state = self.inspect(**changes)
                self.assertEqual(
                    (state["chrony_active"], state["ntp_synchronized"]),
                    (active, synced))
                self.assertEqual(state["observation_errors"], {})

    def test_service_unknown(self) -> None:
        """Without a clear answer nobody may call the service stopped."""
        for answer, reason in (
                ((1, "", "Failed to connect to bus"), "Failed to connect"),
                ((0, ""), "code 0: ''"), ((3, "strange"), "'strange'"),
                ((1, "inactive"), "code 1"), ((0, "inactive"), "code 0"),
                (SYSTEM.CommandError("no such file"), "no such file")):
            with self.subTest(answer=answer):
                state = self.inspect(chrony=answer)
                self.assertIsNone(state["chrony_active"])
                self.assertTrue(state["ntp_synchronized"])
                self.assertIn(reason, state["observation_errors"]["chrony_active"])

    def test_other_service_name_runs(self) -> None:
        """One name without an answer does not matter if the other one runs."""
        state = self.inspect(chrony=(1, "", "error"), chronyd=(0, "active"))
        self.assertTrue(state["chrony_active"])
        self.assertEqual(state["observation_errors"], {})

    def test_synchronization_unknown(self) -> None:
        """An error of timedatectl is not a clock that runs wrong."""
        for answer in ((1, "", "Failed to query server"), (0, ""),
                       (0, "maybe"), (1, "yes"), SYSTEM.CommandError("timeout")):
            with self.subTest(answer=answer):
                state = self.inspect(timedatectl=answer)
                self.assertIsNone(state["ntp_synchronized"])
                self.assertEqual(list(state["observation_errors"]),
                                 ["ntp_synchronized"])

    def test_sources_unknown(self) -> None:
        """A running chrony that lists no sources needs an explanation."""
        state = self.inspect(chronyc=SYSTEM.CommandError("timeout"))
        self.assertEqual(state["source_health"]["selected"], "")
        self.assertEqual(state["observation_errors"],
                         {"source_health": "timeout"})


if __name__ == "__main__":
    unittest.main()
