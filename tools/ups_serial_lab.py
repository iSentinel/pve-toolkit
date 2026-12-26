"""Exercise an isolated NUT serial driver on a private Linux pseudoterminal."""

import argparse
import json
import os
import pty
import select
import shutil
import sqlite3
import subprocess
import threading
import tty
from contextlib import ExitStack, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from loguru import logger

from . import ups_nut_lab as lab
from .ups_runtime import ups_database, ups_timeline
from .ups_runtime import ups_observation as ups

# These replies are sent only to our own pseudoterminal. No path is accepted.
ANSWERS = {
    b"Q1": b"(230.0 230.0 230.0 035 50.0 27.0 25.0 00001001\r",
    b"F": b"#230.0 010 024.0 50.0\r",
    b"I": b"#LAB             TEST       1.0       \r",
}


class VirtualPort:
    """Simulate a silent serial link while keeping the driver running."""

    def __init__(self, stack: ExitStack) -> None:
        """Allocate both ends privately and arrange bounded cleanup."""
        self.master, self.slave = pty.openpty()
        stack.callback(os.close, self.master)
        stack.callback(os.close, self.slave)
        tty.setraw(self.slave)
        self.name = os.ttyname(self.slave)
        self.silent = threading.Event()
        self.done = threading.Event()
        self.failed = False
        self.worker = threading.Thread(target=self.respond, daemon=True)
        self.worker.start()
        stack.callback(self.stop)

    def respond(self) -> None:
        """Answer status queries and reject any other driver request."""
        pending = b""
        try:
            while not self.done.is_set():
                if not select.select([self.master], [], [], 0.1)[0]:
                    continue
                pending += os.read(self.master, 128)
                while b"\r" in pending:
                    query, pending = pending.split(b"\r", 1)
                    if query not in ANSWERS:
                        self.failed = True
                        return
                    if not self.silent.is_set():
                        os.write(self.master, ANSWERS[query])
                if len(pending) > 128:
                    self.failed = True
                    return
        except OSError:
            self.failed = True

    def stop(self) -> None:
        """Stop the responder before closing its descriptors."""
        self.done.set()
        self.worker.join(timeout=2)
        if self.worker.is_alive() or self.failed:
            raise RuntimeError("unexpected serial exchange")

    def verify(self, driver: subprocess.Popen) -> None:
        """Check only the lab child for the exact virtual device inode."""
        expected = os.fstat(self.slave)
        directory = Path(f"/proc/{driver.pid}/fd")
        for entry in directory.iterdir():
            try:
                info = entry.stat()
            except FileNotFoundError:
                continue
            if os.path.samestat(info, expected) and driver.poll() is None:
                return
        raise RuntimeError("driver did not hold the virtual port")


def exercise(folder: Path, port: VirtualPort,
             children: list[subprocess.Popen]) -> dict:
    """Observe actual driver staleness, then validate a recovered reading."""
    with (patch.object(lab.ups_api, "DIRECTORY", folder),
          closing(ups_database.connect(folder / "lab.db", True)) as db):
        first = lab.observe(db, "online", children)
        port.verify(children[0])
        port.silent.set()
        try:
            stale = lab.observe(db, "driver_stale", children)
            port.verify(children[0])
        finally:
            port.silent.clear()
        last = lab.observe(db, "online", children)
        port.verify(children[0])
        if stale["snapshot"] or "communication_restored" not in last["events"]:
            raise RuntimeError("incorrect serial failure sequence")
        for row in (first, last):
            sample = row["snapshot"]
            if sample["load_percent"] != 35 or sample["input_volts"] != 230:
                raise RuntimeError("invalid serial measurements")
        return {"result": "PASS", "states": ["online", "driver_stale",
                                             "online"],
                "samples": len(ups_timeline.timeline(db)), "hardware": False,
                "driver_holds_virtual_port": True}


def check_route(folder: Path, modules: Path, reconnect: bool) -> None:
    """Replay the closed serial database through an extracted PVE router."""
    checkout = Path(__file__).resolve().parents[1]
    with TemporaryDirectory(prefix="ups-route-", dir="/tmp") as private:
        shutil.copy(folder / "lab.db", Path(private) / "lab.db")
        command = [
            "/usr/bin/perl", "-T", f"-I{modules.resolve()}",
            "tests/ups_route.pl", "--native", private, "--serial",
        ]
        if reconnect:
            command.append("--reconnect")
        test = subprocess.run(command, cwd=checkout, timeout=20,
                              capture_output=True, text=True)
        plan = "1..30" if reconnect else "1..28"
        if test.returncode or plan not in test.stdout.splitlines():
            raise RuntimeError("serial GET verification failed")


def start_driver(stack: ExitStack, folder: Path, root: Path,
                 port: VirtualPort) -> subprocess.Popen:
    """Use a lab-owned terminal with a new foreground driver."""
    (folder / "ups.conf").write_text(
        f"[lab]\n driver = nutdrv_qx\n port = {port.name}\n"
        " protocol = megatec\n pollinterval = 1\n"
    )
    libs = str(root / "lib/x86_64-linux-gnu")
    return lab.start(stack, folder, libs,
                     [str(root / "lib/nut/nutdrv_qx"), "-a", "lab"])


def reconnect_driver(stack: ExitStack, original: ExitStack, folder: Path,
                     root: Path, server: subprocess.Popen) -> int:
    """Remove only the lab driver and reattach on a second private port."""
    # Reserve a distinct terminal before releasing the old one.
    replacement = VirtualPort(stack)
    original.close()
    with (patch.object(lab.ups_api, "DIRECTORY", folder),
          closing(ups_database.connect(folder / "lab.db", False)) as db):
        lost = lab.observe(db, "driver_disconnected", [server])
        if lost["snapshot"] is not None:
            raise RuntimeError("disconnected driver returned measurements")
        driver = start_driver(stack, folder, root, replacement)
        last = lab.observe(db, "online", [driver, server])
        replacement.verify(driver)
        if "communication_restored" not in last["events"]:
            raise RuntimeError("missing driver recovery event")
        return len(ups_timeline.timeline(db))


def run(root: Path, modules: Path | None = None,
        reconnect: bool = False) -> dict:
    """Connect only a temporary driver, local NUT server and private client."""
    if os.geteuid() == 0:
        raise PermissionError("run as an ordinary user")
    with TemporaryDirectory() as name, ExitStack() as stack:
        folder = Path(name)
        original = stack.enter_context(ExitStack())
        port = VirtualPort(original)
        number = lab.setup(folder, None)
        libs = str(root / "lib/x86_64-linux-gnu")
        driver = start_driver(original, folder, root, port)
        server = lab.start(stack, folder, libs,
                           [str(root / "lib/nut/upsd"), "-4"])
        command = ["/usr/bin/env", f"LD_LIBRARY_PATH={libs}",
                   str(root / "bin/upsc"), f"lab@127.0.0.1:{number}"]
        with patch.object(ups, "command", return_value=command):
            result = exercise(folder, port, [driver, server])
            if reconnect:
                result["samples"] = reconnect_driver(
                    stack, original, folder, root, server,
                )
                result["states"].extend(["driver_disconnected", "online"])
        if modules:
            check_route(folder, modules, reconnect)
            result["native_route_checks"] = 30 if reconnect else 28
        return result


def main() -> int:
    """Report the lab result without accepting a host or serial device."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--prefix", type=Path, required=True,
                        help="Trusted Debian amd64 NUT tree ending in usr")
    parser.add_argument("--pve-perl", type=Path,
                        help="Also test GET with trusted extracted PVE Perl")
    parser.add_argument("--reconnect", action="store_true",
                        help="Replace the lab driver and its virtual port")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show the plan without starting processes")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps({"loopback": True, "hardware": False,
                          "reconnect": args.reconnect,
                          "driver": "nutdrv_qx", "link": "private PTY"}))
        return 0
    try:
        result = run(args.prefix.resolve(), args.pve_perl, args.reconnect)
        print(json.dumps(result))
        return 0
    except (OSError, RuntimeError, ValueError, sqlite3.Error,
            subprocess.TimeoutExpired) as exc:
        logger.error("Serial lab failed ({})", type(exc).__name__)
        print(json.dumps({"result": "FAIL", "hardware": False}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
