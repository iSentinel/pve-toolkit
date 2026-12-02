"""Signed evidence byte reconciliation; never attest native QA authority."""
from __future__ import annotations

import hashlib
from pathlib import Path, PurePosixPath
import re

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from qa_automation_contract import (
    canonical, decode_json, digest, secure_bytes, secure_identity, validate_policy,
    verification_time, HEX32, HEX64,
)

STORE = Path('/var/lib/pve-toolkit/qa-evidence')
BROWSER_ASSERTIONS = ("installation", "node_proxy_qa", "native_storage_add", "native_storage_edit", "native_storage_error", "native_san_inventory", "sriov_selection", "timesync", "virtual_nvme", "progress", "cancel", "partial_launch")
PREPARED_ASSERTIONS = {'exact_resource_identity', 'prepared_preconditions',
                       'independent_recovery', 'actual_state_verified'}
ARTIFACT_LIMIT = 64 * 1024 * 1024
REPORT_LIMIT = 256 * 1024


def _pin(value: object, pattern: re.Pattern) -> bool:
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def _checked_time(now: float | None, admitted_at: int | None) -> float:
    now = verification_time(now)
    if admitted_at is None:
        return now
    if type(admitted_at) is not int or not 0 <= admitted_at <= now:
        raise ValueError('Invalid protected admission verification time')
    return admitted_at


def _policy(policy: dict, checked: float) -> None:
    """Require a structurally valid supplied policy, not an authenticated one."""
    try:
        validate_policy(policy, now=checked)
    except (TypeError, KeyError, AttributeError, OverflowError) as exc:
        raise ValueError('Malformed supplied evidence policy') from exc


def _report_body(data: dict, policy: dict, reference: str, kind: str,
                 campaign: str, round_id: str) -> dict:
    required = {'schema', 'kind', 'key_id', 'signature', 'campaign', 'round',
                'policy_sha256', 'provenance', 'nodes', 'created_at',
                'expires_at', 'realm', 'assertions', 'artifacts'}
    if kind == 'prepared':
        required |= {'action_id', 'outcome', 'restored'}
    if (set(data) != required or data['schema'] != 'pve-toolkit/qa-evidence/2'
            or data['kind'] != kind or data['realm'] != 'live-pve'):
        raise ValueError('Unsupported, mocked or malformed evidence')
    body = {k: v for k, v in data.items() if k != 'signature'}
    if (digest(body) != reference or data['campaign'] != campaign or
            data['round'] != round_id or data['policy_sha256'] != digest(policy)
            or data['provenance'] != policy['provenance'] or
            data['nodes'] != policy['nodes']):
        raise ValueError('Evidence belongs to another campaign/round/policy/build/cohort')
    return body


def _verify_claims(data: dict, body: dict, policy: dict, kind: str,
                   checked: float, action_id: str | None) -> None:
    created, expiry = data['created_at'], data['expires_at']
    if (type(created) is not int or type(expiry) is not int or
            not policy['issued_at'] <= created <= checked < expiry or
            expiry - created > 3600 or expiry > policy['expires_at']):
        raise ValueError('Evidence is stale, future or outside policy validity')
    if kind == 'prepared' and checked - created > 300:
        raise ValueError('Preparation receipt is stale for this action')
    keys = policy['trust'][kind + '_keys']
    key = data['key_id']
    if (not isinstance(key, str) or key not in keys or
            not _pin(data['signature'], re.compile(r'[a-f0-9]{128}'))):
        raise ValueError('Untrusted evidence signer')
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(keys[key])).verify(
        bytes.fromhex(data['signature']), canonical(body))
    assertions = data['assertions']
    expected = set(BROWSER_ASSERTIONS) if kind == 'browser' else PREPARED_ASSERTIONS
    if (not isinstance(assertions, dict) or set(assertions) != expected or
            any(value is not True for value in assertions.values())):
        raise ValueError('Required real assertions did not pass')
    if kind == 'prepared' and (data['action_id'] != action_id or
            data['outcome'] != 'verified' or data['restored'] is not True):
        raise ValueError('Preparation is unknown, un-restored or for another action')


def _artifact_path(row: dict, seen: set) -> PurePosixPath:
    if (not isinstance(row, dict) or set(row) != {'path', 'sha256'} or
            not isinstance(row['path'], str) or not _pin(row['sha256'], HEX64)):
        raise ValueError('Invalid artifact identity')
    name = row['path']
    relative = PurePosixPath(name)
    if (not 1 <= len(name) <= 512 or not relative.parts or
            relative.is_absolute() or '..' in relative.parts or
            str(relative) != name or name in seen or name == 'report.json' or
            any(not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', p) for p in relative.parts)):
        raise ValueError('Unsafe or duplicate evidence artifact')
    seen.add(name)
    return relative


def _verify_artifacts(directory: Path, files: list, kind: str) -> list:
    if not isinstance(files, list) or not 1 <= len(files) <= 128:
        raise ValueError('Missing evidence artifacts')
    seen, total, has_image = set(), 0, False
    identities = []
    for row in files:
        relative = _artifact_path(row, seen)
        path = directory / relative
        raw, identity, parent = secure_bytes(path, ARTIFACT_LIMIT - total)
        identities.append((path, (identity, parent)))
        total += len(raw)
        if hashlib.sha256(raw).hexdigest() != row['sha256']:
            raise ValueError('Evidence artifact hash mismatch')
        if relative.suffix.lower() == '.png':
            if not raw.startswith(b'\x89PNG\r\n\x1a\n'):
                raise ValueError('Browser artifact is not a PNG screenshot')
            has_image = True
    if kind == 'browser' and not has_image:
        raise ValueError('Browser screenshots are required')
    return identities


def verify_signed(reference: str, policy: dict, *, kind: str, campaign: str,
                  round_id: str, action_id: str | None = None,
                  now: float | None = None, admitted_at: int | None = None) -> dict:
    """Reconcile signature and acquired bytes against supplied policy only."""
    if (kind not in ('browser', 'prepared') or not _pin(reference, HEX64) or
            not _pin(campaign, HEX32) or not _pin(round_id, HEX32) or
            kind == 'prepared' and not _pin(action_id, HEX64) or
            kind == 'browser' and action_id is not None):
        raise ValueError('Invalid signed evidence reference/scope')
    checked = _checked_time(now, admitted_at)
    _policy(policy, checked)
    directory = STORE / reference
    report = directory / 'report.json'
    initial = secure_bytes(report, REPORT_LIMIT)
    data = decode_json(initial[0])
    body = _report_body(data, policy, reference, kind, campaign, round_id)
    _verify_claims(data, body, policy, kind, checked, action_id)
    identities = _verify_artifacts(directory, data['artifacts'], kind)
    if secure_bytes(report, REPORT_LIMIT) != initial:
        raise ValueError('Signed evidence report changed')
    for path, identity in identities:
        if secure_identity(path) != identity:
            raise ValueError('Signed evidence artifact changed')
    return {'verified': True, 'reference': reference, 'kind': kind,
            'campaign': campaign, 'round': round_id, 'created_at': data['created_at'],
            'expires_at': data['expires_at'], 'artifact_count': len(data['artifacts']),
            'signer': data['key_id'], 'verified_at': int(checked),
            'policy_authority_verified': False, 'native_verified': False,
            'execution_allowed': False, 'publication_allowed': False}
