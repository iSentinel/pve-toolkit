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
PACKAGE_OUTPUT = 16 * 1024
PACKAGE_NAMES = frozenset({
    'pve-toolkit-core', 'pve-toolkit-addon-qa', 'pve-toolkit-storage',
    'pve-toolkit-sriov', 'pve-toolkit-timesync', 'pve-toolkit-vnvme',
})
PACKAGE_FORMAT = '-f=${binary:Package}\t${Status}\t${Version}\n'
VERSION_PATTERN = r'[0-9][A-Za-z0-9.+:~\-]{0,127}'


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


def decode_observation(raw: bytes) -> dict | list:
    """Decode bounded native JSON without accepting ambiguous fields."""
    if type(raw) is not bytes or len(raw) > MAX_OUTPUT:
        raise ValueError('Invalid preparation probe bytes')
    data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_keys,
                      parse_constant=_finite_number,
                      parse_float=_finite_number)
    if type(data) not in (dict, list):
        raise ValueError('Invalid preparation probe shape')
    if type(data) is list and len(data) > 4096:
        raise ValueError('Preparation probe row limit exceeded')
    return data


def probe(argv: list[str], deadline: float) -> dict | list:
    """Run one allowlisted observation with a bounded, redacted result."""
    if not _allowed_probe(argv):
        raise ValueError('Preparation probe command refused')
    deadline = min(deadline, time.monotonic() + 8)
    try:
        data = decode_observation(_capture_probe(argv, deadline, MAX_OUTPUT))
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


def package_matrix(manifest: dict) -> dict[str, str]:
    """Require the exact six package names and bounded Debian versions."""
    if type(manifest) is not dict or type(manifest.get('modules')) is not dict:
        raise ValueError('Invalid package matrix')
    modules = manifest['modules']
    if len(modules) != 4 or any(type(row) is not dict for row in modules.values()):
        raise ValueError('Invalid package matrix')
    files = [manifest.get('core_package'), manifest.get('qa_package')]
    files.extend(row.get('file') for row in modules.values())
    wanted = {}
    for filename in files:
        if type(filename) is not str or len(filename) > 256:
            raise ValueError('Invalid package filename')
        parts = filename.split('_')
        if (len(parts) != 3 or parts[0] not in PACKAGE_NAMES
                or parts[0] in wanted or parts[2] != 'all.deb'
                or not re.fullmatch(VERSION_PATTERN, parts[1])):
            raise ValueError('Invalid package filename')
        wanted[parts[0]] = parts[1]
    if (wanted.keys() != PACKAGE_NAMES
            or not files[0].startswith('pve-toolkit-core_')
            or not files[1].startswith('pve-toolkit-addon-qa_')
            or any(row.get('package') != row['file'].split('_')[0]
                   for row in modules.values())):
        raise ValueError('Invalid package matrix')
    return wanted


def parse_packages(raw: bytes, wanted: dict[str, str]) -> dict:
    """Reject unexpected, incomplete, duplicate or malformed package rows."""
    if len(raw) > PACKAGE_OUTPUT or not raw.endswith(b'\n'):
        raise ValueError('Invalid package inventory')
    installed = {}
    for line in raw.decode('ascii').split('\n')[:-1]:
        parts = line.split('\t')
        if len(parts) != 3:
            raise ValueError('Invalid package row')
        name, status, version = parts
        if (name not in wanted or name in installed
                or not re.fullmatch(
                    r'(?:unknown|install|hold|deinstall|purge) '
                    r'(?:ok|reinstreq) (?:not-installed|config-files|'
                    r'half-installed|unpacked|half-configured|'
                    r'triggers-awaited|triggers-pending|installed)', status)
                or (version and not re.fullmatch(VERSION_PATTERN, version))
                or (not version and not status.endswith(' not-installed'))):
            raise ValueError('Invalid package row')
        installed[name] = (status, version)
    if installed.keys() != wanted.keys():
        raise ValueError('Incomplete package inventory')
    return installed


def observe_packages(wanted: dict[str, str], deadline: float) -> dict:
    """Capture only the fixed package query, with no partial success."""
    if wanted.keys() != PACKAGE_NAMES:
        raise ValueError('Invalid package scope')
    deadline = min(deadline, time.monotonic() + 5)
    try:
        raw = _capture_probe(['dpkg-query', '-W', PACKAGE_FORMAT,
                              *sorted(PACKAGE_NAMES)], deadline, PACKAGE_OUTPUT)
        result = parse_packages(raw, wanted)
        _remaining(deadline)
        return result
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise RuntimeError('Package inventory unavailable or invalid') from None


def non_template_count(rows: list) -> int:
    """Count visible VM rows without deriving disposable ownership."""
    if type(rows) is not list or len(rows) > 4096:
        raise ValueError('Invalid VM inventory')
    seen = set()
    count = 0
    for row in rows:
        if type(row) is not dict:
            raise ValueError('Invalid VM row')
        vmid, template = row.get('vmid'), row.get('template', 0)
        if (type(vmid) is not int or not 100 <= vmid <= 999999999
                or vmid in seen or type(template) not in (int, bool)
                or template not in (0, 1)):
            raise ValueError('Invalid VM row')
        seen.add(vmid)
        count += not template
    return count


def cluster_snapshot(rows: list) -> dict[str, str]:
    """Validate visible native node identities and explicit status values."""
    if type(rows) is not list or not 1 <= len(rows) <= 32:
        raise ValueError('Invalid visible cluster inventory')
    nodes = {}
    for row in rows:
        if type(row) is not dict:
            raise ValueError('Invalid visible node row')
        node, status = row.get('node'), row.get('status')
        if (type(node) is not str or not re.fullmatch(
                r'[A-Za-z0-9][A-Za-z0-9-]{0,62}', node)
                or node in nodes or type(status) is not str
                or status not in ('online', 'offline', 'unknown')):
            raise ValueError('Invalid visible node row')
        if 'online' in row:
            flag = row['online']
            if (type(flag) not in (bool, int) or flag not in (0, 1)
                    or status == 'unknown' or bool(flag) != (status == 'online')):
                raise ValueError('Conflicting node status')
        nodes[node] = status
    return nodes


def observe_cluster(deadline: float) -> dict[str, str]:
    """Read one bounded census; visible nodes are not a membership proof."""
    return cluster_snapshot(probe([
        'pvesh', 'get', '/cluster/resources', '--type', 'node',
        '--output-format', 'json'], deadline))


def report_cluster(initial, deadline: float, observed: dict, add) -> None:
    """Corroborate visible census after other checklist queries."""
    observed.update(configured_nodes=None, online_nodes=None,
                    cluster_visibility_verified=False)
    try:
        final = observe_cluster(deadline)
        if initial is None or initial != final:
            raise ValueError('Visible node census changed')
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        add('Cluster', 'Visible cluster nodes', 'Unknown',
            'Node census unavailable, invalid or changed',
            'Restore node API access and recheck', 'runtime')
        return
    online = sum(status == 'online' for status in final.values())
    observed.update(visible_nodes=len(final), online_nodes=online)
    add('Cluster', 'Visible cluster nodes',
        'Action required' if 'offline' in final.values() else 'Unknown',
        f'{online}/{len(final)} visible nodes online; membership unverified',
        'Verify full cluster membership, quorum and ACL visibility', 'runtime')
    add('Topology', 'Three-node scenarios', 'Unknown',
        f'{len(final)} visible nodes; isolated topology not verified',
        'Verify a separate three-node lab before qualification')


def sriov_inventory(data: dict) -> tuple[int, int]:
    """Validate PF identities and VF counts without inferring lab ownership."""
    if type(data) is not dict or type(data.get('adapters')) is not list:
        raise ValueError('Invalid SR-IOV inventory')
    adapters = data['adapters']
    if len(adapters) > 256:
        raise ValueError('SR-IOV inventory limit exceeded')
    seen = set()
    enabled = 0
    for row in adapters:
        if type(row) is not dict:
            raise ValueError('Invalid SR-IOV PF')
        pci = row.get('pci')
        current, maximum = row.get('current_vfs'), row.get('max_vfs')
        if (type(pci) is not str or not re.fullmatch(
                r'[0-9a-f]{4}:[0-9a-f]{2}:[01][0-9a-f]\.[0-7]', pci)
                or pci in seen or type(current) is not int
                or type(maximum) is not int or not 0 <= current <= maximum <= 65535):
            raise ValueError('Invalid SR-IOV PF identity or VF count')
        seen.add(pci)
        enabled += current
    return len(seen), enabled


def sriov_preflight(data: dict) -> tuple[bool, bool]:
    """Validate the consumed preflight claims and reject contradictions."""
    if type(data) is not dict or type(data.get('ready')) is not bool:
        raise ValueError('Invalid SR-IOV preflight')
    missing = False
    for key in ('missing_packages', 'missing_modules', 'missing_iommu_params'):
        rows = data.get(key)
        if (type(rows) is not list or len(rows) > 64
                or any(type(row) is not str or not 0 < len(row) <= 128
                       for row in rows) or len(set(rows)) != len(rows)):
            raise ValueError('Invalid SR-IOV preflight requirements')
        missing = missing or bool(rows)
    boot = data.get('boot')
    if (type(boot) is not dict or type(boot.get('reboot_required')) is not bool
            or data['ready'] == missing):
        raise ValueError('Conflicting SR-IOV preflight')
    return data['ready'], boot['reboot_required']


def observe_sriov(deadline: float, add) -> dict:
    """Project bounded diagnostic counts; never qualify disposable PF/VF use."""
    report = dict(ok=False, qualifiable=False, disposable_verified=False,
                  observed_pfs=None, observed_enabled_vfs=None,
                  preflight_ready=None, reboot_required=None)
    if not shutil.which('pve-toolkit-sriovctl'):
        return report
    try:
        data = probe(['pve-toolkit-sriovctl', 'status'], deadline)
        count, enabled = sriov_inventory(data)
        preflight = data.get('preflight')
        ready, reboot = sriov_preflight(preflight)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        add('SR-IOV', 'Local preflight', 'Unknown',
            'SR-IOV inventory or preflight unavailable or invalid',
            'Verify local SR-IOV observations independently')
        return report
    report.update(ok=True, observed_pfs=count, observed_enabled_vfs=enabled,
                  preflight_ready=ready, reboot_required=reboot)
    add('SR-IOV', 'Configured physical functions and VFs',
        'Unknown' if enabled else 'Action required',
        f'{count} PFs; {enabled} enabled VFs; disposable ownership unverified',
        'Verify isolated PF and VF ownership before qualification')
    add('SR-IOV', 'IOMMU / packages / modules / boot state',
        'Unknown' if ready and not reboot else 'Action required',
        'Preflight claims observed; native readiness unverified',
        'Verify preflight and reboot requirements independently')
    return report


def compatibility_preview(meta: dict) -> dict:
    """Project only held, predefined compatibility observations for the UI."""
    matched = type(meta) is dict and meta.get('observation_matched') is True
    errors = ['QA migration incomplete: native qualification unverified']
    if not matched:
        errors.append('QA compatibility observation unavailable or changed')
    elif (type(meta.get('errors')) is list and
          'Suite package state or version mismatch' in meta['errors']):
        errors.append('Suite package state or version mismatch')
    return dict(ok=False, provenance_verified=False,
                observation_matched=matched, errors=errors)


def _package_checks(manifest: dict, installed: dict | None,
                    deadline: float, add) -> None:
    """Use the supplied package view or one standalone bounded observation."""
    try:
        wanted = package_matrix(manifest)
        if installed is None:
            installed = observe_packages(wanted, deadline)
        if installed.keys() != wanted.keys():
            raise ValueError("Package observation unavailable")
        for package, version in sorted(wanted.items()):
            state, current = installed[package]
            usable = state in {f'{selection} ok installed'
                               for selection in ('install', 'hold')}
            add('Packages', package,
                'Ready' if usable and current == version else 'Action required',
                f'{state}; installed {current or "none"}; required {version}',
                'Inspect package state and version before retrying', 'runtime')
    except (OSError, RuntimeError, ValueError):
        add('Packages', 'Suite modules', 'Unknown',
            'Package matrix or inventory unavailable or invalid',
            'Restore matching package metadata and recheck', 'runtime')


def _tool_checks(deadline: float, add) -> None:
    """Observe local tool availability without executing tools."""
    for command, package, scope in (
        ('pvesh', 'pve-manager', 'runtime'), ('qm', 'qemu-server', 'stage'),
        ('ssh', 'openssh-client', 'runtime'), ('tar', 'tar', 'runtime'),
        ('nvme', 'nvme-cli', 'stage'), ('multipath', 'multipath-tools', 'stage'),
        ('ip', 'iproute2', 'stage'), ('iperf3', 'iperf3', 'performance'),
        ('ib_write_bw', 'perftest', 'performance'), ('ib_send_lat', 'perftest', 'performance'),
        ('chronyc', 'chrony', 'stage'), ('pve-toolkit-sriovctl', 'pve-toolkit-sriov', 'stage')):
        _remaining(deadline)
        present = bool(shutil.which(command))
        add('Tools', command, 'Ready' if present else 'Action required',
            'Command available' if present else 'Command missing', f'Install/check {package}, then recheck', scope)
    for module,package in (("loguru","python3-loguru"),("cryptography","python3-cryptography")):
        _remaining(deadline)
        try:
            present = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            present = False
        add('Tools',package,'Ready' if present else 'Action required',
            'Python module available' if present else 'Python module missing','Install '+package,'runtime')


def _observe_vm(node: str, deadline: float, observed: dict, add) -> None:
    """Count visible non-template VM claims without admitting any VM."""
    try:
        vms = probe(['pvesh', 'get', f'/nodes/{node}/qemu', '--output-format', 'json'], deadline)
        count = non_template_count(vms)
        observed['non_template_vms'] = count
        observed['vm_candidates'] = None
        observed['disposable_vms_verified'] = False
        add('VM', 'Disposable test VM candidates',
            'Unknown' if count else 'Action required',
            f'{count} non-template VM(s) observed; disposable ownership unverified',
            'Verify isolated lab ownership and guest-agent access before selection')
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        observed['vm_candidates'] = None
        observed['disposable_vms_verified'] = False
        add('VM', 'Disposable test VM candidates', 'Unknown',
            'VM inventory unavailable or invalid',
            'Restore node VM inventory API and recheck')


def _observe_stages(node: str, deadline: float, add) -> tuple[dict, dict]:
    """Observe lab claims around a repeated visible cluster census."""
    observed = {}
    try:
        initial_cluster = observe_cluster(deadline)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        initial_cluster = None
    sriov = observe_sriov(deadline, add)
    _observe_vm(node, deadline, observed, add)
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
    report_cluster(initial_cluster, deadline, observed, add)
    return observed, sriov


def inspect_local(meta: dict, manifest: dict, *,
                  deadline: float | None = None, installed: dict | None = None) -> dict:
    """Return runtime blockers and lab requirements, never a live PASS."""
    if deadline is None:
        deadline = time.monotonic() + 45
    _remaining(deadline)
    checks = []
    node = socket.gethostname().split('.')[0]
    meta = compatibility_preview(meta)

    def add(category, requirement, state, reason, action, scope='stage'):
        checks.append(dict(category=category, requirement=requirement, state=state,
                           reason=str(reason)[:1600], action=action, scope=scope))

    add('Runtime', 'Matching Suite / Core / QA payload',
        'Action required', '; '.join(meta['errors']),
        'Recheck matching Suite and optional QA on every node', 'runtime')
    _package_checks(manifest, installed, deadline, add)
    _tool_checks(deadline, add)
    observed, sriov = _observe_stages(node, deadline, add)
    _remaining(deadline)
    unknown = any(c['state'] == 'Unknown' for c in checks)
    blocked = any(c['state'] == 'Action required' for c in checks)
    runtime_ready = not any(c['scope'] == 'runtime' and c['state'] != 'Ready' for c in checks)
    return dict(ok=True, read_only=True, node=node,
                checked_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                state='Action required' if blocked else ('Partial' if unknown else 'Ready'),
                runtime_ready=runtime_ready, qualification_pass=False, checks=checks,
                compatibility=meta, sriov=sriov, observed=observed)
