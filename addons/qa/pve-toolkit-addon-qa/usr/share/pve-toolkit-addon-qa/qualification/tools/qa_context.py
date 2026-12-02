"""Bounded diagnostic policy and signature claims, never QA authority."""
from contextlib import contextmanager
import os
from pathlib import Path
import time

from cryptography.exceptions import InvalidSignature

import qa_automation_contract as contract
import qa_browser_evidence as evidence

LIMIT = 64
CATALOG_SECONDS = 5


def _entries(fd: int, deadline: float) -> tuple[str, ...]:
    """Read a bounded directory census without following entries."""
    names = []
    with os.scandir(fd) as entries:
        for entry in entries:
            if len(names) >= LIMIT or time.monotonic() >= deadline:
                raise ValueError('QA catalog limit exceeded')
            names.append(entry.name)
    return tuple(sorted(names))


@contextmanager
def _catalog(path: Path):
    """Corroborate the visible local directory, not native completeness."""
    deadline = time.monotonic() + CATALOG_SECONDS
    with contract._directory_chain(path) as fd:
        initial = contract._identity(os.fstat(fd))
        if initial[3] != os.geteuid() or initial[2] & 0o022:
            raise ValueError('Untrusted QA catalog directory')
        names = _entries(fd, deadline)
        yield names, deadline
        if (time.monotonic() >= deadline or _entries(fd, deadline) != names or
                contract._identity(os.fstat(fd)) != initial):
            raise ValueError('QA catalog changed')


def _pin(value: str, pattern) -> bool:
    """Check an exact bounded identifier without implicit coercion."""
    return type(value) is str and pattern.fullmatch(value) is not None


def policies(actor: str, meta: dict) -> list[dict]:
    """List structurally valid matching policy claims, never permissions."""
    rows = []
    with _catalog(contract.POLICY_DIR) as (names, deadline):
        for name in names:
            if time.monotonic() >= deadline:
                raise ValueError('QA catalog deadline exceeded')
            if not name.endswith('.json') or not _pin(name[:-5], contract.HEX32):
                continue
            try:
                policy = contract.read_policy(name[:-5], actor=actor, meta=meta)
            except (ValueError, OSError, TypeError, KeyError, RecursionError):
                continue
            rows.append({'id': policy['policy_id'], 'nodes': policy['nodes'],
                         'expires_at': policy['expires_at'],
                         'authority_verified': False})
    return rows


def references(policy: dict, campaign: str, round_id: str) -> list[dict]:
    """Return matching report references as unverified claims only."""
    if not _pin(campaign, contract.HEX32) or not _pin(round_id, contract.HEX32):
        return []
    rows = []
    policy_hash = contract.digest(policy)
    with _catalog(evidence.STORE) as (names, deadline):
        for name in names:
            if time.monotonic() >= deadline:
                raise ValueError('QA catalog deadline exceeded')
            if not _pin(name, contract.HEX64):
                continue
            try:
                data = contract.secure_json(evidence.STORE / name / 'report.json')
            except (ValueError, OSError, TypeError, KeyError, RecursionError):
                continue
            if (data.get('campaign') == campaign and data.get('round') == round_id
                    and data.get('policy_sha256') == policy_hash
                    and data.get('kind') == 'browser'):
                rows.append({'reference': name, 'verified': False})
    return rows


def selected_evidence(reference: str, policy: dict, campaign: str,
                      round_id: str) -> dict:
    """Distinguish signature/byte agreement from native evidence authority."""
    try:
        proof = evidence.verify_signed(reference, policy, kind='browser',
                                       campaign=campaign, round_id=round_id)
        matched = proof.get('verified') is True
    except (ValueError, OSError, InvalidSignature, TypeError, KeyError):
        return {'signature_bytes_match': False, 'evidence_verified': False,
                'evidence_error': 'Selected evidence unavailable or invalid'}
    return {'signature_bytes_match': matched, 'evidence_verified': False}


def _initial(actor: str) -> dict:
    """Build a held diagnostic projection with no authority claims."""
    return {'ok': True, 'read_only': True, 'actor': actor, 'policies': [],
            'references': [], 'authority_verified': False,
            'evidence_verified': False, 'signature_bytes_match': False,
            'bounded_catalog': LIMIT, 'catalog_complete_verified': False,
            'catalog_state': 'unavailable', 'launch_authorized': False,
            'publication_allowed': False}


def inspect(actor: str, meta: dict, policy_id: str = '', reference: str = '',
            campaign: str = '', round_id: str = '') -> dict:
    """Project local diagnostic claims without granting native authority."""
    if not _pin(actor, contract.ACTOR) or len(actor) > 256:
        raise ValueError('Invalid diagnostic actor')
    result = _initial(actor)
    if not isinstance(meta, dict) or any(not isinstance(meta.get(k), str) or
                                        not meta[k] for k in contract.PROVENANCE):
        return result
    try:
        result['policies'] = policies(actor, meta)
        result['catalog_state'] = 'observed-held'
        if not policy_id:
            return result
        if not _pin(policy_id, contract.HEX32) or not any(
                row['id'] == policy_id for row in result['policies']):
            raise ValueError('Selected policy unavailable')
        policy = contract.read_policy(policy_id, actor=actor, meta=meta)
        result.update(policy_id=policy_id, nodes=policy['nodes'],
                      expires_at=policy['expires_at'])
        result['references'] = references(policy, campaign, round_id)
        if reference:
            result.update(selected_evidence(reference, policy, campaign, round_id))
    except (ValueError, OSError, TypeError, KeyError, RecursionError):
        result = _initial(actor)
        result['evidence_error'] = 'Diagnostic context unavailable or invalid'
    return result
