#!/usr/bin/env python3
"""Observe cgroup v2 prerequisites without creating or controlling scopes."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

ROOT = Path('/sys/fs/cgroup')
MOUNTINFO = Path('/proc/self/mountinfo')
MEMBERSHIP = Path('/proc/self/cgroup')
MAX_BYTES = 1024 * 1024
CONTROLS = ('cgroup.procs', 'cgroup.events', 'cgroup.kill')


def bounded_text(path: Path) -> str:
    """Read a bounded kernel text file without modifying it."""
    with path.open('rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('Kernel observation exceeded byte limit')
    return raw.decode('ascii')


def mount_mode(text: str) -> str:
    """Identify a single cgroup2 mount at the standard visible root."""
    matches = []
    for line in text.splitlines():
        left, separator, right = line.partition(' - ')
        fields, filesystem = left.split(), right.split()
        if not separator or len(fields) < 6 or len(filesystem) < 3:
            raise ValueError('Invalid mountinfo record')
        if fields[4] == str(ROOT):
            matches.append((filesystem[0], set(fields[5].split(',')),
                            set(filesystem[2].split(','))))
    if len(matches) != 1 or matches[0][0] != 'cgroup2':
        return 'unavailable'
    _, mount_options, super_options = matches[0]
    if 'ro' in mount_options or 'ro' in super_options:
        return 'read-only'
    if 'rw' in mount_options and 'rw' in super_options:
        return 'read-write-reported'
    return 'unavailable'


def membership_state(text: str) -> str:
    """Classify membership without disclosing the host scope path."""
    rows = [line[3:] for line in text.splitlines() if line.startswith('0::')]
    if len(rows) != 1 or not rows[0].startswith('/'):
        return 'unavailable'
    return 'visible-root' if rows[0] == '/' else 'non-root-reported'


def observe() -> dict[str, Any]:
    """Report prerequisites only; writable does not establish delegation."""
    report = {'schema': 'pve-toolkit/cgroup-containment-observation/1',
              'mount': 'unavailable', 'membership': 'unavailable',
              'controls': {name: None for name in CONTROLS},
              'delegation_verified': False, 'containment_verified': False,
              'measurement_allowed': False, 'release_allowed': False}
    try:
        report['mount'] = mount_mode(bounded_text(MOUNTINFO))
        report['membership'] = membership_state(bounded_text(MEMBERSHIP))
        if report['mount'] != 'unavailable':
            if os.statvfs(ROOT).f_flag & os.ST_RDONLY:
                report['mount'] = 'read-only'
            report['controls'] = {name: (ROOT / name).is_file() for name in CONTROLS}
    except (OSError, ValueError, UnicodeError):
        report['mount'] = 'unavailable'
    return report


def main() -> int:
    """Emit a read-only advisory report; never approve containment."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    report = observe()
    print(json.dumps(report, sort_keys=True))
    # A nonzero status is intentional: no delegated scope is qualified here.
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
