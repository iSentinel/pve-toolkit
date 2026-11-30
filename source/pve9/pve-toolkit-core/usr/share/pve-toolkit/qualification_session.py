#!/usr/bin/python3
"""Run resumable read-only storage-fault evidence sessions."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import time
from typing import Any
import uuid

from evidence_chain import load_verified, seal, write_json_atomic
from evidence_verify import verify
import fault_evidence

FAULTS = ('node-power-loss', 'network-partition', 'path-loss')
STATE_NAME = 'session.json'
STATE_DIGEST = 'state_sha256'


UPTIME_TOLERANCE_SECONDS = 20.0


def _online_uptimes(record: dict[str, Any]) -> dict[str, float]:
    """Return online-node uptime values from one fault evidence record."""
    result: dict[str, float] = {}
    for row in record.get('nodes') or []:
        if str(row.get('status', '')).lower() != 'online':
            continue
        name = str(row.get('node') or '').strip()
        try:
            uptime = float(row.get('uptime'))
        except (TypeError, ValueError):
            continue
        if name:
            result[name] = uptime
    return result


def _fault_triplet(records: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
    """Return baseline, membership-loss fault, and restore records when present."""
    baseline = next((row for row in records if row.get('scenario') == 'baseline'), None)
    fault = next((row for row in records if row.get('scenario') in {'node-power-loss', 'network-partition'}), None)
    restore = next((row for row in records if row.get('scenario') == 'restore'), None)
    return baseline, fault, restore


def _fault_semantics(records: list[dict[str, Any]]) -> tuple[dict[str, Any], list[str]]:
    """Distinguish power loss from network partition using target-node uptime continuity."""
    baseline, fault, restore = _fault_triplet(records)
    if not baseline or not fault or not restore:
        return {}, []
    before = _online_uptimes(baseline); during = _online_uptimes(fault); after = _online_uptimes(restore)
    missing = sorted(set(before) - set(during)); errors: list[str] = []
    detail: dict[str, Any] = {'scenario': fault.get('scenario'), 'missing_nodes': missing}
    if len(missing) != 1:
        return detail, [f"expected exactly one fault target node, observed {len(missing)}"]
    target = missing[0]; detail['target_node'] = target
    if target not in after or target not in before:
        return detail, [f"fault target {target} has no comparable restore uptime"]
    elapsed = max(0.0, float(restore.get('observed_at', 0)) - float(baseline.get('observed_at', 0)))
    expected = before[target] + elapsed; gap = expected - after[target]
    detail.update({'baseline_uptime': before[target], 'restore_uptime': after[target],
                   'elapsed_seconds': elapsed, 'continuous_uptime_expected': expected,
                   'uptime_gap': gap})
    scenario = str(fault.get('scenario') or '')
    if scenario == 'node-power-loss' and gap <= UPTIME_TOLERANCE_SECONDS:
        errors.append(f"node-power-loss target {target} did not show a reboot uptime signature")
    if scenario == 'network-partition' and gap > UPTIME_TOLERANCE_SECONDS:
        errors.append(f"network-partition target {target} rebooted or lost uptime continuity")
    return detail, errors


def _apply_restore_semantics(result: dict[str, Any], records: list[dict[str, Any]]) -> list[str]:
    """Attach semantic fault proof to one restore capture and reseal it."""
    detail, errors = _fault_semantics([*records, result])
    if detail:
        result['fault_semantics'] = detail
    if errors:
        result['errors'] = [*result.get('errors', []), *errors]
        result['ok'] = False
    seal(result)
    return errors


def _step(scenario: str, online: int | None, luns: int,
          paths_min: int | None, paths_max: int | None) -> dict[str, Any]:
    """Build one immutable session-plan step."""
    return {'scenario': scenario, 'expected_online': online, 'expected_luns': luns,
            'expected_paths_min': paths_min, 'expected_paths_max': paths_max}


def _plan(args: argparse.Namespace) -> list[dict[str, Any]]:
    """Build baseline, fault, and restore expectations from CLI arguments."""
    return [
        _step('baseline', args.baseline_online, args.expected_luns,
              args.baseline_paths, args.baseline_paths),
        _step(args.scenario, args.fault_online, args.expected_luns,
              args.fault_paths_min, args.fault_paths_max),
        _step('restore', args.restore_online, args.expected_luns,
              args.restore_paths, args.restore_paths),
    ]


def _state_path(directory: Path) -> Path:
    """Return the fixed state file for one qualification session directory."""
    return directory / STATE_NAME


def _state_digest(state: dict[str, Any]) -> str:
    """Return a stable digest for mutable resumable session state."""
    clean = dict(state)
    clean.pop(STATE_DIGEST, None)
    payload = json.dumps(clean, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(payload).hexdigest()


def _seal_state(state: dict[str, Any]) -> dict[str, Any]:
    """Refresh the session-state digest before an atomic write."""
    state[STATE_DIGEST] = _state_digest(state)
    return state


def _save_state(directory: Path, state: dict[str, Any]) -> None:
    """Persist resumable state with integrity metadata."""
    state['schema'] = 2
    state.setdefault('session_id', str(uuid.uuid4()))
    write_json_atomic(_state_path(directory), _seal_state(state))


def _load_state(directory: Path) -> dict[str, Any]:
    """Load one session state and verify new schema-2 state integrity."""
    data = json.loads(_state_path(directory).read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('schema') not in (1, 2):
        raise ValueError('invalid qualification session state')
    if data.get('schema') == 2 and data.get(STATE_DIGEST) != _state_digest(data):
        raise ValueError('qualification session state digest does not match its content')
    return data


def start(args: argparse.Namespace) -> dict[str, Any]:
    """Create a new fault session without collecting or changing host state."""
    directory = args.directory.resolve()
    state_path = _state_path(directory)
    if state_path.exists() and not args.force:
        raise ValueError(f'session already exists: {state_path}')
    state = {'schema': 2, 'kind': 'fault', 'session_id': str(uuid.uuid4()),
             'created_at': time.time(), 'next_index': 0, 'plan': _plan(args), 'evidence': []}
    _save_state(directory, state)
    return _summary(directory, state)



def _reconcile_plan(state: dict[str, Any], expected: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Repair future legacy plan steps without rewriting captured expectations."""
    plan = state.get('plan') or []
    if len(plan) != len(expected):
        raise ValueError('qualification session plan shape differs from canonical plan')
    next_index = int(state.get('next_index', 0))
    repairs = []
    for index, (current, target) in enumerate(zip(plan, expected, strict=False)):
        if current == target:
            continue
        if index < next_index:
            raise ValueError(f'captured step {index} expectation differs from canonical plan')
        repairs.append({'step_index': index, 'before': current, 'after': target})
        plan[index] = target
    state['plan'] = plan
    return repairs


def reconcile(args: argparse.Namespace) -> dict[str, Any]:
    """Repair uncaptured legacy expectations and preserve existing evidence."""
    directory = args.directory.resolve()
    state = _load_state(directory)
    if state.get('kind') != 'fault':
        raise ValueError('only fault qualification sessions can be reconciled')
    repairs = _reconcile_plan(state, _plan(args))
    if repairs:
        state.setdefault('plan_repairs', []).append(
            {'at': time.time(), 'repairs': repairs})
        state['updated_at'] = time.time()
        _save_state(directory, state)
    result = _summary(directory, state)
    result.update({'repaired': bool(repairs), 'repairs': repairs})
    return result

def _namespace(step: dict[str, Any], previous: Path | None,
               allow_repeat: bool = False) -> argparse.Namespace:
    """Translate one stored plan step into fault_evidence arguments."""
    return argparse.Namespace(
        scenario=step['scenario'], expected_online=step.get('expected_online'),
        expected_luns=step.get('expected_luns'), expected_paths_min=step.get('expected_paths_min'),
        expected_paths_max=step.get('expected_paths_max'), previous=previous, output=None,
        allow_repeat=allow_repeat,
    )


def _previous_path(directory: Path, state: dict[str, Any]) -> Path | None:
    """Return and integrity-check the previous evidence path for chaining."""
    entries = state.get('evidence') or []
    if not entries:
        return None
    path = directory / str(entries[-1].get('file') or '')
    _, errors = load_verified(path)
    if errors:
        raise ValueError('; '.join(errors))
    return path


def _attempt_number(state: dict[str, Any], step_index: int) -> int:
    """Return the next attempt number for one planned step."""
    entries = [row for row in state.get('evidence') or []
               if int(row.get('step_index', -1)) == step_index]
    return len(entries) + 1


def _capture(directory: Path, state: dict[str, Any], step_index: int,
             advance: bool, allow_repeat: bool) -> tuple[dict[str, Any], bool]:
    """Collect one planned step or retry while preserving every attempt."""
    plan = state.get('plan') or []
    previous = _previous_path(directory, state)
    attempt = _attempt_number(state, step_index)
    result = fault_evidence.collect(_namespace(plan[step_index], previous, allow_repeat))
    if plan[step_index].get('scenario') == 'restore':
        _apply_restore_semantics(result, _latest_records(directory, state))
    filename = f"{step_index:02d}-{plan[step_index]['scenario']}-a{attempt:02d}.json"
    write_json_atomic(directory / filename, result)
    state.setdefault('evidence', []).append(
        {'file': filename, 'ok': bool(result.get('ok')), 'step_index': step_index,
         'attempt': attempt, 'scenario': plan[step_index]['scenario']})
    if advance:
        state['next_index'] = step_index + 1
    state['updated_at'] = time.time()
    _save_state(directory, state)
    return _summary(directory, state), bool(result.get('ok'))


def preflight(directory: Path) -> dict[str, Any]:
    """Inspect the next planned state without persisting evidence or advancing."""
    directory = directory.resolve()
    state = _load_state(directory)
    index = int(state.get('next_index', 0))
    plan = state.get('plan') or []
    if index >= len(plan):
        return {'ok': True, 'ready': True, 'complete': True, 'directory': str(directory)}
    previous = _previous_path(directory, state)
    result = fault_evidence.collect(_namespace(plan[index], previous, False))
    inventory = result.get('inventory') or {}
    online = [row for row in result.get('nodes') or []
              if str(row.get('status', '')).lower() == 'online']
    observed = {'online_nodes': len(online), 'total_luns': inventory.get('luns', 0),
                'selected_luns': inventory.get('selected_luns', 0),
                'paths_min': inventory.get('paths_min', 0),
                'paths_max': inventory.get('paths_max', 0),
                'path_count_basis': inventory.get('path_count_basis', 'total'),
                'total_paths': inventory.get('total_paths', []),
                'healthy_paths': inventory.get('healthy_paths', [])}
    semantic, semantic_errors = ({}, [])
    if plan[index].get('scenario') == 'restore':
        semantic, semantic_errors = _fault_semantics([*_latest_records(directory, state), result])
    errors = [*result.get('errors', []), *semantic_errors]
    return {'ok': True, 'ready': bool(result.get('ok')) and not semantic_errors, 'complete': False,
            'directory': str(directory), 'step_index': index,
            'scenario': plan[index].get('scenario'), 'errors': errors,
            'observed': observed, 'selection': inventory.get('selection') or {},
            'fault_semantics': semantic}


def capture(directory: Path) -> tuple[dict[str, Any], bool]:
    """Collect the next planned evidence point and advance resumable state."""
    directory = directory.resolve()
    state = _load_state(directory)
    index = int(state.get('next_index', 0))
    if index >= len(state.get('plan') or []):
        raise ValueError('qualification session is already complete')
    return _capture(directory, state, index, True, False)


def retry(directory: Path) -> tuple[dict[str, Any], bool]:
    """Recheck the latest failed planned step without losing its evidence."""
    directory = directory.resolve()
    state = _load_state(directory)
    step_index = int(state.get('next_index', 0)) - 1
    if step_index < 0:
        raise ValueError('no captured step is available to retry')
    latest = _latest_attempts(state).get(step_index)
    if not latest or latest.get('ok'):
        raise ValueError('latest planned step is not failed')
    return _capture(directory, state, step_index, False, True)


def _latest_attempts(state: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """Return the newest evidence entry for every planned step."""
    latest: dict[int, dict[str, Any]] = {}
    for row in state.get('evidence') or []:
        step = int(row.get('step_index', len(latest)))
        latest[step] = row
    return latest


def _summary(directory: Path, state: dict[str, Any]) -> dict[str, Any]:
    """Return compact resumable session status."""
    index = int(state.get('next_index', 0))
    plan = state.get('plan') or []
    next_step = plan[index].get('scenario') if index < len(plan) else None
    latest = _latest_attempts(state)
    failed = [row['file'] for row in latest.values() if not row.get('ok')]
    return {'ok': not failed, 'directory': str(directory), 'complete': index >= len(plan),
            'next_index': index, 'next_scenario': next_step, 'failed_steps': failed,
            'attempts': len(state.get('evidence') or []), 'evidence': state.get('evidence') or []}


def _latest_records(directory: Path, state: dict[str, Any]) -> list[dict[str, Any]]:
    """Load verified evidence for the latest attempt of each planned step."""
    records = []
    for row in _latest_attempts(state).values():
        record, errors = load_verified(directory / row['file'])
        if errors or record is None:
            raise ValueError('; '.join(errors) or f"invalid evidence: {row['file']}")
        records.append(record)
    return records


def _topology_errors(records: list[dict[str, Any]]) -> list[str]:
    """Require stable logical LUN identity across baseline/fault/restore."""
    hashes = []
    for record in records:
        topology = ((record.get('inventory') or {}).get('topology') or {})
        digest = str(topology.get('sha256') or '')
        if digest:
            hashes.append((str(record.get('scenario') or ''), digest))
    if len(hashes) < 2:
        return []
    baseline = hashes[0][1]
    return [f'topology fingerprint changed at {scenario}'
            for scenario, digest in hashes[1:] if digest != baseline]


def verify_session(directory: Path) -> dict[str, Any]:
    """Verify evidence integrity and calculate the current session verdict."""
    directory = directory.resolve()
    state = _load_state(directory)
    paths = [directory / row['file'] for row in state.get('evidence') or []]
    report = verify(paths) if paths else {'ok': False, 'files': 0, 'kinds': [], 'errors': ['no evidence']}
    complete = int(state.get('next_index', 0)) >= len(state.get('plan') or [])
    latest = _latest_attempts(state)
    failed = [row['file'] for row in latest.values() if not row.get('ok')]
    records = _latest_records(directory, state) if paths else []
    topology_errors = _topology_errors(records)
    semantics, semantic_errors = _fault_semantics(records)
    integrity_ok = bool(report['ok']) and not topology_errors and not semantic_errors
    report['errors'] = [*report.get('errors', []), *topology_errors, *semantic_errors]
    report.update({'integrity_ok': integrity_ok, 'topology_ok': not topology_errors,
                   'fault_semantics': semantics, 'session_complete': complete,
                   'failed_steps': failed, 'attempts': len(paths)})
    report['verdict'] = 'pass' if integrity_ok and complete and not failed else ('fail' if complete else 'incomplete')
    report['ok'] = report['verdict'] == 'pass'
    return report


def parser() -> argparse.ArgumentParser:
    """Build the resumable qualification-session CLI."""
    root = argparse.ArgumentParser(prog="pve-toolkit-qualification-session", description=__doc__)
    commands = root.add_subparsers(dest='command', required=True)
    _expectation_parser(commands.add_parser('start', help='create a three-step fault session'), True)
    _expectation_parser(commands.add_parser('reconcile', help='repair uncaptured legacy expectations'), False)
    for name in ('capture', 'retry', 'status', 'verify', 'preflight'):
        item = commands.add_parser(name)
        item.add_argument('--directory', type=Path, required=True)
    return root


def _expectation_parser(item: argparse.ArgumentParser, allow_force: bool) -> None:
    """Register explicit canonical expectations for start or reconciliation."""
    item.add_argument('--directory', type=Path, required=True)
    item.add_argument('--scenario', choices=FAULTS, required=True)
    item.add_argument('--expected-luns', type=int, choices=(1, 10, 50, 100), required=True)
    item.add_argument('--baseline-online', type=int, required=True)
    item.add_argument('--fault-online', type=int)
    item.add_argument('--restore-online', type=int, required=True)
    item.add_argument('--baseline-paths', type=int, required=True)
    item.add_argument('--fault-paths-min', type=int)
    item.add_argument('--fault-paths-max', type=int)
    item.add_argument('--restore-paths', type=int, required=True)
    if allow_force:
        item.add_argument('--force', action='store_true')


def main() -> int:
    """Create, continue, retry, inspect, or verify a qualification session."""
    args = parser().parse_args()
    try:
        if args.command == 'start':
            result, ok = start(args), True
        elif args.command == 'reconcile':
            result, ok = reconcile(args), True
        elif args.command == 'capture':
            result, ok = capture(args.directory)
        elif args.command == 'retry':
            result, ok = retry(args.directory)
        elif args.command == 'verify':
            result = verify_session(args.directory)
            ok = bool(result['ok'])
        elif args.command == 'preflight':
            result, ok = preflight(args.directory), True
        else:
            result = _summary(args.directory.resolve(), _load_state(args.directory.resolve()))
            ok = True
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        result, ok = {'ok': False, 'error': str(exc)}, False
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
