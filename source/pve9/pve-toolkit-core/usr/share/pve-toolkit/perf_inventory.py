"""Describe all endpoints of the node and check a chosen endpoint."""
from __future__ import annotations

from pathlib import Path
import re
import socket
import subprocess
import time
from typing import Any

import perf_iperf
import perf_network
import perf_perftest
import perf_rdma


def network_inventory() -> dict[str, Any]:
    """Bounded, read-only address/RDMA/default-route evidence; never runs traffic."""
    raw = perf_network._raw_interfaces()
    addresses = [row for iface in raw for row in perf_network._interface_addresses(iface)]
    defaults, routes_ok, route_error = perf_network.default_route_interfaces()
    interfaces = [perf_network._interface_metadata(row, defaults, routes_ok) for row in addresses]
    checks = []
    if not routes_ok:
        checks.append({'status': 'Unknown', 'object': 'Default routes', 'message': route_error})
    try:
        rdma = perf_rdma.rdma_interfaces(addresses, strict=True)
        rdma_ok = True
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        rdma = []
        rdma_ok = False
        checks.append({'status': 'Unknown', 'object': 'RDMA mapping', 'message': str(exc)})
    rdma_rows = []
    for row in rdma:
        item = perf_network._interface_metadata(row, defaults, routes_ok)
        # ACTIVE alone is not proof of a configured IP/GID; rows already require mapping.
        item['link_ready'] = item['link_ready'] and bool(re.search(r'\bACTIVE\b', str(item.get('rdma_state') or '').upper()))
        item['reason'] = '' if item['link_ready'] else 'RDMA port or address interface is not active'
        item['fingerprint'] = perf_network.endpoint_fingerprint(item)
        rdma_rows.append(item)
    for row in interfaces:
        mapped = [r for r in rdma_rows if r['address'] == row['address'] and r['ifname'] == row['ifname']]
        row['rdma_capability'] = 'Mapped' if mapped else 'Not mapped' if rdma_ok else 'Unknown'
        row['fingerprint'] = perf_network.endpoint_fingerprint(row)
    links = list(interfaces)
    addressed = {r['ifname'] for r in interfaces}
    for iface in raw:
        name = iface.get('ifname')
        if not name or name == 'lo' or name in addressed:
            continue
        item = perf_network._interface_metadata({'ifname': name, 'address': '', 'operstate': str(iface.get('operstate') or '').upper(), 'mtu': iface.get('mtu')}, defaults, routes_ok)
        item.update(reason='No usable unicast IP address; configure addressing before a benchmark', rdma_capability='Unknown', link_ready=False)
        links.append(item)
    try:
        iperf = perf_iperf.iperf3_info()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        iperf = {'available': False, 'error': str(exc), 'version': '', 'multithread_streams': False}
    return {'ok': True, 'read_only': True, 'sampled_at': int(time.time()),
            'node': socket.gethostname().split('.')[0], 'interfaces': interfaces,
            'links': links, 'rdma_interfaces': rdma_rows, 'iperf3': iperf,
            'perftest': {test: Path(binary).is_file() for test, binary in perf_perftest.RDMA_TESTS.items()},
            'routes_ok': routes_ok, 'rdma_ok': rdma_ok, 'checks': checks}


def validate_endpoint_guard(guard: dict[str, Any]) -> None:
    name, fingerprint = guard.get('ifname'), guard.get('fingerprint')
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,64}', name) or not isinstance(fingerprint, str) or not re.fullmatch(r'[a-f0-9]{64}', fingerprint):
        raise ValueError('Invalid expected endpoint identity')
    inventory = network_inventory()
    rows = inventory['rdma_interfaces'] if guard.get('device') else inventory['interfaces']
    matches = [row for row in rows if row['ifname'] == name and row['address'] == guard.get('bind') and
               (not guard.get('device') or (row.get('rdma_device') == guard['device'] and row.get('rdma_port') == guard.get('ib_port')))]
    if len(matches) != 1 or matches[0]['fingerprint'] != fingerprint or not matches[0]['link_ready']:
        raise ValueError('Selected network endpoint changed or is not active; reload interfaces and confirm a new test')
