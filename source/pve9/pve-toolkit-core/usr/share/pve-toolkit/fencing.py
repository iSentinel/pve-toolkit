#!/usr/bin/python3
"""Fail-closed external fencing proof adapter for cluster ownership recovery.

The Suite never treats a missing cluster member, elapsed time, or an expired
application lease as proof that a remote writer is dead.  Remote ownership may
be recovered only when a root-controlled provider returns a fresh proof bound
to the exact node and lock token while the local Proxmox cluster is quorate and
still reports that node offline.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import subprocess
import time
from typing import Any

CONFIG = Path('/etc/pve-toolkit/fencing.json')
MEMBERS = Path('/etc/pve/.members')
DEFAULT_TTL = 120
MAX_TTL = 600
MAX_FUTURE_SKEW = 30


def _result(ok: bool, reason: str, **extra: Any) -> dict[str, Any]:
    """Return one stable machine-readable fencing decision."""
    return {'ok': ok, 'reason': reason, **extra}


def _safe_config(path: Path) -> tuple[dict[str, Any] | None, str]:
    """Read a regular root-owned config that is not group/world writable."""
    try:
        info = path.stat()
    except FileNotFoundError:
        return None, 'Remote lock takeover is disabled without fencing/ownership proof (external provider not configured)'
    except OSError as exc:
        return None, f'Cannot inspect fencing config: {exc}'
    if not stat.S_ISREG(info.st_mode) or path.is_symlink():
        return None, 'Fencing config must be a regular non-symlink file'
    if info.st_uid != 0 or info.st_mode & 0o022:
        return None, 'Fencing config must be root-owned and not group/world writable'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        return None, f'Cannot read fencing config: {exc}'
    if not isinstance(data, dict):
        return None, 'Fencing config must contain a JSON object'
    return data, ''


def load_config(path: Path = CONFIG) -> tuple[dict[str, Any] | None, str]:
    """Validate the explicit opt-in provider configuration."""
    data, error = _safe_config(path)
    if data is None:
        return None, error
    if data.get('allow_remote_takeover') is not True:
        return None, 'Remote lock takeover is not enabled in fencing config'
    argv = data.get('provider_argv')
    if not isinstance(argv, list) or not argv or not all(isinstance(x, str) and x for x in argv):
        return None, 'provider_argv must be a non-empty JSON string array'
    if not os.path.isabs(argv[0]):
        return None, 'Fencing provider executable must use an absolute path'
    try:
        info = Path(argv[0]).stat()
    except OSError as exc:
        return None, f'Cannot inspect fencing provider: {exc}'
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        return None, 'Fencing provider must be a root-owned regular file not writable by group/world'
    if not os.access(argv[0], os.X_OK):
        return None, 'Fencing provider is not executable'
    ttl = data.get('proof_ttl_seconds', DEFAULT_TTL)
    if not isinstance(ttl, int) or isinstance(ttl, bool) or not 1 <= ttl <= MAX_TTL:
        return None, f'proof_ttl_seconds must be between 1 and {MAX_TTL}'
    return data, ''


def _members_state(path: Path = MEMBERS) -> tuple[dict[str, Any] | None, str]:
    """Read current pmxcfs cluster membership and quorum state."""
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        return None, f'Cannot read current cluster membership: {exc}'
    if not isinstance(payload, dict):
        return None, 'Cluster membership payload is invalid'
    cluster = payload.get('cluster') if isinstance(payload.get('cluster'), dict) else {}
    nodes = payload.get('nodelist') if isinstance(payload.get('nodelist'), dict) else {}
    return {
        'quorate': cluster.get('quorate') == 1,
        'cluster': str(cluster.get('name') or ''),
        'local_node': str(payload.get('nodename') or ''),
        'online_nodes': {str(name) for name, row in nodes.items()
                         if isinstance(row, dict) and row.get('online') == 1},
    }, ''


def _provider_argv(config: dict[str, Any], node: str, token: str, lock_name: str) -> list[str]:
    """Expand only documented placeholders without invoking a shell."""
    values = {'node': node, 'token': token, 'lock': lock_name}
    result = []
    for item in config['provider_argv']:
        try:
            result.append(item.format_map(values))
        except (KeyError, ValueError) as exc:
            raise ValueError(f'Invalid fencing provider placeholder: {exc}') from exc
    return result


def _run_provider(argv: list[str], timeout: int = 8) -> tuple[dict[str, Any] | None, str]:
    """Run the fencing proof command with no shell and decode one JSON object."""
    try:
        proc = subprocess.run(
            argv, text=True, capture_output=True, timeout=timeout, check=False,
            env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f'Fencing provider failed to execute: {exc}'
    if proc.returncode:
        detail = (proc.stderr or proc.stdout).strip()[:300]
        return None, f'Fencing provider rejected proof: {detail or "non-zero exit"}'
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return None, f'Fencing provider returned invalid JSON: {exc}'
    if not isinstance(payload, dict):
        return None, 'Fencing provider must return one JSON object'
    return payload, ''


def _validate_proof(
    proof: dict[str, Any], config: dict[str, Any], cluster: dict[str, Any],
    node: str, token: str, now: float,
) -> dict[str, Any]:
    """Require a fresh proof tied to node, cluster and exact lock generation."""
    if proof.get('fenced') is not True:
        return _result(False, 'Provider did not confirm that the owner is fenced')
    if str(proof.get('node') or '') != node:
        return _result(False, 'Fencing proof names a different node')
    if str(proof.get('lock_token') or '') != token:
        return _result(False, 'Fencing proof is not bound to the current lock token')
    proof_id = str(proof.get('proof_id') or '')
    if not proof_id or len(proof_id) > 256:
        return _result(False, 'Fencing proof_id is missing or invalid')
    expected_cluster = str(config.get('cluster_name') or cluster.get('cluster') or '')
    proof_cluster = str(proof.get('cluster') or '')
    if expected_cluster and proof_cluster != expected_cluster:
        return _result(False, 'Fencing proof names a different cluster')
    try:
        observed = float(proof.get('observed_at'))
    except (TypeError, ValueError):
        return _result(False, 'Fencing proof observed_at is missing or invalid')
    ttl = int(config.get('proof_ttl_seconds', DEFAULT_TTL))
    if observed > now + MAX_FUTURE_SKEW:
        return _result(False, 'Fencing proof timestamp is in the future')
    if now - observed > ttl:
        return _result(False, 'Fencing proof is too old')
    expires = proof.get('expires_at')
    if expires is not None:
        try:
            if now >= float(expires):
                return _result(False, 'Fencing proof has expired')
        except (TypeError, ValueError):
            return _result(False, 'Fencing proof expires_at is invalid')
    return _result(
        True, 'External provider confirms the remote owner is fenced',
        proof_id=proof_id, observed_at=observed, cluster=proof_cluster or expected_cluster,
    )


def verify_remote_fencing(
    owner: dict[str, Any], lock_name: str, *, config_path: Path = CONFIG,
    members_path: Path = MEMBERS, now: float | None = None,
) -> dict[str, Any]:
    """Return whether remote lock ownership is safe to recover right now."""
    node = str(owner.get('node') or '')
    token = str(owner.get('token') or '')
    if not node or not token:
        return _result(False, 'Lock owner node/token metadata is incomplete')
    config, error = load_config(config_path)
    if config is None:
        return _result(False, error)
    cluster, error = _members_state(members_path)
    if cluster is None:
        return _result(False, error)
    if not cluster['quorate']:
        return _result(False, 'Cluster is not quorate')
    if node in cluster['online_nodes']:
        return _result(False, 'Remote lock owner is still online in current cluster membership')
    configured_cluster = str(config.get('cluster_name') or '')
    if configured_cluster and cluster['cluster'] and configured_cluster != cluster['cluster']:
        return _result(False, 'Fencing config belongs to a different cluster')
    try:
        argv = _provider_argv(config, node, token, lock_name)
    except ValueError as exc:
        return _result(False, str(exc))
    proof, error = _run_provider(argv)
    if proof is None:
        return _result(False, error)
    return _validate_proof(proof, config, cluster, node, token, time.time() if now is None else now)


def configuration_report(config_path: Path = CONFIG) -> dict[str, Any]:
    """Return non-secret fencing configuration health for diagnostics."""
    config, error = load_config(config_path)
    if config is None:
        return {'configured': False, 'automatic_remote_takeover': False, 'reason': error}
    return {
        'configured': True,
        'automatic_remote_takeover': True,
        'proof_ttl_seconds': int(config.get('proof_ttl_seconds', DEFAULT_TTL)),
        'provider': Path(config['provider_argv'][0]).name,
        'cluster_name': str(config.get('cluster_name') or ''),
        'reason': 'External fencing proof is required for every remote lock takeover',
    }
