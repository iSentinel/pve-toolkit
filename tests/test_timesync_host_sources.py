"""Check what happens to the chrony sources when chrony does not restart.

chrony and systemctl are replaced, and all files are in a temporary folder.
"""
import importlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULES = ROOT / "source/pve9/pve-toolkit-timesync/usr/lib/python3/dist-packages"
sys.path.insert(0, str(MODULES))
HOST = importlib.import_module("pve_toolkit_timesync.host_time")
OLD = "server old.example.invalid iburst\n"
NEW = "new.example.invalid"


class HostSourceTests(unittest.TestCase):
    """Apply new sources while the restart works or fails."""

    def setUp(self) -> None:
        """Use a temporary source file and a fake chrony."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "sources.conf"
        # What each restart finds in the source file.
        self.started: list[str | None] = []
        for target, name, value in (
                (HOST, "CHRONY_DROPIN", self.file),
                (HOST, "CHANGE_LOCK", Path(folder.name) / "lock"),
                (HOST, "_dropin_supported", lambda: True),
                (HOST, "inspect_host", lambda: {"ok": True}),
                (shutil, "which", lambda _name: "/usr/bin/chronyc")):
            self.enterContext(patch.object(target, name, value))

    def text(self) -> str | None:
        """Return the content of the source file, if there is one."""
        return self.file.read_text() if self.file.exists() else None

    def apply(self, *failures: Exception | None) -> str:
        """Apply the new source and return the error message, if any.

        Each restart takes the next of the failures; None means that it works.
        """
        left = list(failures)

        def restart() -> None:
            self.started.append(self.text())
            failure = left.pop(0)
            if failure:
                raise failure

        with patch.object(HOST, "_restart_chrony", restart):
            try:
                self.assertEqual(HOST.configure_sources([NEW], True),
                                 {"ok": True})
            except RuntimeError as exc:
                return str(exc)
        return ""

    def test_success(self) -> None:
        """New sources stay when chrony runs with them."""
        self.file.write_text(OLD)
        self.assertEqual(self.apply(None), "")
        self.assertIn(f"server {NEW} iburst prefer", self.text())

    def test_failed_restart(self) -> None:
        """The earlier file, or no file, comes back and is used."""
        for before in (OLD, None):
            for error in (RuntimeError("no start"),
                          HOST.CommandError("timed out")):
                with self.subTest(before=before, error=error):
                    self.file.unlink(missing_ok=True)
                    if before:
                        self.file.write_text(before)
                    self.started.clear()
                    message = self.apply(error, None)
                    self.assertIn(str(error), message)
                    self.assertIn("are back and chrony runs", message)
                    self.assertEqual(self.text(), before)
                    self.assertEqual(self.started[1], before)

    def test_still_stopped(self) -> None:
        """The message does not claim that chrony runs again."""
        self.file.write_text(OLD)
        message = self.apply(RuntimeError("a"), RuntimeError("b"))
        self.assertIn("chrony still does not start", message)
        self.assertEqual(self.text(), OLD)

    def test_second_change(self) -> None:
        """A second change waits for the end of the first one.

        It is refused also with the same sources, because the file alone
        does not tell whose change it is.
        """
        for source in (NEW, "other.example.invalid"):
            for works in (True, False):
                with self.subTest(source=source, works=works):
                    self.file.write_text(OLD)
                    seen = []

                    def restart() -> None:
                        """Try the second change while chrony restarts."""
                        before = self.text()
                        with self.assertRaisesRegex(RuntimeError,
                                                    "still running"):
                            HOST.configure_sources([source], True)
                        self.assertEqual(self.text(), before)
                        seen.append(before)
                        if not works and len(seen) == 1:
                            raise RuntimeError("no start")

                    with patch.object(HOST, "_restart_chrony", restart):
                        if works:
                            HOST.configure_sources([NEW], True)
                        else:
                            with self.assertRaisesRegex(RuntimeError,
                                                        "are back"):
                                HOST.configure_sources([NEW], True)
                    self.assertEqual(self.text() == OLD, not works)
                    # The lock is free again after success and failure.
                    self.assertEqual(self.apply(None), "")

    def test_lock_of_another_process(self) -> None:
        """The lock also holds between two processes."""
        self.file.write_text(OLD)
        code = ("import fcntl, sys; f = open(sys.argv[1], 'w'); "
                "fcntl.flock(f, fcntl.LOCK_EX); print('held', flush=True); "
                "sys.stdin.read()")
        with subprocess.Popen([sys.executable, "-c", code, HOST.CHANGE_LOCK],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True) as other:
            self.assertEqual(other.stdout.readline(), "held\n")
            self.assertIn("Nothing was changed", self.apply())
            other.communicate()
        self.assertEqual(self.text(), OLD)
        self.assertEqual(self.apply(None), "")

    def test_changed_by_others(self) -> None:
        """A file that somebody else has changed is not overwritten."""
        self.file.write_text(OLD)

        def restart() -> None:
            self.file.write_text("server other.example.invalid\n")
            raise RuntimeError("no start")

        with patch.object(HOST, "_restart_chrony", restart):
            with self.assertRaisesRegex(RuntimeError, "was not restored"):
                HOST.configure_sources([NEW], True)
        self.assertEqual(self.text(), "server other.example.invalid\n")

    def test_failed_writes(self) -> None:
        """A failed first write changes nothing; a failed second one is told."""
        self.file.write_text(OLD)
        with patch.object(HOST, "atomic_write", side_effect=OSError("full")):
            with self.assertRaises(OSError):
                HOST.configure_sources([NEW], True)
        self.assertEqual(self.text(), OLD)
        write = HOST.atomic_write

        def full_later(path: Path, text: str) -> None:
            """Accept the new sources only, like a disk that gets full."""
            if NEW not in text:
                raise OSError("full")
            write(path, text)

        with patch.object(HOST, "atomic_write", full_later):
            message = self.apply(RuntimeError("no start"))
        self.assertIn("could not be restored: full", message)


if __name__ == "__main__":
    unittest.main()
