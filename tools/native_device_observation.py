#!/usr/bin/env python3
"""Observe one device through native PVE GET APIs without authorizing writes."""
import argparse
import json
import re
import subprocess
import time

if __package__:
    from .pve_toolkit_native_capture import capture_json, MAX_ROWS
else:
    from pve_toolkit_native_capture import capture_json, MAX_ROWS
from datetime import datetime, timezone

NODE = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,62}\Z')
COMPONENT = re.compile(r'[A-Za-z0-9_+.:=-]+\Z')
OBSERVATION_BUDGET = 45
REQUEST_BUDGET = 15
MAX_COUNT = (1 << 64) - 1
PATH_STATES = ('active', 'running', 'live')
PATH_ADVERSE = ('failed', 'faulty', 'dead', 'offline', 'transport-offline',
                'connecting', 'resetting', 'blocked', 'quiesce', 'deleting')
CHECKER_STATES = ('ready', 'ghost')
CHECKER_ADVERSE = ('faulty', 'failed', 'shaky', 'down', 'timeout')
ANA_STATES = ('optimized', 'non-optimized')
ANA_ADVERSE = ('inaccessible', 'persistent-loss', 'change')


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
    if not isinstance(rows, list) or len(rows) > MAX_ROWS or not all(
            isinstance(row, dict) for row in rows):
        return 'invalid_response', {}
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
    if total == 0 or active == 0:
        return 'no_active_paths'
    if active is not None and expected is not None and active < expected:
        return 'below_expected'
    if total is not None and active is not None and active < total:
        return 'not_all_active'
    if total is None or active is None or expected is None:
        return 'unknown'
    return 'counts_match'


def path_identity(value: object) -> bool:
    """Accept a native path label without accessing or emitting the device."""
    return isinstance(value, str) and (valid_device(value) or (
        len(value) <= 255 and bool(COMPONENT.fullmatch(value))
        and value not in ('.', '..')))


def path_class(row: dict) -> str:
    """Classify explicit adverse states without inferring live path access."""
    fields = [('state', PATH_STATES, PATH_ADVERSE)]
    for key, good, bad in [('checker-state', CHECKER_STATES, CHECKER_ADVERSE),
                           ('ana-state', ANA_STATES, ANA_ADVERSE)]:
        if key in row:
            fields.append((key, good, bad))
    if any(not isinstance(row.get(key), str) or not row[key]
           for key, _, _ in fields):
        return 'invalid'
    if any(row[key] in bad for key, _, bad in fields):
        return 'adverse'
    return ('reported_active' if all(row[key] in good for key, good, _ in fields)
            else 'unknown')


def path_observation(row: dict, total: int | None) -> dict:
    """Summarize bounded distinct native paths; never expose path identities."""
    if 'path-list' not in row:
        return {'state': 'unknown'}
    paths = row['path-list']
    if (not isinstance(paths, list) or len(paths) > MAX_ROWS or any(
            not isinstance(item, dict) or not path_identity(item.get('device'))
            for item in paths)):
        return {'state': 'invalid_response'}
    if len({item['device'] for item in paths}) != len(paths):
        return {'state': 'invalid_response'}
    classes = [path_class(item) for item in paths]
    if 'invalid' in classes:
        return {'state': 'invalid_response'}
    state = 'observed' if total is None or total == len(paths) else 'count_mismatch'
    return {'state': state, 'listed': len(paths),
            'reported_active': classes.count('reported_active'),
            'adverse': classes.count('adverse'), 'unknown': classes.count('unknown')}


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
        report[key] = count if type(count) is int and 0 <= count <= MAX_COUNT else None
    report['usage_hints'] = san_usage_hints(row)
    report['path_count_state'] = san_path_consistency(report)
    report['path_observation'] = path_observation(row, report['paths-total'])
    return report


def read_bounded(node: str, section: str, deadline: float) -> list[dict] | None:
    """Do not dispatch or accept a GET after the common observation budget."""
    budget = min(REQUEST_BUDGET, deadline - time.monotonic())
    if budget <= 0:
        return None
    rows = read_rows(node, section, timeout=budget)
    return rows if time.monotonic() < deadline else None


def selected_snapshot(rows: list[dict] | None, path: str, section: str) -> str | None:
    """Compare the exact selected record and local children privately."""
    state, row = find_row(rows, path)
    if state not in ('observed', 'not_observed'):
        return None
    children = sorted((item for item in rows if item.get('parent') == path),
                      key=lambda item: item['devpath']) if section == 'local' else []
    try:
        return json.dumps([state, row, children], sort_keys=True, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return None


def snapshot_state(first: list[dict] | None, final: list[dict] | None,
                   path: str, section: str) -> str:
    """Distinguish changed observations from missing or malformed evidence."""
    before = selected_snapshot(first, path, section)
    after = selected_snapshot(final, path, section)
    if before is None or after is None:
        return 'unavailable'
    return 'corroborated' if before == after else 'changed'


def size_agreement(local: list[dict] | None, san: list[dict] | None, path: str) -> str:
    """Compare positive reported byte sizes, never infer shared identity."""
    pairs = [find_row(rows, path) for rows in (local, san)]
    if any(state != 'observed' for state, _ in pairs):
        return 'not_comparable'
    sizes = [row.get('size') for _, row in pairs]
    if not all(type(size) is int and 0 < size <= MAX_COUNT for size in sizes):
        return 'unknown'
    return 'matching_report' if sizes[0] == sizes[1] else 'mismatch'


def visibility_report(first: dict, final: dict, path: str) -> dict:
    """Describe response scope without inferring ACL or actual absence."""
    result = {}
    for section in ('local', 'san'):
        initial, _ = find_row(first[section], path)
        repeated, _ = find_row(final[section], path)
        result[section] = {'initial': initial, 'final': repeated,
                           'absence_verified': False}
    return {'endpoints': result, 'acl_verified': False,
            'inventory_visibility_verified': False,
            'guest_usage_visibility': 'acl_dependent_unverified'}


def observe(node: str, path: str) -> dict:
    """Corroborate independent endpoint observations; grant no authority."""
    if not isinstance(node, str) or not NODE.fullmatch(node) or not valid_device(path):
        raise ValueError('invalid node or device label')
    deadline = time.monotonic() + OBSERVATION_BUDGET
    first = {key: read_bounded(node, key, deadline) for key in ('local', 'san')}
    final = {key: read_bounded(node, key, deadline) for key in ('local', 'san')}
    local = local_observation(first['local'], path)
    san = san_observation(first['san'], path)
    stability = {key: snapshot_state(first[key], final[key], path, key)
                 for key in ('local', 'san')}
    size = size_agreement(first['local'], first['san'], path)
    expired = time.monotonic() >= deadline
    paths = san.get('path_observation', {}).get('state')
    complete = (not expired and set(stability.values()) == {'corroborated'}
                and size != 'mismatch' and san.get('path_count_state') != 'inconsistent'
                and paths not in ('invalid_response', 'count_mismatch'))
    final_local = local_observation(final['local'], path)
    final_san = san_observation(final['san'], path)
    states = {row['state'] for row in (local, san, final_local, final_san)}
    overlap = any(a['state'] == b['state'] == 'observed'
                  for a, b in ((local, san), (final_local, final_san)))
    return {'node': node, 'observed_at_utc': datetime.now(timezone.utc).isoformat(),
            'complete': complete, 'device_observed': 'observed' in states,
            'overlap': overlap,
            'stability': stability, 'deadline_exceeded': expired,
            'reported_size_agreement': size,
            'final_reported_size_agreement': size_agreement(final['local'], final['san'], path),
            'local': local, 'san': san,
            'final_local': final_local, 'final_san': final_san,
            'visibility': visibility_report(first, final, path),
            'identity_verified': False, 'signatures_clear_verified': False,
            'ownership_verified': False, 'exclusive_access_verified': False,
            'live_preflight_verified': False, 'apply_allowed': False}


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
