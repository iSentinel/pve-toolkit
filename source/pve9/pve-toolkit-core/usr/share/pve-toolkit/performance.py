#!/usr/bin/python3
"""Bounded pveperf, iperf3 and RDMA perftest helpers for PVE Toolkit."""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
from typing import Any

import perf_inventory
import perf_iperf
import perf_jobs
import perf_network
import perf_perftest
import perf_rdma
import perf_state


def result(payload: dict[str, Any], code: int = 0) -> int:
    """Build a result object for the current operation."""
    print(json.dumps(payload, sort_keys=True))
    return code


def _add_rdma_args(parser: argparse.ArgumentParser, client: bool = False) -> None:
    parser.add_argument('--test', choices=sorted(perf_perftest.RDMA_TESTS), required=True)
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
        return perf_inventory.network_inventory()
    if args.command == 'interfaces':
        return {'ok': True, 'node': socket.gethostname().split('.')[0],
                'interfaces': perf_network.local_interfaces(), 'iperf3': perf_iperf.iperf3_info()}
    if args.command == 'rdma-interfaces':
        return {'ok': True, 'node': socket.gethostname().split('.')[0],
                'interfaces': perf_rdma.rdma_interfaces()}
    if os.geteuid() != 0:
        raise ValueError('Performance job commands require the privileged dispatcher')
    owner = perf_state.validate_owner(args.owner)
    if args.command not in {'pveperf-start', 'disk-usage-start', 'job-status',
                            'job-cancel', 'job-worker'}:
        raise ValueError('Network listener/client and synchronous benchmark admission is held')
    return dispatch_job(args, owner)


def dispatch_job(args: argparse.Namespace, owner: str) -> dict[str, Any]:
    """Route the admitted background job command with its full principal."""
    if args.command == 'pveperf-start':
        return perf_jobs.start_pveperf_job(args.path, owner)
    if args.command == 'disk-usage-start':
        return perf_jobs.start_disk_usage_job(args.path, args.depth, args.top, owner)
    if args.command == 'job-status':
        return perf_jobs.job_status(args.job, owner)
    if args.command == 'job-cancel':
        return perf_jobs.cancel_job(args.job, owner)
    if args.command == 'job-worker':
        return perf_jobs.run_job_worker(args.job, owner)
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
