#!/usr/bin/env python3
"""Compare reported SAN identities across nodes; never authorize storage writes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import re

if __package__:
    from . import native_device_observation as device
    from . import storage_node_observation as cluster
else:
    import native_device_observation as device
    import storage_node_observation as cluster

WWID = re.compile(r'[A-Za-z0-9_.:+-]{1,180}\Z')
PREFIXES = ('scsi-', 'nvme-', 'dm-uuid-mpath-')


def valid_wwid(value: object) -> bool:
    """Accept exact, bounded opaque WWID strings; do not normalize them."""
    return (isinstance(value, str) and bool(WWID.fullmatch(value))
            and value not in ('.', '..'))


def valid_rows(rows: list[dict] | None) -> bool:
    """Reject ambiguous labels and identity keys for the entire response."""
    if rows is None:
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


def inspect_node(node: str, status: str, reference: tuple[str, int]) -> dict:
    """Compare independent SAN responses without exposing identifiers."""
    result = {'node': node, 'state': 'unavailable'}
    if status != 'online':
        result['state'] = f'node_{status}'
        return result
    rows = device.read_rows(node, 'san')
    if rows is None:
        return result
    if not valid_rows(rows):
        result['state'] = 'invalid_response'
        return result
    row = next((item for item in rows if item['wwid'] == reference[0]), None)
    if row is None:
        result['state'] = 'not_observed'
    elif identity(row) is None:
        result['state'] = 'identity_incomplete'
    elif identity(row) != reference:
        result['state'] = 'size_mismatch'
    else:
        result['state'] = 'matching_report'
    return result


def observe(node: str, path: str) -> dict:
    """Use a fresh native reference and compare only reported identity fields."""
    if not isinstance(node, str) or not device.NODE.fullmatch(node) or not device.valid_device(path):
        raise ValueError('invalid node or device label')
    report = {'schema': 'pve-toolkit/san-identity-observation/1', 'reference_node': node,
              'state': 'reference_unavailable', 'nodes': [], 'complete': False,
              'identity_verified': False, 'ownership_verified': False,
              'exclusive_access_verified': False, 'apply_allowed': False}
    nodes = cluster.validate_nodes(cluster.read_list('/nodes'))
    if nodes is None or nodes.get(node) != 'online':
        return report
    rows = device.read_rows(node, 'san')
    if not valid_rows(rows):
        return report
    match = next((row for row in rows if row['devpath'] == path), None)
    reference = identity(match) if match is not None else None
    if reference is None:
        report['state'] = 'reference_identity_incomplete'
        return report
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(inspect_node, name, nodes[name], reference)
                   for name in sorted(nodes)]
        report['nodes'] = [future.result() for future in futures]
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
