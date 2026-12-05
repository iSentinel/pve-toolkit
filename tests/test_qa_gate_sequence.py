"""Test local gate ordering and no replay using actual signed claims."""
import copy
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import qa_gate_sequence as gate
import qa_gate_phase as phase
import qa_child_ready as child
import qa_challenge_ledger as ledger
import qa_ready_provenance as ready
import qa_native_provenance as provenance
import qa_native_lab_plan as plan
from qa_disposable_contract import canonical, digest
import test_qa_ready_provenance as fixtures
from test_qa_native_preflight import fixture, pinned


class GateSequenceTests(unittest.TestCase):
    """Use real ephemeral signatures and ledger, simulated gate faults."""

    def setUp(self):
        self.f = fixtures.ReadyProvenanceTests('test_match_and_replay')
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.proc = Mock()
        self.proc.poll.return_value = None
        self.proc.stdin.fileno.return_value = 19

    def run_sequence(self, *, args=None, samples=None, clock=15,
                     write=1, ack=None, cleanup=True, readback=None):
        """Inject only local I/O faults; keep signature and store checks real."""
        args = self.f.arguments() if args is None else args
        samples = [self.f.sample] * 3 if samples is None else samples
        with patch.object(child, '_sample', side_effect=samples), \
                patch.object(child, '_remaining', return_value=1), \
                patch.object(gate.time, 'monotonic_ns', **(
                    {'side_effect': clock} if isinstance(clock, list)
                    else {'return_value': clock})), \
                patch.object(gate.os, 'write') as send, \
                patch.object(gate, '_ack', side_effect=ack), \
                patch.object(child, '_reap', return_value=cleanup):
            if isinstance(write, Exception):
                send.side_effect = write
            else:
                send.return_value = write
            if readback is None:
                result = gate._sequence(self.proc, 1, self.f.fd, self.f.issue,
                                        args, self.f.sample)
            else:
                with patch.object(ledger, '_readback', side_effect=readback):
                    result = gate._sequence(self.proc, 1, self.f.fd, self.f.issue,
                                            args, self.f.sample)
        for name, value in result.items():
            if name.endswith(('_allowed', '_verified')):
                self.assertIs(value, False)
        return result, send.call_count

    def test_match_and_replay(self):
        result, writes = self.run_sequence()
        self.assertEqual((result['state'], writes), ('local-sequence-match-held', 1))
        self.assertEqual(result['acknowledgement'], 'terminal-match')
        result, writes = self.run_sequence()
        self.assertEqual((result['reservation'], writes), ('already-consumed-held', 0))

    def test_invalid_signature(self):
        args = self.f.arguments()
        args['signatures'] = {}
        result, writes = self.run_sequence(args=args)
        self.assertEqual((result['reservation'], writes), ('signature-mismatch-held', 0))
        self.assertFalse(list(self.f.root.iterdir()))

    def test_post_reservation_drift(self):
        result, writes = self.run_sequence(samples=[self.f.sample, ()])
        self.assertEqual((result['state'], writes), ('reserved-no-gate-held', 0))
        self.assertEqual(self.run_sequence()[1], 0)

    def test_expired(self):
        result, writes = self.run_sequence(clock=20)
        self.assertEqual((result['reservation'], writes), ('invalid-issuance-held', 0))
        self.assertFalse(list(self.f.root.iterdir()))

    def test_expiry_after_reservation(self):
        result, writes = self.run_sequence(clock=[15, 20])
        self.assertEqual((result['state'], writes), ('reserved-no-gate-held', 0))
        self.assertEqual(self.run_sequence()[1], 0)

    def test_expiry_after_readback(self):
        result, writes = self.run_sequence(clock=[15, 16, 20])
        self.assertEqual((result['state'], writes), ('reserved-no-gate-held', 0))
        self.assertEqual(self.run_sequence()[1], 0)

    def test_reservation_readback_drift(self):
        result, writes = self.run_sequence(readback=[True, False, False])
        self.assertEqual((result['state'], writes), ('reserved-no-gate-held', 0))
        self.assertEqual(self.run_sequence()[1], 0)

    def test_unknown_reservation(self):
        with patch.object(ledger.os, 'fsync', side_effect=OSError('private')):
            result, writes = self.run_sequence()
        self.assertEqual((result['reservation'], writes), ('unknown-held', 0))
        self.assertNotIn('private', str(result))
        self.assertEqual(self.run_sequence()[1], 0)

    def test_short_write(self):
        result, writes = self.run_sequence(write=0)
        self.assertEqual((result['state'], writes), ('delivery-uncertain-held', 1))
        self.assertEqual(self.run_sequence()[1], 0)

    def test_write_error(self):
        result, writes = self.run_sequence(write=OSError('private'))
        self.assertEqual((result['delivery'], writes), ('unknown', 1))
        self.assertEqual(self.run_sequence()[1], 0)

    def test_ack_timeout(self):
        result, writes = self.run_sequence(ack=TimeoutError())
        self.assertEqual((result['state'], writes), ('acknowledgement-uncertain-held', 1))
        self.assertEqual(self.run_sequence()[1], 0)

    def test_cleanup_uncertain(self):
        result, writes = self.run_sequence(cleanup=False)
        self.assertEqual((result['state'], writes), ('cleanup-uncertain-held', 1))
        self.assertEqual(result['acknowledgement'], 'terminal-match')
        self.assertEqual(self.run_sequence()[1], 0)

    def test_actual_fixed_child(self):
        deadline = time.monotonic() + child.BUDGET
        proc = subprocess.Popen([sys.executable, '-I', '-S', '-B', '-c', child.CHILD],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, close_fds=True, env={'LC_ALL': 'C'})
        try:
            child._byte(proc, b'R', deadline)
            sample = child._sample(proc, deadline)
            issue, args = actual_claims(self.f, sample)
            result = gate._sequence(proc, deadline, self.f.fd, issue, args, sample)
            self.assertEqual(result['state'], 'local-sequence-match-held', result)
            self.assertTrue(result['direct_child_reaped'])
            self.assertFalse(result['execution_allowed'])
            name, receipt = gate._receipt(issue, args,
                                          gate.decode(issue)['issued_ns'])
            recovered = phase.reconcile(self.f.fd, name, receipt)
            self.assertEqual(recovered['state'], 'terminal-claim-held')
            self.assertEqual(recovered['cleanup_state'], 'direct-reap-claim-held')
            self.assertFalse(recovered['descendant_cleanup_verified'])
        finally:
            child._reap(proc)


def actual_claims(f, sample):
    """Sign a self-generated test inventory, not independently trusted claims."""
    observed = ready.observation(sample)
    row, identity = fixture()
    identity['boot_id'] = observed['boot_id']
    for item in row['observations']:
        item['identity'] = copy.deepcopy(identity)
    artifacts, mapping, entries = {'runner.py': child.CHILD.encode()}, {}, []
    for i, file in enumerate(observed['files']):
        path = 'mapped/file' + str(i)
        locator = file['locator']
        role = 'interpreter' if locator == observed['interpreter_locator'] else 'dependency'
        mapping[locator] = path
        with Path(locator).open('rb') as stream:
            artifacts[path] = stream.read(file['bytes'] + 1)
        entries.append(dict(path=path, role=role, bytes=file['bytes'], sha256=file['sha256']))
    entries.append(runner_entry(artifacts['runner.py']))
    row['pins']['runner_sha256'] = entries[-1]['sha256']
    preflight, pins = pinned(row)
    plan_raw = canonical(dict(schema=plan.SCHEMA, scope=plan.SCOPE, pins=pins,
                              platform='pve9.3-debian13', limits=plan.LIMITS,
                              cases=list(plan.CASES), max_attempts=1, stop_on_unknown=True))
    interpreter = next(e['sha256'] for e in entries if e['role'] == 'interpreter')
    external = dict(plan_sha256=digest(plan_raw), policy_sha256='e'*64, challenge='f'*64)
    manifest = canonical(dict(schema=provenance.SCHEMA, pins=pins, identity=identity,
                              interpreter_sha256=interpreter, **external,
                              files=sorted(entries, key=lambda e: e['path'])))
    p_args = dict(f.fixture.args, external=dict(external, manifest_sha256=digest(manifest)),
                  plan_raw=plan_raw, preflight_raw=preflight, pins=pins, identity=identity,
                  interpreter_sha256=interpreter, artifacts=artifacts,
                  signatures=sign(f, provenance, manifest))
    now = time.monotonic_ns()
    issue = canonical(dict(schema=ledger.SCHEMA, boot_id=identity['boot_id'],
                           issued_ns=now, expires_ns=now+5_000_000_000, **external))
    raw = canonical(dict(schema=ready.SCHEMA, manifest_sha256=digest(manifest),
                         issue_sha256=digest(issue), challenge=external['challenge'], pins=pins,
                         observation=observed, mapping=mapping))
    return issue, dict(raw=raw, ready_sha256=digest(raw), provenance_raw=manifest,
                       provenance_args=p_args, issue_sha256=digest(issue),
                       signatures=sign(f, ready, raw))


def sign(f, module, raw):
    """Use ephemeral test keys only."""
    return {r: k.sign(module.signed_message(raw, r)) for r, k in f.fixture.private.items()}


def runner_entry(raw):
    """Pin the fixed runner source."""
    return dict(path='runner.py', role='runner', bytes=len(raw), sha256=digest(raw))
