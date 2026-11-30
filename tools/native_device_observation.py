#!/usr/bin/env python3
"""Observe one device through native PVE GET APIs without authorizing writes."""
import argparse
import json
import re
import subprocess

if __package__:
    from .pve_toolkit_native_capture import capture_json, MAX_ROWS
else:
    from pve_toolkit_native_capture import capture_json, MAX_ROWS
from datetime import datetime, timezone

NODE = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,62}\Z')
COMPONENT = re.compile(r'[A-Za-z0-9_+.:=-]+\Z')


def valid_device(path: str) -> bool:
    """Validate an exact device label; never open the supplied path."""
    if not isinstance(path, str) or len(path) > 255 or not path.startswith('/dev/'):
        return False
    return all(COMPONENT.fullmatch(part) and part not in ('.', '..')
               for part in path[5:].split('/'))


def command_for(node: str, section: str) -> list[str]:
    """Return only the two qualified native observation commands."""
    if not isinstance(node, str) or not NODE.fullmatch(node):
        raise ValueError('invalid node')
    routes = {'local': ('disks/list', ['--skipsmart', '1', '--include-partitions', '1']),
              'san': ('san/luns', [])}
    if section not in routes:
        raise ValueError('invalid section')
    route, options = routes[section]
    return ['/usr/bin/pvesh', 'get', f'/nodes/{node}/{route}',
            '--output-format', 'json', *options]


def read_rows(node: str, section: str, *, timeout: float = 15) -> list[dict] | None:
    """Return valid array observations, without publishing raw API errors."""
    command = command_for(node, section)
    try:
        rows = capture_json(command, timeout=timeout)
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired):
        return None
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        return None
    if not all(isinstance(row, dict) for row in rows):
        return None
    return rows


def find_row(rows: list[dict] | None, path: str) -> tuple[str, dict]:
    """Reject malformed or duplicate paths rather than picking a row."""
    if rows is None:
        return 'unavailable', {}
    paths = [row.get('devpath') for row in rows]
    if not all(valid_device(item) for item in paths) or len(set(paths)) != len(paths):
        return 'invalid_response', {}
    for row in rows:
        if row['devpath'] == path:
            return 'observed', row
    return 'not_observed', {}


def flag(value: object) -> bool | None:
    """Preserve unknown flag values; accept only PVE boolean encodings."""
    return bool(value) if type(value) in (bool, int) and value in (0, 1) else None


def local_usage(value: object) -> str:
    """Report native usage without echoing arbitrary filesystem labels."""
    if not isinstance(value, str):
        return 'unknown'
    return 'unused_reported' if not value else 'in_use_reported'


def local_observation(rows: list[dict] | None, path: str) -> dict:
    """Project local usage, partition and mount observations only."""
    state, row = find_row(rows, path)
    report = {'state': state}
    if state != 'observed':
        return report
    children = [item for item in rows if item.get('parent') == path]
    partition = row.get('type') == 'partition' or 'parent' in row
    report.update(usage=local_usage(row.get('used')), gpt=flag(row.get('gpt')),
                  mounted=flag(row.get('mounted')), partition=partition,
                  child_partitions=len(children))
    return report


def san_usage_hints(row: dict) -> dict:
    """Project positive usage hints without revealing storage or guest IDs."""
    result = {}
    for field in ('used-by-storage', 'used-by-process', 'used-by-guest'):
        value = row.get(field)
        if field == 'used-by-guest':
            valid = type(value) is int and value > 0
        else:
            valid = isinstance(value, str) and bool(value.strip())
        result[field] = 'reported' if valid else (
            'unknown' if value is None else 'invalid')
    return result


def san_path_consistency(report: dict) -> str:
    """Report contradictory or incomplete path counts, not path safety."""
    total = report.get('paths-total')
    active = report.get('paths-active')
    expected = report.get('paths-expected')
    if total is not None and active is not None and active > total:
        return 'inconsistent'
    if active is not None and expected is not None and active < expected:
        return 'below_expected'
    if total is not None and active is not None and active < total:
        return 'not_all_active'
    if total == 0 or active == 0:
        return 'no_active_paths'
    if total is None or active is None or expected is None:
        return 'unknown'
    return 'counts_match'


def san_observation(rows: list[dict] | None, path: str) -> dict:
    """Project cached SAN usage and path health without target identifiers."""
    state, row = find_row(rows, path)
    report = {'state': state}
    if state != 'observed':
        return report
    usage = row.get('usage')
    health = row.get('state')
    report.update(cached_usage=usage if usage in ('unused', 'lvm', 'other') else 'unknown',
                  path_health=health if health in ('optimal', 'degraded', 'failed') else 'unknown')
    for key in ('paths-total', 'paths-active', 'paths-expected'):
        count = row.get(key)
        report[key] = count if type(count) is int and count >= 0 else None
    report['usage_hints'] = san_usage_hints(row)
    report['path_count_state'] = san_path_consistency(report)
    return report


def observe(node: str, path: str) -> dict:
    """Collect independent observations; a matching label never proves identity."""
    if not isinstance(node, str) or not NODE.fullmatch(node) or not valid_device(path):
        raise ValueError('invalid node or device label')
    local = local_observation(read_rows(node, 'local'), path)
    san = san_observation(read_rows(node, 'san'), path)
    states = {local['state'], san['state']}
    complete = states <= {'observed', 'not_observed'}
    matched = 'observed' in states
    return {'node': node, 'observed_at_utc': datetime.now(timezone.utc).isoformat(),
            'complete': complete, 'device_observed': matched,
            'overlap': local['state'] == san['state'] == 'observed',
            'local': local, 'san': san, 'identity_verified': False,
            'signatures_clear_verified': False, 'ownership_verified': False,
            'exclusive_access_verified': False, 'live_preflight_verified': False,
            'apply_allowed': False}


def main() -> int:
    """Print observation JSON; incomplete or unmatched observations exit 2."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', required=True)
    parser.add_argument('--device', required=True, help='Exact native devpath label')
    args = parser.parse_args()
    try:
        report = observe(args.node, args.device)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))
    return 0 if report['complete'] and report['device_observed'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
