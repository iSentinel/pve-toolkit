"""Shared, fail-closed QA launch receipts; callers serialize via native cfs domain."""
from __future__ import annotations
from pathlib import Path
import re
import socket
import time

from qa_observation import stable_read
from qa_readiness import decode_observation

RECORD = Path('/etc/pve/priv/pve-toolkit/qa-admission/current.json')
TOKEN = re.compile(r'[a-f0-9]{32}\Z')
NODE = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,62}\Z')
PROVENANCE = ('suite_version', 'flavor', 'package_version', 'core_version',
              'manifest_sha256', 'runner_sha256', 'qualification_payload_sha256')


def _token(value: object) -> bool:
    """Require an exact string ID, without coercion."""
    return type(value) is str and bool(TOKEN.fullmatch(value))


def _receipt_scope(data: dict) -> list:
    """Validate legacy membership and reset claims without trusting them."""
    nodes = data.get('nodes')
    if (type(data.get('format')) is not int or data['format'] != 1
            or not _token(data.get('campaign')) or not _token(data.get('round'))
            or type(nodes) is not list or not 1 <= len(nodes) <= 32
            or any(type(n) is not str or not NODE.fullmatch(n) for n in nodes)
            or nodes != sorted(set(nodes)) or data.get('coordinator') != nodes[0]):
        raise ValueError('Invalid shared QA receipt scope')
    reset = data.get('reset_nodes')
    if (type(reset) is not list or any(type(n) is not str or n not in nodes for n in reset)
            or len(reset) != len(set(reset))
            or any(type(data.get(key, False)) is not bool
                   for key in ('advance', 'retired', 'reset_started'))
            or (reset and not data.get('reset_started'))
            or (data.get('retired') and set(reset) != set(nodes))):
        raise ValueError('Invalid shared QA reset claims')
    return nodes


def _receipt_jobs(data: dict, nodes: list) -> dict:
    """Project only exact job IDs and known reservation phases."""
    jobs = data.get('jobs')
    if type(jobs) is not dict or not set(jobs) <= set(nodes):
        raise ValueError('Invalid shared QA job claims')
    result = {}
    for node, row in jobs.items():
        if (type(row) is not dict or not _token(row.get('job'))
                or row.get('phase') not in ('RESERVED', 'PARTIAL_OR_UNKNOWN', 'ACCEPTED')):
            raise ValueError('Invalid shared QA job claim')
        result[node] = {'job': row['job'], 'phase': row['phase']}
    if len({row['job'] for row in result.values()}) != len(result):
        raise ValueError('Duplicate shared QA job claim')
    return result


def _receipt_projection(data: dict) -> dict:
    """Return only validated legacy fields needed for passive status."""
    if type(data) is not dict:
        raise ValueError('Invalid shared QA receipt')
    nodes = _receipt_scope(data)
    jobs = _receipt_jobs(data, nodes)
    meta = data.get('compatibility')
    if (type(meta) is not dict or set(meta) != set(PROVENANCE)
            or any(type(v) is not str or not re.fullmatch(
                r'[A-Za-z0-9.+:~_-]{1,128}', v) for v in meta.values())
            or any(not re.fullmatch(r'[a-f0-9]{64}', meta[key])
                   for key in PROVENANCE if key.endswith('sha256'))):
        raise ValueError('Invalid shared QA provenance claims')
    result = {key: data[key] for key in ('format', 'campaign', 'round',
              'nodes', 'coordinator', 'reset_nodes')}
    result.update({key: data.get(key, False) for key in
                   ('advance', 'retired', 'reset_started')})
    result.update(jobs=jobs, compatibility=meta, lifecycle_verified=False)
    if data.get('automation') is not None:
        options = data['automation']
        if type(options) is not dict or not _token(options.get('policy_id')):
            raise ValueError('Invalid shared QA policy claim')
        result['automation'] = {'policy_id': options['policy_id']}
    return result


def retained() -> dict:
    """Observe bounded legacy shared metadata, never establish authority."""
    try:
        # Fresh installations may have no admission directory yet.
        try:
            first = stable_read(RECORD, 1024 * 1024)
        except FileNotFoundError:
            try:
                RECORD.parent.lstat()
            except FileNotFoundError:
                return {}
            raise ValueError('Shared QA receipt namespace changed') from None
        if first[0] is None:
            return {}
        result = _receipt_projection(decode_observation(first[0]))
        if stable_read(RECORD, 1024 * 1024) != first:
            raise ValueError('Shared QA receipt changed')
        return result
    except (OSError, ValueError, TypeError, RecursionError):
        raise RuntimeError('Shared QA receipt unavailable or invalid') from None


def api(q, node, endpoint, deadline, params=None):
    """Acquire one exact read-only QA observation within the shared budget."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RuntimeError('Cluster admission probe budget exhausted')
    return q.node_api(node, endpoint, params, timeout=min(8, remaining))


def inspect(q):
    """Require all current nodes and exact runtime provenance before any reservation."""
    topology = q.cluster_node_state()
    nodes = topology['configured']
    if not nodes or nodes != topology['online']:
        raise RuntimeError('All configured QA nodes must be online; no partial membership admission')
    q.require_quorum(nodes)
    local = socket.gethostname().split('.')[0]
    if local not in nodes:
        raise RuntimeError('Launch node is not a current cluster member')
    reference = q.require_compatible()
    deadline = time.monotonic() + 35
    states = {}
    for node in nodes:
        state = api(q, node, 'pve-toolkit-qa-status', deadline)
        meta = state.get('compatibility', {})
        if not meta.get('ok'):
            raise RuntimeError(f'{node}: matching QA runtime is not ready')
        q.validate_provenance(reference, meta, node)
        states[node] = state
    return nodes, reference, states, deadline


def terminal(q, record, states, deadline, allow_missing=False):
    """Resolve exact retained jobs; absent replies/jobs never authorize a new round."""
    for node in record['nodes']:
        entry = record.get('jobs', {}).get(node)
        if not entry:
            if allow_missing:
                continue
            raise RuntimeError(f'{node}: previous round was not started; finish or reset it first')
        job = api(q, node, 'pve-toolkit-qa-run-status', deadline, ['--job', entry['job']])
        if job.get('job') != entry['job'] or job.get('campaign_id') != record['campaign'] or job.get('admission_round') != record['round']:
            raise RuntimeError(f'{node}: unknown launch outcome or mismatched retained job; never replay')
        q.validate_provenance(record['compatibility'], job.get('compatibility', {}), node)
        if job.get('status') not in q.TERMINAL_STATES:
            raise RuntimeError(f'{node}: qualification is active or unknown')
        if states[node].get('active') or states[node].get('archive_active'):
            raise RuntimeError(f'{node}: another QA worker still owns the workspace')


def policy_control(q,policy,old,campaign,attempt,advance,states,nodes,deadline,prepared):
    """Node-side limits/actions, independent of the external controller."""
    import hashlib,json
    from qa_browser_evidence import verify_signed
    now=time.time();limits=policy["limits"]
    prior=old.get("control",{}) if old.get("campaign")==campaign else {}
    expiry=prior.get("deadline",min(now+limits["timeout_seconds"],policy["expires_at"]))
    if now>=expiry:raise ValueError("Node-side automation deadline reached")
    if old.get("campaign")==campaign and old.get("round")==attempt:
        return prior
    rounds=prior.get("round_count",0)+1
    if rounds>limits["max_rounds"]:raise ValueError("Node-side round budget reached")
    control={"deadline":expiry,"round_count":rounds,"unchanged":prior.get("unchanged",0)}
    operation="capture-evidence"
    if advance:
        entry=old.get("jobs",{}).get(nodes[0],{})
        report=api(q,nodes[0],'pve-toolkit-qa-run-status',deadline,['--job',entry.get('job','')]).get('qualification',{})
        action=report.get('automation_next') or {}
        if action.get('schema')!='pve-toolkit/qa-automation/2' or action.get('resource_scope')!=policy['resources']:
            raise ValueError("Current node-side typed preparation action is unknown")
        operation=action.get('operation')
        value={'progress':report.get('progress'),'target':action.get('target'),'class':action.get('action_class')}
        fingerprint=hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        control['fingerprint']=fingerprint
        control['unchanged']=prior.get('unchanged',0)+1 if prior.get('fingerprint')==fingerprint else 0
        if control['unchanged']>=limits['max_unchanged']:raise ValueError("Node-side semantic progress budget exhausted")
        if operation=='capture-prepared':
            if not prepared:raise ValueError("Exact signed preparation receipt is required on the node")
            control['prepared_verification']=verify_signed(prepared,policy,kind='prepared',campaign=campaign,round_id=old['round'],action_id=action.get('action_id'))
        control['action']=action;control['prior_round']=old['round']
    if operation not in policy['allowed_operations'] or operation not in {'capture-evidence','capture-prepared'}:
        raise ValueError("Typed capture operation is not authorized by node policy")
    control['operation']=operation
    return control


def start(q, campaign, attempt, advance, browser_confirmed, browser_note, lab_policy="", browser_evidence="", actor="root@pam", prepared_evidence=""):
    """Refuse unqualified cluster launch before I/O."""
    raise RuntimeError("QA cluster launch is held")


def reset(q, confirmation):
    """Refuse unqualified cluster reset before I/O."""
    raise RuntimeError("QA cluster reset is held")


def bridge(q, action, *args):
    """Keep the unqualified native mutation bridge held before any I/O."""
    raise RuntimeError('QA native mutation bridge is held')


def removal_guard(q):
    """Refuse unqualified package removal and upgrade before I/O."""
    raise RuntimeError("QA package removal and upgrade are held")
