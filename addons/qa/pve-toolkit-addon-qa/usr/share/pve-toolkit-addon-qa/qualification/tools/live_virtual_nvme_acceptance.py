#!/usr/bin/python3
"""Verify the required Virtual NVMe live lifecycle evidence set."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

REQUIRED_PHASES = (
    "baseline",
    "after-storage-move",
    "after-offline-migration",
    "after-restore",
    "after-interrupted-operation",
)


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


def evidence_digest(record: dict[str, Any]) -> str:
    """Return schema-3 Virtual NVMe evidence digest excluding its self-digest."""
    clean = dict(record)
    clean.pop("evidence_sha256", None)
    payload = json.dumps(clean, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def read_records(directory: Path) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Load exactly one JSON evidence record for every discovered phase."""
    records: dict[str, dict[str, Any]] = {}
    errors = []
    for path in sorted(directory.glob("*.json")):
        try:
            record = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            errors.append(f"{path.name}: invalid JSON: {exc}")
            continue
        phase = str(record.get("phase") or "")
        if phase not in REQUIRED_PHASES:
            continue
        if phase in records:
            errors.append(f"duplicate Virtual NVMe phase: {phase}")
            continue
        record["_file"] = path.name
        records[phase] = record
    return records, errors


def integrity_errors(records: dict[str, dict[str, Any]]) -> list[str]:
    """Return schema/self-digest/baseline-chain evidence integrity failures."""
    errors = []
    baseline = records.get("baseline") or {}
    baseline_hash = str(baseline.get("evidence_sha256") or "")
    for phase, record in records.items():
        if record.get("schema") != 3:
            errors.append(f"{phase}: expected schema 3")
        if record.get("evidence_sha256") != evidence_digest(record_without_meta(record)):
            errors.append(f"{phase}: evidence_sha256 mismatch")
        if phase != "baseline" and record.get("baseline_sha256") != baseline_hash:
            errors.append(f"{phase}: baseline_sha256 mismatch")
    return errors


def record_without_meta(record: dict[str, Any]) -> dict[str, Any]:
    """Return an evidence record without verifier-only filename metadata."""
    clean = dict(record)
    clean.pop("_file", None)
    return clean


def lifecycle_errors(records: dict[str, dict[str, Any]], vmid: str) -> list[str]:
    """Return phase coverage, VM identity, and Virtual NVMe lifecycle failures."""
    errors = [f"missing Virtual NVMe phase: {phase}" for phase in REQUIRED_PHASES if phase not in records]
    if errors:
        return errors
    baseline = records["baseline"]
    identity = baseline.get("device_identity_sha256")
    for phase in REQUIRED_PHASES:
        row = records[phase]
        if str(row.get("vmid") or "") != vmid:
            errors.append(f"{phase}: expected VMID {vmid}, observed {row.get('vmid')}")
        if not row.get("ok"):
            errors.append(f"{phase}: qualification record is not OK")
        if row.get("device_identity_sha256") != identity:
            errors.append(f"{phase}: guest-visible NVMe identity differs from baseline")
        if row.get("live_migration_supported") is not False:
            errors.append(f"{phase}: live migration safety contract is not explicitly false")
    if records["after-storage-move"].get("backing_changed") is not True:
        errors.append("after-storage-move: backing identity did not change")
    return errors


def verify(directory: Path, vmid: str) -> dict[str, Any]:
    """Verify one complete Virtual NVMe lifecycle evidence directory."""
    directory = directory.resolve()
    records, errors = read_records(directory)
    errors.extend(integrity_errors(records))
    errors.extend(lifecycle_errors(records, vmid))
    return {
        "schema": 1, "kind": "pve-toolkit-virtual-nvme-live-acceptance", "ok": not errors,
        "directory": str(directory), "vmid": vmid, "required_phases": list(REQUIRED_PHASES),
        "observed_phases": sorted(records), "errors": errors,
    }


def build_parser() -> argparse.ArgumentParser:
    """Create the Virtual NVMe lifecycle evidence verifier parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--vmid", required=True)
    parser.add_argument("--output", type=Path)
    return parser


def main() -> int:
    """Verify Virtual NVMe live evidence and return non-zero when incomplete."""
    args = build_parser().parse_args()
    try:
        report = verify(args.directory, str(args.vmid))
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        report = {"ok": False, "errors": [str(exc)]}
    payload = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        PREFLIGHT.atomic_write(args.output, payload)
    print(payload, end="")
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
