#!/usr/bin/env python3
"""Observe a configured storage on selected nodes through native PVE GET APIs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import re
import subprocess
import time

if __package__:
    from .pve_toolkit_native_capture import capture_json, MAX_ROWS
else:
    from pve_toolkit_native_capture import capture_json, MAX_ROWS
from typing import Any

IDENTITY = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z')
NODE = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,62}\Z')
MAX_NODES = 32
OBSERVATION_BUDGET = 45
REQUEST_BUDGET = 15


def read_list(route: str, *, timeout: float = 15) -> list[dict] | None:
    """Read a fixed caller-generated GET route; suppress raw response errors."""
    if route not in ('/storage', '/nodes') and not re.fullmatch(
            r'/nodes/[A-Za-z0-9][A-Za-z0-9-]{0,62}/storage', route):
        raise ValueError('invalid observation route')
    try:
        data = capture_json(['/usr/bin/pvesh', 'get', route,
                             '--output-format', 'json'], timeout=timeout)
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired):
        return None
    if (not isinstance(data, list) or len(data) > MAX_ROWS
            or not all(isinstance(x, dict) for x in data)):
        return None
    return data


def select_unique(rows: list[dict] | None, key: str, value: str) -> tuple[str, dict]:
    """Distinguish missing, duplicate and unavailable observations."""
    if rows is None:
        return 'unavailable', {}
    if any(not isinstance(row.get(key), str) or not row[key] for row in rows):
        return 'invalid_response', {}
    matches = [row for row in rows if row[key] == value]
    if not matches:
        return 'not_observed', {}
    if len(matches) != 1:
        return 'invalid_response', {}
    return 'observed', matches[0]


def node_status(node: str, storage: str, expected_type: str,
                deadline: float) -> dict[str, Any]:
    """Project node status only; do not infer backend registration or safety."""
    state, row = select_unique(read_bounded(f'/nodes/{node}/storage', deadline),
                               'storage', storage)
    if not request_budget(deadline):
        state = 'deadline_exceeded'
    output = {'node': node, 'state': state}
    if state != 'observed':
        return output
    if row.get('type') != expected_type:
        output['state'] = 'type_mismatch'
    elif any(type(row.get(key)) not in (bool, int) or row[key] not in (0, 1)
             for key in ('active', 'enabled')):
        output['state'] = 'invalid_response'
    else:
        output['state'] = ('disabled' if not row['enabled'] else
                           'active' if row['active'] else 'inactive')
    return output


def validate_nodes(nodes: list[dict] | None) -> dict[str, str] | None:
    """Validate an explicit node census; reject duplicates and unknown status."""
    if not nodes or len(nodes) > MAX_NODES:
        return None
    mapping = {}
    for row in nodes:
        name, status = row.get('node'), row.get('status')
        if (not isinstance(name, str) or not NODE.fullmatch(name)
                or name in mapping or status not in ('online', 'offline', 'unknown')):
            return None
        mapping[name] = status
    return mapping


def request_budget(deadline: float) -> float:
    """Return remaining bounded GET budget; zero prevents dispatch."""
    return max(0, min(REQUEST_BUDGET, deadline - time.monotonic()))


def read_bounded(route: str, deadline: float) -> list[dict] | None:
    """Read only within the common observation budget."""
    budget = request_budget(deadline)
    return read_list(route, timeout=budget) if budget else None


def config_snapshot(config: dict) -> str | None:
    """Compare exact JSON value types and fields privately, never emit them."""
    try:
        return json.dumps(config, sort_keys=True, separators=(',', ':'),
                          ensure_ascii=True, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return None


def collect_node(node: str, status: str, storage: str, expected_type: str,
                 deadline: float) -> dict:
    """Avoid contacting an offline or unknown node or dispatching late GETs."""
    if status != 'online':
        return {'node': node, 'state': f'node_{status}'}
    return node_status(node, storage, expected_type, deadline)


def collect_nodes(nodes: dict[str, str], storage: str, kind: str,
                  deadline: float) -> list[dict]:
    """Limit concurrency and share the deadline with queued work."""
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(collect_node, name, nodes[name], storage,
                                   kind, deadline) for name in sorted(nodes)]
        return [future.result() for future in futures]


def corroborate(storage: str, snapshot: str, nodes: dict[str, str],
                deadline: float) -> str:
    """Compare census and full selected config, without disclosing fields."""
    final_nodes = validate_nodes(read_bounded('/nodes', deadline))
    if not request_budget(deadline):
        return 'deadline_exceeded'
    if final_nodes is None:
        return 'membership_unavailable'
    if final_nodes != nodes:
        return 'membership_changed'
    state, config = select_unique(read_bounded('/storage', deadline),
                                  'storage', storage)
    if not request_budget(deadline):
        return 'deadline_exceeded'
    if state == 'not_observed':
        return 'configuration_not_observed'
    if state != 'observed':
        return 'configuration_unavailable'
    final = config_snapshot(config)
    if final is None:
        return 'configuration_unavailable'
    if final != snapshot:
        return 'configuration_changed'
    return 'corroborated'


def observe(storage: str) -> dict[str, Any]:
    """Collect bounded cluster observations without authorizing any action."""
    if not isinstance(storage, str) or not IDENTITY.fullmatch(storage):
        raise ValueError('invalid storage ID')
    deadline = time.monotonic() + OBSERVATION_BUDGET
    report = {'storage': storage, 'state': 'unavailable', 'nodes': [],
              'complete': False, 'stability': 'not_corroborated',
              'compatibility_verified': False, 'apply_allowed': False}
    state, config = select_unique(read_bounded('/storage', deadline),
                                  'storage', storage)
    report['state'] = state
    if not request_budget(deadline):
        report['state'] = report['stability'] = 'deadline_exceeded'
        return report
    if state != 'observed':
        return report
    kind, snapshot = config.get('type'), config_snapshot(config)
    if not isinstance(kind, str) or not IDENTITY.fullmatch(kind) or snapshot is None:
        report['state'] = 'invalid_response'
        return report
    report['type'] = kind
    nodes = validate_nodes(read_bounded('/nodes', deadline))
    if not request_budget(deadline):
        report['state'] = report['stability'] = 'deadline_exceeded'
        return report
    if nodes is None:
        report['state'] = 'node_inventory_unavailable'
        return report
    report['nodes'] = collect_nodes(nodes, storage, kind, deadline)
    return finalize(report, corroborate(storage, snapshot, nodes, deadline))


def finalize(report: dict, stability: str) -> dict:
    """Withhold completeness unless endpoint corroboration succeeded."""
    report['stability'] = stability
    if stability != 'corroborated':
        report['state'] = ('deadline_exceeded' if stability == 'deadline_exceeded'
                           else 'inconsistent' if stability.endswith('_changed')
                           else 'partial')
        return report
    report['complete'] = all(row['state'] in ('active', 'inactive', 'disabled')
                             for row in report['nodes'])
    report['state'] = 'observed' if report['complete'] else 'partial'
    return report


def main() -> int:
    """Print read-only JSON; incomplete observation exits 2."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--storage', required=True)
    args = parser.parse_args()
    if not IDENTITY.fullmatch(args.storage):
        parser.error('invalid storage ID')
    report = observe(args.storage)
    print(json.dumps(report, indent=2))
    return 0 if report['complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
