#!/usr/bin/python3
"""Legacy SR-IOV qualification is held; pure historical projections only."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


PHASES = ("baseline", "after-reboot")


def run_status() -> dict[str, Any]:
    """Refuse legacy qualification before native or workspace I/O."""
    raise ValueError("Legacy SR-IOV qualification held")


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
    """Refuse legacy qualification before native or workspace I/O."""
    raise ValueError("Legacy SR-IOV qualification held")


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
    """Refuse legacy qualification before native or workspace I/O."""
    raise ValueError("Legacy SR-IOV qualification held")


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
    """Report held legacy qualification without reading or writing evidence."""
    build_parser().parse_args()
    print(json.dumps({"ok": False, "state": "qualification-held",
                      "native_verified": False, "publication_allowed": False,
                      "errors": ["Legacy SR-IOV qualification held"]},
                     sort_keys=True))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
