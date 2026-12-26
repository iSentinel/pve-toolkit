#!/usr/bin/env python3
"""Count API requests that get lost when many arrive at the same time.

The check runs the web server of Proxmox VE from its unpacked packages on
127.0.0.1, with the request limit of the Toolkit (Bridge.pm), and sends it
requests from many clients at once. It needs no Proxmox VE node.

Every request must be answered: with a result, or with HTTP 503 when the
worker is too busy. A closed connection counts as lost. A browser would see
it as error 596. After a 503 a client waits for a moment and goes on.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
import http.client
import json
from pathlib import Path
import random
import socket
import subprocess
import sys
import tempfile
import time

from loguru import logger

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / 'tests/fixtures/api_worker.pl'
CORE_LIB = ROOT / 'source/pve9/pve-toolkit-core/usr/share/perl5'
# pvedaemon starts three workers (max_workers in PVE/Service/pvedaemon.pm).
WORKERS = 3
# pveproxy waits this long for pvedaemon.
ANSWER_TIMEOUT = 30
# A connection is open for a moment before its request arrives. Requests
# are only lost when the worker becomes busy in this moment.
LONGEST_SEND_DELAY = 0.03


@dataclass(frozen=True)
class Load:
    """How the server and the clients behave in one run."""

    call_seconds: float
    limit: float
    workers: int = WORKERS


def free_port() -> int:
    """Return a TCP port that is free on 127.0.0.1."""
    with socket.create_server(('127.0.0.1', 0)) as probe:
        return probe.getsockname()[1]


@contextmanager
def api_server(pve_lib: Path, load: Load):
    """Run the web server for one load and yield its port."""
    port = free_port()
    with tempfile.TemporaryDirectory() as folder:
        command = ['perl', f'-I{CORE_LIB}', str(SERVER), str(pve_lib),
                   str(port), str(load.workers), str(load.call_seconds),
                   str(load.limit), f'{folder}/lock']
        with subprocess.Popen(command, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as server:
            try:
                if server.stdout.readline() != 'ready\n':
                    raise RuntimeError('server did not start: '
                                       + server.stderr.read())
                yield port
            finally:
                server.terminate()


def ask(port: int, send_delay: float) -> str:
    """Send one request; return its HTTP status, or "lost"."""
    connection = http.client.HTTPConnection('127.0.0.1', port,
                                            timeout=ANSWER_TIMEOUT)
    try:
        connection.connect()
        time.sleep(send_delay)
        connection.request('GET', '/api2/json/toolkit',
                           headers={'Cookie': 'PVEAuthCookie=test'})
        answer = connection.getresponse()
        answer.read()
        return str(answer.status)
    except (OSError, http.client.HTTPException):
        return 'lost'
    finally:
        connection.close()


def client(port: int, end: float) -> Counter:
    """Send requests one after the other until the time is over."""
    results = Counter()
    while time.monotonic() < end:
        result = ask(port, random.uniform(0, LONGEST_SEND_DELAY))
        results[result] += 1
        if result != '200':
            time.sleep(random.uniform(1, 3))
    return results


def measure(pve_lib: Path, load: Load, clients: int, seconds: float) -> dict:
    """Run one load and return the number of answers by kind."""
    with api_server(pve_lib, load) as port, \
            ThreadPoolExecutor(clients) as pool:
        end = time.monotonic() + seconds
        parts = list(pool.map(lambda _: client(port, end), range(clients)))
    total = sum(parts, Counter())
    known = {'answered': total.pop('200', 0), 'refused': total.pop('503', 0),
             'lost': total.pop('lost', 0)}
    return {'clients': clients, 'call_seconds': load.call_seconds,
            'limit': load.limit, **known, 'other': sum(total.values())}


def build_parser() -> argparse.ArgumentParser:
    """Create the command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pve_lib', type=Path,
                        help='usr/share/perl5 of the unpacked packages '
                             'libpve-http-server-perl and libpve-common-perl')
    parser.add_argument('--clients', type=int, nargs='+', default=[2, 8, 16],
                        help='clients at the same time, one run for each '
                             'number (default: 2 8 16)')
    parser.add_argument('--call-seconds', type=float, default=0.55,
                        help='how long one call keeps a worker busy; use 2 '
                             'for a slow node (default: 0.55)')
    parser.add_argument('--seconds', type=float, default=20,
                        help='length of each run (default: 20)')
    parser.add_argument('--limit', type=float, default=4.5,
                        help='limit for calls that waited together, like in '
                             'Bridge.pm; 0 switches it off (default: 4.5)')
    return parser


def main(argv: list[str] | None = None) -> int:
    """Print one JSON line for each run; exit 1 if a request was lost."""
    args = build_parser().parse_args(argv)
    if not (args.pve_lib / 'PVE/APIServer/AnyEvent.pm').is_file():
        logger.error('No PVE web server in {}', args.pve_lib)
        return 2
    load = Load(args.call_seconds, args.limit)
    failed = False
    for clients in args.clients:
        row = measure(args.pve_lib, load, clients, args.seconds)
        print(json.dumps(row), flush=True)
        failed = failed or row['lost'] > 0 or row['other'] > 0
    logger.info('Result: {}', 'FAIL' if failed else 'PASS')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
