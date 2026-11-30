"""Verify offline lab evidence bytes without granting qualification authority."""
from __future__ import annotations

import hashlib
import re
from typing import Any

SCHEMA = 'pve-toolkit/vnvme-lab-evidence/1'
DIGEST = re.compile(r'[0-9a-f]{64}\Z')
MAX_ARTIFACT = 1024 * 1024
# Evidence roles are fixed, not paths supplied by a report.
CASES = {
    'competing-writers': ('node-a', 'node-b', 'retained-record'),
    'expired-lock': ('original-worker', 'competing-worker', 'retained-record'),
    'quorum-loss': ('before', 'during', 'after'),
    'worker-crash': ('before', 'restart', 'readback'),
    'authority-drift': ('before', 'after', 'refusal'),
    'corrupt-record': ('before', 'after', 'refusal'),
    'descendant-containment': ('process-start', 'cancel', 'empty-scope'),
}


def is_digest(value: Any) -> bool:
    """Accept only canonical lowercase SHA-256 strings."""
    return isinstance(value, str) and DIGEST.fullmatch(value) is not None


def expected_roles() -> set[str]:
    """Return fixed logical evidence identifiers, not filesystem paths."""
    return {f'{case}:{role}' for case, roles in CASES.items() for role in roles}


def validate_manifest(manifest: Any, candidate: str) -> dict[str, str]:
    """Reject foreign candidates, incomplete matrices and unknown roles."""
    if not is_digest(candidate):
        raise ValueError('Invalid expected candidate digest')
    if (not isinstance(manifest, dict)
            or manifest.keys() != {'schema', 'candidate_sha256', 'artifacts'}
            or manifest['schema'] != SCHEMA
            or manifest['candidate_sha256'] != candidate):
        raise ValueError('Invalid or foreign evidence manifest')
    artifacts = manifest['artifacts']
    if not isinstance(artifacts, dict) or artifacts.keys() != expected_roles():
        raise ValueError('Incomplete or unknown evidence roles')
    if not all(is_digest(value) for value in artifacts.values()):
        raise ValueError('Invalid evidence digest')
    return dict(artifacts)


def verify(manifest: Any, candidate: str, artifacts: dict[str, bytes]) -> dict:
    """Verify completeness and exact bytes, not authenticity or case outcomes."""
    expected = validate_manifest(manifest, candidate)
    if not isinstance(artifacts, dict) or artifacts.keys() != expected.keys():
        raise ValueError('Incomplete or unknown evidence bytes')
    issues = []
    seen = set()
    for role, digest in sorted(expected.items()):
        raw = artifacts[role]
        if type(raw) is not bytes or not 0 < len(raw) <= MAX_ARTIFACT:
            issues.append(role + ':invalid-size-or-type')
            continue
        actual = hashlib.sha256(raw).hexdigest()
        if actual != digest:
            issues.append(role + ':digest-mismatch')
        # Identical bytes cannot be substituted for independent observations.
        if actual in seen:
            issues.append(role + ':duplicate-bytes')
        seen.add(actual)
    return {'schema': SCHEMA, 'candidate_sha256': candidate, 'issues': issues,
            'evidence_bytes_match': not issues, 'case_count': len(CASES),
            'artifact_count': len(expected), 'authenticity_verified': False,
            'independence_verified': False, 'live_qualification_verified': False,
            'mutation_allowed': False, 'publication_allowed': False,
            'release_allowed': False}
