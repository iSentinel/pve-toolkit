"""Run the RDMA tests of the package perftest and read their report."""
from __future__ import annotations

import ipaddress
from pathlib import Path
import re
from typing import Any

import perf_network
import perf_process
import perf_rdma
import perf_state

RDMA_TESTS = {
    'write_bw': '/usr/bin/ib_write_bw',
    'read_bw': '/usr/bin/ib_read_bw',
    'send_bw': '/usr/bin/ib_send_bw',
    'write_lat': '/usr/bin/ib_write_lat',
    'read_lat': '/usr/bin/ib_read_lat',
    'send_lat': '/usr/bin/ib_send_lat',
}


def _rdma_binary(test: str) -> str:
    binary = RDMA_TESTS.get(test)
    if not binary or not Path(binary).is_file():
        raise ValueError(f'RDMA perftest {test!r} is unavailable; install the optional package: apt install perftest')
    return binary


def perftest_capabilities(test: str) -> dict[str, bool]:
    """Implement the perftest capabilities operation used by this module."""
    binary = _rdma_binary(test)
    proc = perf_process.run([binary, '--help'], 8)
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
    perf_rdma.ensure_rdma_endpoint(device, ib_port, bind)
    perf_network.validate_port(tcp_port)
    _validate_rdma_options(duration, size, qps)
    caps = perftest_capabilities(test)
    command = [_rdma_binary(test), "-d", device, "-i", str(ib_port)]
    gid_index = perf_rdma._gid_index_for_address(device, ib_port, bind)
    if gid_index is not None:
        command += ["-x", str(gid_index)]
    if not caps["duration"]:
        raise ValueError("Duration mode is unsupported by this perftest")
    command += ["-p", str(tcp_port), "-s", str(size), "-D", str(duration)]
    _append_rdma_mode_options(command, test, qps, rdma_cm, bidirectional, caps)
    _append_rdma_address_options(command, bind, reversed_dir, caps, gid_index)
    return command


def _rdma_client_command(test: str, device: str, ib_port: int, bind: str,
                         server: str, tcp_port: int, duration: int, size: int,
                         qps: int, rdma_cm: bool, bidirectional: bool,
                         reversed_dir: bool) -> tuple[list[str], str]:
    server = str(ipaddress.ip_address(server))
    perf_network.validate_peer(server, bind)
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
    perf_state._raise_if_cancelled(job)
    proc = perf_process.run(command, duration + 45, perf_state.cancel_file(job) if job else None)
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
