"""Find the RDMA devices of the node and their addresses."""
from __future__ import annotations

import ipaddress
from pathlib import Path
import re
from typing import Any

import perf_network
import perf_process

RDMA_TOOLS = ('/usr/bin/rdma', '/usr/sbin/rdma')


def _read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ''


def _rdma_port(device: Path, ifname: str) -> int | None:
    """Resolve a port through gid_attrs when sysfs exposes netdev names there."""
    ports = device / 'ports'
    if not ports.is_dir():
        return None
    for port in sorted(ports.iterdir(), key=lambda p: p.name):
        ndevs = port / 'gid_attrs' / 'ndevs'
        if not ndevs.is_dir():
            continue
        if any(_read(item) == ifname for item in ndevs.iterdir()):
            try:
                return int(port.name)
            except ValueError:
                return None
    return None


def _rdma_tool() -> str:
    for candidate in RDMA_TOOLS:
        if Path(candidate).is_file():
            return candidate
    return ''


def parse_rdma_link(text: str) -> list[dict[str, Any]]:
    """Parse ``rdma link show`` output into RDMA-device/netdev mappings.

    This is intentionally the primary discovery path.  Renamed Ethernet
    interfaces do not always retain a useful ``/sys/class/net/<if>/device/
    infiniband`` relationship, while iproute2 reports the authoritative mapping
    directly, for example::

        link rocep95s0f0/1 state ACTIVE physical_state LINK_UP netdev nic4
    """
    rows: list[dict[str, Any]] = []
    pattern = re.compile(
        r'^\s*link\s+(?P<device>[^/\s]+)/(?P<port>\d+)\s+'
        r'state\s+(?P<state>\S+)'
        r'(?:\s+physical_state\s+(?P<physical>\S+))?'
        r'(?:\s+netdev\s+(?P<netdev>\S+))?\s*$',
        re.IGNORECASE,
    )
    for line in text.splitlines():
        match = pattern.match(line)
        if not match or not match.group('netdev'):
            continue
        rows.append({
            'rdma_device': match.group('device'),
            'rdma_port': int(match.group('port')),
            'rdma_state': (match.group('state') or '').upper(),
            'rdma_physical_state': (match.group('physical') or '').upper(),
            'ifname': match.group('netdev'),
        })
    return rows


def rdma_links(strict: bool = False) -> list[dict[str, Any]]:
    """Implement the rdma links operation used by this module."""
    tool = _rdma_tool()
    if not tool:
        if strict:
            raise RuntimeError('RDMA link tool is unavailable; mapping has not been verified')
        return []
    proc = perf_process.run([tool, 'link', 'show'], 10)
    if proc.returncode:
        if strict:
            raise RuntimeError(proc.stderr.strip() or 'RDMA link query failed')
        return []
    return parse_rdma_link(proc.stdout or '')


def _related_netdevs(ifname: str) -> list[str]:
    """Return the RDMA netdev and any Linux upper/master devices.

    RoCE commonly lives on a physical netdev while the IP address used for the
    GID is configured on a bridge, bond, VLAN or renamed upper interface.
    """
    ordered: list[str] = []
    queue = [ifname]
    seen: set[str] = set()
    while queue:
        current = queue.pop(0)
        if not current or current in seen:
            continue
        seen.add(current)
        ordered.append(current)
        root = perf_network.SYS_CLASS_NET / current
        candidates: list[Path] = []
        master = root / 'master'
        if master.exists():
            candidates.append(master)
        try:
            candidates.extend(sorted(root.glob('upper_*'), key=lambda item: item.name))
        except OSError:
            pass
        for candidate in candidates:
            try:
                name = candidate.resolve().name
            except OSError:
                continue
            if name and name not in seen:
                queue.append(name)
    return ordered


def _gid_ip(value: str) -> str:
    """Return an IP address represented by an RDMA GID, if any."""
    value = value.strip()
    if not value:
        return ''
    try:
        gid = ipaddress.IPv6Address(value)
    except ipaddress.AddressValueError:
        return ''
    if gid.ipv4_mapped:
        address = gid.ipv4_mapped
    else:
        address = gid
    if address.is_unspecified or address.is_loopback or address.is_link_local:
        return ''
    return str(address)


def rdma_gid_addresses(device: str, port: int) -> list[dict[str, Any]]:
    """Return IP-like GIDs for one RDMA device/port.

    This is an important fallback when the kernel RDMA netdev itself has no IP
    but an upper Linux interface owns the address represented by the RoCE GID.
    """
    root = Path('/sys/class/infiniband') / device / 'ports' / str(port) / 'gids'
    if not root.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for entry in sorted(root.iterdir(), key=lambda item: int(item.name) if item.name.isdigit() else 999999):
        if not entry.name.isdigit():
            continue
        address = _gid_ip(_read(entry))
        if address:
            rows.append({'gid_index': int(entry.name), 'address': address})
    return rows


def _gid_index_for_address(device: str, port: int, address: str) -> int | None:
    """Return the GID index representing a selected local source address."""
    for row in rdma_gid_addresses(device, port):
        if row['address'] == address:
            return int(row['gid_index'])
    return None


def _rdma_from_sysfs(networks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compatibility fallback for hosts where ``rdma link`` is unavailable."""
    rows: list[dict[str, Any]] = []
    for net in networks:
        ib_root = perf_network.SYS_CLASS_NET / net['ifname'] / 'device' / 'infiniband'
        if not ib_root.is_dir():
            continue
        for device in sorted(ib_root.iterdir(), key=lambda p: p.name):
            port = _rdma_port(device, net['ifname'])
            if not port:
                continue
            row = dict(net)
            row.update(_rdma_metadata(device.name, port))
            rows.append(row)
    return rows


def _rdma_network_indexes(
    networks: list[dict[str, Any]],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    """Index local network rows by interface name and address."""
    by_ifname: dict[str, list[dict[str, Any]]] = {}
    by_address: dict[str, list[dict[str, Any]]] = {}
    for net in networks:
        by_ifname.setdefault(net['ifname'], []).append(net)
        by_address.setdefault(net['address'], []).append(net)
    return by_ifname, by_address


def _rdma_link_networks(
    link: dict[str, Any],
    by_ifname: dict[str, list[dict[str, Any]]],
    by_address: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Return unique local IP rows usable by one RDMA provider link."""
    device = str(link['rdma_device'])
    port = int(link['rdma_port'])
    rdma_netdev = str(link['ifname'])
    related: list[dict[str, Any]] = []
    for name in _related_netdevs(rdma_netdev):
        related.extend(by_ifname.get(name, []))
    gids: list[dict[str, Any]] = []
    for gid in rdma_gid_addresses(device, port):
        gids.extend(by_address.get(str(gid['address']), []))
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for net in gids or related:
        key = (str(net['ifname']), str(net['address']))
        if key not in seen:
            seen.add(key)
            rows.append(net)
    return rows


def _rdma_endpoint_row(
    link: dict[str, Any], net: dict[str, Any],
) -> dict[str, Any]:
    """Build one normalized RDMA endpoint row."""
    device = str(link['rdma_device'])
    port = int(link['rdma_port'])
    row = dict(net)
    row.update(_rdma_metadata(device, port))
    row['rdma_device'] = device
    row['rdma_port'] = port
    row['rdma_netdev'] = str(link['ifname'])
    row['address_ifname'] = str(net['ifname'])
    row['gid_index'] = _gid_index_for_address(device, port, str(net['address']))
    row['rdma_state'] = str(link.get('rdma_state') or row.get('rdma_state') or '')
    row['rdma_physical_state'] = str(link.get('rdma_physical_state') or '')
    return row


def _rdma_key(row: dict[str, Any]) -> tuple[str, int, str, str]:
    """Return the de-duplication key for an RDMA endpoint row."""
    return (
        str(row['rdma_device']), int(row['rdma_port']),
        str(row.get('address_ifname') or row['ifname']), str(row['address']),
    )


def _sysfs_rdma_endpoint(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize one endpoint produced by the older sysfs fallback."""
    result = dict(row)
    result['rdma_netdev'] = str(result['ifname'])
    result['address_ifname'] = str(result['ifname'])
    result['gid_index'] = _gid_index_for_address(
        str(result['rdma_device']), int(result['rdma_port']), str(result['address']))
    return result


def rdma_interfaces(networks: list[dict[str, Any]] | None = None, *, strict: bool = False) -> list[dict[str, Any]]:
    """Return routable IP-addressed RDMA endpoints from RDMA core and sysfs."""
    networks = perf_network.local_interfaces() if networks is None else networks
    by_ifname, by_address = _rdma_network_indexes(networks)
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, int, str, str]] = set()
    for link in (rdma_links(strict=True) if strict else rdma_links()):
        for net in _rdma_link_networks(link, by_ifname, by_address):
            row = _rdma_endpoint_row(link, net)
            key = _rdma_key(row)
            if key not in seen:
                seen.add(key)
                rows.append(row)
    for raw in _rdma_from_sysfs(networks):
        row = _sysfs_rdma_endpoint(raw)
        key = _rdma_key(row)
        if key not in seen:
            seen.add(key)
            rows.append(row)
    rows.sort(key=lambda row: (
        row['network'], row['rdma_device'], row['rdma_port'], row['address']))
    return rows


def _rdma_metadata(device: str, port: int) -> dict[str, Any]:
    root = Path('/sys/class/infiniband') / device / 'ports' / str(port)
    return {
        'rdma_device': device, 'rdma_port': port,
        'rdma_state': _read(root / 'state'),
        'rdma_physical_state': _read(root / 'phys_state'),
        'link_layer': _read(root / 'link_layer'),
        'rate': _read(root / 'rate'),
    }


def ensure_rdma_endpoint(device: str, port: int, address: str) -> dict[str, Any]:
    """Ensure rdma endpoint."""
    address = perf_network.ensure_local_address(address)
    for row in rdma_interfaces():
        if (row['rdma_device'] == device and int(row['rdma_port']) == port
                and row['address'] == address):
            return row
    raise ValueError(
        f'RDMA endpoint is not available locally: {device}/{port} {address}')
