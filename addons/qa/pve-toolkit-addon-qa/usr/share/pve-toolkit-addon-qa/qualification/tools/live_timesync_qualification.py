#!/usr/bin/python3
"""Legacy Time Sync qualification is held; pure historical projections only."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

PHASES = ("baseline", "after-reboot")
MODES = ("vmclock", "kvm", "hardware")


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
    """Refuse legacy qualification before native or workspace I/O."""
    raise ValueError("Legacy Time Sync qualification held")


def record_digest(record: dict[str, Any]) -> str:
    """Return the stable evidence digest excluding its self-digest field."""
    clean = dict(record)
    clean.pop("evidence_sha256", None)
    payload = json.dumps(clean, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def load_baseline(path: Path | None) -> dict[str, Any] | None:
    """Refuse legacy qualification before native or workspace I/O."""
    raise ValueError("Legacy Time Sync qualification held")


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
    """Refuse legacy qualification before native or workspace I/O."""
    raise ValueError("Legacy Time Sync qualification held")


def build_parser() -> argparse.ArgumentParser:
    """Create the Time Sync live qualification command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=PHASES, required=True)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--vm", action="append", type=guest_expectation, default=[], required=True)
    parser.add_argument("--output", type=Path)
    return parser


def main() -> int:
    """Report held legacy qualification without reading or writing evidence."""
    build_parser().parse_args()
    print(json.dumps({"ok": False, "state": "qualification-held",
                      "native_verified": False, "publication_allowed": False,
                      "errors": ["Legacy Time Sync qualification held"]},
                     sort_keys=True))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
