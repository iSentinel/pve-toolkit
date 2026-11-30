#!/usr/bin/python3
"""Verify PVE Toolkit qualification evidence before archiving or defect filing."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from evidence_chain import load_verified, verify_chain


def _kind(record: dict[str, Any]) -> str:
    """Classify one supported evidence object."""
    if "scenario" in record:
        return "fault"
    if "vmid" in record and "phase" in record:
        return "virtual-nvme"
    if "phase" in record:
        return "upgrade"
    return "unknown"


def _paths(args: argparse.Namespace) -> list[Path]:
    """Resolve explicitly supplied evidence files or one directory."""
    paths = list(args.files)
    if args.directory:
        paths.extend(sorted(args.directory.glob("*.json")))
    return sorted(set(path.resolve() for path in paths))


def _vnvme_errors(rows: list[tuple[Path, dict[str, Any]]]) -> list[str]:
    """Verify Virtual NVMe baseline references across a supplied evidence set."""
    errors = []
    baselines = {row.get("evidence_sha256") for _, row in rows if row.get("phase") == "baseline"}
    for path, record in rows:
        if record.get("phase") == "baseline":
            continue
        reference = str(record.get("baseline_sha256") or "")
        if not reference or reference not in baselines:
            errors.append(f"{path}: referenced Virtual NVMe baseline is missing")
    return errors


def verify(paths: list[Path]) -> dict[str, Any]:
    """Verify all supplied evidence and return a machine-readable report."""
    records: list[tuple[Path, dict[str, Any]]] = []
    errors: list[str] = []
    for path in paths:
        record, current = load_verified(path)
        errors.extend(current)
        if record is not None:
            records.append((path, record))
    groups: dict[str, list[tuple[Path, dict[str, Any]]]] = {}
    for item in records:
        groups.setdefault(_kind(item[1]), []).append(item)
    for kind, rows in groups.items():
        if kind == "virtual-nvme":
            errors.extend(_vnvme_errors(rows))
            continue
        if kind == "unknown":
            errors.extend(f"{path}: unknown evidence kind" for path, _ in rows)
            continue
        for chain_rows in _chains(rows).values():
            errors.extend(verify_chain(chain_rows))
            errors.extend(_sequence_errors(kind, chain_rows))
    return {"ok": bool(records) and not errors, "files": len(records),
            "kinds": sorted(groups), "errors": errors}



def _ordered(rows: list[tuple[Path, dict[str, Any]]]) -> list[tuple[Path, dict[str, Any]]]:
    """Return one chain ordered by its immutable sequence index."""
    return sorted(rows, key=lambda item: int((item[1].get('chain') or {}).get('index', -1)))


def _sequence_errors(kind: str, rows: list[tuple[Path, dict[str, Any]]]) -> list[str]:
    """Verify semantic phase/scenario transitions after hash continuity."""
    allowed = _allowed_transitions(kind)
    if not allowed:
        return []
    key = 'scenario' if kind == 'fault' else 'phase'
    errors = []
    ordered = _ordered(rows)
    for (_before_path, before), (after_path, after) in zip(ordered, ordered[1:], strict=False):
        old = str(before.get(key) or '')
        new = str(after.get(key) or '')
        if new not in allowed.get(old, set()):
            errors.append(f"{after_path}: invalid {kind} transition {old!r} -> {new!r}")
    return errors


def _allowed_transitions(kind: str) -> dict[str, set[str]]:
    """Return accepted transitions, including repeat captures for fault retries."""
    if kind == 'upgrade':
        return {'pre-node': {'post-node'}, 'post-node': {'pre-node', 'final'}}
    if kind != 'fault':
        return {}
    faults = {'node-power-loss', 'network-partition', 'path-loss'}
    result = {'baseline': set(faults), 'reconnect': {'reconnect', 'restore'},
              'restore': {'restore', 'baseline'}}
    for scenario in faults:
        result[scenario] = {scenario, 'reconnect', 'restore'}
    return result

def _chains(rows: list[tuple[Path, dict[str, Any]]]) -> dict[str, list[tuple[Path, dict[str, Any]]]]:
    """Group independent fault or upgrade sequences by immutable chain id."""
    chains: dict[str, list[tuple[Path, dict[str, Any]]]] = {}
    for path, record in rows:
        chain_id = str((record.get("chain") or {}).get("id") or "")
        if not chain_id:
            chain_id = "legacy"
        chains.setdefault(chain_id, []).append((path, record))
    return chains


def parser() -> argparse.ArgumentParser:
    """Build the evidence-verification CLI."""
    root = argparse.ArgumentParser(prog="pve-toolkit-evidence-verify", description=__doc__)
    root.add_argument("files", nargs="*", type=Path, help="Evidence JSON files in one sequence")
    root.add_argument("--directory", type=Path, help="Verify all *.json files in a directory")
    return root


def main() -> int:
    """Verify evidence and print one JSON result."""
    args = parser().parse_args()
    paths = _paths(args)
    if not paths:
        parser().error("provide evidence files or --directory")
    result = verify(paths)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
