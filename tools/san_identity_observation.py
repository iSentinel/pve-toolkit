#!/usr/bin/env python3
"""Compare reported SAN identities across nodes; never authorize storage writes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import re
import time

if __package__:
    from . import native_device_observation as device
    from . import storage_node_observation as cluster
else:
    import native_device_observation as device
    import storage_node_observation as cluster

WWID = re.compile(r'[A-Za-z0-9_.:+-]{1,180}\Z')
OBSERVATION_BUDGET = 45
REQUEST_BUDGET = 15
PREFIXES = ('scsi-', 'nvme-', 'dm-uuid-mpath-')


def valid_wwid(value: object) -> bool:
    """Accept exact, bounded opaque WWID strings; do not normalize them."""
    return (isinstance(value, str) and bool(WWID.fullmatch(value))
            and value not in ('.', '..'))


def valid_rows(rows: list[dict] | None) -> bool:
    """Reject ambiguous labels and identity keys for the entire response."""
    if rows is None or not all(isinstance(row, dict) for row in rows):
        return False
    paths = [row.get('devpath') for row in rows]
    keys = [row.get('wwid') for row in rows]
    return (all(device.valid_device(path) for path in paths)
            and all(valid_wwid(key) for key in keys)
            and len(set(paths)) == len(paths) and len(set(keys)) == len(keys))


def identity(row: dict) -> tuple[str, int] | None:
    """Require a reported native WWID link and positive integer capacity."""
    key, size = row.get('wwid'), row.get('size')
    if not valid_wwid(key) or type(size) is not int or size <= 0:
        return None
    links = {f'/dev/disk/by-id/{prefix}{key}' for prefix in PREFIXES}
    link = row.get('by-id')
    if not isinstance(link, str) or link not in links:
        return None
    return key, size


def request_budget(deadline: float) -> float:
    """Do not start queued GETs after the aggregate observation budget."""
    return max(0, min(REQUEST_BUDGET, deadline - time.monotonic()))


def read_membership(deadline: float) -> dict[str, str] | None:
    """Read the native census within the remaining observation budget."""
    budget = request_budget(deadline)
    return cluster.validate_nodes(cluster.read_list('/nodes', timeout=budget)) if budget else None


def read_san(node: str, deadline: float) -> list[dict] | None:
    """Read bounded SAN rows only while the common deadline permits."""
    budget = request_budget(deadline)
    return device.read_rows(node, 'san', timeout=budget) if budget else None


def inspect_node(node: str, status: str, reference: tuple[str, int],
                 deadline: float, reference_path: str | None = None) -> dict:
    """Compare independent SAN responses without exposing identifiers."""
    result = {'node': node, 'state': 'unavailable'}
    if status != 'online':
        result['state'] = f'node_{status}'
        return result
    if not request_budget(deadline):
        result['state'] = 'deadline_exceeded'
        return result
    rows = read_san(node, deadline)
    if not request_budget(deadline):
        result['state'] = 'deadline_exceeded'
        return result
    if rows is None:
        return result
    if not valid_rows(rows):
        result['state'] = 'invalid_response'
        return result
    row = next((item for item in rows if item['wwid'] == reference[0]), None)
    if row is None:
        result['state'] = 'not_observed'
    elif reference_path is not None and row['devpath'] != reference_path:
        result['state'] = 'reference_path_changed'
    elif identity(row) is None:
        result['state'] = 'identity_incomplete'
    elif identity(row) != reference:
        result['state'] = 'size_mismatch'
    else:
        result['state'] = 'matching_report'
    return result


def reference_row(rows: list[dict] | None, path: str) -> tuple[str, int, str] | None:
    """Bind the selected path to exact WWID, capacity and reported link."""
    if not valid_rows(rows):
        return None
    row = next((item for item in rows if item['devpath'] == path), None)
    value = identity(row) if row is not None else None
    return (*value, row['by-id']) if value is not None else None


def corroborate(node: str, path: str, nodes: dict[str, str],
                reference: tuple[str, int, str], deadline: float) -> str:
    """Compare endpoints of observation; do not claim continuous stability."""
    final_nodes = read_membership(deadline)
    final_rows = read_san(node, deadline) if final_nodes == nodes else None
    if not request_budget(deadline):
        return 'deadline_exceeded'
    if final_nodes is None:
        return 'membership_unavailable'
    if final_nodes != nodes:
        return 'membership_changed'
    if not valid_rows(final_rows):
        return 'reference_unavailable'
    if reference_row(final_rows, path) != reference:
        return 'reference_changed'
    return 'corroborated'


def collect(nodes: dict[str, str], node: str, path: str,
            reference: tuple[str, int], deadline: float) -> list[dict]:
    """Limit concurrency and apply the same budget even to queued requests."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(inspect_node, name, nodes[name], reference,
                               deadline, path if name == node else None)
                   for name in sorted(nodes)]
        return [future.result() for future in futures]


def observe(node: str, path: str) -> dict:
    """Compare bounded observations, corroborating census and reference."""
    if not isinstance(node, str) or not device.NODE.fullmatch(node) or not device.valid_device(path):
        raise ValueError('invalid node or device label')
    deadline = time.monotonic() + OBSERVATION_BUDGET
    report = {'schema': 'pve-toolkit/san-identity-observation/1', 'reference_node': node,
              'state': 'reference_unavailable', 'nodes': [], 'complete': False,
              'stability': 'not_corroborated', 'identity_verified': False,
              'ownership_verified': False, 'exclusive_access_verified': False,
              'apply_allowed': False}
    nodes = read_membership(deadline)
    if not request_budget(deadline):
        report['state'] = report['stability'] = 'deadline_exceeded'
        return report
    if nodes is None or nodes.get(node) != 'online':
        return report
    rows = read_san(node, deadline)
    if not request_budget(deadline):
        report['state'] = report['stability'] = 'deadline_exceeded'
        return report
    if not valid_rows(rows):
        return report
    reference = reference_row(rows, path)
    if reference is None:
        report['state'] = 'reference_identity_incomplete'
        return report
    report['nodes'] = collect(nodes, node, path, reference[:2], deadline)
    stability = corroborate(node, path, nodes, reference, deadline)
    report['stability'] = stability
    if stability != 'corroborated':
        report['state'] = ('deadline_exceeded' if stability == 'deadline_exceeded'
                           else 'inconsistent' if stability.endswith('_changed')
                           else 'partial')
        return report
    report['complete'] = all(row['state'] == 'matching_report' for row in report['nodes'])
    report['state'] = ('matching_reports' if report['complete'] and len(nodes) > 1
                       else 'single_node_only' if report['complete'] else 'partial')
    return report


def main() -> int:
    """Print advisory observations only; exit 2 without multi-node matches."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', required=True)
    parser.add_argument('--device', required=True)
    args = parser.parse_args()
    try:
        report = observe(args.node, args.device)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))
    return 0 if report['state'] == 'matching_reports' else 2


if __name__ == '__main__':
    raise SystemExit(main())
