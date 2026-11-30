#!/usr/bin/python3
"""Collect and compare read-only SR-IOV release-candidate evidence."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
from typing import Any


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
PHASES = ("baseline", "after-reboot")


def run_status() -> dict[str, Any]:
    """Run the existing read-only pve-toolkit-sriovctl status command and decode JSON."""
    result = subprocess.run(["pve-toolkit-sriovctl", "status"], text=True, capture_output=True, check=False, timeout=30)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
        raise RuntimeError(f"pve-toolkit-sriovctl status failed: {detail}")
    data = json.loads(result.stdout)
    if not isinstance(data, dict):
        raise RuntimeError("pve-toolkit-sriovctl status did not return one JSON object")
    return data


def adapter_state(adapters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return stable PF/VF state used by reboot comparison."""
    rows = []
    for row in adapters:
        persisted = row.get("persisted") or {}
        rows.append({
            "pci": row.get("pci"), "firmware_pci": row.get("firmware_pci"),
            "current_vfs": row.get("current_vfs"), "max_vfs": row.get("max_vfs"),
            "persisted_vfs": persisted.get("vf_count"), "iommu_group": row.get("iommu_group"),
        })
    return sorted(rows, key=lambda item: str(item.get("pci") or ""))


def record_digest(record: dict[str, Any]) -> str:
    """Return the stable evidence digest excluding its self-digest field."""
    clean = dict(record)
    clean.pop("evidence_sha256", None)
    payload = json.dumps(clean, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def load_baseline(path: Path | None) -> dict[str, Any] | None:
    """Load and verify optional baseline evidence."""
    if path is None:
        return None
    data = json.loads(path.read_text())
    if data.get("evidence_sha256") != record_digest(data):
        raise ValueError("SR-IOV baseline evidence digest is invalid")
    if data.get("phase") != "baseline":
        raise ValueError("SR-IOV reference evidence is not a baseline")
    return data


def expectation_errors(status: dict[str, Any], args: argparse.Namespace) -> list[str]:
    """Return current SR-IOV readiness and inventory expectation failures."""
    adapters = status.get("adapters") or []
    errors = []
    if not (status.get("preflight") or {}).get("ready"):
        errors.append("SR-IOV preflight is not ready")
    if len(adapters) < args.expected_pfs:
        errors.append(f"expected at least {args.expected_pfs} PFs, observed {len(adapters)}")
    enabled = sum(int(row.get("current_vfs") or 0) for row in adapters)
    if enabled < args.min_enabled_vfs:
        errors.append(f"expected at least {args.min_enabled_vfs} enabled VFs, observed {enabled}")
    if any(row.get("current_vfs") and not row.get("iommu_group") for row in adapters):
        errors.append("one or more enabled SR-IOV PFs have no IOMMU group")
    if any(row.get("firmware_reboot_required") for row in adapters):
        errors.append("one or more SR-IOV PFs still require a firmware reboot")
    return errors


def comparison_errors(state: list[dict[str, Any]], baseline: dict[str, Any] | None, phase: str) -> list[str]:
    """Require restored PF/VF state after a reboot capture."""
    if phase == "baseline":
        return []
    if baseline is None:
        return ["baseline evidence is required for after-reboot"]
    return [] if state == baseline.get("adapter_state") else ["SR-IOV PF/VF state differs from baseline"]


def collect(args: argparse.Namespace) -> dict[str, Any]:
    """Collect one SR-IOV evidence record without changing adapter state."""
    status = run_status()
    state = adapter_state(status.get("adapters") or [])
    baseline = load_baseline(args.baseline)
    errors = expectation_errors(status, args)
    errors.extend(comparison_errors(state, baseline, args.phase))
    record = {
        "schema": 1, "phase": args.phase, "ok": not errors, "errors": errors,
        "preflight": status.get("preflight") or {}, "adapters": status.get("adapters") or [],
        "adapter_state": state, "baseline_sha256": str((baseline or {}).get("evidence_sha256") or ""),
    }
    record["evidence_sha256"] = record_digest(record)
    return record


def build_parser() -> argparse.ArgumentParser:
    """Create the SR-IOV live qualification command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=PHASES, required=True)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--expected-pfs", type=int, default=1)
    parser.add_argument("--min-enabled-vfs", type=int, default=1)
    parser.add_argument("--output", type=Path)
    return parser


def main() -> int:
    """Collect one read-only SR-IOV evidence record."""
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
