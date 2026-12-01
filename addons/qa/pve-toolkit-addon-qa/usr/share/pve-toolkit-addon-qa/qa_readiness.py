"""Bounded read-only preparation checklist; never start QA or repair a node."""
from datetime import datetime, timezone
import importlib.util
import json
import math
import os
import re
import selectors
import signal
import shutil
import socket
import subprocess
import time

MAX_OUTPUT = 4 * 1024 * 1024


def _remaining(deadline: float) -> float:
    """Return the remaining monotonic acceptance budget."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('Preparation probe deadline exceeded')
    return remaining


def _allowed_probe(argv: list[str]) -> bool:
    """Admit only the five fixed read-only checklist operations."""
    if type(argv) is not list or not all(type(arg) is str for arg in argv):
        return False
    if argv in (['pve-toolkit-sriovctl', 'status'],
                ['pve-toolkit-sriovctl', 'preflight'],
                ['pvesh', 'get', '/cluster/resources', '--type', 'node',
                 '--output-format', 'json']):
        return True
    return (len(argv) == 5 and argv[:2] == ['pvesh', 'get']
            and argv[3:] == ['--output-format', 'json']
            and bool(re.fullmatch(r'/nodes/[A-Za-z0-9][A-Za-z0-9-]{0,62}'
                                  r'/(?:qemu|san/luns)', argv[2])))


def _read_probe(stream, deadline: float, limit: int) -> bytes:
    """Read at most limit + 1 bytes before rejecting excess output."""
    data = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(stream, selectors.EVENT_READ)
        while True:
            if not selector.select(_remaining(deadline)):
                raise TimeoutError('Preparation probe deadline exceeded')
            chunk = os.read(stream.fileno(), min(65536, limit - len(data) + 1))
            if not chunk:
                return bytes(data)
            data.extend(chunk)
            if len(data) > limit:
                raise ValueError('Preparation probe output exceeds limit')


def _stop_probe(proc: subprocess.Popen) -> None:
    """Stop the command group and reap its direct child, not a cgroup."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=2)


def _capture_probe(argv: list[str], deadline: float, limit: int) -> bytes:
    """Capture bounded stdout; discard stderr and never expose child errors."""
    if type(limit) is not int or not 0 < limit <= MAX_OUTPUT:
        raise ValueError('Invalid preparation probe limit')
    _remaining(deadline)
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            start_new_session=True, close_fds=True,
                            env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin',
                                 'LC_ALL': 'C'})
    try:
        raw = _read_probe(proc.stdout, deadline, limit)
        if proc.wait(timeout=_remaining(deadline)):
            raise ValueError('Preparation probe command failed')
        _remaining(deadline)
        return raw
    except (OSError, ValueError, subprocess.TimeoutExpired):
        # Do not signal a group after the direct child has already been reaped.
        if proc.returncode is None:
            _stop_probe(proc)
        raise
    finally:
        proc.stdout.close()


def _unique_keys(pairs: list) -> dict:
    """Reject duplicate JSON fields at all nesting levels."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate preparation probe field')
        result[key] = value
    return result


def _finite_number(value: str) -> float:
    """Reject nonfinite values, including overflowing exponents."""
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('Nonfinite preparation probe number')
    return number


def probe(argv: list[str], deadline: float) -> dict | list:
    """Run one allowlisted observation with a bounded, redacted result."""
    if not _allowed_probe(argv):
        raise ValueError('Preparation probe command refused')
    deadline = min(deadline, time.monotonic() + 8)
    try:
        raw = _capture_probe(argv, deadline, MAX_OUTPUT)
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_keys,
                          parse_constant=_finite_number,
                          parse_float=_finite_number)
        if type(data) not in (dict, list):
            raise ValueError('Invalid preparation probe shape')
        if type(data) is list and len(data) > 4096:
            raise ValueError('Preparation probe row limit exceeded')
        _remaining(deadline)
        return data
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired):
        raise RuntimeError('Preparation probe unavailable or invalid') from None


def observe_san(node: str, deadline: float) -> dict:
    """Observe native SAN row cardinality without asserting eligibility."""
    try:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,62}', node):
            raise ValueError('Invalid node name')
        rows = probe(['pvesh', 'get', f'/nodes/{node}/san/luns',
                      '--output-format', 'json'], deadline)
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            raise ValueError('Invalid native SAN LUN inventory')
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        return {'available': False, 'raw_rows': None, 'qualified': False,
                'reason': 'Native SAN inventory unavailable or invalid'}
    return {'available': True, 'raw_rows': len(rows), 'qualified': False,
            'reason': 'Native SAN rows observed; identity/path semantics unqualified'}


def inspect_local(meta, manifest):
    """Return runtime blockers and stage-specific lab requirements, not live PASS."""
    deadline = time.monotonic() + 45
    checks = []
    node = socket.gethostname().split('.')[0]

    def add(category, requirement, state, reason, action, scope='stage'):
        checks.append(dict(category=category, requirement=requirement, state=state,
                           reason=str(reason)[:1600], action=action, scope=scope))

    add('Runtime', 'Matching Suite / Core / QA payload',
        'Ready' if meta.get('ok') else 'Action required',
        '; '.join(meta.get('errors') or []) or 'Exact runtime matrix verified',
        'Recheck after installing matching Suite and optional QA on every node', 'runtime')
    files = [manifest.get('core_package', ''), manifest.get('qa_package', '')] + [m.get('file', '') for m in manifest.get('modules', {}).values()]
    wanted = {}
    for filename in files:
        parts = filename.rsplit('_', 2)
        if len(parts) == 3 and re.fullmatch(r'[a-z0-9][a-z0-9+.-]*', parts[0]):
            wanted[parts[0]] = parts[1]
    if not manifest.get('qa_package'):
        add('Packages', 'Matching optional QA package', 'Unknown', 'QA package declaration is missing', 'Reinstall matching QA archive', 'runtime')
    if not wanted:
        add('Packages', 'Suite modules', 'Unknown', 'Embedded package matrix is missing', 'Reinstall matching QA archive', 'runtime')
    else:
        try:
            result = subprocess.run(['dpkg-query', '-W', '-f=${binary:Package}\t${Status}\t${Version}\n', *sorted(wanted)],
                                    capture_output=True, text=True, check=False, timeout=5)
            if result.returncode not in (0, 1):
                raise RuntimeError('Package inventory failed')
            installed = {}
            for line in result.stdout.splitlines():
                parts = line.split('\t')
                if len(parts) == 3:
                    installed[parts[0].split(':')[0]] = parts[1:]
            for package, version in wanted.items():
                state, current = installed.get(package, ('not installed', ''))
                usable = state in {f'{selection} ok {status}' for selection in ('install', 'hold') for status in ('installed', 'triggers-pending', 'triggers-awaited')}
                add('Packages', package, 'Ready' if usable and current == version else 'Action required',
                    f'{state}; installed {current or "none"}; required {version}',
                    'Install the matching Suite archive; inspect configure failure before retrying', 'runtime')
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            add('Packages', 'Suite modules', 'Unknown', exc, 'Restore dpkg-query availability and recheck', 'runtime')
    for command, package, scope in (
        ('pvesh', 'pve-manager', 'runtime'), ('qm', 'qemu-server', 'stage'),
        ('ssh', 'openssh-client', 'runtime'), ('tar', 'tar', 'runtime'),
        ('nvme', 'nvme-cli', 'stage'), ('multipath', 'multipath-tools', 'stage'),
        ('ip', 'iproute2', 'stage'), ('iperf3', 'iperf3', 'performance'),
        ('ib_write_bw', 'perftest', 'performance'), ('ib_send_lat', 'perftest', 'performance'),
        ('chronyc', 'chrony', 'stage'), ('pve-toolkit-sriovctl', 'pve-toolkit-sriov', 'stage')):
        present = bool(shutil.which(command))
        add('Tools', command, 'Ready' if present else 'Action required',
            'Command available' if present else 'Command missing', f'Install/check {package}, then recheck', scope)
    for module,package in (("loguru","python3-loguru"),("cryptography","python3-cryptography")):
        try:present=importlib.util.find_spec(module) is not None
        except (ImportError,ValueError):present=False
        add('Tools',package,'Ready' if present else 'Action required',
            'Python module available' if present else 'Python module missing','Install '+package,'runtime')
    observed = {}
    try:
        rows = probe(['pvesh', 'get', '/cluster/resources', '--type', 'node', '--output-format', 'json'], deadline)
        if not isinstance(rows, list) or not rows or any(not isinstance(r, dict) or not r.get('node') for r in rows):
            raise ValueError('Invalid configured node inventory')
        observed['configured_nodes'] = len(rows)
        observed['online_nodes'] = sum(bool(r.get('online')) for r in rows)
        add('Cluster', 'Reachable configured nodes', 'Ready' if observed['online_nodes'] == len(rows) else 'Action required',
            f'{observed["online_nodes"]}/{len(rows)} online', 'Restore offline nodes before healthy-baseline checks', 'runtime')
        add('Topology', 'Three-node scenarios', 'Ready' if len(rows) >= 3 else 'Not applicable',
            f'{len(rows)} configured nodes; scenarios requiring three nodes cannot run on two',
            'Use a separate three-node lab for these scenarios; adaptive QA retains unsupported coverage explicitly')
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        add('Cluster', 'Reachable configured nodes', 'Unknown', exc, 'Restore node API access and recheck', 'runtime')
    sriov = dict(ok=False, qualifiable=False, error='Local SR-IOV inventory unavailable')
    if shutil.which('pve-toolkit-sriovctl'):
        try:
            data = probe(['pve-toolkit-sriovctl', 'status'], deadline)
            if not isinstance(data, dict) or not isinstance(data.get('adapters'), list):
                raise ValueError('Invalid SR-IOV status')
            adapters = data['adapters']; enabled = sum(int(a.get('current_vfs') or 0) for a in adapters)
            sriov = dict(ok=True, qualifiable=bool(adapters) and enabled > 0, expected_pfs=len(adapters), min_enabled_vfs=enabled, platform=meta.get('flavor'))
            add('SR-IOV', 'Configured physical functions and VFs', 'Ready' if sriov['qualifiable'] else 'Action required',
                f'{len(adapters)} PFs; {enabled} enabled VFs', 'Use SR-IOV preflight and explicitly configure a test PF; no VF changes are made here')
            preflight = data.get('preflight')
            if not isinstance(preflight, dict):
                preflight = probe(['pve-toolkit-sriovctl', 'preflight'], deadline)
            if not isinstance(preflight, dict) or not isinstance(preflight.get('ready'), bool):
                raise ValueError('Invalid SR-IOV preflight')
            sriov['preflight_ready'] = preflight['ready']
            sriov['qualifiable'] = sriov['qualifiable'] and preflight['ready']
            boot = preflight.get('boot') or {}
            problems = []
            for key in ('missing_packages', 'missing_modules', 'missing_iommu_params'):
                problems.extend(str(v) for v in preflight.get(key) or [])
            if boot.get('reboot_required'):
                problems.append('Configured boot parameters are not active; scheduled reboot required')
            add('SR-IOV', 'IOMMU / packages / modules / boot state', 'Ready' if preflight['ready'] else 'Action required',
                '; '.join(problems) or ('Preflight ready' if preflight['ready'] else 'Inspect SR-IOV preflight details'),
                'Correct boot parameters in SR-IOV, review reboot requirement and schedule reboot explicitly')
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            sriov = dict(ok=False, qualifiable=False, error=str(exc)[:600], platform=meta.get('flavor'))
            add('SR-IOV', 'Local preflight', 'Unknown', exc, 'Inspect local pve-toolkit-sriovctl status/preflight and recheck')
    try:
        vms = probe(['pvesh', 'get', f'/nodes/{node}/qemu', '--output-format', 'json'], deadline)
        if not isinstance(vms, list) or any(not isinstance(r, dict) for r in vms):
            raise ValueError('Invalid VM inventory')
        candidates = [r for r in vms if not r.get('template')]
        observed['vm_candidates'] = len(candidates)
        add('VM', 'Disposable test VM candidates', 'Ready' if candidates else 'Action required',
            f'{len(candidates)} non-template VM(s); inventory does not prove guest-agent or test suitability',
            'Install qemu-guest-agent inside disposable test VMs, enable the agent option and prepare required devices; select only authorized lab VMs')
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        add('VM', 'Disposable test VM candidates', 'Unknown', exc, 'Restore node VM inventory API and recheck')
    storage = observe_san(node, deadline)
    observed['native_san'] = storage
    add('Storage', 'Remote LUNs and paths', 'Unknown', storage['reason'],
        'Qualify native LUN identity and path health before selecting fault cases')
    add('Topology', 'Exactly four paths per LUN', 'Unknown',
        'Native path-health schema has not been qualified',
        'Use independently verified lab fixtures; no topology inference from raw counts')
    add('Lab', 'SSH / guest agent / fault control', 'Unknown',
        'This passive checklist does not authenticate SSH, execute guest commands or inject faults',
        'Use directed SSH Trust checks; verify guest-agent access and external power/network/path controls before the corresponding stages')
    unknown = any(c['state'] == 'Unknown' for c in checks)
    blocked = any(c['state'] == 'Action required' for c in checks)
    runtime_ready = not any(c['scope'] == 'runtime' and c['state'] != 'Ready' for c in checks)
    return dict(ok=True, read_only=True, node=node,
                checked_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                state='Action required' if blocked else ('Partial' if unknown else 'Ready'),
                runtime_ready=runtime_ready, qualification_pass=False, checks=checks,
                compatibility=meta, sriov=sriov, observed=observed)
