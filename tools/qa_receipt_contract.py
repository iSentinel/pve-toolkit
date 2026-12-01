"""Review pinned QA receipt and topology claims without launching QA."""
from __future__ import annotations

from typing import Any

from qa_disposable_contract import (SHA, TOKEN, decode, digest, pattern,
                                    read_scope, report, uint, valid_nodes)

SCHEMA = 'pve-toolkit/qa-retained/1'
FIELDS = {'schema', 'scope_sha256', 'generation', 'revision', 'nodes',
          'coordinator', 'jobs', 'reset_started', 'reset_nodes', 'retired'}
JOB_FIELDS = {'node', 'job', 'phase'}
PHASES = ('reserved', 'accepted', 'partial-or-unknown', 'terminal')
TOPOLOGY = {'scope_sha256', 'configured', 'online', 'quorate', 'mounted'}


def _jobs(rows: Any, nodes: list[str]) -> bool:
    """Validate unique per-node and per-job identities, not actual jobs."""
    if type(rows) is not list or len(rows) > len(nodes):
        return False
    for row in rows:
        if (type(row) is not dict or set(row) != JOB_FIELDS
                or type(row['node']) is not str or row['node'] not in nodes
                or not pattern(row['job'], TOKEN)
                or type(row['phase']) is not str
                or row['phase'] not in PHASES):
            return False
    names = [row['node'] for row in rows]
    jobs = [row['job'] for row in rows]
    return names == sorted(set(names)) and len(jobs) == len(set(jobs))


def _reset(row: dict) -> bool:
    """Reject inconsistent retirement and partially unknown reset claims."""
    nodes, reset = row['nodes'], row['reset_nodes']
    if (type(row['reset_started']) is not bool
            or type(row['retired']) is not bool or type(reset) is not list
            or len(reset) > len(nodes)
            or not all(type(n) is str and n in nodes for n in reset)
            or reset != sorted(set(reset))):
        return False
    if not row['reset_started']:
        return not reset and not row['retired']
    if (len(row['jobs']) != len(nodes)
            or any(j['phase'] != 'terminal' for j in row['jobs'])):
        return False
    return row['retired'] == (reset == nodes)


def _receipt(raw: bytes, scope: str, generation: str, nodes: list) -> dict:
    """Require an exact bounded receipt tied to the external scope."""
    row = decode(raw)
    if (set(row) != FIELDS or row['schema'] != SCHEMA
            or row['scope_sha256'] != scope or row['generation'] != generation
            or not uint(row['revision']) or row['nodes'] != nodes
            or row['coordinator'] != nodes[0]
            or not _jobs(row['jobs'], nodes) or not _reset(row)):
        raise ValueError('invalid receipt')
    return row


def _topology(raw: bytes, scope: str) -> dict:
    """Validate supplied native membership and quorum observations."""
    row = decode(raw)
    if (set(row) != TOPOLOGY or row['scope_sha256'] != scope
            or not valid_nodes(row['configured'])
            or type(row['online']) is not list
            or len(row['online']) > len(row['configured'])
            or not all(type(n) is str and n in row['configured']
                       for n in row['online'])
            or row['online'] != sorted(set(row['online']))
            or type(row['quorate']) is not bool
            or type(row['mounted']) is not bool):
        raise ValueError('invalid topology')
    return row


def _state(row: dict) -> str:
    """Classify retained history conservatively; never permit replay."""
    if row['retired']:
        return 'retired-held'
    if row['reset_started']:
        return 'reset-incomplete-held'
    if len(row['jobs']) != len(row['nodes']):
        return 'partial-held'
    if any(job['phase'] != 'terminal' for job in row['jobs']):
        return 'active-or-unknown-held'
    return 'terminal-claims-held'


def _report(state: str) -> dict:
    """Project no raw receipt identities or authority."""
    result = report(state)
    result['schema'] = SCHEMA
    result['topology_authenticated'] = False
    result['receipt_authenticated'] = False
    result['durability_verified'] = False
    return result


def review(pins: dict, scope_raw: bytes, scope_sha256: str, generation: str,
           receipt_sha256: str, retained: bytes, final: bytes,
           topology_initial: bytes, topology_final: bytes) -> dict:
    """Compare explicit receipt and topology claims; do not read live state."""
    try:
        read_scope(scope_raw, scope_sha256, pins)
        if not pattern(generation, TOKEN) or not pattern(receipt_sha256, SHA):
            raise ValueError('invalid receipt pins')
        row = _receipt(retained, scope_sha256, generation, pins['nodes'])
        after = _receipt(final, scope_sha256, generation, pins['nodes'])
        if digest(retained) != receipt_sha256:
            raise ValueError('foreign receipt')
    except ValueError:
        return _report('receipt-invalid-held')
    if row != after:
        return _report('receipt-changed-held')
    try:
        before = _topology(topology_initial, scope_sha256)
        last = _topology(topology_final, scope_sha256)
    except ValueError:
        return _report('topology-invalid-held')
    if before != last:
        return _report('topology-changed-held')
    if (before['configured'] != pins['nodes']
            or before['online'] != pins['nodes']
            or not before['quorate'] or not before['mounted']):
        return _report('topology-incomplete-held')
    return _report(_state(row))
