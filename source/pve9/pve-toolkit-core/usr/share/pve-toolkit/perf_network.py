"""Read the network interfaces of the node and check addresses and ports."""
from __future__ import annotations

import hashlib
import ipaddress
import json
from pathlib import Path
import re
import subprocess
from typing import Any

import perf_process

SYS_CLASS_NET = Path('/sys/class/net')
IP = '/usr/sbin/ip'


def validate_peer(server: str, bind: str) -> None:
    """Validate peer."""
    peer, source = ipaddress.ip_address(server), ipaddress.ip_address(bind)
    if peer.version != source.version:
        raise ValueError('Source and destination must use the same IP family')
    if peer == source or peer.is_unspecified or peer.is_multicast or peer.is_loopback or peer.is_link_local:
        raise ValueError('Select a remote unicast benchmark address')


def local_interfaces() -> list[dict[str, Any]]:
    """Implement the local interfaces operation used by this module."""
    interfaces = _raw_interfaces()
    rows: list[dict[str, Any]] = []
    for iface in interfaces:
        rows.extend(_interface_addresses(iface))
    rows.sort(key=lambda row: (
        row['family'], row['network'], row['ifname'], row['address']))
    return rows


def _interface_addresses(iface: dict[str, Any]) -> list[dict[str, Any]]:
    ifname = str(iface.get('ifname') or '')
    if not ifname or ifname == 'lo':
        return []
    rows = []
    for addr in iface.get('addr_info') or []:
        row = _address_row(iface, addr)
        if row:
            rows.append(row)
    return rows


def _address_row(iface: dict[str, Any], addr: dict[str, Any]) -> dict[str, Any] | None:
    family = str(addr.get('family') or '')
    local = str(addr.get('local') or '')
    if family not in {'inet', 'inet6'} or not local or addr.get('scope') == 'host':
        return None
    ip = ipaddress.ip_address(local)
    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return None
    prefix = int(addr.get('prefixlen') or 0)
    network = ipaddress.ip_network(f'{local}/{prefix}', strict=False)
    return {
        'ifname': str(iface.get('ifname') or ''), 'address': local,
        'prefix': prefix, 'network': network.with_prefixlen,
        'family': 'ipv4' if family == 'inet' else 'ipv6',
        'operstate': str(iface.get('operstate') or '').upper(),
        'mtu': int(iface.get('mtu') or 0),
    }


def _raw_interfaces() -> list[dict[str, Any]]:
    proc = perf_process.run([IP, '-j', 'address', 'show'], 10)
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or 'ip address show failed')
    data = json.loads(proc.stdout or '[]')
    if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
        raise ValueError('Invalid interface inventory')
    if len(data) > 1024:
        raise ValueError('Interface inventory exceeds 1024 entries')
    return data


def _net_read(path: Path) -> str:
    try:
        with path.open('rb') as stream:
            raw = stream.read(4097)
        return raw.decode(errors='replace').strip() if len(raw) <= 4096 else ''
    except OSError:
        return ''


def default_route_interfaces() -> tuple[set[str], bool, str]:
    names: set[str] = set()
    try:
        for family in ('-4', '-6'):
            proc = perf_process.run([IP, family, '-j', 'route', 'show', 'default'], 4)
            if proc.returncode:
                return names, False, proc.stderr.strip() or 'Default route query failed'
            rows = json.loads(proc.stdout or '[]')
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise ValueError('Invalid default route response')
            for row in rows:
                if row.get('dev'):
                    names.add(str(row['dev']))
                hops = row.get('nexthops') or []
                if not isinstance(hops, list) or any(not isinstance(hop, dict) for hop in hops):
                    raise ValueError('Invalid default route nexthops')
                for hop in hops:
                    if hop.get('dev'):
                        names.add(str(hop['dev']))
        return names, True, ''
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        return names, False, str(exc)


def _driver_netdevs(ifname: str) -> list[str]:
    """Bounded traversal of lower bridge/bond/VLAN members for driver evidence."""
    queue, seen = [ifname], set()
    while queue and len(seen) < 128:
        name = queue.pop(0)
        if name in seen or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,64}', name):
            continue
        seen.add(name)
        root = SYS_CLASS_NET / name
        try:
            links = list(root.glob('lower_*')) + list((root / 'brif').glob('*'))
            for link in links[:128]:
                queue.append(link.resolve().name)
        except OSError:
            continue
    return sorted(seen)


def _interface_metadata(row: dict[str, Any], defaults: set[str], routes_ok: bool) -> dict[str, Any]:
    result = dict(row)
    name = str(row.get('ifname') or '')
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,64}', name):
        raise ValueError('Invalid local interface name')
    net = SYS_CLASS_NET / name
    drivers = set()
    for relative in _driver_netdevs(name):
        if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,64}', relative):
            continue
        link = SYS_CLASS_NET / relative / 'device/driver'
        try:
            if link.exists():
                drivers.add(link.resolve().name)
        except OSError:
            pass
    carrier = _net_read(net / 'carrier')
    up = carrier != '0' and (row.get('operstate') == 'UP' or (row.get('operstate') == 'UNKNOWN' and carrier == '1'))
    result.update(driver=', '.join(sorted(drivers)) or '',
                  carrier=carrier if carrier in {'0', '1'} else None,
                  link_ready=bool(up), default_route=name in defaults if routes_ok else None)
    result['management_hint'] = name.casefold() == 'idrac' and 'cdc_ether' in drivers
    result['reason'] = ('Possible out-of-band management interface; excluded from benchmark selection by default' if result['management_hint'] else '') if up else 'Link state is down or has not been verified'
    return result


def endpoint_fingerprint(row: dict[str, Any]) -> str:
    keys = ('ifname', 'address', 'prefix', 'network', 'family', 'mtu', 'driver',
            'operstate', 'carrier', 'default_route', 'management_hint', 'rdma_device', 'rdma_port',
            'gid_index', 'rdma_state', 'rdma_physical_state', 'link_layer')
    data = {key: row.get(key) for key in keys}
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def ensure_local_address(value: str) -> str:
    """Ensure local address."""
    address = str(ipaddress.ip_address(value))
    if address not in {row['address'] for row in local_interfaces()}:
        raise ValueError(f'Address is not configured on this node: {address}')
    return address


def validate_port(value: int) -> int:
    """Validate port."""
    if value < 1024 or value > 65535:
        raise ValueError('Port must be between 1024 and 65535')
    return value
