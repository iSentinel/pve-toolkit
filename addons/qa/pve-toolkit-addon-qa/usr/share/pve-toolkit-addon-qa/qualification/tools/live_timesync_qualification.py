#!/usr/bin/python3
"""Collect read-only host/guest Time Sync release-candidate evidence."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
from typing import Any

PHASES = ("baseline", "after-reboot")
MODES = ("vmclock", "kvm", "hardware")


def load_preflight():
    """Import the sibling atomic-write helper without relying on sys.path."""
    path = Path(__file__).with_name("live_rc_preflight.py")
    spec = importlib.util.spec_from_file_location("pve_toolkit_live_rc_preflight", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load preflight helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PREFLIGHT = load_preflight()


def guest_expectation(value: str) -> tuple[int, str]:
    """Parse VMID:mode into a validated guest expectation tuple."""
    vmid_text, sep, mode = value.partition(":")
    if not sep or not vmid_text.isdigit() or mode not in MODES:
        raise argparse.ArgumentTypeError("--vm must use VMID:vmclock|kvm|hardware")
    return int(vmid_text), mode


def inspection_code(vmids: list[int]) -> str:
    """Return a read-only installed-package inspection program for one host."""
    return (
        "import json\n"
        "from pve_toolkit_timesync.host_time import inspect_host\n"
        "from pve_toolkit_timesync.capabilities import inspect_capabilities\n"
        "from pve_toolkit_timesync.guest_time import inspect_vm\n"
        f"vmids={vmids!r}\n"
        "guests=[]\n"
        "for vmid in vmids:\n"
        "  try: guests.append(inspect_vm(vmid))\n"
        "  except Exception as exc: guests.append({'vmid': vmid, 'inspection_error': str(exc), 'sync_healthy': False})\n"
        "print(json.dumps({'host': inspect_host(), 'capabilities': inspect_capabilities(), 'guests': guests}))\n"
    )


def run_inspection(vmids: list[int]) -> dict[str, Any]:
    """Run installed Time Sync read-only host and guest inspection."""
    command = ["python3", "-c", inspection_code(vmids)]
    result = subprocess.run(command, text=True, capture_output=True, check=False, timeout=30)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
        raise RuntimeError(f"Time Sync inspection failed: {detail}")
    data = json.loads(result.stdout)
    if not isinstance(data, dict):
        raise RuntimeError("Time Sync inspection did not return one JSON object")
    service = subprocess.run(
        ["systemctl", "is-active", "pve-toolkit-timesyncd.service"],
        text=True, capture_output=True, check=False,
     timeout=30)
    data["daemon_active"] = service.stdout.strip() == "active"
    return data


def record_digest(record: dict[str, Any]) -> str:
    """Return the stable evidence digest excluding its self-digest field."""
    clean = dict(record)
    clean.pop("evidence_sha256", None)
    payload = json.dumps(clean, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def load_baseline(path: Path | None) -> dict[str, Any] | None:
    """Load and verify optional Time Sync baseline evidence."""
    if path is None:
        return None
    data = json.loads(path.read_text())
    if data.get("evidence_sha256") != record_digest(data):
        raise ValueError("Time Sync baseline evidence digest is invalid")
    if data.get("phase") != "baseline":
        raise ValueError("Time Sync reference evidence is not a baseline")
    return data


def host_errors(data: dict[str, Any]) -> list[str]:
    """Return Time Sync host health failures."""
    host = data.get("host") or {}
    errors = []
    if not data.get("daemon_active"):
        errors.append("pve-toolkit-timesyncd.service is not active")
    if not host.get("chrony_active"):
        errors.append("chrony is not active on the Proxmox host")
    if not host.get("ntp_synchronized"):
        errors.append("Proxmox host is not NTP synchronized")
    return errors


def guest_errors(data: dict[str, Any], expected: dict[int, str]) -> list[str]:
    """Return guest mode/synchronization failures for requested VMIDs."""
    rows = {int(row.get("vmid") or 0): row for row in data.get("guests") or []}
    errors = []
    for vmid, mode in expected.items():
        row = rows.get(vmid)
        if not row:
            errors.append(f"VM {vmid} inspection is missing")
            continue
        if row.get("inspection_error"):
            errors.append(f"VM {vmid} inspection failed: {row['inspection_error']}")
        if row.get("selected_mode") != mode:
            errors.append(f"VM {vmid} expected mode {mode}, observed {row.get('selected_mode')}")
        if not row.get("sync_healthy"):
            errors.append(f"VM {vmid} time synchronization is not healthy")
    return errors


def stable_state(data: dict[str, Any], expected: dict[int, str]) -> dict[str, Any]:
    """Return reboot-stable host/guest Time Sync identity and selected modes."""
    guests = {int(row.get("vmid") or 0): row for row in data.get("guests") or []}
    selected = {str(vmid): guests.get(vmid, {}).get("selected_mode") for vmid in sorted(expected)}
    phcs = []
    for row in (data.get("capabilities") or {}).get("hardware_phcs") or []:
        phcs.append({"pci": row.get("pci"), "clock_name": row.get("clock_name"), "virtual": row.get("virtual")})
    return {"guests": selected, "hardware_phcs": sorted(phcs, key=lambda row: (str(row["pci"]), str(row["clock_name"])))}


def collect(args: argparse.Namespace) -> dict[str, Any]:
    """Collect one host/guest Time Sync evidence record."""
    expected = dict(args.vm)
    data = run_inspection(sorted(expected))
    baseline = load_baseline(args.baseline)
    errors = host_errors(data) + guest_errors(data, expected)
    stable = stable_state(data, expected)
    if args.phase != "baseline" and baseline is None:
        errors.append("baseline evidence is required for after-reboot")
    elif baseline is not None and stable != baseline.get("stable_state"):
        errors.append("Time Sync host/guest stable state differs from baseline")
    record = {
        "schema": 1, "phase": args.phase, "ok": not errors, "errors": errors,
        "expected_guests": {str(key): value for key, value in expected.items()},
        "inspection": data, "stable_state": stable,
        "baseline_sha256": str((baseline or {}).get("evidence_sha256") or ""),
    }
    record["evidence_sha256"] = record_digest(record)
    return record


def build_parser() -> argparse.ArgumentParser:
    """Create the Time Sync live qualification command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=PHASES, required=True)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--vm", action="append", type=guest_expectation, default=[], required=True)
    parser.add_argument("--output", type=Path)
    return parser


def main() -> int:
    """Collect one read-only Time Sync evidence record."""
    args = build_parser().parse_args()
    try:
        record = collect(args)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        record = {"schema": 1, "phase": args.phase, "ok": False, "errors": [str(exc)]}
    payload = json.dumps(record, indent=2, sort_keys=True) + "\n"
    if args.output:
        PREFLIGHT.atomic_write(args.output, payload)
    print(payload, end="")
    return 0 if record.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
