"""Run iperf3 and read its report."""
from __future__ import annotations

import ipaddress
import json
import math
from pathlib import Path
import re
from typing import Any

import perf_network
import perf_process
import perf_state

IPERF = '/usr/bin/iperf3'


def _require_iperf3() -> None:
    """Raise an actionable error when the optional iperf3 tool is absent."""
    if not Path(IPERF).is_file():
        raise ValueError("iperf3 is unavailable; install the optional package: apt install iperf3")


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
    proc = perf_process.run([IPERF, '--version'], 5)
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
    bind = perf_network.ensure_local_address(bind)
    perf_network.validate_peer(server, bind)
    port = perf_network.validate_port(port)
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
    perf_state._raise_if_cancelled(job)
    proc = perf_process.run(command, duration + 30, perf_state.cancel_file(job) if job else None)
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or 'iperf3 client failed')
    payload = json.loads(proc.stdout or '{}')
    return {
        'ok': True, 'server': server, 'bind': bind, 'port': port,
        'streams': streams, 'duration': duration, 'reverse': reverse,
        'summary': summarize_iperf(payload), 'iperf3': iperf3_info(),
    }
