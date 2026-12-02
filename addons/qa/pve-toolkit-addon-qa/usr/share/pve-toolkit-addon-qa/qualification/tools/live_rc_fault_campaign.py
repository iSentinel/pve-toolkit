#!/usr/bin/python3
"""Plan the fixed 72-case storage-fault campaign without inducing faults."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
import subprocess
from typing import Any

NODES = (2, 3)
LUNS = (1, 10, 50, 100)
PATHS = (2, 4, 8)
SCENARIOS = ("node-power-loss", "network-partition", "path-loss")
SHORT = {"node-power-loss": "power", "network-partition": "network", "path-loss": "path"}


def case_id(nodes: int, luns: int, paths: int, scenario: str) -> str:
    """Return the canonical matrix case identifier."""
    return f"n{nodes}-l{luns}-p{paths}-{SHORT[scenario]}"


def cases() -> list[dict[str, Any]]:
    """Return the complete deterministic 72-case inventory."""
    return [
        {"id": case_id(nodes, luns, paths, scenario), "nodes": nodes,
         "luns": luns, "paths": paths, "scenario": scenario}
        for nodes in NODES for luns in LUNS for paths in PATHS for scenario in SCENARIOS
    ]


def inventory() -> dict[str, Any]:
    """Project deterministic PVE9 case definitions without host or state I/O."""
    rows = cases()
    return {"ok": True, "platform": "pve9", "case_count": len(rows),
            "cases": rows, "execution_allowed": False,
            "capability_verified": False, "evidence_verified": False,
            "admission": "held"}


def run_json(command: list[str]) -> dict[str, Any]:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def ensure_matrix(root: Path) -> dict[str, Any]:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def matrix_report(root: Path) -> dict[str, Any]:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def qualification_mode() -> str:
    """Read the operator-selected qualification policy."""
    mode = os.environ.get("PVE_TOOLKIT_QA_MODE", "adaptive").lower()
    if mode not in {"strict", "adaptive"}:
        raise ValueError("PVE_TOOLKIT_QA_MODE must be strict or adaptive")
    return mode


def path_count(row: dict[str, Any]) -> int:
    """Apply the Core fault_evidence path-count precedence."""
    for key in ("total_paths", "path_count"):
        try:
            if row.get(key) not in (None, ""):
                return max(0, int(row[key]))
        except (TypeError, ValueError):
            pass
    details = row.get("path_details")
    return len(details) if isinstance(details, list) else 0


def healthy_path_count(row: dict[str, Any], count: int) -> int:
    """Determine whether an observed inventory can serve as a healthy baseline."""
    try:
        if row.get("healthy_paths") not in (None, ""):
            return max(0, int(row["healthy_paths"]))
    except (TypeError, ValueError):
        pass
    details = row.get("path_details")
    if isinstance(details, list) and details:
        return sum(bool(item.get("healthy")) for item in details if isinstance(item, dict))
    return count


def topology_inventory() -> dict[str, Any]:
    """Block legacy fault planning until native SAN topology is qualified."""
    return {"available": False, "stable_topology": False,
            "error": "Native SAN fault topology not qualified"}


def fault_step_active(report: dict[str, Any]) -> bool:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def capability_baseline(root: Path, observed: dict[str, Any], matrix_id: str,
                        report: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def capability_plan(report: dict[str, Any], inventory: dict[str, Any], mode: str,
                    baseline: dict[str, Any] | None = None) -> dict[str, Any]:
    """Do not treat supplied legacy capability claims as admission."""
    return {"ok": False, "mode": mode, "cases": [],
            "code": "QA_MIGRATION_PENDING", "not_applicable": 0}


def fault_expectations(case: dict[str, Any]) -> str:
    """Return scenario-specific fault expectations for the selected matrix case."""
    nodes = int(case["nodes"]); paths = int(case["paths"]); scenario = case["scenario"]
    if scenario in {"node-power-loss", "network-partition"}:
        return f" --fault-online {max(1, nodes - 1)}"
    if scenario == "path-loss":
        return (f" --fault-online {nodes} --fault-paths-min 1 "
                f"--fault-paths-max {max(1, paths - 1)}")
    return ""


def start_command(root: Path, case: dict[str, Any]) -> str:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def reconcile_command(root: Path, case: dict[str, Any]) -> list[str]:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def reconcile_session(root: Path, case: dict[str, Any]) -> dict[str, Any]:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def session_index(directory: Path) -> int | None:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def operator_instruction(case: dict[str, Any], index: int) -> str:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def session_preflight(directory: Path) -> dict[str, Any]:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def readiness_text(case: dict[str, Any], index: int, report: dict[str, Any]) -> str:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def case_action(root: Path, row: dict[str, Any]) -> dict[str, Any]:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def next_action(root: Path) -> dict[str, Any]:
    """Return a held result without reading historical state."""
    return {"ok": False, "complete": False, "next": None,
            "code": "QA_MIGRATION_PENDING"}


def summary(report: dict[str, Any]) -> dict[str, Any]:
    """Refuse unqualified legacy fault campaign access before I/O."""
    raise RuntimeError("QA fault campaign qualification is pending")


def parser() -> argparse.ArgumentParser:
    """Build the storage-fault campaign CLI."""
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    for name in ("prepare", "next", "status"):
        item = commands.add_parser(name)
        item.add_argument("--root", type=Path, required=True)
    commands.add_parser("inventory", help="List held PVE9 case definitions")
    return root


def main() -> int:
    """Expose only the pure case inventory; refuse legacy operations."""
    args = parser().parse_args()
    if args.command == "inventory":
        print(json.dumps(inventory(), sort_keys=True))
        return 0
    print(json.dumps(next_action(args.root), sort_keys=True))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
