#!/usr/bin/python3
"""Legacy Virtual NVMe qualification is held; pure historical projections only."""
from __future__ import annotations

import argparse
import hashlib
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


def evidence_digest(record: dict[str, Any]) -> str:
    """Return schema-3 Virtual NVMe evidence digest excluding its self-digest."""
    clean = dict(record)
    clean.pop("evidence_sha256", None)
    payload = json.dumps(clean, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def read_records(directory: Path) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Refuse legacy qualification before native or workspace I/O."""
    raise ValueError("Legacy Virtual NVMe qualification held")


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
    """Refuse legacy qualification before native or workspace I/O."""
    raise ValueError("Legacy Virtual NVMe qualification held")


def build_parser() -> argparse.ArgumentParser:
    """Create the Virtual NVMe lifecycle evidence verifier parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--vmid", required=True)
    parser.add_argument("--output", type=Path)
    return parser


def main() -> int:
    """Report held legacy qualification without reading or writing evidence."""
    build_parser().parse_args()
    print(json.dumps({"ok": False, "state": "qualification-held",
                      "native_verified": False, "publication_allowed": False,
                      "errors": ["Legacy Virtual NVMe qualification held"]},
                     sort_keys=True))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
