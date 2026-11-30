#!/usr/bin/python3
"""Plan and summarize the PVE Toolkit 2/3-node live qualification matrix."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
import uuid

from evidence_chain import write_json_atomic
from qualification_session import _load_state, verify_session
from suite_doctor import SUITE_VERSION

NODES = (2, 3)
LUNS = (1, 10, 50, 100)
PATHS = (2, 4, 8)
SCENARIOS = ('node-power-loss', 'network-partition', 'path-loss')
MATRIX_NAME = 'qualification-matrix.json'


def _case_id(nodes: int, luns: int, paths: int, scenario: str) -> str:
    """Return a stable directory-safe matrix case identifier."""
    short = {'node-power-loss': 'power', 'network-partition': 'network', 'path-loss': 'path'}[scenario]
    return f'n{nodes}-l{luns}-p{paths}-{short}'


def cases() -> list[dict[str, Any]]:
    """Return the complete deterministic qualification matrix."""
    return [
        {'id': _case_id(nodes, luns, paths, scenario), 'nodes': nodes,
         'luns': luns, 'paths': paths, 'scenario': scenario}
        for nodes in NODES for luns in LUNS for paths in PATHS for scenario in SCENARIOS
    ]


def init(root: Path, force: bool = False) -> dict[str, Any]:
    """Create a machine-readable matrix manifest without inducing any faults."""
    root = root.resolve()
    path = root / MATRIX_NAME
    if path.exists() and not force:
        raise ValueError(f'matrix already exists: {path}')
    record = {'schema': 1, 'kind': 'pve-toolkit-live-qualification-matrix',
              'matrix_id': str(uuid.uuid4()), 'suite_version': SUITE_VERSION,
              'created_at': datetime.now(timezone.utc).isoformat(), 'cases': cases()}
    write_json_atomic(path, record)
    (root / 'cases').mkdir(parents=True, exist_ok=True)
    return {'ok': True, 'path': str(path), 'cases': len(record['cases'])}


def _load_matrix(root: Path) -> dict[str, Any]:
    """Load and validate one qualification matrix manifest."""
    path = root / MATRIX_NAME
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('schema') != 1:
        raise ValueError('invalid qualification matrix manifest')
    expected = {row['id'] for row in cases()}
    actual = {str(row.get('id')) for row in data.get('cases') or []}
    if expected != actual:
        raise ValueError('qualification matrix case inventory differs from release contract')
    return data


def _plan_errors(case: dict[str, Any], state: dict[str, Any]) -> list[str]:
    """Return errors when a session does not represent its matrix case."""
    plan = state.get('plan') or []
    if len(plan) != 3:
        return ['session plan must contain baseline, fault, and restore']
    errors = []
    expected = [(case['nodes'], case['luns'], case['paths']),
                (None, case['luns'], None), (case['nodes'], case['luns'], case['paths'])]
    if plan[1].get('scenario') != case['scenario']:
        errors.append('session fault scenario differs from matrix case')
    for index, (online, luns, paths) in enumerate(expected):
        step = plan[index]
        if online is not None and step.get('expected_online') != online:
            errors.append(f'plan step {index} online-node expectation differs from matrix')
        if step.get('expected_luns') != luns:
            errors.append(f'plan step {index} LUN expectation differs from matrix')
        if paths is not None and (step.get('expected_paths_min'), step.get('expected_paths_max')) != (paths, paths):
            errors.append(f'plan step {index} path expectation differs from matrix')
    return errors


def _case_status(root: Path, case: dict[str, Any]) -> dict[str, Any]:
    """Return the current status of one expected live-lab case."""
    directory = root / 'cases' / case['id']
    state_path = directory / 'session.json'
    if not state_path.is_file():
        return {**case, 'status': 'not-started', 'directory': str(directory)}
    try:
        state = _load_state(directory)
        errors = _plan_errors(case, state)
        result = verify_session(directory)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return {**case, 'status': 'invalid', 'directory': str(directory), 'errors': [str(exc)]}
    if errors:
        return {**case, 'status': 'invalid', 'directory': str(directory), 'errors': errors}
    status = result.get('verdict', 'invalid')
    return {**case, 'status': status, 'directory': str(directory),
            'attempts': result.get('attempts', 0), 'failed_steps': result.get('failed_steps', [])}


def report(root: Path) -> dict[str, Any]:
    """Summarize matrix coverage without changing any qualification session."""
    root = root.resolve()
    manifest = _load_matrix(root)
    rows = [_case_status(root, case) for case in manifest['cases']]
    counts = Counter(row['status'] for row in rows)
    completed = counts['pass'] + counts['fail']
    return {'schema': 1, 'kind': 'pve-toolkit-live-qualification-report',
            'matrix_id': manifest['matrix_id'], 'suite_version': SUITE_VERSION,
            'cases': len(rows), 'completed': completed, 'passed': counts['pass'],
            'failed': counts['fail'], 'in_progress': counts['incomplete'],
            'invalid': counts['invalid'], 'not_started': counts['not-started'],
            'coverage_percent': round(100.0 * completed / len(rows), 2), 'results': rows}


def parser() -> argparse.ArgumentParser:
    """Build the matrix planning and reporting command-line interface."""
    root = argparse.ArgumentParser(prog="pve-toolkit-qualification-matrix", description=__doc__)
    commands = root.add_subparsers(dest='command', required=True)
    start = commands.add_parser('init')
    start.add_argument('--root', type=Path, required=True)
    start.add_argument('--force', action='store_true')
    status = commands.add_parser('status')
    status.add_argument('--root', type=Path, required=True)
    status.add_argument('--output', type=Path)
    return root


def main() -> int:
    """Create or summarize the fixed live qualification matrix."""
    args = parser().parse_args()
    try:
        result = init(args.root, args.force) if args.command == 'init' else report(args.root)
        if args.command == 'status' and args.output:
            write_json_atomic(args.output, result)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        result = {'ok': False, 'error': str(exc)}
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result.get('ok', True) else 1


if __name__ == '__main__':
    raise SystemExit(main())
