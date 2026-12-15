#!/usr/bin/python3
"""Authoritative module presence for the UI and support archives."""
from __future__ import annotations
import fcntl
import json
import socket
from pathlib import Path
from platform_compat import package_status, package_inventory, CONFIGURED_STATES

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
                  '/usr/share/pve-manager/js/pve-toolkit-storage.js'),
    'sriov': ('/usr/bin/pve-toolkit-sriovctl', '/usr/bin/pve-toolkit-sriovd'),
    'timesync': ('/usr/bin/pve-toolkit-timesyncd',),
    'ups': (
        '/usr/share/pve-toolkit/optional-api/UPSHistory.pm',
        '/usr/share/pve-manager/js/pve-toolkit-ups.js',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/__init__.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_api.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_collect.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_history.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_inventory.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_observation.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_reader.py',
        '/usr/lib/python3/dist-packages/pve_toolkit_ups/ups_report.py',
        '/usr/bin/pve-toolkit-ups',
    ),
    'virtual-nvme': ('/usr/bin/pve-toolkit-vnvme',),
}


def _module_row(module_id: str, title: str, package: str, snapshot: dict) -> dict:
    """Report a module from one package observation and its local runtime assets."""
    observed = package_status(package, snapshot)
    version = observed['version'] if observed['query_ok'] and observed['status'] in CONFIGURED_STATES else ''
    row = dict(id=module_id, title=title, package=package, version=version,
               installed=bool(version), ui_installed=bool(version),
               package_status=observed['status'], observed_version=observed['version'],
               package_query_ok=observed['query_ok'])
    row['readiness_reason'] = '' if version else title + ' is not installed'
    missing = [asset for asset in MODULE_ASSETS[module_id] if not Path(asset).is_file()]
    row.update(package_installed=bool(version), ready=bool(row["installed"] and not missing))
    if version and missing:
        row['readiness_reason'] = 'Required runtime files are missing: ' + ', '.join(missing)
    if not observed['query_ok']:
        row.update(ready=False, readiness_reason=observed['error'], state='unknown')
    elif not version and observed['status'] not in ('not installed', 'install ok not-installed', 'deinstall ok config-files', 'purge ok not-installed'):
        row.update(ready=False, state='unconfigured',
                   readiness_reason=title + ' is not configured: ' + observed['status'])
    elif not version:
        row['state'] = 'absent'
    else:
        row['state'] = 'ready' if row['ready'] else 'error'
    return row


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
    core = core_observed['version'] if core_observed['query_ok'] and core_observed['status'] in CONFIGURED_STATES else ''
    return dict(ok=True, core_version=core.split('-')[0],
                core_package_version=core,
                core_package_status=core_observed['status'],
                core_observed_version=core_observed['version'],
                node=socket.gethostname(), modules=rows)


def record_inventory(data: dict) -> None:
    """Log transitions once across API workers; diagnostics must not break reads."""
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
                old = next((r for r in previous.get('modules', []) if r['id'] == row['id']), None)
                if row != old:
                    state = row.get('state', 'ready' if row.get('ready') else 'error')
                    status = {'ready': 'ok', 'absent': 'absent', 'unconfigured': 'warning',
                              'unknown': 'error', 'error': 'error'}.get(state, 'error')
                    log_event('module.inventory', status,
                              row['readiness_reason'] or row['title'] + ' is ready',
                              node=data['node'], module=row['id'], current=row, previous=old,
                              core_package_version=data['core_package_version'],
                              core_package_status=data.get('core_package_status', 'unknown'),
                              core_observed_version=data.get('core_observed_version', ''))
            temp = STATE.with_suffix('.tmp')
            temp.write_text(json.dumps(data, sort_keys=True) + '\n')
            temp.chmod(0o600)
            temp.replace(STATE)
    except (OSError, ImportError, ValueError):
        pass


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record', action='store_true', help='Record transitions from a lifecycle operation, never from GET')
    args = parser.parse_args()
    result = inventory()
    if args.record:
        record_inventory(result)
    print(json.dumps(result, sort_keys=True))
