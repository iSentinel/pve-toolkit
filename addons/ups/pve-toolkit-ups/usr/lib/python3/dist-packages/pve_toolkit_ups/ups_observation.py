"""Inspect local NUT devices or simulate one UPS without sending commands."""

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import selectors
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from loguru import logger

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
# One NUT status flag, such as "OL" or "DISCHRG".
FLAG = re.compile(r"[A-Z0-9_]{1,32}")
# Most status flags one reading may carry. The history reader uses the
# same limit, so a reading that is saved can always be read back.
MAX_FLAGS = 32
LIMIT = 65536
TIMEOUT = 5
SCENARIOS = {
    "online": ("OL", 100, 2700, 230),
    "battery": ("OB DISCHRG", 65, 1200, 0),
    "low": ("OB LB DISCHRG", 8, 90, 0),
    "calibration": ("OB CAL", 80, 1500, 230),
    "recovery": ("OL CHRG", 30, 600, 231),
    "overload": ("OL OVER", 95, 300, 229),
}
METRICS = {
    "battery.charge": ("charge_percent", 100),
    "battery.runtime": ("runtime_seconds", 2**31 - 1),
    "ups.load": ("load_percent", 1000),
    "input.voltage": ("input_volts", 10000),
    "output.voltage": ("output_volts", 10000),
}


# Fields that tell one physical UPS from another. NUT 2.8 uses the
# "device." names, older drivers the "ups." names. Their values are only
# used to build a fingerprint and are never stored or shown as text.
# A stored owner fingerprint: format, key and hash in hex. The prefix
# "unverified:" marks an owner enrolled without a serial number; "none"
# then means the driver reported no maker or model either.
_HASH = r"v1:[0-9a-f]{32}:[0-9a-f]{64}"
FINGERPRINT = re.compile(rf"{_HASH}|unverified:(?:{_HASH}|none)")
IDENTITY = (("device.mfr", "ups.mfr"), ("device.model", "ups.model"),
            ("device.serial", "ups.serial"))


def command(name: str | None) -> list[str]:
    """Restrict queries to a named local UPS or the local device list."""
    if name is None:
        return ["/usr/bin/upsc", "-l", "127.0.0.1"]
    if not NAME.fullmatch(name):
        raise ValueError("invalid local UPS name")
    return ["/usr/bin/upsc", f"{name}@127.0.0.1"]


class DriverUnavailable(ValueError):
    """The driver is starting or NUT has rejected old data."""

    def __init__(self, reason: str) -> None:
        """Expose only stable status codes, never the client's raw text."""
        self.reason = reason
        super().__init__(reason)


def remaining(deadline: float) -> float:
    """Stop an overdue client before consuming any further output."""
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("NUT deadline exceeded")
    return seconds


def stop_process(proc: subprocess.Popen) -> None:
    """Reap the client and stop its isolated group on error."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=2)


def read_client(proc: subprocess.Popen, deadline: float) -> bytes:
    """Drain both pipes within a shared byte limit and monotonic deadline."""
    output, errors = bytearray(), bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ, output)
        selector.register(proc.stderr, selectors.EVENT_READ, errors)
        while selector.get_map():
            ready = selector.select(remaining(deadline))
            if not ready:
                raise TimeoutError("NUT client timed out")
            for key, _ in ready:
                left = LIMIT - len(output) - len(errors)
                chunk = os.read(key.fd, min(8192, left + 1))
                if not chunk:
                    selector.unregister(key.fd)
                elif len(chunk) > left:
                    raise ValueError("NUT response limit exceeded")
                else:
                    key.data.extend(chunk)
    if proc.wait(timeout=remaining(deadline)):
        if b"Error: Driver not connected" in errors.splitlines():
            raise DriverUnavailable("driver_disconnected")
        if b"Error: Data stale" in errors.splitlines():
            raise DriverUnavailable("driver_stale")
        raise ValueError("local NUT query failed")
    return bytes(output)


def run_client(args: list[str], end: float) -> bytes:
    """Run one upsc command before a deadline and return its output."""
    remaining(end)
    with subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        env={"LC_ALL": "C"},
    ) as proc:
        try:
            return read_client(proc, end)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            stop_process(proc)
            raise


def query(name: str | None, *, deadline: float | None = None) -> bytes:
    """Limit the time and output of the read-only client."""
    end = time.monotonic() + TIMEOUT
    if deadline is not None:
        end = min(end, deadline)
    return run_client(command(name), end)


def devices(data: bytes) -> list[str]:
    """Reject ambiguous device lists and names that cannot be queried."""
    names = data.decode("utf-8").splitlines()
    if len(names) != len(set(names)) or any(
        not NAME.fullmatch(name) for name in names
    ):
        raise ValueError("invalid local UPS list")
    return sorted(names)


def fields(data: bytes) -> dict[str, str]:
    """Keep only measurements and status, excluding serials and settings."""
    result = {}
    for line in data.decode("utf-8").split("\n"):
        if not line.strip():
            continue
        key, separator, value = line.partition(":")
        if not separator or not key:
            raise ValueError("invalid NUT response")
        if key != "ups.status" and key not in METRICS:
            continue
        if key in result:
            raise ValueError("duplicate UPS field")
        result[key] = value.strip()
    return result


def identity(data: bytes) -> list[str] | None:
    """Return maker, model and serial number, or None if none is given.

    A missing field is an empty string, so the list always has three
    entries. A field given twice, or old and new names with different
    values, is refused. The result is private: pass it only to a
    fingerprint.
    """
    values = {}
    for line in data.decode("utf-8").split("\n"):
        key, separator, value = line.partition(":")
        if separator and any(key in names for names in IDENTITY):
            if key in values:
                raise ValueError("duplicate UPS identity field")
            values[key] = value.strip()
    found = []
    for names in IDENTITY:
        given = {values[name] for name in names if values.get(name)}
        if len(given) > 1:
            raise ValueError("conflicting UPS identity fields")
        found.append(given.pop() if given else "")
    return found if any(found) else None


class DeviceChanged(Exception):
    """The UPS answering to a name is not the one the history belongs to.

    This is not a ValueError on purpose: it must never be saved as an
    ordinary missing reading.
    """


def fingerprint(found: list[str], salt: bytes | None = None) -> str:
    """Turn maker, model and serial into a keyed hash that hides them.

    A new random key is made for each history, so the same UPS gives
    different fingerprints in different histories and the stored value
    does not show the serial number. The key is stored next to the hash,
    so this does not stop someone who can read the file from testing
    guessed serial numbers; the private folder is what protects it.
    """
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hmac.new(salt, json.dumps(found).encode(), hashlib.sha256)
    return f"v1:{salt.hex()}:{digest.hexdigest()}"


def owner_fingerprint(found: list[str] | None, unverified: bool) -> str:
    """Choose the fingerprint to store at enrollment.

    Two units of the same model can only be told apart by the serial
    number, so enrollment without one is refused unless unverified is
    set. The history then carries an "identity_unverified" finding.
    """
    if found and found[2]:
        return fingerprint(found)
    if not unverified:
        raise ValueError("UPS reports no serial number")
    return "unverified:" + (fingerprint(found) if found else "none")


def check_identity(data: bytes, stored: str) -> None:
    """Raise DeviceChanged unless data comes from the enrolled UPS.

    stored must already match FINGERPRINT.
    """
    found = identity(data)
    expected = stored.removeprefix("unverified:")
    if expected == "none" or found is None:
        same = expected == "none" and found is None
    else:
        salt = bytes.fromhex(expected.split(":")[1])
        same = hmac.compare_digest(expected, fingerprint(found, salt))
    if not same:
        raise DeviceChanged("a different UPS answers to this name")


def measurements(values: dict[str, str]) -> dict[str, float | None]:
    """Keep missing measurements distinct from a measured zero."""
    result = {}
    for key, (label, maximum) in METRICS.items():
        raw = values.get(key)
        if raw is None:
            result[label] = None
            continue
        if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,9})?", raw):
            raise ValueError("invalid UPS measurement")
        number = float(raw)
        if number > maximum:
            raise ValueError("UPS measurement out of range")
        result[label] = number
    return result


def snapshot(data: bytes) -> dict:
    """Report the UPS mode without inferring a power outage."""
    values = fields(data)
    flags = values.get("ups.status", "").split()
    if not flags or any(not FLAG.fullmatch(f) for f in flags):
        raise ValueError("missing or invalid UPS status")
    if len(flags) > MAX_FLAGS:
        raise ValueError("too many UPS status flags")
    codes = set(flags)
    if "WAIT" in codes:
        raise DriverUnavailable("driver_starting")
    if "STALE" in codes:
        raise DriverUnavailable("driver_stale")
    if {"OL", "OB"} <= codes or len(codes) != len(flags):
        raise ValueError("ambiguous UPS status")
    mode = "unknown"
    if "OFF" in codes:
        mode = "off"
    elif "BYPASS" in codes:
        mode = "bypass"
    elif "OB" in codes:
        mode = "battery"
    elif "OL" in codes:
        mode = "online"
    return {
        "mode": mode,
        "flags": sorted(codes),
        "calibrating": "CAL" in codes,
        "low_battery": "LB" in codes,
        **measurements(values),
    }


def enrolled_snapshot(data: bytes, stored: str) -> dict:
    """Return a usable reading from the enrolled device only.

    On startup a driver may give just WAIT or STALE and no serial.
    An unavailable reading without a serial cannot establish a swap.
    A different serial still blocks, even during startup.
    """
    try:
        check_identity(data, stored)
    except DeviceChanged:
        found = identity(data)
        if not found or not found[2]:
            # A usable answer missing the enrolled identity still blocks.
            snapshot(data)
        raise
    return snapshot(data)


def simulate(scenario: str) -> bytes:
    """Send synthetic values through the same parser as local readings."""
    status, charge, runtime, volts = SCENARIOS[scenario]
    load = 115 if scenario == "overload" else 35
    return (
        f"ups.status: {status}\n"
        f"battery.charge: {charge}\n"
        f"battery.runtime: {runtime}\n"
        f"ups.load: {load}\n"
        f"input.voltage: {volts}\n"
        "output.voltage: 230\n"
    ).encode()


def replay(path: Path) -> dict:
    """Read a saved upsc or commented DDL sample without executing it."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular capture file")
    try:
        with path.open("rb") as stream:
            data = stream.read(LIMIT + 1)
    except OSError as exc:
        raise ValueError("cannot read saved capture") from exc
    if len(data) > LIMIT:
        raise ValueError("capture exceeds size limit")
    lines = (line for line in data.splitlines()
             if not line.lstrip().startswith(b"#"))
    return snapshot(b"\n".join(lines))


def arguments() -> argparse.Namespace:
    """Require an explicit choice before starting a local client."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--list", action="store_true", help="List local UPSs")
    source.add_argument("--ups", metavar="NAME", help="Read one local UPS")
    source.add_argument("--capture", type=Path,
                        help="Read a saved upsc or DDL sample offline")
    source.add_argument("--simulate", choices=SCENARIOS, help="Run offline")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show the planned command without running it")
    return parser.parse_args()


def failure_reason(error: Exception) -> str:
    """Give the operator a useful reason without printing client output."""
    if isinstance(error, FileNotFoundError):
        return "upsc is missing at /usr/bin/upsc"
    if isinstance(error, (TimeoutError, subprocess.TimeoutExpired)):
        return "local NUT query timed out"
    if isinstance(error, UnicodeError):
        return "invalid NUT response encoding"
    if isinstance(error, ValueError):
        return str(error)
    return "cannot run the local NUT client"


def main() -> int:
    """Write one JSON report without exposing client errors or raw data."""
    args = arguments()
    offline = args.simulate or args.capture
    report = {
        "schema": "ups-observation-v1",
        "source": "simulator" if args.simulate else "nut-local",
        "dry_run": args.dry_run,
        "scenario": args.simulate,
        "device": args.ups,
    }
    if args.capture:
        report["source"] = "offline-capture"
    try:
        if args.dry_run:
            report["command"] = None if offline else command(args.ups)
        elif args.capture:
            report["snapshot"] = replay(args.capture)
        elif args.list:
            report["devices"] = devices(query(None))
        elif args.simulate:
            report["snapshot"] = snapshot(simulate(args.simulate))
        else:
            report["snapshot"] = snapshot(query(args.ups))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        reason = failure_reason(exc)
        logger.error("UPS observation failed ({})", reason)
        print(json.dumps({"schema": report["schema"], "result": "FAIL",
                          "error": reason}))
        return 1
    report["reported_at"] = datetime.now(timezone.utc).isoformat()
    print(json.dumps({"result": "PASS", **report}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
