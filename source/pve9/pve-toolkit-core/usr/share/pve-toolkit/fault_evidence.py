#!/usr/bin/python3
"""Collect read-only cluster/storage evidence after an operator-induced fault."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
from pathlib import Path
import socket
import subprocess
import sys
import time
from typing import Any

CORE_DIR = Path(__file__).resolve().parent
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

from evidence_chain import chain_link, load_verified, seal, write_json_atomic

SCENARIOS = ('baseline', 'node-power-loss', 'network-partition', 'path-loss', 'reconnect', 'restore')


def _command(command: list[str], timeout: int = 20) -> dict[str, Any]:
    """Run one read-only command and retain bounded output plus status."""
    try:
        result = subprocess.run(
            command, text=True, capture_output=True, timeout=timeout, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {'ok': False, 'command': command, 'error': str(exc)}
    return {
        'ok': result.returncode == 0, 'command': command, 'exit': result.returncode,
        'stdout': result.stdout[-200000:], 'stderr': result.stderr[-20000:],
    }


def _json_command(command: list[str]) -> tuple[Any | None, dict[str, Any]]:
    """Decode JSON from one read-only command while preserving raw evidence."""
    record = _command(command)
    if not record['ok']:
        return None, record
    try:
        return json.loads(record['stdout']), record
    except json.JSONDecodeError as exc:
        record['ok'] = False
        record['error'] = f'invalid JSON: {exc}'
        return None, record


def _cluster_state() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return PVE node resources and the command record used to obtain them."""
    data, record = _json_command([
        'pvesh', 'get', '/cluster/resources', '--type', 'node', '--output-format', 'json',
    ])
    rows = [row for row in data or [] if isinstance(row, dict)] if isinstance(data, list) else []
    return rows, record


def _inventory() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fail closed until native row identity and path semantics are qualified."""
    return [], {'ok': False, 'error': 'Native SAN fault inventory not qualified'}


def _path_count(row: dict[str, Any]) -> int:
    """Return normalized path cardinality for one storage candidate."""
    for key in ('total_paths', 'path_count'):
        try:
            if row.get(key) not in (None, ''):
                return max(0, int(row[key]))
        except (TypeError, ValueError):
            pass
    details = row.get('path_details')
    return len(details) if isinstance(details, list) else 0


def _stable_topology_row(row: dict[str, Any]) -> dict[str, Any]:
    """Return stable LUN identity fields while excluding path/runtime state."""
    return {
        'id': row.get('id'), 'protocol': row.get('protocol'),
        'remote_identity': row.get('remote_identity'), 'size': row.get('size'),
        'geometry': row.get('geometry'), 'vendor': row.get('vendor'),
        'model': row.get('model'),
    }


def _healthy_path_count(row: dict[str, Any]) -> int | None:
    """Return authoritative usable paths; missing or contradictory health is unknown."""
    total = _path_count(row)
    value = row.get('healthy_paths')
    if value is not None:
        if isinstance(value, bool) or not str(value).isdigit():
            return None
        count = int(value)
        return count if 0 <= count <= total else None
    details = row.get('path_details')
    if isinstance(details, list) and len(details) == total and total > 0:
        if all(isinstance(item, dict) and isinstance(item.get('healthy'), bool) for item in details):
            return sum(item['healthy'] for item in details)
    return None


def _policy_path_count(row: dict[str, Any], args: argparse.Namespace) -> int | None:
    """A failed multipath member may remain enumerated; fault policy counts usable paths."""
    if getattr(args, 'scenario', None) == 'path-loss':
        return _healthy_path_count(row)
    return _path_count(row)


def _row_key(row: dict[str, Any]) -> str:
    """Return a stable identity key for one logical remote LUN."""
    ident = str(row.get('id') or '').strip()
    if ident:
        return ident
    stable = json.dumps(_stable_topology_row(row), sort_keys=True, separators=(',', ':'), default=str)
    return 'sha256:' + hashlib.sha256(stable.encode()).hexdigest()


def _selection_entry(row: dict[str, Any]) -> dict[str, Any]:
    """Return stable selected-LUN evidence without transient path state."""
    return {'key': _row_key(row), **_stable_topology_row(row)}


def _path_allowed(row: dict[str, Any], args: argparse.Namespace) -> bool:
    """Return whether one row satisfies the current path-count expectation."""
    count = _policy_path_count(row, args)
    minimum = getattr(args, 'expected_paths_min', None)
    maximum = getattr(args, 'expected_paths_max', None)
    return count is not None and (minimum is None or count >= minimum) and (maximum is None or count <= maximum)


def _selection_rank(row: dict[str, Any]) -> tuple[int, str, str]:
    """Prefer in-use storage, then deterministic protocol and identity ordering."""
    in_use = 0 if str(row.get('vg_names') or '').strip() else 1
    return in_use, str(row.get('protocol') or ''), _row_key(row)


def _previous_selection(previous: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return selected identities from current or legacy fault evidence."""
    inventory = (previous or {}).get('inventory') or {}
    selection = inventory.get('selection') or {}
    rows = selection.get('rows') if isinstance(selection, dict) else None
    if isinstance(rows, list) and rows:
        return [row for row in rows if isinstance(row, dict)]
    topology = inventory.get('topology') or {}
    rows = topology.get('rows') if isinstance(topology, dict) else None
    return [row for row in rows or [] if isinstance(row, dict)]


def _select_rows(args: argparse.Namespace, rows: list[dict[str, Any]],
                 previous: dict[str, Any] | None) -> tuple[list[dict[str, Any]], list[str]]:
    """Select a stable test subset while allowing unrelated extra LUNs."""
    expected = getattr(args, 'expected_luns', None)
    if expected is None:
        return list(rows), []
    previous_rows = _previous_selection(previous)
    by_key = {_row_key(row): row for row in rows}
    if previous_rows:
        keys = [_row_key(row) for row in previous_rows]
        selected = [by_key[key] for key in keys if key in by_key]
        missing = [key for key in keys if key not in by_key]
        errors = [f'selected LUN disappeared: {key}' for key in missing]
        return selected, errors
    candidates = sorted((row for row in rows if _path_allowed(row, args)), key=_selection_rank)
    selected = candidates[:expected]
    errors = [] if len(selected) == expected else [
        f'expected at least {expected} LUNs matching path policy, observed {len(candidates)}'
    ]
    return selected, errors


def _topology(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Return deterministic logical-storage topology and its SHA-256 digest."""
    stable = [_stable_topology_row(row) for row in rows]
    stable.sort(key=lambda row: json.dumps(row, sort_keys=True, default=str))
    payload = json.dumps(stable, sort_keys=True, separators=(',', ':'), default=str)
    return {'sha256': hashlib.sha256(payload.encode()).hexdigest(), 'rows': stable}


def _evaluate(args: argparse.Namespace, nodes: list[dict[str, Any]], selected: list[dict[str, Any]]) -> list[str]:
    """Evaluate explicit expectations against the selected logical-LUN subset."""
    errors: list[str] = []
    online = [row for row in nodes if str(row.get('status', '')).lower() == 'online']
    if args.expected_online is not None and len(online) != args.expected_online:
        errors.append(f'expected {args.expected_online} online nodes, observed {len(online)}')
    if args.expected_luns is not None and len(selected) != args.expected_luns:
        errors.append(f'expected {args.expected_luns} selected LUNs, observed {len(selected)}')
    paths = []
    for row in selected:
        count = _policy_path_count(row, args)
        if count is None:
            errors.append('selected LUN path health is unavailable or inconsistent: ' + _row_key(row))
        else:
            paths.append(count)
        healthy = _healthy_path_count(row)
        if getattr(args, 'scenario', None) in {'baseline', 'restore', 'reconnect'}:
            if healthy is None and ('healthy_paths' in row or 'path_details' in row):
                errors.append('selected LUN path health is unavailable or inconsistent: ' + _row_key(row))
            elif healthy is not None and healthy != _path_count(row):
                errors.append('selected LUN still has unhealthy paths: ' + _row_key(row))
    if paths and args.expected_paths_min is not None and min(paths) < args.expected_paths_min:
        errors.append(f'minimum selected paths/LUN {min(paths)} is below {args.expected_paths_min}')
    if paths and args.expected_paths_max is not None and max(paths) > args.expected_paths_max:
        errors.append(f'maximum selected paths/LUN {max(paths)} exceeds {args.expected_paths_max}')
    return errors




def _previous(path: Path | None) -> tuple[dict[str, Any] | None, list[str]]:
    """Load and verify the previous evidence record when chaining was requested."""
    if path is None:
        return None, []
    return load_verified(path)

def _transition_error(previous: dict[str, Any] | None, scenario: str,
                      allow_repeat: bool = False) -> str:
    """Return an error for an invalid evidence sequence transition."""
    if previous is None:
        return ''
    before = str(previous.get('scenario') or '')
    if allow_repeat and before == scenario:
        return ''
    allowed = {
        'baseline': {'node-power-loss', 'network-partition', 'path-loss'},
        'node-power-loss': {'reconnect', 'restore'},
        'network-partition': {'reconnect', 'restore'},
        'path-loss': {'reconnect', 'restore'},
        'reconnect': {'restore'},
        'restore': {'baseline'},
    }
    return '' if scenario in allowed.get(before, set()) else f'invalid evidence transition {before!r} -> {scenario!r}'

def collect(args: argparse.Namespace) -> dict[str, Any]:
    """Collect one immutable evidence point after a lab fault or recovery action."""
    nodes, cluster_cmd = _cluster_state()
    rows, inventory_cmd = _inventory()
    previous, errors = _previous(getattr(args, 'previous', None))
    if not inventory_cmd.get('ok'):
        errors.append(str(inventory_cmd.get('error') or 'Storage inventory unavailable'))
    if not cluster_cmd.get('ok'):
        errors.append(str(cluster_cmd.get('error') or 'Cluster inventory unavailable'))
    transition = _transition_error(previous, args.scenario, bool(getattr(args, 'allow_repeat', False)))
    if transition:
        errors.append(transition)
    selected, selection_errors = _select_rows(args, rows, previous)
    errors.extend(selection_errors)
    errors.extend(_evaluate(args, nodes, selected))
    paths = [count for row in selected if (count := _policy_path_count(row, args)) is not None]
    total_paths = [_path_count(row) for row in selected]
    chain = chain_link(previous, 'fault')
    chain['previous_scenario'] = str((previous or {}).get('scenario') or '')
    selection = {'requested_luns': getattr(args, 'expected_luns', None),
                 'keys': [_row_key(row) for row in selected],
                 'rows': [_selection_entry(row) for row in selected]}
    evidence = {
        'schema': 4, 'scenario': args.scenario, 'observed_at': time.time(),
        'host': socket.gethostname(), 'kernel': platform.release(), 'ok': not errors,
        'errors': errors, 'chain': chain, 'nodes': nodes,
        'inventory': {'available': bool(inventory_cmd.get('ok')),
                      'luns': len(rows) if inventory_cmd.get('ok') else None,
                      'selected_luns': len(selected) if inventory_cmd.get('ok') else None,
                      'path_count_basis': 'healthy' if args.scenario == 'path-loss' else 'total',
                      'total_paths': total_paths,
                      'healthy_paths': [_healthy_path_count(row) for row in selected],
                      'paths_min': min(paths) if paths else None,
                      'paths_max': max(paths) if paths else None,
                      'selection': selection, 'topology': _topology(selected), 'rows': rows},
        'commands': {'cluster': cluster_cmd, 'inventory': inventory_cmd},
    }
    evidence['commands']['nvme'] = _command(['nvme', 'list-subsys', '-o', 'json'])
    evidence['commands']['multipath'] = _command(['multipathd', 'show', 'maps', 'json'])
    return seal(evidence)


def parser() -> argparse.ArgumentParser:
    """Build the read-only fault-evidence CLI."""
    root = argparse.ArgumentParser(prog="pve-toolkit-fault-evidence", description=__doc__)
    root.add_argument('--scenario', choices=SCENARIOS, required=True)
    root.add_argument('--expected-online', type=int)
    root.add_argument('--expected-luns', type=int, choices=(1, 10, 50, 100))
    root.add_argument('--expected-paths-min', type=int)
    root.add_argument('--expected-paths-max', type=int)
    root.add_argument('--previous', type=Path, help='Previous evidence JSON to verify and hash-link')
    root.add_argument('--output', type=Path)
    return root


def main() -> int:
    """Write current evidence to stdout and optionally to a durable JSON file."""
    args = parser().parse_args()
    result = collect(args)
    text = json.dumps(result, indent=2, sort_keys=True) + '\n'
    if args.output:
        write_json_atomic(args.output, result)
    sys.stdout.write(text)
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
