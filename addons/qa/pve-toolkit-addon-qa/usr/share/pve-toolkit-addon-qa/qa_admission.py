"""Shared, fail-closed QA launch receipts; callers serialize via native cfs domain."""
from __future__ import annotations
from pathlib import Path
import re
import socket
import sys
import time
import uuid

sys.path.insert(0, '/usr/share/pve-toolkit')
from maintenance_state import read, write

RECORD = Path('/etc/pve/priv/pve-toolkit/qa-admission/current.json')
BRIDGE = '/usr/share/pve-toolkit/cluster_bridge.pl'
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
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RuntimeError('Cluster admission probe budget exhausted; refresh without retrying launch')
    rc, data, error = q.run_json(['/usr/bin/pvesh', 'get', f'/nodes/{node}/scan/{endpoint}',
                                '--output-format', 'json', *(params or [])], timeout=min(8, remaining))
    if rc or not isinstance(data, dict) or (endpoint == 'pve-toolkit-qa-status' and data.get('ok') is False):
        raise RuntimeError(f'{node}: admission query failed: {error or data.get("error", "invalid response")}')
    return data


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
    """Called only under native cfs lock; record before launching, never retry unknown."""
    if not TOKEN.fullmatch(campaign) or not TOKEN.fullmatch(attempt):
        raise ValueError('Campaign and admission round IDs are required; reload the current UI')
    context=q.automation_authorize(lab_policy,actor) if lab_policy else None
    if browser_evidence and not context:raise ValueError("Browser evidence requires an approved policy")
    if browser_evidence:
        from qa_browser_evidence import verify_signed
        verify_signed(browser_evidence,context["policy"],kind="browser",campaign=campaign,round_id=attempt)
    options={"policy_id":lab_policy,"policy_sha256":context["policy_sha256"],"actor":actor,"browser_evidence":browser_evidence,"prepared_evidence":prepared_evidence} if context else None
    old = retained()
    if old and not old.get("retired") and old.get("campaign")==campaign:
        retained_options=old.get("automation")
        if bool(retained_options)!=bool(options) or options and any(retained_options.get(k)!=options[k] for k in ("policy_id","policy_sha256","actor")):
            raise ValueError("Retained campaign lab policy/service identity changed")
        if old.get("round")==attempt and retained_options!=options:raise ValueError("Exact round automation options changed; never replay")
    tombstone = RECORD.with_name('campaign-' + campaign + '.json')
    if tombstone.exists() or tombstone.is_symlink() or (old.get('retired') and old.get('campaign') == campaign):
        raise RuntimeError('Retired campaign ID cannot be reused; create a fresh campaign')
    prior_round = RECORD.with_name(attempt + '.json')
    if (prior_round.exists() or prior_round.is_symlink()) and (old.get('round') != attempt or old.get('retired')):
        raise RuntimeError('Retained round ID cannot be reused; do not replay an old launch request')
    nodes, meta, states, deadline = inspect(q)
    local = socket.gethostname().split('.')[0]
    if old and not old.get('retired'):
        if old['nodes'] != nodes or old['compatibility'] != {k: meta[k] for k in q.PROVENANCE_FIELDS}:
            raise RuntimeError('Cluster membership or payload changed; retained admission requires explicit cleanup')
        if old['campaign'] != campaign:
            raise RuntimeError('Another campaign owns cluster admission; reset all nodes first')
        if old.get('reset_started'):
            raise RuntimeError('Campaign reset is partial; complete cleanup before launching')
        if old['round'] == attempt:
            if bool(old['advance']) != bool(advance if local == nodes[0] else old['advance']):
                raise RuntimeError('Admission round options changed; refresh state')
            entry = old.get('jobs', {}).get(local)
            if entry:
                # Local record was persisted before launching a process. A missing or foreign
                # record is ambiguous, including a crash between reservation and local persist.
                state = q.read_job(entry['job'])
                if state.get('campaign_id') != campaign or state.get('admission_round') != attempt:
                    raise RuntimeError('Unknown reserved launch outcome; inspect retained evidence, do not replay')
                q.validate_provenance(old['compatibility'], state.get('compatibility', {}), local)
                return state
            record = old
        else:
            if local != nodes[0] or not advance:
                raise RuntimeError('Only the deterministic coordinator can open the next round')
            terminal(q, old, states, deadline)
            record = None
    else:
        if local != nodes[0] or advance:
            raise RuntimeError('The coordinator must admit a new campaign before observers start')
        record = None
    if record is None:
        if old:
            write(RECORD.with_name(old['round'] + '.json'), old)
        for node, state in states.items():
            previous = state.get('latest') or {}
            if state.get('active') or state.get('archive_active'):
                raise RuntimeError(f'{node}: active QA worker prevents admission')
            if previous.get('campaign_id') and not previous.get('campaign_reset'):
                if previous['campaign_id'] != campaign or not advance:
                    raise RuntimeError(f'{node}: retained local campaign requires explicit reset')
        record = {'format': 1, 'campaign': campaign, 'round': attempt,
                  'advance': bool(advance), 'nodes': nodes, 'coordinator': nodes[0],
                  'compatibility': {k: meta[k] for k in q.PROVENANCE_FIELDS},
                  'jobs': {}, 'reset_nodes': [], 'created_at': q.now()}
    if context:
        if record.get('round')==attempt and record.get('control'):
            if time.time()>=record['control']['deadline']:raise ValueError("Node-side automation deadline reached")
        else:
            record['control']=policy_control(q,context['policy'],old,campaign,attempt,advance,states,nodes,deadline,prepared_evidence)
    if options:record["automation"]=options
    # Deterministic local reservation is durable before *any* worker side effect.
    if q.cluster_node_state() != {'configured': nodes, 'online': nodes}:
        raise RuntimeError('Cluster membership changed during admission')
    q.require_quorum(nodes)
    job_id = uuid.uuid4().hex
    record['jobs'][local] = {'job': job_id, 'phase': 'RESERVED', 'updated_at': q.now()}
    if hasattr(q,"reserve_start"):
        q.reserve_start(job_id,campaign,attempt,meta,nodes[0],options)
    write(RECORD, record)
    try:
        extra={"lab_policy":lab_policy,"browser_evidence":browser_evidence,"actor":actor,"prepared_evidence":prepared_evidence} if context else {}
        state = q.start(campaign, bool(record['advance']) if local == nodes[0] else False,
                        browser_confirmed, browser_note, job_id=job_id, admission_round=attempt, **extra)
    except Exception:
        record['jobs'][local]['phase'] = 'PARTIAL_OR_UNKNOWN'
        write(RECORD, record)
        raise
    record['jobs'][local].update(phase='ACCEPTED', updated_at=q.now())
    write(RECORD, record)
    return state


def reset(q, confirmation):
    """Serialize reset with launch, retaining all evidence and partial-reset ownership."""
    nodes, _meta, states, deadline = inspect(q)
    local = socket.gethostname().split('.')[0]
    record = retained()
    if not record or record.get('retired'):
        return q.reset_campaign(confirmation)
    if confirmation != 'RESET ' + record['campaign'] or nodes != record['nodes']:
        raise RuntimeError('Campaign or membership changed; inspect shared admission before cleanup')
    if any(state.get('active') or state.get('archive_active') for state in states.values()):
        raise RuntimeError('Active QA worker prevents cluster campaign reset')
    terminal(q, record, states, deadline, allow_missing=True)
    record['reset_started'] = True
    write(RECORD, record)
    if local in record['reset_nodes']:
        return {'ok': True, 'campaign_id': record['campaign'], 'evidence_retained': True}
    previous = states[local].get('latest') or {}
    if previous.get('campaign_id') == record['campaign'] and not previous.get('campaign_reset'):
        result = q.reset_campaign(confirmation)
    else:
        if local in record['jobs'] and not previous.get('campaign_reset'):
            raise RuntimeError('Reserved local campaign is missing; cleanup outcome is unknown')
        result = {'ok': True, 'campaign_id': record['campaign'], 'evidence_retained': True}
    record['reset_nodes'].append(local)
    record['retired'] = set(record['reset_nodes']) == set(nodes)
    if record['retired']:
        write(RECORD.with_name('campaign-' + record['campaign'] + '.json'), record)
    write(RECORD, record)
    return result


def bridge(q, action, *args):
    """Fixed native lock helper. Timeout is unknown, never an automatic retry."""
    rc, data, error = q.run_json(['/usr/bin/perl', BRIDGE, action, *args], timeout=55)
    if rc or not isinstance(data, dict) or data.get('ok') is False:
        raise RuntimeError(error or data.get('error') or 'Admission outcome unknown; refresh retained cluster state')
    return data


def removal_guard(q):
    """A payload must remain available while a reserved launch is active/unknown."""
    record = retained()
    if not record or record.get('retired'):
        return
    if any(node not in record.get('jobs', {}) for node in record['nodes']) and not record.get('reset_started'):
        raise RuntimeError('Partial QA admission prevents upgrade/removal; complete or reset the campaign first')
    deadline = time.monotonic() + 25
    for node, entry in record.get('jobs', {}).items():
        if node in record.get('reset_nodes', []):
            continue
        state = api(q, node, 'pve-toolkit-qa-run-status', deadline, ['--job', entry['job']])
        if state.get('job') != entry['job'] or state.get('campaign_id') != record['campaign'] or state.get('admission_round') != record['round'] or state.get('status') not in q.TERMINAL_STATES:
            raise RuntimeError(f'{node}: reserved QA job is active or unknown; keep the payload for recovery')
