"""Shared, fail-closed QA launch receipts; callers serialize via native cfs domain."""
from __future__ import annotations
from pathlib import Path
import re
import socket
import sys
import time

sys.path.insert(0, '/usr/share/pve-toolkit')
from maintenance_state import read

RECORD = Path('/etc/pve/priv/pve-toolkit/qa-admission/current.json')
TOKEN = re.compile(r'[a-f0-9]{32}\Z')


def retained():
    """Passive shared state, never infer completion from elapsed time."""
    if not RECORD.exists() and not RECORD.is_symlink():
        return {}
    data = read(RECORD)
    if not isinstance(data, dict) or data.get('format') != 1 or not TOKEN.fullmatch(str(data.get('campaign', ''))):
        raise ValueError('Invalid shared QA admission receipt; inspect it before starting')
    return data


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
