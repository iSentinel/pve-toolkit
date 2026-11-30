#!/usr/bin/python3
"""Bounded pveperf, iperf3 and RDMA perftest helpers for PVE Toolkit."""
from __future__ import annotations

import argparse
import heapq
import fcntl
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import signal
import selectors
import shutil
import socket
import stat
import subprocess
import sys
import time
import uuid
from typing import Any, Iterator

LEGACY_STATE_DIR = Path('/var/tmp/pve-toolkit-performance')
STATE_DIR = Path('/var/tmp/pve-toolkit-performance-v1')
JOB_SCHEMA = 'pve-toolkit/performance-job/1'
LISTENER_SCHEMA = 'pve-toolkit/performance-listener/1'
MAX_SOCKET_TABLE_BYTES = 1024 * 1024
MAX_LISTENER_FDS = 4096
MAX_LISTENER_SCAN_BYTES = 16 * 1024 * 1024
MAX_LISTENER_SCAN_SECONDS = 2.0
BACKGROUND_KINDS = {'pveperf', 'disk-usage', 'iperf3-client', 'rdma-client'}
ADMITTED_BACKGROUND_KINDS = {'pveperf', 'disk-usage'}
SYS_CLASS_NET = Path('/sys/class/net')
IPERF = '/usr/bin/iperf3'
PVEPERF = '/usr/bin/pveperf'
IP = '/usr/sbin/ip'
RDMA_TOOLS = ('/usr/bin/rdma', '/usr/sbin/rdma')
TIMEOUT = '/usr/bin/timeout'
SERVER_LIFETIME = 180
SELF = '/usr/sbin/pve-toolkit-performance'
TERMINAL_JOB_STATES = {'complete', 'error', 'cancelled'}
MAX_STATE_ENTRIES = 180
MAX_STATE_BYTES = 8 * 1024 * 1024
MAX_ERROR_BYTES = 4096
DISK_SCAN_ENTRY_LIMIT = 2_000_000
RDMA_TESTS = {
    'write_bw': '/usr/bin/ib_write_bw',
    'read_bw': '/usr/bin/ib_read_bw',
    'send_bw': '/usr/bin/ib_send_bw',
    'write_lat': '/usr/bin/ib_write_lat',
    'read_lat': '/usr/bin/ib_read_lat',
    'send_lat': '/usr/bin/ib_send_lat',
}


def result(payload: dict[str, Any], code: int = 0) -> int:
    """Build a result object for the current operation."""
    print(json.dumps(payload, sort_keys=True))
    return code


MAX_COMMAND_OUTPUT = 2 * 1024 * 1024


class BenchmarkCancelled(RuntimeError):
    """Raised after a benchmark process group is cancelled by the user."""


class ExecutionStateUncertain(RuntimeError):
    """Execution could not be reconciled with its retained claim."""


# Only set by the local claimed worker; direct diagnostics have no claim.
_EXECUTION_CLAIM: ContextVar[tuple[str, int, tuple[bytes, tuple[int, ...]]] | None] = (
    ContextVar('performance_execution_claim', default=None)
)


_OBSERVED_CANCEL: ContextVar[tuple[int, ...] | None] = (
    ContextVar('performance_observed_cancel', default=None)
)


class ProcessCleanupUncertain(RuntimeError):
    """The owned process group's termination could not be reconciled."""


class StateDurabilityUncertain(OSError):
    """A published state transition has an unconfirmed durable outcome."""


def _leader_exited(proc: subprocess.Popen[bytes]) -> bool:
    """Observe without reaping, so the session leader PID cannot be reused."""
    if proc.returncode is not None:
        raise ProcessCleanupUncertain('Process group leader was already reaped')
    try:
        return os.waitid(os.P_PID, proc.pid,
                         os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    except OSError as exc:
        raise ProcessCleanupUncertain('Unable to verify owned process leader') from exc


def _signal_owned_group(proc: subprocess.Popen[bytes], sig: int) -> None:
    """Signal only the unreaped leader's newly created process group."""
    _leader_exited(proc)
    try:
        os.killpg(proc.pid, sig)
    except ProcessLookupError:
        pass
    except OSError as exc:
        raise ProcessCleanupUncertain('Unable to signal owned process group') from exc


def _reap_leader(proc: subprocess.Popen[bytes]) -> None:
    """Reap within a bounded interval; never block indefinitely on cleanup."""
    try:
        proc.wait(timeout=1.0)
    except subprocess.TimeoutExpired as exc:
        raise ProcessCleanupUncertain('Process leader did not exit after cleanup') from exc


def _terminate_process_group(proc: subprocess.Popen[bytes], grace: float = 0.5) -> None:
    """Signal residual group members even if the original leader has exited."""
    _signal_owned_group(proc, signal.SIGTERM)
    # Do not reap or return early: descendants can ignore TERM after leader exit.
    time.sleep(grace)
    _signal_owned_group(proc, signal.SIGKILL)
    _reap_leader(proc)


def _read_command_output(selector: selectors.BaseSelector,
                         output: dict[str, bytearray], remaining: float) -> None:
    """Drain bounded chunks without ever retaining more than the output cap."""
    for key, _ in selector.select(min(remaining, 0.2)):
        try:
            block = os.read(key.fileobj.fileno(), 65536)
        except BlockingIOError:
            continue
        if not block:
            selector.unregister(key.fileobj)
            continue
        if sum(map(len, output.values())) + len(block) > MAX_COMMAND_OUTPUT:
            raise RuntimeError('Command output exceeded the 2 MiB limit')
        output[key.data].extend(block)


def _capture_command(proc: subprocess.Popen[bytes], command: list[str],
                     timeout: float, deadline: float,
                     cancel_path: Path | None) -> dict[str, bytearray]:
    """Poll cancellation and deadline even after both output streams close."""
    output = {"stdout": bytearray(), "stderr": bytearray()}
    with selectors.DefaultSelector() as selector:
        for name in output:
            stream = getattr(proc, name)
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ, name)
        while True:
            cancelled = _execution_cancel_requested(cancel_path)
            exited = _leader_exited(proc)
            if cancelled:
                if exited:
                    raise ExecutionStateUncertain('Cancellation observed after leader exit')
                raise BenchmarkCancelled('Benchmark cancelled by user')
            if not selector.get_map() and exited:
                return output
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(command, timeout)
            if selector.get_map():
                _read_command_output(selector, output, remaining)
            else:
                time.sleep(min(remaining, 0.2))


def run(command: list[str], timeout: float,
        cancel_path: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Bound output, execution and leader reaping for an owned process group."""
    deadline = time.monotonic() + timeout
    if _execution_cancel_requested(cancel_path):
        raise BenchmarkCancelled('Benchmark cancelled before command start')
    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            start_new_session=True)
    try:
        try:
            output = _capture_command(proc, command, timeout, deadline, cancel_path)
        except BaseException:
            _terminate_process_group(proc)
            raise
        # The leader has exited without being reaped. Signal any residual
        # group members before reaping; this is not proof of a group-empty state.
        _signal_owned_group(proc, signal.SIGKILL)
        _reap_leader(proc)
    finally:
        proc.stdout.close()
        proc.stderr.close()
    return subprocess.CompletedProcess(command, proc.returncode,
        output['stdout'].decode('utf-8', errors='replace'),
        output['stderr'].decode('utf-8', errors='replace'))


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
    proc = run([IP, '-j', 'address', 'show'], 10)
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
            proc = run([IP, family, '-j', 'route', 'show', 'default'], 4)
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


def network_inventory() -> dict[str, Any]:
    """Bounded, read-only address/RDMA/default-route evidence; never runs traffic."""
    raw = _raw_interfaces()
    addresses = [row for iface in raw for row in _interface_addresses(iface)]
    defaults, routes_ok, route_error = default_route_interfaces()
    interfaces = [_interface_metadata(row, defaults, routes_ok) for row in addresses]
    checks = []
    if not routes_ok:
        checks.append({'status': 'Unknown', 'object': 'Default routes', 'message': route_error})
    try:
        rdma = rdma_interfaces(addresses, strict=True)
        rdma_ok = True
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        rdma = []
        rdma_ok = False
        checks.append({'status': 'Unknown', 'object': 'RDMA mapping', 'message': str(exc)})
    rdma_rows = []
    for row in rdma:
        item = _interface_metadata(row, defaults, routes_ok)
        # ACTIVE alone is not proof of a configured IP/GID; rows already require mapping.
        item['link_ready'] = item['link_ready'] and bool(re.search(r'\bACTIVE\b', str(item.get('rdma_state') or '').upper()))
        item['reason'] = '' if item['link_ready'] else 'RDMA port or address interface is not active'
        item['fingerprint'] = endpoint_fingerprint(item)
        rdma_rows.append(item)
    for row in interfaces:
        mapped = [r for r in rdma_rows if r['address'] == row['address'] and r['ifname'] == row['ifname']]
        row['rdma_capability'] = 'Mapped' if mapped else 'Not mapped' if rdma_ok else 'Unknown'
        row['fingerprint'] = endpoint_fingerprint(row)
    links = list(interfaces)
    addressed = {r['ifname'] for r in interfaces}
    for iface in raw:
        name = iface.get('ifname')
        if not name or name == 'lo' or name in addressed:
            continue
        item = _interface_metadata({'ifname': name, 'address': '', 'operstate': str(iface.get('operstate') or '').upper(), 'mtu': iface.get('mtu')}, defaults, routes_ok)
        item.update(reason='No usable unicast IP address; configure addressing before a benchmark', rdma_capability='Unknown', link_ready=False)
        links.append(item)
    try:
        iperf = iperf3_info()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        iperf = {'available': False, 'error': str(exc), 'version': '', 'multithread_streams': False}
    return {'ok': True, 'read_only': True, 'sampled_at': int(time.time()),
            'node': socket.gethostname().split('.')[0], 'interfaces': interfaces,
            'links': links, 'rdma_interfaces': rdma_rows, 'iperf3': iperf,
            'perftest': {test: Path(binary).is_file() for test, binary in RDMA_TESTS.items()},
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
    proc = run([tool, 'link', 'show'], 10)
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
        root = SYS_CLASS_NET / current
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
        ib_root = SYS_CLASS_NET / net['ifname'] / 'device' / 'infiniband'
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
    networks = local_interfaces() if networks is None else networks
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
    address = ensure_local_address(address)
    for row in rdma_interfaces():
        if (row['rdma_device'] == device and int(row['rdma_port']) == port
                and row['address'] == address):
            return row
    raise ValueError(
        f'RDMA endpoint is not available locally: {device}/{port} {address}')


def parse_pveperf(text: str) -> list[dict[str, str]]:
    """Parse and return pveperf."""
    rows = []
    for line in text.splitlines():
        key, sep, value = line.partition(':')
        if sep:
            rows.append({'metric': key.strip(), 'value': value.strip()})
    return rows


def validate_pveperf_path(path: str) -> Path:
    """Validate pveperf path."""
    target = Path(path)
    if not target.is_absolute() or not target.exists() or not target.is_dir():
        raise ValueError('pveperf path must be an existing absolute directory')
    return target


def do_pveperf(path: str, job: str | None = None) -> dict[str, Any]:
    """Implement the do pveperf operation used by this module."""
    target = validate_pveperf_path(path)
    _raise_if_cancelled(job)
    proc = run([PVEPERF, str(target)], 180, cancel_file(job) if job else None)
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or 'pveperf failed')
    return {
        'ok': True, 'path': str(target),
        'metrics': parse_pveperf(proc.stdout), 'raw': proc.stdout,
    }


def open_state_directory(create: bool = False) -> int:
    """Open private state and durably establish its name before new work."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(STATE_DIR.parent, flags)
    try:
        if create:
            try:
                os.mkdir(STATE_DIR.name, mode=0o700, dir_fd=parent)
            except FileExistsError:
                pass
        fd = os.open(STATE_DIR.name, flags, dir_fd=parent)
        try:
            info = os.fstat(fd)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise ValueError('Unsafe performance state directory')
            if create:
                # Also retry a previous uncertain directory creation.
                os.fsync(parent)
        except BaseException:
            os.close(fd)
            raise
        return fd
    finally:
        os.close(parent)


def require_state_capacity() -> None:
    """Refuse new work near capacity without removing any existing entries."""
    fd = open_state_directory(create=True)
    try:
        with os.scandir(fd) as entries:
            for count, _ in enumerate(entries, start=1):
                if count >= MAX_STATE_ENTRIES - 4:
                    raise ValueError('Performance state capacity requires review')
    finally:
        os.close(fd)


def cancel_file(job: str) -> Path:
    """Return the validated cancellation marker for a client benchmark job."""
    if not re.fullmatch(r'[a-f0-9]{32}', job):
        raise ValueError('Invalid job id')
    return STATE_DIR / f'{job}.cancel'


def _marker_present(path: Path) -> bool:
    """Treat even a malformed marker as a stop request; propagate IO errors."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _cancel_identity(directory: int, job: str) -> tuple[int, ...] | None:
    """Observe marker identity without following links or opening special files."""
    try:
        info = os.stat(cancel_file(job).name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    return _file_identity(info)


def _execution_cancel_requested(path: Path | None) -> bool:
    """Corroborate the executing worker's claim before observing cancellation."""
    claim = _EXECUTION_CLAIM.get()
    if claim is None:
        return path is not None and _marker_present(path)
    job, directory, expected = claim
    try:
        if path is not None and path != cancel_file(job):
            raise ValueError('Execution cancellation scope changed')
        if _state_snapshot(directory, job) != expected:
            raise ValueError('Execution claim changed')
        marker = _cancel_identity(directory, job)
        previous = _OBSERVED_CANCEL.get()
        if previous is not None and marker != previous:
            raise ValueError('Previously observed cancellation intent changed')
        if marker is not None:
            _OBSERVED_CANCEL.set(marker)
        if _state_snapshot(directory, job) != expected:
            raise ValueError('Execution claim changed')
        return marker is not None
    except (OSError, ValueError) as exc:
        raise ExecutionStateUncertain('Execution claim unavailable; do not replay') from exc


def _cancel_requested(job: str | None) -> bool:
    return _execution_cancel_requested(cancel_file(job) if job else None)


def _raise_if_cancelled(job: str | None) -> None:
    if _cancel_requested(job):
        raise BenchmarkCancelled('Benchmark cancelled by user')


def state_file(job: str) -> Path:
    """Implement the state file operation used by this module."""
    if not re.fullmatch(r'[a-f0-9]{32}', job):
        raise ValueError('Invalid job id')
    return STATE_DIR / f'{job}.json'


def validate_owner(owner: str) -> str:
    """Accept the full trusted PVE principal, including a token suffix."""
    if (not isinstance(owner, str) or len(owner) > 256
            or not re.fullmatch(r'[^\s@!]+@[^\s@!]+(?:![^\s@!]+)?', owner)
            or any(ord(char) < 33 or ord(char) == 127 for char in owner)):
        raise ValueError('Invalid performance job principal')
    return owner


@contextmanager
def state_lock(create: bool = False) -> Iterator[int]:
    """Serialize cooperative reservation and claim without blocking forever."""
    fd = open_state_directory(create)
    try:
        deadline = time.monotonic() + 2
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise ValueError('Performance state lock unavailable')
                time.sleep(0.05)
        yield fd
    finally:
        os.close(fd)


def require_fresh_namespace() -> None:
    """Never infer old processes have exited from a new empty directory."""
    try:
        LEGACY_STATE_DIR.lstat()
    except FileNotFoundError:
        return
    raise ValueError('Previous performance namespace requires reconciliation')


def encode_state(data: dict[str, Any]) -> bytes:
    """Reject unserializable or oversized state before filesystem access."""
    raw = (json.dumps(data, sort_keys=True, allow_nan=False) + '\n').encode()
    if len(raw) > MAX_STATE_BYTES:
        raise ValueError('Performance job state exceeds limit')
    return raw


def _directory_identity(fd: int) -> tuple[int, int]:
    """Require the locked directory to remain the configured namespace."""
    info = os.fstat(fd)
    named = STATE_DIR.lstat()
    if (not stat.S_ISDIR(named.st_mode) or named.st_uid != os.geteuid()
            or stat.S_IMODE(named.st_mode) != 0o700
            or (info.st_dev, info.st_ino) != (named.st_dev, named.st_ino)):
        raise ValueError('Performance state directory changed')
    return info.st_dev, info.st_ino


def _file_identity(info: os.stat_result) -> tuple[int, ...]:
    """Compare metadata without the access time modified by reads."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid,
            info.st_gid, info.st_nlink, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns)


def _publish_state(fd: int, job: str, raw: bytes, *,
                   expected: tuple[bytes, tuple[int, ...]] | None = None,
                   create_only: bool = False) -> tuple[bytes, tuple[int, ...]]:
    """Publish within the pinned directory; never replace a stale claim."""
    name = state_file(job).name
    tmp = f'.{job}.{uuid.uuid4().hex}.tmp'
    _directory_identity(fd)
    raw_fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=fd)
    try:
        with os.fdopen(raw_fd, 'wb') as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
            written = os.fstat(handle.fileno())
        _directory_identity(fd)
        if expected is not None and _state_snapshot(fd, job) != expected:
            raise ValueError('Performance reservation changed; do not replay')
        if create_only:
            os.link(tmp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            os.unlink(tmp, dir_fd=fd)
        else:
            os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
        try:
            os.fsync(fd)
            snapshot = _state_snapshot(fd, job)
            if (snapshot[0] != raw
                    or snapshot[1][2:4] != (written.st_dev, written.st_ino)):
                raise ValueError('Performance publication readback differs')
            return snapshot
        except (OSError, ValueError) as exc:
            raise StateDurabilityUncertain(
                'Performance state published; durability unknown; do not replay') from exc
    finally:
        try:
            os.unlink(tmp, dir_fd=fd)
        except FileNotFoundError:
            pass


def write_state(job: str, data: dict[str, Any], *, directory: int | None = None,
                expected: tuple[bytes, tuple[int, ...]] | None = None,
                create_only: bool = False) -> tuple[bytes, tuple[int, ...]]:
    """Publish bounded state, optionally against a locked record snapshot."""
    raw = encode_state(data)
    if directory is not None:
        return _publish_state(directory, job, raw, expected=expected,
                              create_only=create_only)
    fd = open_state_directory()
    try:
        return _publish_state(fd, job, raw, expected=expected, create_only=create_only)
    finally:
        os.close(fd)


def _state_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject duplicate JSON fields in a retained job record."""
    payload: dict[str, Any] = {}
    for key, value in pairs:
        if key in payload:
            raise ValueError('Duplicate performance job field')
        payload[key] = value
    return payload


def _finite_state_number(value: str) -> float:
    """Reject nonfinite JSON numbers, including exponent overflow."""
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('Invalid performance job number')
    return number


def _state_snapshot(fd: int, job: str, limit: int = MAX_STATE_BYTES
                    ) -> tuple[bytes, tuple[int, ...]]:
    """Read bounded state with descriptor, name and namespace corroboration."""
    limit = min(limit, MAX_STATE_BYTES)
    if limit <= 0:
        raise ValueError('Performance state scan budget exhausted')
    directory = _directory_identity(fd)
    name = state_file(job).name
    raw_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(raw_fd, 'rb') as handle:
        info = os.fstat(handle.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise ValueError('Unsafe performance job file')
        if info.st_size > limit:
            raise ValueError('Performance job state exceeds limit')
        raw = handle.read(limit + 1)
        identity = _file_identity(info)
        named = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if (len(raw) != info.st_size or identity != _file_identity(named)
                or identity != _file_identity(os.fstat(handle.fileno()))
                or directory != _directory_identity(fd)):
            raise ValueError('Performance state changed during read')
    return raw, directory + identity


def _read_state_bytes(job: str, limit: int = MAX_STATE_BYTES) -> bytes:
    """Read private state within both the record and caller byte budgets."""
    fd = open_state_directory()
    try:
        return _state_snapshot(fd, job, limit)[0]
    finally:
        os.close(fd)


def _decode_state_record(raw: bytes) -> Any:
    """Decode bounded state and reject ambiguous or nonfinite JSON."""
    try:
        payload = json.loads(raw.decode('utf-8'), object_pairs_hook=_state_pairs,
                             parse_constant=_finite_state_number,
                             parse_float=_finite_state_number)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('Invalid performance job encoding') from exc
    return payload


def _read_state_record(job: str) -> Any:
    """Read bounded private state without interpreting its schema."""
    return _decode_state_record(_read_state_bytes(job, MAX_STATE_BYTES))


def load_state(job: str, owner: str) -> dict[str, Any]:
    """Read background state and require exact owner, node and schema."""
    return _validate_job_state(_read_state_record(job), job, owner)


def _validate_job_state(payload: Any, job: str, owner: str) -> dict[str, Any]:
    """Validate the record obtained from a single pinned observation."""
    validate_owner(owner)
    if (not isinstance(payload, dict) or payload.get('job') != job
            or payload.get('node') != socket.gethostname().split('.')[0]
            or payload.get('schema') != JOB_SCHEMA or payload.get('owner') != owner
            or payload.get('kind') not in BACKGROUND_KINDS
            or payload.get('status') not in ('queued', 'running', 'complete', 'error',
                                             'cancelled')):
        raise ValueError('Invalid performance job identity or state')
    return payload


def _job_lifetime(kind: str, params: dict[str, Any]) -> int:
    if kind == 'pveperf':
        return 240
    if kind == 'disk-usage':
        return 900
    duration = int(params.get('duration') or 10)
    return max(90, duration + 75)


def _public_job_state(state: dict[str, Any]) -> dict[str, Any]:
    hidden = {'params', 'pid', 'identity', 'owner'}
    return {key: value for key, value in state.items() if key not in hidden}


def _job_process_alive(state: dict[str, Any]) -> bool:
    pid = state.get('pid')
    if type(pid) is not int or pid <= 1 or not isinstance(state.get('identity'), dict):
        return state.get('status') == 'queued'
    try:
        return process_identity(pid) == state['identity']
    except (OSError, ValueError, IndexError):
        return False


def start_background_job(kind: str, params: dict[str, Any], owner: str) -> dict[str, Any]:
    """Start background job."""
    validate_owner(owner)
    require_fresh_namespace()
    _validate_background_job(kind, params)
    now = int(time.time())
    job = uuid.uuid4().hex
    state = {
        'schema': JOB_SCHEMA, 'owner': owner,
        'ok': True, 'job': job, 'kind': kind, 'status': 'queued',
        'node': socket.gethostname().split('.')[0], 'created': now,
        'expires': now + _job_lifetime(kind, params), 'params': params,
    }
    with state_lock(create=True) as directory:
        require_state_capacity()
        reservation = write_state(job, state, directory=directory, create_only=True)
    try:
        subprocess.Popen(
            [SELF, '--owner', owner, 'job-worker', '--job', job], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, close_fds=True)
    except OSError as exc:
        state.update(ok=False, status='error', error=bounded_error(exc),
                     finished=int(time.time()))
        with state_lock() as directory:
            write_state(job, state, directory=directory, expected=reservation)
        raise RuntimeError(f'Unable to start performance worker: {exc}') from exc
    return _public_job_state(state)


def _sync_cancellation_marker(directory: int, name: str) -> None:
    """Durably acknowledge intent, including retries after uncertain sync."""
    _directory_identity(directory)
    flags = os.O_NOFOLLOW | os.O_NONBLOCK
    created = False
    try:
        fd = os.open(name, flags | os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                     0o600, dir_fd=directory)
        created = True
    except FileExistsError:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('Unsafe cancellation marker')
        fd = os.open(name, flags | os.O_RDONLY, dir_fd=directory)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise ValueError('Unsafe cancellation marker')
        try:
            if created:
                data = (str(int(time.time())) + '\n').encode('ascii')
                if os.write(fd, data) != len(data):
                    raise OSError('Incomplete cancellation marker write')
            os.fsync(fd)
            os.fsync(directory)
            named = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if _file_identity(os.fstat(fd)) != _file_identity(named):
                raise ValueError('Cancellation marker changed')
            _directory_identity(directory)
        except (OSError, ValueError) as exc:
            # The intent may already be observed. Never remove it on failure.
            raise StateDurabilityUncertain(
                'Cancellation intent visible; durability unknown; observe job') from exc
    finally:
        os.close(fd)


def cancel_job(job: str, owner: str) -> dict[str, Any]:
    """Durably request cancellation only for an owned background job."""
    with state_lock() as directory:
        snapshot = _state_snapshot(directory, job)
        state = _validate_job_state(_decode_state_record(snapshot[0]), job, owner)
        if state['status'] in TERMINAL_JOB_STATES:
            return _public_job_state(state)
        _sync_cancellation_marker(directory, cancel_file(job).name)
        if _state_snapshot(directory, job) != snapshot:
            raise StateDurabilityUncertain(
                'Cancellation reservation changed; intent retained; observe job')
    return {'ok': True, 'job': job, 'status': 'cancelling'}


def job_status(job: str, owner: str) -> dict[str, Any]:
    """Return a read-only observation, not a persisted task transition."""
    fd = open_state_directory()
    try:
        snapshot = _state_snapshot(fd, job)
        state = _validate_job_state(_decode_state_record(snapshot[0]), job, owner)
        public = _observe_job_status(state)
        if _state_snapshot(fd, job) != snapshot:
            raise ValueError('Performance state changed during observation')
        return public
    finally:
        os.close(fd)


def _observe_job_status(state: dict[str, Any]) -> dict[str, Any]:
    """Project a process observation without modifying the saved job."""
    status = state.get('status')
    now = int(time.time())
    reason = None
    created = state.get('created')
    if status == 'queued' and (type(created) is not int or created <= 0):
        reason = 'Worker creation time unavailable; outcome unknown'
    elif status == 'queued' and now - created > 10:
        reason = 'Worker start not observed; outcome unknown'
    elif status == 'running' and not _job_process_alive(state):
        reason = 'Worker identity no longer observed; outcome unknown'
    public = _public_job_state(state)
    if reason:
        # Keep the existing polling error contract, without changing the record
        # or asserting that the underlying command failed or was rolled back.
        public.update(ok=False, status='error', error=reason,
                      persisted_status=status, observation_only=True)
    return public


def _execute_background_job(state: dict[str, Any]) -> dict[str, Any]:
    """Execute only a currently admitted background kind."""
    if state.get('kind') not in ADMITTED_BACKGROUND_KINDS:
        raise ValueError('Network benchmark admission is held')
    params = dict(state.get('params') or {})
    guard = params.pop('endpoint_guard', None)
    if guard is not None:
        validate_endpoint_guard(guard)
    kind = str(state.get('kind') or '')
    job = str(state['job'])
    if kind == 'pveperf':
        return do_pveperf(str(params['path']), job)
    if kind == 'disk-usage':
        return do_disk_usage(str(params['path']), int(params['depth']), int(params['top']), job)
    raise ValueError(f'Unsupported performance job kind: {kind}')


def _claim_worker(job: str, owner: str
                  ) -> tuple[dict[str, Any], tuple[bytes, tuple[int, ...]]]:
    """Claim one queued reservation and retain its exact file identity."""
    require_fresh_namespace()
    with state_lock() as directory:
        original = _state_snapshot(directory, job)
        state = _validate_job_state(_decode_state_record(original[0]), job, owner)
        if state['status'] != 'queued':
            raise ValueError('Performance job is not queued')
        expires = state.get('expires')
        if type(expires) is not int or expires <= int(time.time()):
            raise ValueError('Performance reservation expired; outcome requires review')
        if _cancel_requested(job):
            state.update(ok=False, status='cancelled',
                         error='Benchmark cancelled by user', finished=int(time.time()))
        else:
            state.update(status='running', pid=os.getpid(), started=int(time.time()))
            state['identity'] = process_identity(os.getpid())
        claimed = write_state(job, state, directory=directory, expected=original)
        return state, claimed


def claim_worker(job: str, owner: str) -> dict[str, Any]:
    """Claim one queued reservation once; never replay a running job."""
    return _claim_worker(job, owner)[0]


def bounded_error(exc: Exception) -> str:
    """Bound diagnostic error text, preserving a visible truncation marker."""
    raw = str(exc).encode('utf-8', errors='replace')
    if len(raw) <= MAX_ERROR_BYTES:
        return raw.decode('utf-8')
    suffix = ' [truncated]'
    return raw[:MAX_ERROR_BYTES - len(suffix)].decode('utf-8', errors='ignore') + suffix


def terminal_state(state: dict[str, Any]) -> dict[str, Any]:
    """Execute once; distinguish a returned result from successful retention."""
    report = dict(state)
    returned = False
    try:
        data = _execute_background_job(state)
    except BenchmarkCancelled as exc:
        report.update(ok=False, status='cancelled', error=bounded_error(exc))
    except ProcessCleanupUncertain as exc:
        report.update(ok=False, status='error', operation_outcome='unknown',
                      cleanup='unverified', error=bounded_error(exc))
    except ExecutionStateUncertain as exc:
        report.update(ok=False, status='error', operation_outcome='unknown',
                      error=bounded_error(exc))
    except Exception as exc:  # noqa: BLE001 - report worker failure without replay.
        report.update(ok=False, status='error', error=bounded_error(exc))
    else:
        returned = True
        report.update(ok=True, status='complete', result=data)
    report['finished'] = int(time.time())
    try:
        encode_state(report)
    except (ValueError, TypeError, OverflowError, RecursionError):
        report.pop('result', None)
        report.update(ok=False, status='error', result_retention='unavailable',
                      operation_outcome='returned' if returned else 'unknown',
                      error='Worker finished; result exceeds retention contract; do not replay')
        encode_state(report)
    return report


def _reconcile_terminal_cancel(directory: int, job: str, report: dict[str, Any],
                               observed: tuple[int, ...] | None) -> None:
    """Withhold a definite terminal result when cancellation evidence conflicts."""
    try:
        marker = _cancel_identity(directory, job)
        uncertain = (observed is not None and marker != observed
                     or report['status'] == 'complete' and marker is not None
                     or report['status'] == 'cancelled' and observed is None)
    except OSError:
        uncertain = True
    if uncertain:
        report.pop('result', None)
        report.update(ok=False, status='error', operation_outcome='unknown',
                      error='Cancellation evidence changed or arrived late; do not replay')


def run_job_worker(job: str, owner: str) -> dict[str, Any]:
    """Execute exactly one claimed reservation; no automatic replay."""
    state, claimed = _claim_worker(job, owner)
    if state['status'] == 'cancelled':
        return _public_job_state(state)
    fd = open_state_directory()
    try:
        if _state_snapshot(fd, job) != claimed:
            raise ValueError('Performance reservation changed before execution')
        token = _EXECUTION_CLAIM.set((job, fd, claimed))
        cancel_token = _OBSERVED_CANCEL.set(None)
        try:
            report = terminal_state(state)
            observed_cancel = _OBSERVED_CANCEL.get()
        finally:
            _OBSERVED_CANCEL.reset(cancel_token)
            _EXECUTION_CLAIM.reset(token)
    finally:
        os.close(fd)
    with state_lock() as directory:
        if (state['pid'] != os.getpid()
                or state['identity'] != process_identity(os.getpid())):
            raise ValueError('Performance worker identity changed; do not replay')
        _reconcile_terminal_cancel(directory, job, report, observed_cancel)
        write_state(job, report, directory=directory, expected=claimed)
        # Retain cancellation intent until an explicit retention policy exists.
    return _public_job_state(report)


def process_identity(pid: int) -> dict[str, str]:
    """Identify the process incarnation, including across host reboots."""
    stat = Path(f'/proc/{pid}/stat').read_text()
    fields = stat.rsplit(')', 1)[1].split()
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    return {'start_ticks': fields[19], 'boot_id': boot}


def _tcp_endpoint(bind: str, port: int) -> tuple[str, int]:
    """Accept a specific IPv4 address and unprivileged TCP port only."""
    if not isinstance(bind, str):
        raise ValueError('Invalid listener address')
    address = ipaddress.IPv4Address(bind)
    if address.is_unspecified or address.is_multicast or type(port) is not int:
        raise ValueError('Invalid listener endpoint')
    return str(address), validate_port(port)


def _listener_boot_id() -> str:
    """Read and validate the current Linux boot incarnation."""
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    if not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', boot):
        raise ValueError('Invalid listener boot identity')
    return boot


def _listener_clock_ns() -> int:
    """Use boot-relative time, including time spent suspended."""
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def _require_listener_lease(state: dict[str, Any]) -> None:
    """Reject legacy, expired and foreign-boot leases without replay."""
    lease = state.get('lease')
    if not isinstance(lease, dict) or set(lease) != {'boot_id', 'start_ns', 'end_ns'}:
        raise ValueError('Listener lease requires reconciliation')
    start, end = lease['start_ns'], lease['end_ns']
    now = _listener_clock_ns()
    if (lease['boot_id'] != _listener_boot_id()
            or type(start) is not int or type(end) is not int
            or start < 0 or end - start != SERVER_LIFETIME * 10**9
            or not start <= now < end):
        raise ValueError('Invalid or expired listener lease')


def _require_listener_port_available(port: int) -> None:
    """Under the reservation lock, refuse retained port claims across owners."""
    fd = open_state_directory()
    remaining = MAX_LISTENER_SCAN_BYTES
    deadline = time.monotonic() + MAX_LISTENER_SCAN_SECONDS
    try:
        with os.scandir(fd) as entries:
            for count, entry in enumerate(entries, start=1):
                if time.monotonic() >= deadline:
                    raise ValueError('Listener state scan deadline exceeded')
                if count >= MAX_STATE_ENTRIES:
                    raise ValueError('Listener state capacity requires review')
                if not entry.name.endswith('.json'):
                    continue
                raw = _read_state_bytes(entry.name[:-5], remaining)
                remaining -= len(raw)
                record = _decode_state_record(raw)
                if time.monotonic() >= deadline:
                    raise ValueError('Listener state scan deadline exceeded')
                if not isinstance(record, dict):
                    raise ValueError('Listener state requires reconciliation')
                if record.get('schema') == JOB_SCHEMA:
                    if record.get('kind') not in BACKGROUND_KINDS:
                        raise ValueError('Performance state requires reconciliation')
                    continue
                if (record.get('schema') != LISTENER_SCHEMA
                        or record.get('job') != entry.name[:-5]
                        or record.get('kind') != 'tcp-listener'):
                    raise ValueError('Listener state requires reconciliation')
                _, retained_port = _tcp_endpoint(record.get('bind'), record.get('port'))
                if retained_port == port:
                    raise ValueError('Listener port reservation requires reconciliation')
    finally:
        os.close(fd)


def reserve_tcp_listener(bind: str, port: int, owner: str,
                         guard: dict[str, Any]) -> dict[str, Any]:
    """Persist a prototype reservation; no listener admission or spawn."""
    validate_owner(owner)
    require_fresh_namespace()
    bind, port = _tcp_endpoint(bind, port)
    if (not isinstance(guard, dict) or set(guard) != {'ifname', 'fingerprint', 'bind'}
            or guard.get('bind') != bind):
        raise ValueError('Listener endpoint observation required')
    ensure_local_address(bind)
    validate_endpoint_guard(guard)
    now, job = int(time.time()), uuid.uuid4().hex
    start = _listener_clock_ns()
    lease = {'boot_id': _listener_boot_id(), 'start_ns': start,
             'end_ns': start + SERVER_LIFETIME * 10**9}
    state = {'schema': LISTENER_SCHEMA, 'job': job, 'owner': owner,
             'node': socket.gethostname().split('.')[0], 'kind': 'tcp-listener',
             'status': 'reserved', 'created': now, 'expires': now + SERVER_LIFETIME,
             'bind': bind, 'port': port, 'endpoint_guard': dict(guard), 'lease': lease}
    with state_lock(create=True) as directory:
        require_state_capacity()
        _require_listener_port_available(port)
        _require_external_tcp_port_clear(port)
        _require_listener_lease(state)
        if os.path.lexists(state_file(job)):
            raise ValueError('Duplicate listener reservation ID')
        write_state(job, state, directory=directory, create_only=True)
    return state


def _load_listener_record(job: str, owner: str) -> dict[str, Any]:
    """Validate retained identity and endpoint without admitting execution."""
    return _validate_listener_record(_read_state_record(job), job, owner)


def _validate_listener_record(state: Any, job: str, owner: str) -> dict[str, Any]:
    """Validate the same bytes used for a guarded transition."""
    validate_owner(owner)
    if (not isinstance(state, dict) or state.get('schema') != LISTENER_SCHEMA
            or state.get('job') != job or state.get('owner') != owner
            or state.get('node') != socket.gethostname().split('.')[0]
            or state.get('kind') != 'tcp-listener'
            or state.get('status') not in ('reserved', 'claimed', 'associated')
            or type(state.get('created')) is not int
            or type(state.get('expires')) is not int
            or state['expires'] - state['created'] != SERVER_LIFETIME):
        raise ValueError('Invalid or expired listener reservation')
    _tcp_endpoint(state.get('bind'), state.get('port'))
    guard = state.get('endpoint_guard')
    if (not isinstance(guard, dict) or set(guard) != {'ifname', 'fingerprint', 'bind'}
            or guard.get('bind') != state['bind']):
        raise ValueError('Invalid listener endpoint observation')
    return state


def load_listener_reservation(job: str, owner: str) -> dict[str, Any]:
    """Require both a valid retained record and a current lease for admission."""
    state = _load_listener_record(job, owner)
    _require_listener_lease(state)
    return state


def _observe_retained_lease(state: dict[str, Any]) -> str:
    """Classify a lease for diagnosis without granting execution authority."""
    lease = state.get('lease')
    if not isinstance(lease, dict) or set(lease) != {'boot_id', 'start_ns', 'end_ns'}:
        return 'invalid'
    start, end, boot = lease['start_ns'], lease['end_ns'], lease['boot_id']
    if (type(start) is not int or type(end) is not int or start < 0
            or end - start != SERVER_LIFETIME * 10**9
            or not isinstance(boot, str)
            or not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', boot)):
        return 'invalid'
    try:
        if boot != _listener_boot_id():
            return 'foreign-boot'
        now = _listener_clock_ns()
    except (OSError, ValueError):
        return 'unavailable'
    if now < start:
        return 'invalid'
    return 'expired' if now >= end else 'current'


def _observe_retained_process(state: dict[str, Any], role: str) -> str:
    """Compare saved incarnation to a proc snapshot; never signal a PID."""
    pid_key, identity_key = f'{role}_pid', f'{role}_identity'
    expected = (state['status'] != 'reserved' if role == 'worker'
                else state['status'] == 'associated')
    if not expected:
        return 'invalid' if pid_key in state or identity_key in state else 'not-recorded'
    pid, identity = state.get(pid_key), state.get(identity_key)
    if (type(pid) is not int or pid <= 1 or pid > 2**31 - 1
            or not isinstance(identity, dict)
            or set(identity) != {'boot_id', 'start_ticks'}
            or not isinstance(identity['boot_id'], str)
            or not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',
                                identity['boot_id'])
            or not isinstance(identity['start_ticks'], str)
            or not re.fullmatch(r'[0-9]{1,20}', identity['start_ticks'])):
        return 'invalid'
    try:
        observed = process_identity(pid)
    except FileNotFoundError:
        return 'not-observed'
    except (OSError, ValueError, IndexError):
        return 'unavailable'
    return 'identity-observed' if observed == identity else 'identity-mismatch'


def observe_listener_reconciliation(job: str, owner: str) -> dict[str, Any]:
    """Read-only private diagnostics; snapshots never prove safe release."""
    fd = open_state_directory()
    try:
        snapshot = _state_snapshot(fd, job)
        state = _validate_listener_record(_decode_state_record(snapshot[0]), job, owner)
        report = _project_listener_reconciliation(state)
        if _state_snapshot(fd, job) != snapshot:
            raise ValueError('Listener state changed during reconciliation')
        return report
    finally:
        os.close(fd)


def _project_listener_reconciliation(state: dict[str, Any]) -> dict[str, Any]:
    """Project process and port evidence from a single retained record."""
    report = {'schema': 'pve-toolkit/listener-reconciliation/1',
              'job': state['job'], 'node': state['node'], 'persisted_status': state['status'],
              'lease': _observe_retained_lease(state),
              'worker': _observe_retained_process(state, 'worker'),
              'child': _observe_retained_process(state, 'child'),
              'port': 'unavailable', 'observation_only': True,
              'cleanup_verified': False, 'release_allowed': False,
              'measurement_allowed': False}
    try:
        listeners = _observed_tcp_port_listeners(state['port'])
    except (OSError, ValueError, UnicodeError):
        pass
    else:
        report['port'] = 'listener-observed' if listeners else 'no-listener-observed'
    return report


def _claim_listener(job: str, owner: str
                    ) -> tuple[dict[str, Any], tuple[bytes, tuple[int, ...]]]:
    """Persist an exclusive claim and return its synced identity."""
    require_fresh_namespace()
    with state_lock() as directory:
        original = _state_snapshot(directory, job)
        state = _validate_listener_record(_decode_state_record(original[0]), job, owner)
        _require_listener_lease(state)
        if state['status'] != 'reserved':
            raise ValueError('Listener reservation already claimed; do not replay')
        validate_endpoint_guard(state['endpoint_guard'])
        _require_external_tcp_port_clear(state['port'])
        _require_listener_lease(state)
        state.update(status='claimed', worker_pid=os.getpid(),
                     worker_identity=process_identity(os.getpid()),
                     claimed=int(time.time()))
        claimed = write_state(job, state, directory=directory, expected=original)
    return state, claimed


def claim_listener_reservation(job: str, owner: str) -> dict[str, Any]:
    """Persist an exclusive worker claim before any child creation."""
    return _claim_listener(job, owner)[0]


def _require_listener_worker(state: dict[str, Any]) -> None:
    """Only the exact claiming process may associate or observe its child."""
    if (state.get('worker_pid') != os.getpid()
            or state.get('worker_identity') != process_identity(os.getpid())):
        raise ValueError('Listener worker identity changed; reconciliation required')


def _associate_listener_child(job: str, owner: str,
                             proc: subprocess.Popen[bytes], *,
                             expected: tuple[bytes, tuple[int, ...]] | None = None
                             ) -> tuple[dict[str, Any], tuple[bytes, tuple[int, ...]]]:
    """Associate a single owned child and return the exact published snapshot."""
    require_fresh_namespace()
    with state_lock() as directory:
        original = _state_snapshot(directory, job)
        if expected is not None and original != expected:
            raise ValueError('Listener claim changed; reconciliation required')
        state = _validate_listener_record(_decode_state_record(original[0]), job, owner)
        _require_listener_lease(state)
        if state['status'] != 'claimed':
            raise ValueError('Listener child association is not available')
        _require_listener_worker(state)
        identity = process_identity(proc.pid)
        if not _listener_child_current(proc, identity):
            raise ValueError('Listener child identity unavailable')
        _require_listener_lease(state)
        _require_listener_worker(state)
        state.update(status='associated', child_pid=proc.pid, child_identity=identity)
        associated = write_state(job, state, directory=directory, expected=original)
    return state, associated


def associate_listener_child(job: str, owner: str,
                             proc: subprocess.Popen[bytes], *,
                             expected: tuple[bytes, tuple[int, ...]] | None = None
                             ) -> dict[str, Any]:
    """Associate a single owned child after a persisted claim; never spawn."""
    return _associate_listener_child(job, owner, proc, expected=expected)[0]


@contextmanager
def _owned_listener_association(job: str, owner: str, command: list[str]
                                ) -> Iterator[tuple[subprocess.Popen[bytes],
                                                    dict[str, Any], int,
                                                    tuple[bytes, tuple[int, ...]]]]:
    """Own a private fixture child; no public listener admission or replay.

    The caller may observe the borrowed handle but must not poll, wait, reap
    or signal it. The claim is retained even after successful cleanup.
    """
    _, claimed = _claim_listener(job, owner)
    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    try:
        state, associated = _associate_listener_child(job, owner, proc, expected=claimed)
        fd = open_state_directory()
        try:
            if _state_snapshot(fd, job) != associated:
                raise ValueError('Listener association changed before supervision')
            yield proc, state, fd, associated
        finally:
            os.close(fd)
    finally:
        # Only the locally created, unreaped handle can authorize cleanup.
        # Never release a reservation based on leader reaping alone.
        _terminate_process_group(proc)


@contextmanager
def owned_listener_child(job: str, owner: str,
                         command: list[str]) -> Iterator[subprocess.Popen[bytes]]:
    """Borrow a locally owned child handle without reaping or signalling it."""
    with _owned_listener_association(job, owner, command) as association:
        yield association[0]


def _wait_listener_lease(proc: subprocess.Popen[bytes], state: dict[str, Any],
                         directory: int, expected: tuple[bytes, tuple[int, ...]]) -> str:
    """Observe the exact associated claim before and after each leader check."""
    while True:
        try:
            _require_listener_lease(state)
        except (OSError, ValueError):
            return 'lease-unavailable-or-expired'
        try:
            if _state_snapshot(directory, state['job']) != expected:
                return 'association-unavailable-or-changed'
            _require_listener_worker(state)
            exited = _leader_exited(proc)
            if _state_snapshot(directory, state['job']) != expected:
                return 'association-unavailable-or-changed'
            _require_listener_worker(state)
        except (OSError, ValueError, IndexError):
            return 'association-unavailable-or-changed'
        if exited:
            return 'leader-exited'
        time.sleep(0.05)


def supervise_owned_listener(job: str, owner: str,
                             command: list[str]) -> dict[str, Any]:
    """Private supervisor; no callback, readiness publication or API admission."""
    with _owned_listener_association(job, owner, command) as association:
        proc, state, directory, expected = association
        outcome = _wait_listener_lease(proc, state, directory, expected)
    # A failed group cleanup raises instead of reporting a successful return.
    return {'schema': LISTENER_SCHEMA, 'job': job, 'node': state['node'],
            'outcome': outcome, 'leader_exit_code': proc.returncode,
            'measurement_allowed': False, 'reservation_released': False}


def _tcp_port_listeners(table: bytes, port: int, digits: int) -> set[str]:
    """Project all same-port LISTEN inodes, regardless of bind address."""
    if len(table) > MAX_SOCKET_TABLE_BYTES or digits not in (8, 32):
        raise ValueError('TCP socket table exceeds observation limit')
    lines = table.decode('ascii').splitlines()
    if not lines or 'local_address' not in lines[0] or 'inode' not in lines[0]:
        raise ValueError('Invalid TCP socket table')
    listeners = set()
    for line in lines[1:]:
        fields = line.split()
        if (len(fields) < 10 or not fields[9].isdigit()
                or not re.fullmatch(r'[0-9A-Fa-f]{2}', fields[3])):
            raise ValueError('Invalid TCP socket record')
        match = re.fullmatch(rf'[0-9A-Fa-f]{{{digits}}}:([0-9A-Fa-f]{{4}})',
                             fields[1])
        if not match:
            raise ValueError('Invalid TCP socket endpoint')
        if fields[3].upper() == '0A' and int(match[1], 16) == port:
            listeners.add(fields[9])
    return listeners


def _read_tcp_table(name: str) -> bytes:
    """Bound one read in the worker's own Linux network namespace."""
    with open(f'/proc/self/net/{name}', 'rb') as handle:
        return handle.read(MAX_SOCKET_TABLE_BYTES + 1)


def _observed_tcp_port_listeners(port: int) -> set[str]:
    """Observe both families; inability to read either is not a clear port."""
    return (_tcp_port_listeners(_read_tcp_table('tcp'), port, 8)
            | _tcp_port_listeners(_read_tcp_table('tcp6'), port, 32))


def _require_external_tcp_port_clear(port: int) -> None:
    """Conservatively reject any same-port LISTEN; never bind or connect."""
    try:
        listeners = _observed_tcp_port_listeners(port)
    except (OSError, ValueError) as exc:
        raise ValueError('External TCP port observation unavailable') from exc
    if listeners:
        raise ValueError('External TCP port conflict observed')


def _tcp_listen_inodes(table: bytes, bind: str, port: int) -> set[str]:
    """Project exact IPv4 LISTEN entries; wildcard binds are not equivalent."""
    if len(table) > MAX_SOCKET_TABLE_BYTES:
        raise ValueError('TCP socket table exceeds observation limit')
    address = ipaddress.IPv4Address(bind)
    endpoint = f'{int.from_bytes(address.packed, sys.byteorder):08X}:{port:04X}'
    lines = table.decode('ascii').splitlines()
    if not lines or 'local_address' not in lines[0] or 'inode' not in lines[0]:
        raise ValueError('Invalid TCP socket table')
    matches = set()
    for line in lines[1:]:
        fields = line.split()
        if len(fields) < 10 or not fields[9].isdigit():
            raise ValueError('Invalid TCP socket record')
        if fields[1] == endpoint and fields[3] == '0A' and fields[9] != '0':
            matches.add(fields[9])
    return matches


def _owned_socket_inodes(pid: int) -> set[str]:
    """Read bounded socket links belonging to the observed process only."""
    inodes = set()
    with os.scandir(f'/proc/{pid}/fd') as entries:
        for count, entry in enumerate(entries, start=1):
            if count > MAX_LISTENER_FDS:
                raise ValueError('Listener descriptor limit exceeded')
            match = re.fullmatch(r'socket:\[([0-9]+)\]', os.readlink(entry.path))
            if match:
                inodes.add(match[1])
    return inodes


def _listener_child_current(proc: subprocess.Popen[bytes],
                            identity: dict[str, str]) -> bool:
    """Require an unreaped child session leader in our network namespace."""
    return (not _leader_exited(proc) and process_identity(proc.pid) == identity
            and os.getsid(proc.pid) == proc.pid and os.getpgid(proc.pid) == proc.pid
            and os.readlink(f'/proc/{proc.pid}/ns/net') == os.readlink('/proc/self/ns/net'))


def observe_tcp_listener(job: str, owner: str, proc: subprocess.Popen[bytes],
                         identity: dict[str, str]) -> dict[str, Any]:
    """Observe an exact child-owned TCP socket, never authorize measurement."""
    fd = open_state_directory()
    try:
        snapshot = _state_snapshot(fd, job)
        state = _validate_listener_record(_decode_state_record(snapshot[0]), job, owner)
        _require_listener_lease(state)
        report = _observe_tcp_socket(state, proc, identity)
        try:
            stable = _state_snapshot(fd, job) == snapshot
        except (OSError, ValueError):
            stable = False
        if not stable:
            report.update(socket_observed=False, observation='unavailable')
        return report
    finally:
        os.close(fd)


def _observe_tcp_socket(state: dict[str, Any], proc: subprocess.Popen[bytes],
                        identity: dict[str, str]) -> dict[str, Any]:
    """Project socket and process evidence against a single retained state."""
    report = {'schema': LISTENER_SCHEMA, 'job': state['job'], 'node': state['node'],
              'socket_observed': False, 'measurement_allowed': False}
    try:
        _require_listener_worker(state)
        if (state['status'] != 'associated' or state.get('child_pid') != proc.pid
                or state.get('child_identity') != identity
                or not _listener_child_current(proc, identity)):
            raise ValueError('Listener child association unavailable')
        with open(f'/proc/{proc.pid}/net/tcp', 'rb') as handle:
            table = handle.read(MAX_SOCKET_TABLE_BYTES + 1)
        matches = _tcp_listen_inodes(table, state['bind'], state['port'])
        owned = _owned_socket_inodes(proc.pid)
        report['socket_observed'] = (len(matches) == 1 and matches <= owned
                                     and _observed_tcp_port_listeners(state['port']) == matches
                                     and _listener_child_current(proc, identity)
                                     and matches <= _owned_socket_inodes(proc.pid))
        _require_listener_lease(state)
    except (OSError, ValueError, UnicodeError, ProcessCleanupUncertain):
        report['socket_observed'] = False
        report['observation'] = 'unavailable'
    else:
        report['observation'] = 'observed' if report['socket_observed'] else 'not-confirmed'
    return report


def _spawn_server(command: list[str], kind: str, state: dict[str, Any],
                  lifetime: int) -> dict[str, Any]:
    """Refuse unqualified listener creation before opening files or spawning."""
    raise ValueError('Listener start admission is held')


def _require_iperf3() -> None:
    """Raise an actionable error when the optional iperf3 tool is absent."""
    if not Path(IPERF).is_file():
        raise ValueError("iperf3 is unavailable; install the optional package: apt install iperf3")



def start_server(bind: str, port: int) -> dict[str, Any]:
    """Start server."""
    _require_iperf3()
    bind = ensure_local_address(bind)
    port = validate_port(port)
    job_life = str(SERVER_LIFETIME)
    command = [
        TIMEOUT, '--signal=TERM', '--kill-after=5', job_life,
        IPERF, '-s', '-1', '-B', bind, '-p', str(port), '-J',
    ]
    return _spawn_server(command, 'iperf3', {'bind': bind, 'port': port}, SERVER_LIFETIME)


def stop_server(job: str, owner: str) -> dict[str, Any]:
    """Refuse listener stop until the listener contract is qualified."""
    raise ValueError('Listener stop admission is held')


def _signal_saved_process(state: dict[str, Any]) -> None:
    pid = int(state.get('pid') or 0)
    if pid <= 1:
        return
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        return
    try:
        if not state.get('identity') or process_identity(pid) != state['identity']:
            raise ValueError('Refusing to stop performance job: process identity changed')
        signal.pidfd_send_signal(fd, signal.SIGTERM)
    except (ProcessLookupError, FileNotFoundError):
        pass
    finally:
        os.close(fd)


def summarize_iperf(payload: dict[str, Any]) -> dict[str, Any]:
    """Missing or invalid measurements remain unknown, including retransmits."""
    def mapping(value):
        return value if isinstance(value, dict) else {}
    def number(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return value if math.isfinite(value) and value >= 0 else None
    end = mapping(payload.get('end'))
    sent, received = mapping(end.get('sum_sent')), mapping(end.get('sum_received'))
    cpu = mapping(end.get('cpu_utilization_percent'))
    seconds = number(received.get('seconds'))
    return {'sender_bps': number(sent.get('bits_per_second')),
            'receiver_bps': number(received.get('bits_per_second')),
            'retransmits': number(sent.get('retransmits')),
            'seconds': seconds if seconds is not None else number(sent.get('seconds')),
            'client_cpu': number(cpu.get('host_total')),
            'server_cpu': number(cpu.get('remote_total'))}


def parse_iperf_version(text: str) -> tuple[int, int, int] | None:
    """Return an iperf3 semantic version tuple from its version banner."""
    match = re.search(r'\biperf(?:3)?\s+(\d+)\.(\d+)(?:\.(\d+))?', text, re.I)
    if not match:
        return None
    return tuple(int(part or 0) for part in match.groups())


def iperf3_info() -> dict[str, Any]:
    """Report local iperf3 version and per-stream threading capability."""
    if not Path(IPERF).is_file():
        return {'available': False, 'version': '', 'multithread_streams': False}
    proc = run([IPERF, '--version'], 5)
    text = (proc.stdout or '') + '\n' + (proc.stderr or '')
    parsed = parse_iperf_version(text)
    version = ''
    if parsed:
        version = f'{parsed[0]}.{parsed[1]}'
        if parsed[2]:
            version += f'.{parsed[2]}'
    return {
        'available': bool(parsed) or proc.returncode == 0,
        'version': version,
        'multithread_streams': bool(parsed and parsed >= (3, 16, 0)),
        'minimum_multithread_version': '3.16',
    }


def _iperf_client_command(server: str, bind: str, port: int, streams: int,
                          duration: int, reverse: bool) -> tuple[list[str], str, str, int]:
    _require_iperf3()
    server = str(ipaddress.ip_address(server))
    bind = ensure_local_address(bind)
    validate_peer(server, bind)
    port = validate_port(port)
    if streams < 1 or streams > 64:
        raise ValueError('Parallel streams must be between 1 and 64')
    if duration < 1 or duration > 120:
        raise ValueError('Duration must be between 1 and 120 seconds')
    command = [
        IPERF, '-c', server, '-B', bind, '-p', str(port), '-P',
        str(streams), '-t', str(duration), '-J', '--get-server-output',
    ]
    if reverse:
        command.append('-R')
    return command, server, bind, port


def run_client(server: str, bind: str, port: int, streams: int,
               duration: int, reverse: bool, job: str | None = None) -> dict[str, Any]:
    """Implement the run client operation used by this module."""
    command, server, bind, port = _iperf_client_command(
        server, bind, port, streams, duration, reverse)
    _raise_if_cancelled(job)
    proc = run(command, duration + 30, cancel_file(job) if job else None)
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or 'iperf3 client failed')
    payload = json.loads(proc.stdout or '{}')
    return {
        'ok': True, 'server': server, 'bind': bind, 'port': port,
        'streams': streams, 'duration': duration, 'reverse': reverse,
        'summary': summarize_iperf(payload), 'iperf3': iperf3_info(),
    }


def _rdma_binary(test: str) -> str:
    binary = RDMA_TESTS.get(test)
    if not binary or not Path(binary).is_file():
        raise ValueError(f'RDMA perftest {test!r} is unavailable; install the optional package: apt install perftest')
    return binary


def perftest_capabilities(test: str) -> dict[str, bool]:
    """Implement the perftest capabilities operation used by this module."""
    binary = _rdma_binary(test)
    proc = run([binary, '--help'], 8)
    text = (proc.stdout or '') + '\n' + (proc.stderr or '')
    return {
        'rdma_cm': '--rdma_cm' in text or ' -R' in text,
        'bind_source_ip': '--bind_source_ip' in text,
        'ipv6_addr': '--ipv6-addr' in text,
        'ipv6': bool(re.search(r'--ipv6(?:\s|=|$)', text)),
        'duration': '--duration' in text or ' -D' in text,
        'qps': '--qp' in text or ' -q' in text,
        'bidirectional': '--bidirectional' in text or ' -b' in text,
        'report_gbits': '--report_gbits' in text,
        'reversed': '--reversed' in text,
    }


def _validate_rdma_options(duration: int, size: int, qps: int) -> None:
    """Validate common RDMA benchmark limits."""
    if not 1 <= duration <= 120:
        raise ValueError("RDMA duration must be between 1 and 120 seconds")
    if not 1 <= size <= 16 * 1024 * 1024:
        raise ValueError("RDMA message size must be between 1 and 16777216 bytes")
    if not 1 <= qps <= 64:
        raise ValueError("RDMA QPs must be between 1 and 64")


def _append_rdma_mode_options(
    command: list[str], test: str, qps: int, rdma_cm: bool,
    bidirectional: bool, caps: dict[str, bool],
) -> None:
    """Append options that depend on the selected benchmark mode."""
    if qps != 1 and (not test.endswith("_bw") or not caps["qps"]):
        raise ValueError("Multiple QPs are unsupported by this perftest")
    if test.endswith("_bw") and caps["qps"]:
        command += ["-q", str(qps)]
    if test.endswith("_bw") and caps["report_gbits"]:
        command.append("--report_gbits")
    if bidirectional:
        if not caps["bidirectional"] or not test.endswith("_bw"):
            raise ValueError("Bidirectional mode is unsupported by this perftest")
        command.append("-b")
    if rdma_cm:
        if not caps["rdma_cm"]:
            raise ValueError("RDMA CM is unsupported by this perftest")
        command.append("-R")


def _append_rdma_address_options(
    command: list[str], bind: str, reversed_dir: bool, caps: dict[str, bool],
    gid_index: int | None,
) -> None:
    """Pin the selected address using source binding or its RDMA GID."""
    address = ipaddress.ip_address(bind)
    if caps["bind_source_ip"]:
        command += ["--bind_source_ip", bind]
    elif gid_index is None:
        raise ValueError("Selected RDMA address cannot be pinned by this perftest")
    if address.version == 6:
        if not caps.get("ipv6_addr") or not caps.get("ipv6"):
            raise ValueError("Explicit IPv6 negotiation and GID selection are unsupported by this perftest")
        command += ["--ipv6-addr", "--ipv6"]
    if reversed_dir:
        if not caps["reversed"]:
            raise ValueError("Reversed mode is unsupported by this perftest")
        command.append("--reversed")


def _rdma_common(
    test: str, device: str, ib_port: int, bind: str, tcp_port: int,
    duration: int, size: int, qps: int, rdma_cm: bool,
    bidirectional: bool, reversed_dir: bool,
) -> list[str]:
    """Build validated common command arguments for an RDMA benchmark."""
    ensure_rdma_endpoint(device, ib_port, bind)
    validate_port(tcp_port)
    _validate_rdma_options(duration, size, qps)
    caps = perftest_capabilities(test)
    command = [_rdma_binary(test), "-d", device, "-i", str(ib_port)]
    gid_index = _gid_index_for_address(device, ib_port, bind)
    if gid_index is not None:
        command += ["-x", str(gid_index)]
    if not caps["duration"]:
        raise ValueError("Duration mode is unsupported by this perftest")
    command += ["-p", str(tcp_port), "-s", str(size), "-D", str(duration)]
    _append_rdma_mode_options(command, test, qps, rdma_cm, bidirectional, caps)
    _append_rdma_address_options(command, bind, reversed_dir, caps, gid_index)
    return command


def start_rdma_server(test: str, device: str, ib_port: int, bind: str,
                      tcp_port: int, duration: int, size: int, qps: int,
                      rdma_cm: bool, bidirectional: bool,
                      reversed_dir: bool) -> dict[str, Any]:
    """Start rdma server."""
    command = _rdma_common(
        test, device, ib_port, bind, tcp_port, duration, size, qps,
        rdma_cm, bidirectional, reversed_dir)
    life = max(duration + 45, 60)
    bounded = [TIMEOUT, '--signal=TERM', '--kill-after=5', str(life)] + command
    return _spawn_server(bounded, 'rdma', {
        'test': test, 'device': device, 'ib_port': ib_port,
        'bind': bind, 'port': tcp_port, 'duration': duration,
    }, life)


def _rdma_client_command(test: str, device: str, ib_port: int, bind: str,
                         server: str, tcp_port: int, duration: int, size: int,
                         qps: int, rdma_cm: bool, bidirectional: bool,
                         reversed_dir: bool) -> tuple[list[str], str]:
    server = str(ipaddress.ip_address(server))
    validate_peer(server, bind)
    command = _rdma_common(
        test, device, ib_port, bind, tcp_port, duration, size, qps,
        rdma_cm, bidirectional, reversed_dir)
    command.append(server)
    return command, server


def run_rdma_client(test: str, device: str, ib_port: int, bind: str,
                    server: str, tcp_port: int, duration: int, size: int,
                    qps: int, rdma_cm: bool, bidirectional: bool,
                    reversed_dir: bool, job: str | None = None) -> dict[str, Any]:
    """Implement the run rdma client operation used by this module."""
    command, server = _rdma_client_command(
        test, device, ib_port, bind, server, tcp_port, duration, size, qps,
        rdma_cm, bidirectional, reversed_dir)
    _raise_if_cancelled(job)
    proc = run(command, duration + 45, cancel_file(job) if job else None)
    if proc.returncode:
        raise RuntimeError(
            proc.stderr.strip() or proc.stdout.strip() or 'RDMA perftest client failed')
    return {
        'ok': True, 'test': test, 'server': server, 'bind': bind,
        'device': device, 'ib_port': ib_port, 'port': tcp_port,
        'duration': duration, 'size': size, 'qps': qps,
        'rdma_cm': rdma_cm, 'bidirectional': bidirectional,
        'reversed': reversed_dir, 'raw': proc.stdout, 'metrics': parse_perftest(proc.stdout),
    }


def parse_perftest(text: str) -> list[dict[str, Any]]:
    """Retain declared column units; unknown versions remain raw, not invented rates."""
    header = None
    rows = []
    for line in text.splitlines():
        if '#bytes' in line and '#iterations' in line:
            header = re.split(r'\s{2,}', line.strip())
            if len(header) < 3:
                header = None
            continue
        if header:
            values = line.strip().split()
            if len(values) == len(header) and all(re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', value) for value in values):
                for key, value in zip(header, values, strict=True):
                    unmeasured = 'BW peak' in key and bool(re.search(r"BW peak (?:won't|will not) be measured", text, re.I))
                    rows.append({'metric': key, 'value': None if unmeasured else value, **({'reason': 'Not measured by this run'} if unmeasured else {})})
    return rows


def validate_disk_scan(path: str, depth: int, top: int) -> Path:
    """Validate one bounded read-only disk-usage request."""
    target = Path(path)
    if not target.is_absolute() or not target.exists() or not target.is_dir():
        raise ValueError('Disk usage path must be an existing absolute directory')
    if not 1 <= depth <= 5:
        raise ValueError('Disk usage depth must be between 1 and 5')
    if not 5 <= top <= 100:
        raise ValueError('Disk usage Top-N must be between 5 and 100')
    return target


def _push_top(heap: list[tuple[int, str]], size: int, path: str, limit: int) -> None:
    """Keep only the largest ``limit`` entries without retaining the full file list."""
    row = (size, path)
    if len(heap) < limit:
        heapq.heappush(heap, row)
    elif row > heap[0]:
        heapq.heapreplace(heap, row)


def _add_directory_bytes(root: Path, path: Path, size: int, depth: int, totals: dict[str, int]) -> None:
    """Accumulate one file into reportable ancestors up to the selected depth."""
    parent = path.parent
    while True:
        try:
            relative_depth = len(parent.relative_to(root).parts)
        except ValueError:
            return
        if relative_depth <= depth:
            totals[str(parent)] = totals.get(str(parent), 0) + size
        if parent == root:
            return
        parent = parent.parent


def _filesystem_capacity(path: Path) -> dict[str, Any]:
    """Return byte and percentage capacity for the filesystem containing ``path``."""
    data = os.statvfs(path)
    total = data.f_blocks * data.f_frsize
    free = data.f_bavail * data.f_frsize
    used = max(0, total - free)
    return {'total': total, 'used': used, 'free': free,
            'percent': round((used * 100 / total) if total else 0, 2)}


def _scan_tree(root: Path, depth: int, top: int, job: str | None) -> tuple[dict[str, int], list[tuple[int, str]], int, bool]:
    """Scan one filesystem without following symlinks or crossing mount devices."""
    device = root.stat().st_dev
    totals: dict[str, int] = {str(root): 0}
    largest: list[tuple[int, str]] = []
    stack = [root]
    entries = 0
    truncated = False
    while stack:
        _raise_if_cancelled(job)
        directory = stack.pop()
        try:
            children = os.scandir(directory)
        except OSError:
            continue
        with children:
            for entry in children:
                entries += 1
                if entries > DISK_SCAN_ENTRY_LIMIT:
                    truncated = True
                    stack.clear()
                    break
                if entries % 256 == 0:
                    _raise_if_cancelled(job)
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if info.st_dev != device or entry.is_symlink():
                    continue
                item = Path(entry.path)
                if entry.is_dir(follow_symlinks=False):
                    stack.append(item)
                elif entry.is_file(follow_symlinks=False):
                    _push_top(largest, info.st_size, str(item), top)
                    _add_directory_bytes(root, item, info.st_size, depth, totals)
    return totals, largest, entries, truncated


def _disk_findings(capacity: dict[str, Any]) -> list[dict[str, Any]]:
    """Report filesystem pressure without inspecting retained product state."""
    percent = float(capacity.get('percent') or 0)
    if percent < 85:
        return []
    return [{'severity': 'critical' if percent >= 95 else 'warning',
             'message': f'Filesystem is {percent:.1f}% full'}]


def do_disk_usage(path: str, depth: int, top: int, job: str | None = None) -> dict[str, Any]:
    """Analyze capacity and largest files/directories on one filesystem."""
    root = validate_disk_scan(path, depth, top)
    started = time.monotonic()
    capacity = _filesystem_capacity(root)
    totals, files, entries, truncated = _scan_tree(root, depth, top, job)
    directories = [
        {'path': name, 'bytes': size}
        for name, size in sorted(totals.items(), key=lambda row: row[1], reverse=True)
        if name != str(root)
    ][:top]
    largest = [{'path': name, 'bytes': size} for size, name in sorted(files, reverse=True)]
    return {
        'ok': True, 'node': socket.gethostname().split('.')[0], 'path': str(root),
        'depth': depth, 'top': top, 'filesystem': capacity, 'directories': directories,
        'files': largest, 'findings': _disk_findings(capacity), 'entries': entries,
        'truncated': truncated, 'elapsed': round(time.monotonic() - started, 3),
    }


def start_disk_usage_job(path: str, depth: int, top: int, owner: str) -> dict[str, Any]:
    """Start one cancellable read-only filesystem analysis job."""
    validate_disk_scan(path, depth, top)
    return start_background_job('disk-usage', {'path': path, 'depth': depth, 'top': top}, owner)


def _validate_background_job(kind: str, params: dict[str, Any]) -> None:
    """Refuse held job kinds before validating any endpoint or command."""
    if kind not in ADMITTED_BACKGROUND_KINDS:
        raise ValueError('Network benchmark admission is held')
    params = dict(params)
    guard = params.pop('endpoint_guard', None)
    if guard is not None:
        validate_endpoint_guard(guard)
    if kind == 'pveperf':
        validate_pveperf_path(str(params['path']))
        return
    if kind == 'disk-usage':
        validate_disk_scan(str(params['path']), int(params['depth']), int(params['top']))
        return
    raise ValueError(f'Unsupported performance job kind: {kind}')


def start_pveperf_job(path: str, owner: str) -> dict[str, Any]:
    """Start pveperf job."""
    return start_background_job('pveperf', {'path': path}, owner)


def start_iperf_client_job(server: str, bind: str, port: int, streams: int,
                           duration: int, reverse: bool, owner: str, endpoint_guard: dict[str, Any] | None = None) -> dict[str, Any]:
    """Start iperf client job."""
    params = {
        'server': server, 'bind': bind, 'port': port, 'streams': streams,
        'duration': duration, 'reverse': reverse,
    }
    if endpoint_guard is not None:
        params['endpoint_guard'] = endpoint_guard
    return start_background_job('iperf3-client', params, owner)


def start_rdma_client_job(test: str, device: str, ib_port: int, bind: str,
                          server: str, tcp_port: int, duration: int, size: int,
                          qps: int, rdma_cm: bool, bidirectional: bool,
                          reversed_dir: bool, owner: str, endpoint_guard: dict[str, Any] | None = None) -> dict[str, Any]:
    """Start rdma client job."""
    params = {
        'test': test, 'device': device, 'ib_port': ib_port, 'bind': bind,
        'server': server, 'tcp_port': tcp_port, 'duration': duration,
        'size': size, 'qps': qps, 'rdma_cm': rdma_cm,
        'bidirectional': bidirectional, 'reversed_dir': reversed_dir,
    }
    if endpoint_guard is not None:
        params['endpoint_guard'] = endpoint_guard
    return start_background_job('rdma-client', params, owner)


def _add_rdma_args(parser: argparse.ArgumentParser, client: bool = False) -> None:
    parser.add_argument('--test', choices=sorted(RDMA_TESTS), required=True)
    parser.add_argument('--device', required=True)
    parser.add_argument('--ib-port', type=int, required=True)
    parser.add_argument('--bind', required=True)
    if client:
        parser.add_argument('--server', required=True)
    parser.add_argument('--port', type=int, default=18515)
    parser.add_argument('--duration', type=int, default=10)
    parser.add_argument('--size', type=int, default=65536)
    parser.add_argument('--qps', type=int, default=1)
    parser.add_argument('--rdma-cm', action='store_true')
    parser.add_argument('--bidirectional', action='store_true')
    parser.add_argument('--reversed', action='store_true')


def _add_disk_parser(sub: argparse._SubParsersAction) -> None:
    """Register bounded read-only disk analysis arguments."""
    disk = sub.add_parser('disk-usage-start')
    disk.add_argument('--path', default='/')
    disk.add_argument('--depth', type=int, default=2)
    disk.add_argument('--top', type=int, default=25)


def build_parser() -> argparse.ArgumentParser:
    """Build and return the command-line argument parser."""
    parser = argparse.ArgumentParser(prog="pve-toolkit-performance", description=__doc__)
    parser.add_argument('--owner', help='Trusted PVE principal (privileged dispatcher only)')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('network-inventory')
    sub.add_parser('interfaces')
    sub.add_parser('rdma-interfaces')
    perf = sub.add_parser('pveperf')
    perf.add_argument('--path', default='/')
    perf_start = sub.add_parser('pveperf-start')
    perf_start.add_argument('--path', default='/')
    _add_disk_parser(sub)
    srv = sub.add_parser('iperf-server')
    srv.add_argument('--bind', required=True)
    srv.add_argument('--port', type=int, default=5201)
    stop = sub.add_parser('iperf-stop')
    stop.add_argument('--job', required=True)
    cancel = sub.add_parser('job-cancel')
    cancel.add_argument('--job', required=True)
    cli = sub.add_parser('iperf-client')
    cli_start = sub.add_parser('iperf-client-start')
    for item in (cli, cli_start):
        item.add_argument('--server', required=True)
        item.add_argument('--bind', required=True)
        item.add_argument('--port', type=int, default=5201)
        item.add_argument('--parallel', type=int, default=1)
        item.add_argument('--duration', type=int, default=10)
        item.add_argument('--reverse', action='store_true')
    rdma_srv = sub.add_parser('rdma-server')
    _add_rdma_args(rdma_srv)
    rdma_cli = sub.add_parser('rdma-client')
    _add_rdma_args(rdma_cli, client=True)
    rdma_cli_start = sub.add_parser('rdma-client-start')
    _add_rdma_args(rdma_cli_start, client=True)
    rdma_stop = sub.add_parser('rdma-stop')
    rdma_stop.add_argument('--job', required=True)
    job_state = sub.add_parser('job-status')
    job_state.add_argument('--job', required=True)
    for endpoint_parser in (srv, cli, cli_start, rdma_srv, rdma_cli, rdma_cli_start):
        endpoint_parser.add_argument('--expected-ifname')
        endpoint_parser.add_argument('--expected-fingerprint')
    worker = sub.add_parser('job-worker')
    worker.add_argument('--job', required=True)
    return parser


def dispatch(args: argparse.Namespace) -> dict[str, Any]:
    """Dispatch passive inventory or authorized background operations."""
    if args.command == 'network-inventory':
        return network_inventory()
    if args.command == 'interfaces':
        return {'ok': True, 'node': socket.gethostname().split('.')[0],
                'interfaces': local_interfaces(), 'iperf3': iperf3_info()}
    if args.command == 'rdma-interfaces':
        return {'ok': True, 'node': socket.gethostname().split('.')[0],
                'interfaces': rdma_interfaces()}
    if os.geteuid() != 0:
        raise ValueError('Performance job commands require the privileged dispatcher')
    owner = validate_owner(args.owner)
    if args.command not in {'pveperf-start', 'disk-usage-start', 'job-status',
                            'job-cancel', 'job-worker'}:
        raise ValueError('Network listener/client and synchronous benchmark admission is held')
    return dispatch_job(args, owner)


def dispatch_job(args: argparse.Namespace, owner: str) -> dict[str, Any]:
    """Route the admitted background job command with its full principal."""
    if args.command == 'pveperf-start':
        return start_pveperf_job(args.path, owner)
    if args.command == 'disk-usage-start':
        return start_disk_usage_job(args.path, args.depth, args.top, owner)
    if args.command == 'job-status':
        return job_status(args.job, owner)
    if args.command == 'job-cancel':
        return cancel_job(args.job, owner)
    if args.command == 'job-worker':
        return run_job_worker(args.job, owner)
    raise ValueError('Network benchmark admission is held')


def main() -> int:
    """Run the command-line entry point."""
    args = build_parser().parse_args()
    try:
        return result(dispatch(args))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError,
            json.JSONDecodeError) as exc:
        return result({'ok': False, 'error': str(exc)}, 1)


if __name__ == '__main__':
    raise SystemExit(main())
