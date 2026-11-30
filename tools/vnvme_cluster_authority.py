"""Offline comparison of cluster observations; never grants write authority."""
from __future__ import annotations

import re
from typing import Any

from tools import vnvme_recovery_contract as recovery

SCHEMA = 'pve-toolkit/vnvme-cluster-observation/1'
FIELDS = frozenset(('schema', 'intent_sha256', 'sequence', 'mounted',
                    'quorate', 'local_node', 'vm_node', 'vm_type', 'vmid',
                    'upid', 'owner', 'worker_current', 'acl_current',
                    'cluster_epoch', 'config_sha256', 'backing_sha256',
                    'request_sha256', 'journal_state'))
FLAGS = ('mounted', 'quorate', 'worker_current', 'acl_current')
DIGESTS = ('intent_sha256', 'cluster_epoch', 'config_sha256',
           'backing_sha256', 'request_sha256')
JOURNAL_STATES = ('absent-observed', 'present', 'unknown')


def validate_snapshot(snapshot: dict[str, Any]) -> None:
    """Reject incomplete, ambiguous or improperly typed observations."""
    if not isinstance(snapshot, dict) or snapshot.keys() != FIELDS:
        raise ValueError('Invalid cluster observation fields')
    if snapshot['schema'] != SCHEMA:
        raise ValueError('Invalid cluster observation schema')
    for key in FLAGS:
        if type(snapshot[key]) is not bool:
            raise ValueError(f'Invalid boolean: {key}')
    for key in DIGESTS:
        value = snapshot[key]
        if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
            raise ValueError(f'Invalid digest: {key}')
    for key in ('local_node', 'vm_node', 'vm_type', 'upid', 'owner'):
        value = snapshot[key]
        if not isinstance(value, str) or not 0 < len(value) <= 512:
            raise ValueError(f'Invalid text: {key}')
    for key, minimum, maximum in (('sequence', 1, 2**63 - 1),
                                  ('vmid', 100, 999999999)):
        value = snapshot[key]
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f'Invalid integer: {key}')
    if snapshot['journal_state'] not in JOURNAL_STATES:
        raise ValueError('Invalid journal observation')
    recovery.canonical(snapshot)


def snapshot_issues(intent: dict[str, Any], snapshot: dict[str, Any]) -> list[str]:
    """Compare claimed native facts to the exact proposed intent."""
    recovery.validate_intent(intent)
    validate_snapshot(snapshot)
    expected = {key: intent[key] for key in
                ('vmid', 'upid', 'owner', 'config_sha256',
                 'backing_sha256', 'request_sha256')}
    expected.update(intent_sha256=recovery.digest(intent),
                    local_node=intent['node'], vm_node=intent['node'],
                    vm_type='qemu', journal_state='absent-observed')
    issues = [key + ':mismatch' for key, value in expected.items()
              if snapshot[key] != value]
    issues.extend(key + ':not-confirmed' for key in FLAGS if not snapshot[key])
    return issues


def compare(intent: dict[str, Any], before: dict[str, Any],
            after: dict[str, Any]) -> dict[str, Any]:
    """Check consistency of ordered claims, not their authenticity or freshness."""
    issues = ['before:' + issue for issue in snapshot_issues(intent, before)]
    issues += ['after:' + issue for issue in snapshot_issues(intent, after)]
    if after['sequence'] != before['sequence'] + 1:
        issues.append('sequence:nonconsecutive')
    if before['cluster_epoch'] != after['cluster_epoch']:
        issues.append('cluster_epoch:changed')
    return {'schema': SCHEMA, 'intent_sha256': recovery.digest(intent),
            'before_sha256': recovery.digest(before),
            'after_sha256': recovery.digest(after), 'issues': issues,
            'claims_consistent': not issues, 'authority_verified': False,
            'freshness_verified': False, 'exclusion_verified': False,
            'publication_allowed': False, 'mutation_allowed': False,
            'release_allowed': False}
