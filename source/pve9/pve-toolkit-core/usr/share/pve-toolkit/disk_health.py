#!/usr/bin/env python3
"""Show the health history of the local disks of a node.

The service smartd of Proxmox VE reads every disk each 30 minutes and adds one
line to a file in ``/var/lib/smartmontools``. This tool only reads these
files. It starts no self-test, sends no command to a disk and changes nothing.

Usage::

    disk_health.py list                    # all disks, changes of 30 days
    disk_health.py list --days 7           # changes of the last 7 days
    disk_health.py readings --disk ID      # readings of one disk for charts
    disk_health.py readings --disk ID --days 365

``ID`` is the value ``id`` of a disk in the answer of ``list``.

The answer is one JSON object on standard output. Exit status: 0 for an
answer, 1 if the data could not be read (the answer then has ``"ok": false``
and ``"error"``), 2 for wrong arguments.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from loguru import logger

LOG_DIR = Path("/var/lib/smartmontools")
LOG_NAME = re.compile(
    r"attrlog\.(?P<id>[A-Za-z0-9_-]{1,200}\.(?P<protocol>ata|scsi|nvme))\.csv"
)
DISK_ID = re.compile(r"[A-Za-z0-9_-]{1,200}\.(?:ata|scsi|nvme)")

# Limits that keep one request short on a node with many or old files.
MAX_DISKS = 64
LIST_BYTES = 2 * 1024 * 1024
HISTORY_BYTES = 16 * 1024 * 1024
MAX_POINTS = 300
MAX_DAYS = 366
COMMAND_TIMEOUT = 5

# smartd reads a disk every 30 minutes. After this time without a new line
# the last reading is called old.
STALE_SECONDS = 2 * 3600

# Wear of 90 % and more gives a warning.
WEAR_WARNING = 90

# Values that only grow on a healthy disk. A lower value than before means
# that the disk or its counter was replaced.
COUNTERS = (
    "media_errors",
    "reallocated",
    "crc_errors",
    "non_medium_errors",
    "power_on_hours",
    "unsafe_shutdowns",
    "written_bytes",
)

# SATA: attribute number -> name. The raw value of these attributes is a
# plain count on all common disks. Wear has no common number, so it is not
# taken from these files.
ATA_COUNTS = {5: "reallocated", 197: "pending", 198: "media_errors", 199: "crc_errors"}
ATA_TEMPERATURES = (194, 190)

# NVMe: name in the file -> name in the answer.
NVME_NAMES = {
    "temperature": "temperature",
    "percentage-used": "wear_used",
    "available-spare": "spare",
    "available-spare-threshold": "spare_threshold",
    "critical-warning": "critical_warning",
    "media-errors": "media_errors",
    "power-on-hours": "power_on_hours",
    "unsafe-shutdowns": "unsafe_shutdowns",
}
# One NVMe data unit is 1000 blocks of 512 bytes.
NVME_UNIT_BYTES = 512000

SCSI_ERRORS = ("read-total-unc-errors", "write-total-unc-errors", "verify-total-unc-errors")


def sanitize(text: str) -> str:
    """Replace every character that smartd does not keep in a file name."""
    return re.sub(r"[^A-Za-z0-9]", "_", text.strip())


def run(command: list[str]) -> str | None:
    """Return the output of a short command, or None if it did not answer."""
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, timeout=COMMAND_TIMEOUT, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip()


def source_state(log_dir: Path) -> dict[str, Any]:
    """Say whether smartd runs here, so that an empty list has a reason."""
    return {
        "service": run(["systemctl", "is-active", "smartmontools.service"]) or "unknown",
        "virtualization": run(["systemd-detect-virt"]) or "unknown",
        "log_dir": log_dir.is_dir(),
    }


def is_local(row: dict[str, Any]) -> bool:
    """Tell a disk of this node from a volume of a storage system."""
    name = str(row.get("name") or "")
    if row.get("type") != "disk" or row.get("tran") in ("iscsi", "fc"):
        return False
    if name.startswith("nvme"):
        controller = re.match(r"nvme\d+", name)
        transport = Path(f"/sys/class/nvme/{controller.group(0)}/transport")
        try:
            return transport.read_text().strip() == "pcie"
        except OSError:
            return True
    return bool(re.fullmatch(r"(?:sd|hd|vd|xvd)[a-z]+", name))


def local_disks() -> list[dict[str, str]] | None:
    """List the disks that are connected now, or None if lsblk failed."""
    out = run(["lsblk", "-J", "-d", "-n", "-o", "NAME,MODEL,SERIAL,TRAN,TYPE"])
    try:
        rows = json.loads(out or "")["blockdevices"]
    except (ValueError, KeyError, TypeError):
        return None
    return [
        {
            "device": str(row["name"]),
            "model": str(row.get("model") or "").strip(),
            "serial": str(row.get("serial") or "").strip(),
        }
        for row in rows
        if is_local(row)
    ]


def split_id(disk_id: str) -> tuple[str, str, str]:
    """Split the name of a file into model, serial number and disk type.

    smartd writes MODEL-SERIAL for SATA and NVMe (NVMe may add ``-n1`` for
    one namespace) and VENDOR-MODEL-SERIAL for SAS.
    """
    name, protocol = disk_id.rsplit(".", 1)
    parts = name.split("-")
    if protocol == "nvme" and len(parts) > 2 and re.fullmatch(r"n\d+", parts[-1]):
        parts.pop()
    if protocol == "scsi" and len(parts) > 2:
        parts = [parts[0] + " " + parts[1], *parts[2:]]
    return parts[0], "-".join(parts[1:]), protocol


def read_tail(path: Path, limit: int) -> tuple[list[str], bool]:
    """Read the last lines of a file, at most ``limit`` bytes.

    Returns the complete lines and whether older lines were left out.
    A link is refused: the folder must hold plain files only.
    """
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        cut = size > limit
        if cut:
            stream.seek(size - limit)
        lines = stream.read(limit).decode("ascii", "replace").split("\n")
    # The first line after a cut is only a part of a line.
    return (lines[1:] if cut else lines), cut


def parse_time(text: str) -> float | None:
    """Turn "2026-12-27 07:30:00" in the local time of the node into seconds."""
    try:
        return time.mktime(time.strptime(text, "%Y-%m-%d %H:%M:%S"))
    except (ValueError, OverflowError):
        return None


def ata_values(fields: list[list[str]]) -> dict[str, float]:
    """Pick the known values of a SATA disk. A field is number;value;raw."""
    raw = {int(f[0]): int(f[2]) for f in fields if len(f) >= 3}
    values: dict[str, float] = {
        name: raw[number] for number, name in ATA_COUNTS.items() if number in raw
    }
    for number in ATA_TEMPERATURES:
        if number in raw:
            # The lowest byte is the temperature now, in degrees Celsius.
            values["temperature"] = raw[number] & 0xFF
            break
    return values


def named_values(fields: list[list[str]], protocol: str) -> dict[str, float]:
    """Pick the known values of a SAS or NVMe disk. A field is name;value."""
    raw = {f[0]: float(f[1]) for f in fields if len(f) >= 2}
    if not all(math.isfinite(value) for value in raw.values()):
        raise ValueError("not a number")
    if protocol == "nvme":
        values = {new: raw[old] for old, new in NVME_NAMES.items() if old in raw}
        if "data-units-written" in raw:
            values["written_bytes"] = raw["data-units-written"] * NVME_UNIT_BYTES
        return values
    values = {k: raw[k] for k in ("temperature",) if k in raw}
    if "non-medium-errors" in raw:
        values["non_medium_errors"] = raw["non-medium-errors"]
    found = [raw[name] for name in SCSI_ERRORS if name in raw]
    if found:
        values["media_errors"] = sum(found)
    return values


def parse_line(line: str, protocol: str) -> dict[str, float] | None:
    """Read one line of smartd.

    Returns None for a damaged line. A line without any known value is
    damaged too: it must not count as a fresh reading without problems.
    """
    parts = line.split("\t")
    moment = parse_time(parts[0].rstrip(";"))
    if moment is None:
        return None
    fields = [part.split(";") for part in parts[1:] if part]
    try:
        values = ata_values(fields) if protocol == "ata" else named_values(fields, protocol)
    except ValueError:
        return None
    return {"time": moment, **values} if values else None


def read_samples(path: Path, protocol: str, since: float, limit: int) -> dict[str, Any]:
    """Read the readings of one disk that are not older than ``since``."""
    lines, cut = read_tail(path, limit)
    parsed = [parse_line(line, protocol) for line in lines if line.strip()]
    samples = [row for row in parsed if row and row["time"] >= since]
    samples.sort(key=lambda row: row["time"])
    # Lines are missing if the cut removed some that belong to the period.
    truncated = cut and (not samples or len(samples) == len(parsed))
    # Damaged lines at the end hide the newest state of the disk.
    readable = [index for index, row in enumerate(parsed) if row]
    damaged_at_end = len(parsed) - 1 - readable[-1] if readable else len(parsed)
    return {
        "samples": samples,
        "truncated": truncated,
        "damaged": parsed.count(None),
        "damaged_at_end": damaged_at_end,
    }


def find_resets(samples: list[dict[str, float]]) -> list[dict[str, Any]]:
    """Find counters that went down, the sign of a replaced disk or counter."""
    resets: dict[str, float] = {}
    for before, after in zip(samples, samples[1:]):
        for name in COUNTERS:
            if name in before and name in after and after[name] < before[name]:
                resets[name] = after["time"]
    return [{"metric": name, "time": moment} for name, moment in sorted(resets.items())]


def error_problems(disk: dict[str, Any]) -> list[tuple[str, str]]:
    """Name the problems that the error counters of a disk show."""
    latest, change = disk["latest"], disk["change"]

    def grew(*names: str) -> bool:
        return any(change.get(name, 0) > 0 for name in names)

    def present(*names: str) -> bool:
        return any(latest.get(name, 0) > 0 for name in names)

    surface = ("media_errors", "reallocated")
    link = ("crc_errors", "non_medium_errors")
    checks = [
        ("errors_grew", "warning", grew(*surface)),
        ("link_errors_grew", "warning", grew(*link)),
        ("pending", "warning", present("pending")),
        ("errors_old", "info", present(*surface, *link) and not grew(*surface, *link)),
    ]
    return [(code, severity) for code, severity, wanted in checks if wanted]


def evidence_problems(disk: dict[str, Any], now: float) -> list[tuple[str, str]]:
    """Name what keeps the data of a disk from being complete and fresh."""
    stale = disk["present"] is not False and now - disk["last_time"] > STALE_SECONDS
    checks = [
        ("no_recent_reading", "unknown", stale),
        ("latest_damaged", "unknown", disk["damaged_at_end"] > 0),
        ("values_missing", "unknown", bool(disk["lost_values"])),
        ("file_cut", "unknown", disk["truncated"]),
        ("connection_unknown", "unknown", disk["present"] is None),
        ("counter_reset", "info", bool(disk["resets"])),
        ("not_connected", "info", disk["present"] is False),
    ]
    return [(code, severity) for code, severity, wanted in checks if wanted]


def find_problems(disk: dict[str, Any], now: float) -> list[dict[str, str]]:
    """Name what is wrong with a disk. Each entry has a code and a severity.

    Missing evidence gives "unknown". It never removes a warning or a
    critical problem that the readings show.
    """
    latest = disk["latest"]
    spare_low = "spare" in latest and latest["spare"] < latest.get("spare_threshold", 0)
    checks = [
        ("critical_warning", "critical", latest.get("critical_warning", 0) != 0),
        ("spare_low", "critical", spare_low),
        ("wear_high", "warning", latest.get("wear_used", 0) >= WEAR_WARNING),
    ]
    found = [(code, severity) for code, severity, wanted in checks if wanted]
    found += error_problems(disk) + evidence_problems(disk, now)
    return [{"code": code, "severity": severity} for code, severity in found]


def summarize(disk_id: str, data: dict[str, Any], now: float) -> dict[str, Any] | None:
    """Build the list entry of one disk, or None if it has no reading."""
    samples = data["samples"]
    if not samples:
        return None
    model, serial, protocol = split_id(disk_id)
    first, last = samples[0], samples[-1]
    latest = {name: value for name, value in last.items() if name != "time"}
    change = {
        name: latest[name] - first[name]
        for name in (*COUNTERS, "wear_used")
        if name in latest and name in first
    }
    temperatures = [row["temperature"] for row in samples if "temperature" in row]
    # Values of the reading before that the last reading does not have.
    before = samples[-2] if len(samples) > 1 else {}
    lost = sorted(set(before) - set(last))
    return {
        "id": disk_id,
        "protocol": protocol,
        "model": model.replace("_", " ").strip(),
        "serial": serial,
        "first_time": first["time"],
        "last_time": last["time"],
        "samples": len(samples),
        "latest": latest,
        "change": change,
        "temperature_max": max(temperatures) if temperatures else None,
        "resets": find_resets(samples),
        "truncated": data["truncated"],
        "damaged_lines": data["damaged"],
        "damaged_at_end": data["damaged_at_end"],
        "lost_values": lost,
    }


def log_files(log_dir: Path) -> list[tuple[str, str, Path]]:
    """List the files of smartd as (disk id, disk type, path), sorted."""
    found = []
    try:
        names = sorted(os.listdir(log_dir))
    except OSError:
        return []
    for name in names:
        match = LOG_NAME.fullmatch(name)
        if match:
            found.append((match["id"], match["protocol"], log_dir / name))
    return found


def attach_devices(disks: list[dict[str, Any]], connected: list[dict[str, str]] | None) -> None:
    """Add the device name to each disk that is connected now.

    A disk is found by its serial number. Without a list of connected disks
    nobody knows whether a disk is there: "present" is then None.
    """
    for disk in disks:
        if connected is None:
            disk.update(present=None, devices=[])
            continue
        names = [
            row["device"]
            for row in connected
            if row["serial"] and sanitize(row["serial"]) == disk["serial"]
        ]
        disk.update(present=bool(names), devices=names)


def without_history(
    disks: list[dict[str, Any]], connected: list[dict[str, str]] | None
) -> list[dict[str, str]]:
    """List the connected disks that have no file of smartd."""
    known = {name for disk in disks for name in disk["devices"]}
    return [row for row in connected or [] if row["device"] not in known]


def list_disks(log_dir: Path, days: int) -> dict[str, Any]:
    """Answer of "list": every disk with its last reading and its changes."""
    now = time.time()
    files = log_files(log_dir)
    disks, unreadable = [], 0
    for disk_id, protocol, path in files[:MAX_DISKS]:
        try:
            data = read_samples(path, protocol, now - days * 86400, LIST_BYTES)
        except OSError as error:
            logger.warning("Cannot read {}: {}", path.name, error)
            unreadable += 1
            continue
        entry = summarize(disk_id, data, now)
        if entry:
            disks.append(entry)
        elif data["damaged"]:
            # Only damaged lines: the file tells nothing about its disk.
            unreadable += 1
    connected = local_disks()
    attach_devices(disks, connected)
    for disk in disks:
        disk["problems"] = find_problems(disk, now)
    return {
        "ok": True,
        "schema": 1,
        "node": socket.gethostname().split(".")[0],
        "sampled_at": int(now),
        "days": days,
        "source": source_state(log_dir),
        "disks": disks,
        "without_history": without_history(disks, connected),
        "connected_known": connected is not None,
        "truncated": len(files) > MAX_DISKS,
        "unreadable": unreadable,
    }


def thin_out(samples: list[dict[str, float]], limit: int) -> list[dict[str, float]]:
    """Keep at most ``limit`` readings: the last one of each equal time span."""
    if len(samples) <= limit:
        return samples
    start, end = samples[0]["time"], samples[-1]["time"]
    span = (end - start) / limit or 1
    kept: dict[int, dict[str, float]] = {}
    for row in samples:
        kept[min(limit - 1, int((row["time"] - start) / span))] = row
    return [kept[key] for key in sorted(kept)]


def disk_history(log_dir: Path, disk_id: str, days: int) -> dict[str, Any]:
    """Answer of "readings": the readings of one disk for charts."""
    files = {found: (protocol, path) for found, protocol, path in log_files(log_dir)}
    if disk_id not in files:
        raise ValueError("No history for this disk")
    protocol, path = files[disk_id]
    data = read_samples(path, protocol, time.time() - days * 86400, HISTORY_BYTES)
    return {
        "ok": True,
        "schema": 1,
        "disk": disk_id,
        "days": days,
        "points": thin_out(data["samples"], MAX_POINTS),
        "samples": len(data["samples"]),
        "resets": find_resets(data["samples"]),
        "truncated": data["truncated"],
    }


def disk_id_type(value: str) -> str:
    """Check the value of --disk."""
    if not DISK_ID.fullmatch(value):
        raise argparse.ArgumentTypeError("not a disk id of the list")
    return value


def days_type(value: str) -> int:
    """Check the value of --days."""
    days = int(value)
    if not 1 <= days <= MAX_DAYS:
        raise argparse.ArgumentTypeError(f"must be from 1 to {MAX_DAYS}")
    return days


def build_parser() -> argparse.ArgumentParser:
    """Describe the command line."""
    parser = argparse.ArgumentParser(
        description="Show the health history of local disks from the files of smartd. "
        "The tool only reads.",
    )
    parser.add_argument(
        "--log-dir", type=Path, default=LOG_DIR, help="folder with the files of smartd"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="all disks with their changes")
    history = commands.add_parser("readings", help="readings of one disk for charts")
    history.add_argument("--disk", type=disk_id_type, required=True, help="id from the list")
    for command in (listing, history):
        command.add_argument(
            "--days", type=days_type, default=30, help="period in days (default: 30)"
        )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one command and print its answer as JSON."""
    logger.remove()
    logger.add(sys.stderr, format="{level}: {message}", level="WARNING")
    args = build_parser().parse_args(argv)
    try:
        if args.command == "list":
            answer = list_disks(args.log_dir, args.days)
        else:
            answer = disk_history(args.log_dir, args.disk, args.days)
    except (OSError, ValueError) as error:
        print(json.dumps({"ok": False, "error": str(error)}))
        return 1
    print(json.dumps(answer, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
