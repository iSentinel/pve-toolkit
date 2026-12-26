"""Exercise a temporary NUT driver and server on loopback without hardware."""

import argparse
import json
import os
import pwd
import signal
import socket
import sqlite3
import subprocess
import tempfile
import time
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch

from loguru import logger

from .ups_runtime import ups_api, ups_collect
from .ups_runtime import ups_database, ups_timeline
from .ups_runtime import ups_history as history
from .ups_runtime import ups_inventory as inventory
from .ups_runtime import ups_observation as ups


def setup(folder: Path, sample: Path | None) -> int:
    """Select a loopback port and write data, never driver commands."""
    with socket.socket() as channel:
        channel.bind(("127.0.0.1", 0))
        port = channel.getsockname()[1]
    data = (ups.replay(sample) if sample
            else ups.snapshot(ups.simulate("online")))
    if data["mode"] != "online":
        raise ValueError("the lab requires an online baseline")
    lines = ["ups.status: " + " ".join(data["flags"])]
    for key, (field, _) in ups.METRICS.items():
        if data[field] is not None:
            lines.append(f"{key}: {data[field]}")
    (folder / "sample.dev").write_text("\n".join(lines) + "\n")
    (folder / "ups.conf").write_text(
        "[lab]\n driver = dummy-ups\n port = sample.dev\n pollinterval = 1\n"
    )
    (folder / "upsd.conf").write_text(
        f"LISTEN 127.0.0.1 {port}\nMAXAGE 6\nSTATEPATH {folder}\n"
    )
    (folder / "upsd.users").touch()
    return port


def stop(process: subprocess.Popen) -> None:
    """Resume and reap only a child started by this lab."""
    process.send_signal(signal.SIGCONT)
    process.terminate()
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=2)


def start(stack: ExitStack, folder: Path, library: str,
          args: list[str]) -> subprocess.Popen:
    """Keep daemon paths private and run in the foreground without root."""
    env = {name: str(folder) for name in (
        "NUT_CONFPATH", "NUT_STATEPATH", "NUT_PIDPATH", "NUT_ALTPIDPATH"
    )}
    env.update(LC_ALL="C", LD_LIBRARY_PATH=library)
    user = pwd.getpwuid(os.getuid()).pw_name
    process = subprocess.Popen(
        [*args, "-F", "-u", user], env=env, cwd=folder,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    stack.callback(stop, process)
    return process


def observe(db: sqlite3.Connection, expected: str,
            children: list[subprocess.Popen]) -> dict:
    """Poll until the required state appears or the lab deadline expires."""
    deadline = time.monotonic() + 18
    args = argparse.Namespace(ups="lab", simulate=None)
    while time.monotonic() < deadline:
        if any(child.poll() is not None for child in children):
            raise RuntimeError("a NUT child stopped unexpectedly")
        # Register the device once. All later polls use the timer entry point.
        if db.execute("SELECT 1 FROM samples LIMIT 1").fetchone():
            ups_collect.collect("lab")
        else:
            history.record(db, args)
        row = ups_timeline.timeline(db, 2)[-1]
        state = row["error"] or (row["snapshot"] or {}).get("mode")
        if state == expected:
            return row
        time.sleep(0.5)
    raise TimeoutError("expected NUT state was not observed")


def exercise(folder: Path, children: list[subprocess.Popen]) -> dict:
    """Force stale data by pausing only the disposable dummy driver."""
    with (patch.object(ups_api, "DIRECTORY", folder),
          closing(ups_database.connect(folder / "lab.db", True)) as db):
        first = observe(db, "online", children)
        mapping = inventory.inspect()
        expected = [{"device": "lab", "state": "simulator"}]
        if mapping["devices"] != expected or mapping["result"] != "REVIEW":
            raise RuntimeError("simulator mistaken for a physical UPS")
        children[0].send_signal(signal.SIGSTOP)
        try:
            stale = observe(db, "driver_stale", children)
        finally:
            children[0].send_signal(signal.SIGCONT)
        restored = observe(db, "online", children)
        if stale["snapshot"] or "driver_stale" not in stale["events"]:
            raise RuntimeError("stale data were not isolated")
        if "communication_restored" not in restored["events"]:
            raise RuntimeError("missing recovery event")
        if first["snapshot"] != restored["snapshot"]:
            raise RuntimeError("inconsistent readings after recovery")
        return {"result": "PASS", "samples": len(ups_timeline.timeline(db)),
                "states": ["online", "driver_stale", "online"],
                "hardware": False, "inventory": "simulator"}


def run(root: Path, sample: Path | None) -> dict:
    """Use a private Debian directory tree without changing the host."""
    if os.geteuid() == 0:
        raise PermissionError("run the lab as an ordinary user")
    with tempfile.TemporaryDirectory() as name, ExitStack() as stack:
        folder = Path(name)
        port = setup(folder, sample)
        library = str(root / "lib/x86_64-linux-gnu")
        driver = start(stack, folder, library,
                       [str(root / "lib/nut/dummy-ups"), "-a", "lab"])
        server = start(stack, folder, library,
                       [str(root / "lib/nut/upsd"), "-4"])

        def client(name: str | None) -> list[str]:
            """Route both list and read operations to this lab only."""
            target = f"127.0.0.1:{port}"
            args = ["-l", target] if name is None else [f"lab@{target}"]
            return ["/usr/bin/env", f"LD_LIBRARY_PATH={library}",
                    str(root / "bin/upsc"), *args]

        with patch.object(ups, "command", side_effect=client):
            return exercise(folder, [driver, server])


def main() -> int:
    """Print a machine-readable lab outcome and always release children."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--prefix", type=Path, required=True,
                        help="Trusted Debian amd64 NUT tree ending in usr")
    parser.add_argument("--capture", type=Path, help="Saved online sample")
    parser.add_argument("--dry-run", action="store_true",
                        help="Describe the test without starting processes")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps({"loopback": True, "driver": "dummy-ups",
                          "prefix": str(args.prefix)}))
        return 0
    try:
        print(json.dumps(run(args.prefix.resolve(), args.capture)))
        return 0
    except (OSError, RuntimeError, ValueError, sqlite3.Error,
            subprocess.TimeoutExpired) as exc:
        logger.error("NUT lab failed ({})", type(exc).__name__)
        print(json.dumps({"result": "FAIL", "hardware": False}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
