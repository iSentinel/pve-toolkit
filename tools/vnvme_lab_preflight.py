#!/usr/bin/env python3
"""Collect read-only prerequisites for an isolated Virtual NVMe lab."""
from __future__ import annotations

import argparse
import json
import re
from typing import Any
import subprocess

if __package__:
    from . import cgroup_containment_observation as cgroup
    from .pve_toolkit_native_capture import capture_json
else:
    import cgroup_containment_observation as cgroup
    from pve_toolkit_native_capture import capture_json

SCHEMA = 'pve-toolkit/vnvme-lab-preflight/1'
NODE = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,62}\Z')
VERSION = re.compile(r'9\.3(?:\.[0-9]+)?\Z')
QUORUM_PROBE = ('use PVE::Cluster; use JSON::PP; '
                'print encode_json({mounted=>'
                'PVE::Cluster::check_cfs_is_mounted(1)?1:0,'
                'quorate=>PVE::Cluster::check_cfs_quorum(1)?1:0});')
COMMANDS = {
    'version': ['/usr/bin/pvesh', 'get', '/version', '--output-format', 'json'],
    'cluster': ['/usr/bin/pvesh', 'get', '/cluster/status', '--output-format', 'json'],
    'quorum': ['/usr/bin/perl', '-e', QUORUM_PROBE],
}


def binary(value: Any) -> bool:
    """Accept native integer/boolean flags, never strings or floats."""
    return type(value) in (int, bool) and value in (0, 1)


def cluster_summary(rows: Any) -> dict[str, Any] | None:
    """Project a strict census without returning host names or addresses."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= 65:
        return None
    nodes = {}
    clusters = []
    for row in rows:
        if not isinstance(row, dict):
            return None
        if row.get('type') == 'cluster':
            clusters.append(row)
        elif row.get('type') == 'node':
            name = row.get('name')
            if (not isinstance(name, str) or not NODE.fullmatch(name)
                    or name in nodes or not binary(row.get('online'))):
                return None
            nodes[name] = bool(row['online'])
        else:
            return None
    if not nodes or len(clusters) > 1:
        return None
    record = clusters[0] if clusters else None
    if record is not None and (not binary(record.get('quorate'))
                               or type(record.get('nodes')) is not int
                               or record['nodes'] != len(nodes)):
        return None
    return {'node_count': len(nodes), 'online_count': sum(nodes.values()),
            'cluster_record': record is not None,
            'reported_quorum': bool(record['quorate']) if record else None}


def quorum_summary(value: Any) -> dict[str, bool] | None:
    """Require both native mount and quorum observations."""
    if (not isinstance(value, dict) or value.keys() != {'mounted', 'quorate'}
            or not all(binary(item) for item in value.values())):
        return None
    return {key: bool(item) for key, item in value.items()}


def capture(name: str) -> Any:
    """Use fixed native read-only commands, with bounded capture."""
    try:
        return capture_json(COMMANDS[name], timeout=10, limit=256 * 1024)
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired):
        return None


def assess(version: Any, cluster: Any, quorum: Any,
           containment: dict[str, Any]) -> dict[str, Any]:
    """Report blockers; observations never establish test authorization."""
    release = version.get('version') if isinstance(version, dict) else None
    supported = isinstance(release, str) and bool(VERSION.fullmatch(release))
    census, native = cluster_summary(cluster), quorum_summary(quorum)
    issues = []
    if not supported:
        issues.append('pve-9.3-not-observed')
    if not census or not census['cluster_record'] or census['node_count'] < 3:
        issues.append('three-node-census-not-observed')
    if not census or census['online_count'] != census['node_count']:
        issues.append('all-nodes-online-not-observed')
    if not census or census['reported_quorum'] is not True:
        issues.append('cluster-quorum-not-observed')
    if not native or not all(native.values()):
        issues.append('native-mount-quorum-not-observed')
    if containment.get('mount') != 'read-write-reported':
        issues.append('writable-cgroup-not-observed')
    return {'schema': SCHEMA, 'pve_9_3_observed': supported,
            'cluster': census, 'native': native,
            'cgroup_mount': containment.get('mount'), 'issues': issues,
            'prerequisites_observed': not issues,
            'isolation_verified': False, 'voting_topology_verified': False,
            'delegation_verified': False, 'fault_tests_allowed': False,
            'publication_allowed': False, 'mutation_allowed': False,
            'release_allowed': False}


def main() -> int:
    """Emit advisory JSON and return HOLD even with complete observations."""
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(json.dumps(assess(capture('version'), capture('cluster'),
                            capture('quorum'), cgroup.observe()), sort_keys=True))
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
