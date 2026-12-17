#!/usr/bin/python3
"""Restart Proxmox services from an independent unit after APT/dpkg finishes."""
import argparse
import errno
import sys
import fcntl
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import time
import uuid
from contextlib import contextmanager

QUEUE = Path('/run/pve-toolkit-deferred-refresh')
LOCKS = tuple(Path(path) for path in ('/var/lib/dpkg/lock-frontend', '/var/lib/dpkg/lock',
                                      '/var/cache/apt/archives/lock', '/var/lib/apt/lists/lock'))
ALLOWED = {'pvedaemon.service', 'pveproxy.service', 'pvestatd.service', 'pvescheduler.service',
           'pve-ha-lrm.service', 'pve-ha-crm.service', 'lvm2-monitor.service', 'pve-toolkit-sriovd.service'}
# PVE daemons that load new code on reload (see service_action()).
RELOAD_UNITS = {'pvedaemon.service', 'pveproxy.service', 'pvestatd.service',
                'pvescheduler.service'}

@contextmanager
def transaction_locks(paths=None):
    """Hold the POSIX locks used by APT/dpkg, closing the check/restart race."""
    handles = []
    ready = True
    try:
        for path in LOCKS if paths is None else paths:
            try:
                handle = path.open('r+')
            except FileNotFoundError:
                continue
            handles.append(handle)
            try:
                fcntl.lockf(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                ready = False
                break
        yield ready
    finally:
        for handle in reversed(handles):
            handle.close()

def pending(quarantine=True):
    """One corrupt queue record must not block valid service requests."""
    rows = []
    for path in sorted(QUEUE.glob('request-*.json')):
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_uid != os.geteuid():
                raise ValueError('unsafe queue file')
            if path.stat().st_size > 8192:
                raise ValueError('oversized queue file')
            record = json.loads(path.read_text())
            units = record.get('units')
            if not isinstance(units, list) or not units or any(not isinstance(unit, str) or unit not in ALLOWED for unit in units):
                raise ValueError('invalid queued service request')
            rows.append((path, units))
        except (OSError, ValueError, AttributeError) as exc:
            if quarantine:
                rejected = QUEUE / 'rejected'
                rejected.mkdir(mode=0o700, exist_ok=True)
                path.replace(rejected / path.name)
                print(f'Rejected deferred refresh request {path.name}: {exc}', file=sys.stderr, flush=True)
    return rows


def record_status(state, **fields):
    path = QUEUE / 'status.json'
    tmp = QUEUE / ('status-' + uuid.uuid4().hex + '.tmp')
    tmp.write_text(json.dumps(dict(state=state, updated_at=time.time(), **fields)) + '\n')
    tmp.chmod(0o600)
    tmp.replace(path)


def status():
    rows = pending(quarantine=False)
    try:
        result = json.loads((QUEUE / 'status.json').read_text())
    except (OSError, ValueError):
        result = {'state': 'idle' if not rows else 'pending'}
    result.update(pending=len(rows), oldest_age_seconds=max((time.time()-path.stat().st_mtime for path,_ in rows), default=0),
                  units=sorted({unit for _, units in rows for unit in units}),
                  rejected=len(list((QUEUE/'rejected').glob('request-*.json'))))
    try:
        result['integration'] = json.loads(Path('/var/lib/pve-toolkit/integration-status.json').read_text())
    except (OSError, ValueError):
        result['integration'] = {'ok': None, 'reason': 'No integration transaction recorded'}
    if rows and result.get('state') == 'complete':
        result['state'] = 'pending'
    return result

def sriov_jobs_busy():
    for path in Path('/var/lib/pve-toolkit-sriov/jobs').glob('*.json'):
        try:
            if json.loads(path.read_text()).get('state') in {'queued', 'running'}:
                return True
        except (OSError, ValueError, AttributeError):
            return True
    return False


def suite_tasks_busy():
    """Use native PVE status/PID checks; never infer completion from age or list status alone."""
    deadline = time.monotonic() + 20
    command = ['pvesh', 'get', '/nodes/localhost/tasks', '--source', 'active',
               '--limit', '2048', '--output-format', 'json']
    result = subprocess.run(command, capture_output=True, text=True, timeout=15, check=False)
    if result.returncode or len(result.stdout) > 8 * 1024 * 1024:
        raise RuntimeError('Cannot verify native Suite tasks; refresh/removal deferred')
    rows = json.loads(result.stdout)
    if not isinstance(rows, list) or len(rows) >= 2048:
        raise RuntimeError('Incomplete or invalid native task list; refresh/removal deferred')
    busy = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('type'), str):
            raise RuntimeError('Malformed native task entry; refresh/removal deferred')
        if not row['type'].startswith(('vnvme', 'vnvm', 'swinitiator', 'swsshcheck', 'swsshrepair', 'pvetoolkitsshcheck', 'pvetoolkitsshrepair', 'swtimesync', 'pvetoolkittimesync')):
            continue
        upid = row.get('upid')
        if not isinstance(upid, str) or len(upid) > 1024 or not re.fullmatch(
                r'UPID:[A-Za-z0-9-]+:[0-9A-Fa-f]{8}:[0-9A-Fa-f]{8,9}:'
                r'[0-9A-Fa-f]{8}:[^:\s/]+:[^:\s/]*:[^:\s/]+:', upid):
            raise RuntimeError('Malformed Suite task identifier; refresh/removal deferred')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError('Suite task verification deadline exceeded; refresh/removal deferred')
        state = subprocess.run(['pvesh', 'get', '/nodes/localhost/tasks/' + upid + '/status',
                                '--output-format', 'json'], capture_output=True, text=True, timeout=min(15, remaining), check=False)
        if state.returncode or len(state.stdout) > 8192:
            raise RuntimeError('Cannot verify Suite task status; refresh/removal deferred')
        info = json.loads(state.stdout)
        if (not isinstance(info, dict) or info.get('upid') != upid
                or info.get('type') != row['type']
                or upid.split(':')[5] != row['type']
                or info.get('node') != upid.split(':')[1]
                or info.get('status') not in {'running', 'stopped'}):
            raise RuntimeError('Invalid Suite task status; refresh/removal deferred')
        if info['status'] == 'running':
            busy.append(upid)
    return busy


def toolkit_work_busy(rows):
    """Return True while Toolkit jobs or tasks must not see a service restart.

    These checks call pvesh and can take several seconds. They run before
    the APT/dpkg locks are taken, so that apt-get started by the
    administrator right after an install is not refused because of them.
    """
    units = {unit for _, services in rows for unit in services}
    if 'pve-toolkit-sriovd.service' in units and sriov_jobs_busy():
        record_status('blocked-sriov-job', recovery='Wait for the active SR-IOV job to finish')
        return True
    if {'pvedaemon.service', 'pveproxy.service', 'pvestatd.service'} & units:
        try:
            busy = suite_tasks_busy()
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            record_status('blocked-task-check', recovery=str(exc))
            return True
        if busy:
            record_status('blocked-suite-task', upids=busy, recovery='Wait for native Suite tasks to finish; do not delete operation markers')
            return True
    return False


def service_action(unit):
    """Return the systemctl action used to make a unit load the new code.

    The PVE API daemons re-execute themselves on reload, which is much
    faster than a full restart and keeps the dpkg lock busy for a shorter
    time. pve-manager uses the same action after its own updates. Other
    units keep the plain restart and its handling of disabled units.
    """
    return 'reload-or-try-restart' if unit in RELOAD_UNITS else 'restart'


def apply_requests(rows):
    """Reload or restart the queued services; the caller holds the locks."""
    audit = subprocess.run(['dpkg', '--audit'], capture_output=True, text=True, timeout=60)
    if audit.returncode or audit.stdout.strip() or audit.stderr.strip():
        print('Deferred refresh blocked: dpkg requires recovery. Run dpkg --configure -a, then request the refresh again.', flush=True)
        record_status('blocked-dpkg', recovery='dpkg --configure -a; pve-toolkit-pve-refresh')
        return 1
    units = sorted({unit for _, services in rows for unit in services})
    print('APT/dpkg locks acquired; refreshing: ' + ', '.join(units), flush=True)
    completed = set()
    failed = []
    for unit in units:
        try:
            command = ['deb-systemd-invoke', service_action(unit), unit]
            result = subprocess.run(command, timeout=300, check=False)
            if result.returncode:
                failed.append(unit)
            else:
                completed.add(unit)
        except subprocess.TimeoutExpired:
            failed.append(unit)
        # Persist progress after every unit; a later failure must not restart successful units.
        for path, services in rows:
            remaining = [item for item in services if item not in completed]
            if remaining:
                temporary = path.with_suffix('.progress.tmp')
                temporary.write_text(json.dumps({'units': remaining})+'\n')
                temporary.chmod(0o600)
                temporary.replace(path)
            else:
                path.unlink(missing_ok=True)
    if failed:
        record_status('failed-services', units=failed, recovery='Repair failed service units; successful units will not be restarted again')
        return 1
    for path, _ in rows:
        path.unlink(missing_ok=True)
    record_status('complete', last_success=time.time(), units=units)
    print('Deferred refresh complete.', flush=True)
    return 0

def remove_worker_copy(script=None):
    """Delete the copy of this script that request() put in the queue folder.

    Python has already read the file, so the running worker is not affected.
    The installed script in /usr/share/pve-toolkit is never touched.
    """
    script = Path(__file__).resolve() if script is None else script
    if script.parent == QUEUE and script.name.startswith('worker-'):
        script.unlink(missing_ok=True)


def worker():
    """Run queued requests, then remove this worker's script copy from /run."""
    try:
        return worker_loop()
    finally:
        remove_worker_copy()


def worker_loop():
    """Run queued requests until the queue is empty or the deadline passes.

    Only one worker runs the queue at a time (worker.lock). A worker that
    finds the lock taken exits at once: request() writes its file before it
    starts a worker, so the lock holder sees that file when it looks at the
    queue again after it has released the lock.
    """
    deadline = time.monotonic() + 7200
    while True:
        rc = locked_pass(deadline)
        if rc is None:
            return 0  # the lock holder checks the queue again after release
        if rc or not pending(quarantine=False):
            return rc


def locked_pass(deadline):
    """Run the queue under worker.lock; return None if another worker has it."""
    with (QUEUE / 'worker.lock').open('a+') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return None
        while time.monotonic() < deadline:
            rows = pending()
            if not rows:
                return 0
            if toolkit_work_busy(rows):
                time.sleep(30)
                continue
            with transaction_locks() as ready:
                if ready:
                    rc = apply_requests(rows)
                    if not rc:
                        continue
                    if status().get('state') == 'failed-services':
                        print('Automatic restart retries stopped; repair the failed unit and request refresh again.', flush=True)
                        return rc
            time.sleep(30)
    record_status('timeout', recovery='dpkg --configure -a; pve-toolkit-pve-refresh')
    print('Deferred refresh timed out waiting for package-manager locks; requests retained.', flush=True)
    return 1

def request(units):
    if not Path('/run/systemd/system').is_dir():
        print('PVE Toolkit: service refresh deferred until boot (systemd is not running).')
        return 0
    # /run is empty after every boot and no unit creates the queue folder.
    QUEUE.mkdir(mode=0o700, exist_ok=True)
    token = uuid.uuid4().hex
    path = QUEUE / ('request-' + token + '.json')
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps({'units': sorted(set(units)), 'created_at': time.time()}) + '\n')
    temporary.replace(path)
    # Keep the worker usable even when the requesting package is removed.
    script = QUEUE / ('worker-' + token + '.py')
    shutil.copyfile(Path(__file__), script)
    unit = 'pve-toolkit-deferred-refresh-' + token
    result = subprocess.run(['systemd-run', '--quiet', '--collect', '--no-block',
                             '--unit=' + unit, '--property=Type=exec',
                             '/usr/bin/python3', str(script), '--worker'], check=False)
    if result.returncode:
        remove_worker_copy(script)
        print('PVE Toolkit: could not schedule deferred refresh; request retained: ' + str(path), flush=True)
    else:
        print('PVE Toolkit: service refresh queued after APT/dpkg; journalctl -u ' + unit, flush=True)
    return result.returncode

def check_jobs() -> int:
    """Print running Toolkit work; return 0 when idle, 1 when busy, 2 on error."""
    try:
        busy = suite_tasks_busy()
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print('PVE Toolkit: cannot check Toolkit tasks: ' + str(exc), file=sys.stderr)
        return 2
    sriov = sriov_jobs_busy()
    print(json.dumps({'suite_tasks': busy, 'sriov_jobs_busy': sriov}))
    return 1 if busy or sriov else 0


def main() -> int:
    """Queue a service reload, run the queue, or report its state.

    Without options the named services are queued and reloaded by a
    separate systemd unit after APT/dpkg has finished.
    """
    parser = argparse.ArgumentParser(prog="pve-toolkit-pve-refresh", description=__doc__)
    parser.add_argument('--worker', action='store_true',
                        help='run the queued requests (started by systemd-run)')
    parser.add_argument('--status', action='store_true',
                        help='print the queue and the last integration result as JSON')
    parser.add_argument('--check-jobs', action='store_true',
                        help='exit 1 while Toolkit tasks or SR-IOV jobs are running')
    parser.add_argument('units', nargs='*',
                        help='services to reload: ' + ', '.join(sorted(ALLOWED)))
    args = parser.parse_args()
    if args.worker:
        return worker()
    if args.status:
        print(json.dumps(status(), indent=2))
        return 0
    if args.check_jobs:
        return check_jobs()
    unknown = sorted(set(args.units) - ALLOWED)
    if unknown:
        parser.error('not an allowed service: ' + ', '.join(unknown))
    if not args.units:
        parser.error('name one or more services to reload')
    return request(args.units)


if __name__ == '__main__':
    raise SystemExit(main())
