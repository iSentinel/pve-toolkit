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


def run_json(command: list[str]) -> dict[str, Any]:
    """Run one package-owned matrix/session command and decode JSON."""
    try:
        result = subprocess.run(command, text=True, capture_output=True, check=False, timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Qualification command timed out after 30s") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
        raise RuntimeError(f"{' '.join(command)} failed: {detail}")
    data = json.loads(result.stdout)
    if not isinstance(data, dict):
        raise RuntimeError("qualification command did not return one JSON object")
    return data


def ensure_matrix(root: Path) -> dict[str, Any]:
    """Initialize the matrix manifest when it is missing."""
    manifest = root / "qualification-matrix.json"
    if manifest.is_file():
        return {"ok": True, "created": False, "path": str(manifest)}
    root.mkdir(parents=True, exist_ok=True)
    report = run_json(["pve-toolkit-qualification-matrix", "init", "--root", str(root)])
    return {"ok": True, "created": True, "report": report}


def matrix_report(root: Path) -> dict[str, Any]:
    """Return the current package-owned qualification matrix report."""
    return run_json(["pve-toolkit-qualification-matrix", "status", "--root", str(root)])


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
    """Prevent topology replanning while a captured fault awaits recovery."""
    for row in report.get("results") or []:
        if row.get("status") != "incomplete":
            continue
        path = Path(row.get("directory") or "") / "session.json"
        try:
            if int(json.loads(path.read_text()).get("next_index") or 0) > 0:
                return True
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
    return False


def capability_baseline(root: Path, observed: dict[str, Any], matrix_id: str,
                        report: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Retain only a fully healthy inventory for adaptive capability decisions."""
    path = root / "capability-baseline.json"
    try:
        previous = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        previous = None
    if not isinstance(previous, dict) or not previous.get("baseline_verified") or previous.get("matrix_id") != matrix_id:
        previous = None
    active_fault = fault_step_active(report or {})
    old_by_id = {row["id"]: row["paths"] for row in (previous or {}).get("luns") or []
                 if row["paths"] in PATHS}
    new_by_id = {row["id"]: row["paths"] for row in observed.get("luns") or []}
    nondecreasing = (not previous or
                     observed.get("configured_nodes", 0) >= previous.get("configured_nodes", 0)
                     and all(new_by_id.get(key, -1) >= count for key, count in old_by_id.items()))
    if observed.get("available") and observed.get("stable_topology") and not active_fault and nondecreasing:
        baseline = {key: observed[key] for key in
                    ("configured_nodes", "online_nodes", "total_luns", "path_counts", "luns")}
        baseline["available"] = True
        baseline["baseline_verified"] = True
        baseline["matrix_id"] = matrix_id
        root.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(baseline, indent=2, sort_keys=True) + "\n")
        temp.replace(path)
        return baseline
    return previous


def capability_plan(report: dict[str, Any], inventory: dict[str, Any], mode: str,
                    baseline: dict[str, Any] | None = None) -> dict[str, Any]:
    """Classify physical capability without fabricating PASS evidence."""
    baseline = baseline or (dict(inventory, baseline_verified=True)
                            if inventory.get("stable_topology") else None)
    results = []
    for case in report.get("results") or []:
        available_luns = (baseline or {}).get("luns") or []
        eligible = [row for row in available_luns if row["paths"] == int(case["paths"])]
        unsupported = bool(baseline and baseline.get("baseline_verified")) and (
            baseline.get("configured_nodes", 0) < int(case["nodes"]) or len(eligible) < int(case["luns"]))
        result = {"id": case["id"], "required": {key: case[key] for key in ("nodes", "luns", "paths")},
                  "eligible_luns": len(eligible), "observed": inventory,
                  "capability_baseline": baseline or {},
                  "rejected_luns": [{"id": row["id"], "paths": row["paths"],
                                     "reason": f"requires exactly {case['paths']} paths/LUN; observed {row['paths']}"}
                                    for row in available_luns if row["paths"] != int(case["paths"])],
                  "status": "NOT_APPLICABLE" if unsupported and mode == "adaptive" and (case["status"] == "not-started" or (case["status"] == "incomplete" and not case.get("attempts")))
                  else ("REQUIRES_TOPOLOGY_CHANGE" if unsupported else
                        ("READY" if baseline else "CAPABILITY_UNKNOWN"))}
        results.append(result)
    return {"mode": mode, "inventory": inventory, "cases": results,
            "capability_baseline": baseline or {},
            "not_applicable": sum(row["status"] == "NOT_APPLICABLE" for row in results)}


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
    """Return the exact non-destructive session-start command for one case."""
    directory = root / "cases" / case["id"]
    base = (
        f"pve-toolkit-qualification-session start --directory {directory} "
        f"--scenario {case['scenario']} --expected-luns {case['luns']} "
        f"--baseline-online {case['nodes']} --restore-online {case['nodes']} "
        f"--baseline-paths {case['paths']} --restore-paths {case['paths']}"
    )
    return base + fault_expectations(case)


def reconcile_command(root: Path, case: dict[str, Any]) -> list[str]:
    """Return the canonical metadata-repair command for one existing session."""
    directory = root / "cases" / case["id"]
    command = [
        "pve-toolkit-qualification-session", "reconcile", "--directory", str(directory),
        "--scenario", str(case["scenario"]), "--expected-luns", str(case["luns"]),
        "--baseline-online", str(case["nodes"]), "--restore-online", str(case["nodes"]),
        "--baseline-paths", str(case["paths"]), "--restore-paths", str(case["paths"]),
    ]
    scenario = case["scenario"]
    if scenario in {"node-power-loss", "network-partition"}:
        command.extend(["--fault-online", str(max(1, int(case["nodes"]) - 1))])
    elif scenario == "path-loss":
        command.extend(["--fault-online", str(case["nodes"]),
                        "--fault-paths-min", "1",
                        "--fault-paths-max", str(max(1, int(case["paths"]) - 1))])
    return command


def reconcile_session(root: Path, case: dict[str, Any]) -> dict[str, Any]:
    """Repair legacy uncaptured plan constraints before readiness evaluation."""
    return run_json(reconcile_command(root, case))


def session_index(directory: Path) -> int | None:
    """Return the next session index from one existing state file."""
    path = directory / "session.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text())
    return int(data.get("next_index", 0))


def operator_instruction(case: dict[str, Any], index: int) -> str:
    """Describe the external lab state required before the next capture."""
    if index == 0:
        return "establish a healthy baseline topology"
    if index == 2:
        return "restore cluster membership, selected LUNs, and path connectivity"
    instructions = {
        "node-power-loss": "perform the planned node power-loss by powering off one non-controller node; do not simulate this case with a network partition; wait until it is reported offline",
        "network-partition": "isolate cluster/corosync connectivity for one non-controller node while keeping that node powered; do not reboot or power it off; wait until it is reported offline",
        "path-loss": "keep all cluster nodes online; remove at least one storage path from each selected test LUN and wait for path convergence; do not power off or isolate a cluster node",
    }
    return instructions[case["scenario"]]


def session_preflight(directory: Path) -> dict[str, Any]:
    """Return read-only readiness for the next capture step."""
    return run_json([
        "pve-toolkit-qualification-session", "preflight",
        "--directory", str(directory),
    ])


def readiness_text(case: dict[str, Any], index: int, report: dict[str, Any]) -> str:
    """Render exact observed topology or the remaining operator correction."""
    observed = report.get("observed") or {}
    raw = topology_inventory()
    counts = ", ".join(str(value) for value in raw.get("path_counts") or []) or "unknown"
    summary = (f"observed {observed.get('online_nodes', 0)} online node(s), "
               f"{observed.get('selected_luns', 0)}/{observed.get('total_luns', 0)} selected LUN(s), "
               f"observed path counts: {counts}")
    if observed.get('path_count_basis') == 'healthy':
        summary += (f"; selected usable paths/LUN {observed.get('paths_min', 0)}–{observed.get('paths_max', 0)}"
                    f"; selected enumerated paths: {observed.get('total_paths', [])}; fault policy counts usable paths")
    if report.get("ready"):
        label = "healthy baseline" if index == 0 else ("restored topology" if index == 2 else "fault state")
        semantic = report.get("fault_semantics") or {}
        target = str(semantic.get("target_node") or "")
        proof = f", target {target} uptime semantics verified" if index == 2 and target else ""
        return f"{label} verified ({summary}{proof}); click Continue qualification to capture evidence"
    errors = "; ".join(str(item) for item in report.get("errors") or [])
    return f"{operator_instruction(case, index)}; {errors or 'required state not observed'} ({summary})"


def case_action(root: Path, row: dict[str, Any]) -> dict[str, Any]:
    """Return one preflight-aware operator/capture action for an incomplete case."""
    case = {key: row[key] for key in ("id", "nodes", "luns", "paths", "scenario")}
    directory = root / "cases" / case["id"]
    index = session_index(directory)
    if index is None:
        return {
            "case": case, "action": "start-session",
            "action_class": "setup-ready",
            "operator_instruction": (
                "initialize this case and capture its healthy baseline; "
                "do not induce the fault yet; click Continue qualification"
            ),
            "command": start_command(root, case),
        }
    repair = reconcile_session(root, case)
    index = session_index(directory)
    if index is None:
        raise RuntimeError("qualification session disappeared during plan reconciliation")
    if index >= 3:
        return {"case": case, "action": "verify-session", "plan_reconcile": repair,
                "command": f"pve-toolkit-qualification-session verify --directory {directory}"}
    preflight = session_preflight(directory)
    ready = bool(preflight.get("ready"))
    return {
        "case": case, "action": "capture", "step_index": index, "plan_reconcile": repair,
        "action_class": "capture-ready" if ready else "operator-required",
        "ready_to_capture": ready, "preflight": preflight,
        "operator_instruction": readiness_text(case, index, preflight),
        "command": f"pve-toolkit-qualification-session capture --directory {directory}",
    }


def next_action(root: Path) -> dict[str, Any]:
    """Return one deterministic next action from the current matrix report."""
    report = matrix_report(root)
    observed = topology_inventory()
    if not observed.get('available'):
        return {'ok': False, 'complete': False, 'next': None,
                'error': observed.get('error') or 'Native SAN inventory unavailable'}
    plan = capability_plan(report, observed, qualification_mode(),
                           capability_baseline(root, observed, str(report.get("matrix_id") or ""), report))
    planned = {row["id"]: row for row in plan["cases"]}
    pending = [row for row in report.get("results", []) if row.get("status") != "pass"
               and planned[row["id"]]["status"] != "NOT_APPLICABLE"]
    if not pending:
        return {"ok": True, "complete": True, "report": summary(report), "plan": plan, "next": None}
    selected = pending[0]
    capability = planned[selected["id"]]
    if capability["status"] == "REQUIRES_TOPOLOGY_CHANGE" and selected["status"] == "not-started":
        action = {"case": selected, "action": "topology-change", "action_class": "unsupported-topology",
                  "operator_instruction": (f"Case requires {selected['nodes']} nodes, {selected['luns']} LUNs, "
                                           f"{selected['paths']} paths/LUN; observed path counts: "
                                           f"{', '.join(map(str, plan['inventory'].get('path_counts') or [])) or 'unknown'}; "
                                           f"healthy baseline path counts: {', '.join(map(str, plan['capability_baseline'].get('path_counts') or [])) or 'unknown'}; "
                                           f"eligible LUNs: {capability['eligible_luns']}; "
                                           "add topology or use adaptive mode for N/A"),
                  "capability": capability}
    else:
        action = case_action(root, selected)
        action["capability"] = capability
        if action.get("action_class") == "operator-required" and action.get("step_index") in (0, 2) and capability["status"] == "REQUIRES_TOPOLOGY_CHANGE":
            action["action_class"] = "unsupported-topology"
    return {"ok": True, "complete": False, "report": summary(report), "plan": plan, "next": action}


def summary(report: dict[str, Any]) -> dict[str, Any]:
    """Count cases and captured steps separately without interpreting stages as cases."""
    keys = ("cases", "completed", "passed", "failed", "in_progress", "invalid", "not_started")
    result = {key: report.get(key) for key in keys}
    result["steps_total"] = int(report.get("cases") or 0) * 3
    steps = 0
    for row in report.get("results") or []:
        path = Path(row.get("directory") or "") / "session.json"
        if not path.is_file():
            continue
        try:
            steps += max(0, min(3, int(json.loads(path.read_text()).get("next_index") or 0)))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
    result["steps_completed"] = steps
    return result


def parser() -> argparse.ArgumentParser:
    """Build the storage-fault campaign CLI."""
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    for name in ("prepare", "next", "status"):
        item = commands.add_parser(name)
        item.add_argument("--root", type=Path, required=True)
    return root


def main() -> int:
    """Prepare, inspect, or advance planning for the 72-case campaign."""
    args = parser().parse_args()
    try:
        root = args.root.resolve()
        if args.command == "prepare":
            report = ensure_matrix(root)
        elif args.command == "next":
            report = next_action(root)
        else:
            current = matrix_report(root)
            report = {"ok": True, "summary": summary(current), "results": current.get("results", [])}
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        report = {"ok": False, "error": str(exc)}
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
