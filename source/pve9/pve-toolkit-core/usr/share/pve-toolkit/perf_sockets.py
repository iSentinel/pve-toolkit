"""Find out which process listens on a TCP port."""
from __future__ import annotations

import ipaddress
import os
import re
import sys

MAX_SOCKET_TABLE_BYTES = 1024 * 1024
MAX_LISTENER_FDS = 4096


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
