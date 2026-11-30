#!/usr/bin/python3
"""Create a compact redacted defect bundle around qualification evidence."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import tarfile
import tempfile
from typing import Any

from loguru import logger

from evidence_chain import load_verified
from evidence_verify import verify
from qualification_session import _load_state, verify_session
from suite_doctor import cluster_report, local_report
from suite_support import BUNDLE_ROOT, redact

COMMANDS = {
    'pveversion.txt': ['pveversion', '-v'],
    'pvecm-status.txt': ['pvecm', 'status'],
    'uname.txt': ['uname', '-a'],
    'pvesm-status.txt': ['pvesm', 'status'],
}


def _digest(path: Path) -> str:
    """Return SHA-256 for one bundle input file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(command: list[str]) -> str:
    """Run one bounded read-only diagnostic command and redact its text."""
    try:
        result = subprocess.run(command, text=True, capture_output=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return f'ERROR: {exc}\n'
    text = result.stdout + ('\nSTDERR:\n' + result.stderr if result.stderr else '')
    return redact(text[-65536:])


def _evidence_paths(args: argparse.Namespace) -> list[Path]:
    """Resolve evidence inputs without traversing arbitrary directories."""
    paths = list(args.evidence)
    if args.evidence_dir:
        paths.extend(sorted(args.evidence_dir.glob('*.json')))
    control = {'session.json', 'qualification-matrix.json', 'qualification-report.json'}
    return sorted({path.resolve() for path in paths if path.name not in control})


def _write_json(path: Path, data: Any) -> None:
    """Write one readable JSON bundle member."""
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def _stage_session(root: Path, source: Path | None) -> dict[str, Any]:
    """Copy verified resumable-session state when a session directory was supplied."""
    if source is None or not (source / 'session.json').is_file():
        return {}
    state = _load_state(source)
    target = root / 'session.json'
    target.write_bytes((source / 'session.json').read_bytes())
    return {'session': {'id': state.get('session_id'), 'verdict': verify_session(source).get('verdict')}}


def _evidence_view(record: dict[str, Any]) -> dict[str, Any]:
    """Return compact fields useful when comparing qualification phases."""
    inventory = record.get('inventory') or {}
    topology = inventory.get('topology') or {}
    nodes = record.get('nodes') or []
    online = sum(str(row.get('status', '')).lower() == 'online' for row in nodes)
    return {'scenario': record.get('scenario'), 'ok': bool(record.get('ok')),
            'online_nodes': online, 'luns': inventory.get('luns'),
            'paths_min': inventory.get('paths_min'), 'paths_max': inventory.get('paths_max'),
            'topology_sha256': topology.get('sha256'), 'errors': record.get('errors') or []}


def _qualification_diff(source: Path | None) -> dict[str, Any]:
    """Return baseline/fault/restore comparison for a resumable session."""
    if source is None or not (source / 'session.json').is_file():
        return {}
    state = _load_state(source)
    latest = {}
    for row in state.get('evidence') or []:
        latest[int(row.get('step_index', -1))] = row
    phases = []
    for index in sorted(latest):
        record, errors = load_verified(source / latest[index]['file'])
        if errors or record is None:
            raise ValueError('; '.join(errors) or 'invalid qualification evidence')
        phases.append(_evidence_view(record))
    hashes = [row.get('topology_sha256') for row in phases if row.get('topology_sha256')]
    return {'phases': phases, 'topology_stable': len(set(hashes)) <= 1}


def _stage(root: Path, evidence: list[Path]) -> dict[str, Any]:
    """Stage verified evidence and small read-only diagnostics."""
    evidence_dir = root / 'evidence'
    evidence_dir.mkdir()
    for path in evidence:
        (evidence_dir / path.name).write_bytes(path.read_bytes())
    _write_json(root / 'evidence-verification.json', verify(evidence))
    _write_json(root / 'doctor-local.json', local_report())
    _write_json(root / 'doctor-cluster.json', cluster_report())
    diagnostics = root / 'diagnostics'
    diagnostics.mkdir()
    for name, command in COMMANDS.items():
        (diagnostics / name).write_text(_run(command), encoding='utf-8')
    return {'evidence': [{'file': path.name, 'sha256': _digest(path)} for path in evidence]}


def _content_manifest(root: Path) -> list[dict[str, Any]]:
    """Return hashes for every staged file except the manifest itself."""
    rows = []
    for path in sorted(root.rglob('*')):
        if path.is_file() and path.name != 'manifest.json':
            rows.append({'file': path.relative_to(root).as_posix(), 'size': path.stat().st_size,
                         'sha256': _digest(path)})
    return rows


def _manifest(root: Path, details: dict[str, Any], issue: str) -> dict[str, Any]:
    """Build the minimal bundle provenance manifest."""
    verification = json.loads((root / 'evidence-verification.json').read_text())
    return {
        'schema': 2, 'kind': 'pve-toolkit-minimal-defect', 'issue': issue,
        'host': socket.gethostname(), 'created_at': datetime.now(timezone.utc).isoformat(),
        'evidence_verification': verification, 'files': _content_manifest(root), **details,
    }


def create(args: argparse.Namespace) -> dict[str, Any]:
    """Create a compact tar.gz bundle and return its metadata."""
    evidence = _evidence_paths(args)
    if not evidence:
        raise ValueError('no evidence JSON files were supplied')
    verification = verify(evidence)
    if not verification['ok']:
        raise ValueError('evidence integrity verification failed: ' + '; '.join(verification['errors']))
    BUNDLE_ROOT.mkdir(parents=True, exist_ok=True)
    output = args.output or _default_output(args.issue)
    with tempfile.TemporaryDirectory(prefix='pve-toolkit-defect-', dir=BUNDLE_ROOT) as temporary:
        root = Path(temporary) / 'pve-toolkit-defect'
        root.mkdir()
        details = _stage(root, evidence)
        source = args.evidence_dir.resolve() if args.evidence_dir else None
        details.update(_stage_session(root, source))
        diff = _qualification_diff(source)
        if diff:
            _write_json(root / 'qualification-diff.json', diff)
            details['qualification_diff'] = diff
        _write_json(root / 'manifest.json', _manifest(root, details, args.issue))
        _archive(root, output)
    logger.info('Created minimal defect bundle {}', output)
    return {'ok': True, 'path': str(output), 'size': output.stat().st_size, 'sha256': _digest(output)}


def _default_output(issue: str) -> Path:
    """Return a package-owned output path with no user-controlled directories."""
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    suffix = ''.join(ch for ch in issue if ch.isalnum() or ch in '-_')[:48]
    name = f'pve-toolkit-defect-{suffix + "-" if suffix else ""}{stamp}.tar.gz'
    return BUNDLE_ROOT / name


def _archive(root: Path, output: Path) -> None:
    """Write a gzip-compressed defect archive after staging completes."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(output, 'w:gz') as archive:
        archive.add(root, arcname=root.name)


def parser() -> argparse.ArgumentParser:
    """Build the minimal defect-bundle command-line interface."""
    root = argparse.ArgumentParser(prog="pve-toolkit-defect-bundle", description=__doc__)
    root.add_argument('evidence', nargs='*', type=Path)
    root.add_argument('--evidence-dir', type=Path)
    root.add_argument('--issue', default='', help='Optional Jira/defect identifier')
    root.add_argument('--output', type=Path)
    return root


def main() -> int:
    """Create a verified defect bundle and print JSON metadata."""
    args = parser().parse_args()
    try:
        result = create(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        logger.error('Defect bundle creation failed: {}', exc)
        result = {'ok': False, 'error': str(exc)}
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
