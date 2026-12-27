#!/usr/bin/python3
"""Authoritative module presence for the UI and support archives."""
from __future__ import annotations
import base64
import fcntl
import hashlib
import json
import socket
from collections.abc import Callable
from pathlib import Path
from platform_compat import (CONFIGURED_STATES, package_inventory,
                             package_status)

MODULES = [
    ('initiator', 'Storage inventory', 'pve-toolkit-storage'),
    ('sriov', 'SR-IOV', 'pve-toolkit-sriov'),
    ('timesync', 'Time Sync', 'pve-toolkit-timesync'),
    ('virtual-nvme', 'Virtual NVMe', 'pve-toolkit-vnvme'),
]
STATE = Path('/var/lib/pve-toolkit/module-inventory.json')
MODULE_ASSETS = {
    'initiator': ('/usr/sbin/pve-toolkit-rdma-inventory',
                  '/usr/sbin/pve-toolkit-storage-observe',
                  '/usr/sbin/pve-toolkit-storage-iser',
                  '/usr/lib/pve-toolkit-storage/connect',
                  '/usr/share/pve-manager/js/pve-toolkit-storage.js'),
    'sriov': ('/usr/bin/pve-toolkit-sriovctl', '/usr/bin/pve-toolkit-sriovd'),
    'timesync': ('/usr/bin/pve-toolkit-timesyncd',),
    'ups': (
        '/usr/share/pve-toolkit/optional-api/UPSHistory.pm',
        '/usr/share/pve-toolkit/optional-api/UPSShutdownFacts.pm',
        '/usr/share/pve-manager/js/pve-toolkit-ups.js',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/__init__.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_api.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_collect.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_database.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_enroll.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_history.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_inventory.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_journal.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_notify.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_observation.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_outages.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_reader.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_report.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_schedule.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_shutdown.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_store.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_summary.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_timeline.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_trends.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_upsmon.py',
        '/usr/bin/pve-toolkit-ups',
        '/usr/lib/pve-toolkit-ups/send-notification',
        '/usr/lib/pve-toolkit-ups/shutdown-facts',
    ),
    'virtual-nvme': ('/usr/bin/pve-toolkit-vnvme',),
}


def _ups_integrity(path: Path) -> str:
    """Identify the exact UI file needed by this node, even across rebuilds."""
    limit = 256 * 1024
    if path.is_symlink() or not path.is_file():
        raise ValueError('expected a regular UPS browser asset')
    with path.open('rb') as source:
        data = source.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError('unexpected UPS browser asset size')
    digest = hashlib.sha256(data).digest()
    return 'sha256-' + base64.b64encode(digest).decode('ascii')


def _configured_version(observed: dict) -> str:
    """Use a version only when dpkg confirms successful configuration."""
    if observed['query_ok'] and observed['status'] in CONFIGURED_STATES:
        return observed['version']
    return ''


def _module_row(module_id: str, title: str, package: str,
                snapshot: dict) -> dict:
    """Check the installed package and all files needed to use it."""
    observed = package_status(package, snapshot)
    version = _configured_version(observed)
    status = observed['status']
    row = dict(id=module_id, title=title, package=package, version=version,
               installed=bool(version), ui_installed=bool(version),
               package_status=status, observed_version=observed['version'],
               package_query_ok=observed['query_ok'], ready=False,
               package_installed=bool(version))
    if not observed['query_ok']:
        row.update(state='unknown', readiness_reason=observed['error'])
    elif version:
        _check_assets(row)
    elif status in ('not installed', 'install ok not-installed',
                    'deinstall ok config-files', 'purge ok not-installed'):
        row.update(state='absent',
                   readiness_reason=title + ' is not installed')
    else:
        reason = title + ' is not configured: ' + status
        row.update(state='unconfigured', readiness_reason=reason)
    return row


def _check_assets(row: dict) -> None:
    """Bind an optional UPS view to the selected node's browser file."""
    assets = MODULE_ASSETS[row['id']]
    missing = [path for path in assets if not Path(path).is_file()]
    if missing:
        reason = 'Required runtime files are missing: ' + ', '.join(missing)
        row.update(state='error', readiness_reason=reason)
        return
    if row['id'] == 'ups':
        script = next(p for p in assets if p.endswith('.js'))
        try:
            row['ui_integrity'] = _ups_integrity(Path(script))
        except (OSError, ValueError):
            row.update(state='error',
                       readiness_reason='Cannot verify the UPS browser file')
            return
    row.update(state='ready', ready=True, readiness_reason='')


def inventory() -> dict:
    """Report standard modules without external backend dependencies."""
    snapshot = package_inventory()
    rows = []
    for module_id, title, package in MODULES:
        rows.append(_module_row(module_id, title, package, snapshot))
    # Do not advertise an optional package on nodes without it.
    if 'pve-toolkit-ups' in snapshot.get('states', {}):
        rows.append(_module_row('ups', 'Power Management',
                                'pve-toolkit-ups', snapshot))
    core_observed = package_status('pve-toolkit-core', snapshot)
    core = _configured_version(core_observed)
    return dict(ok=True, core_version=core.split('-')[0],
                core_package_version=core,
                core_package_status=core_observed['status'],
                core_observed_version=core_observed['version'],
                node=socket.gethostname(), modules=rows)


def _log_change(log_event: Callable, row: dict, old: dict | None,
                data: dict) -> None:
    """Keep the previous observation with each module transition."""
    state = row.get('state', 'ready' if row.get('ready') else 'error')
    status = {'ready': 'ok', 'absent': 'absent', 'unconfigured': 'warning',
              'unknown': 'error', 'error': 'error'}.get(state, 'error')
    message = row['readiness_reason'] or row['title'] + ' is ready'
    log_event('module.inventory', status, message, node=data['node'],
              module=row['id'], current=row, previous=old,
              core_package_version=data['core_package_version'],
              core_package_status=data.get('core_package_status', 'unknown'),
              core_observed_version=data.get('core_observed_version', ''))


def record_inventory(data: dict) -> None:
    """Log each change once without interrupting inventory reads."""
    try:
        from suite_support import log_event
        STATE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with STATE.with_suffix('.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                previous = json.loads(STATE.read_text())
            except (OSError, ValueError):
                previous = {}
            if previous == data:
                return
            for row in data['modules']:
                old = next((r for r in previous.get('modules', [])
                            if r['id'] == row['id']), None)
                if row != old:
                    _log_change(log_event, row, old, data)
            temp = STATE.with_suffix('.tmp')
            temp.write_text(json.dumps(data, sort_keys=True) + '\n')
            temp.chmod(0o600)
            temp.replace(STATE)
    except (OSError, ImportError, ValueError):
        pass


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record', action='store_true',
                        help='Record lifecycle transitions outside GET')
    args = parser.parse_args()
    result = inventory()
    if args.record:
        record_inventory(result)
    print(json.dumps(result, sort_keys=True))
