"""Check create-only phase evidence and conservative crash reconciliation."""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import qa_gate_phase as phase
import qa_gate_sequence as gate
import qa_challenge_ledger as ledger
import qa_ready_provenance as ready
import test_qa_gate_sequence as fixtures
from qa_disposable_contract import canonical


class PhaseTests(unittest.TestCase):
    """Use actual local phase files with bound signed fixture reservations."""

    def setUp(self):
        self.f = fixtures.GateSequenceTests('test_match_and_replay')
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.store = self.f.f
        self.args = self.store.arguments()
        self.name, self.payload = gate._receipt(self.store.issue, self.args, 15)

    def reserve(self):
        """Create the signed reservation before phase recording."""
        result = ready.review_and_consume_local(self.store.fd, self.store.issue,
                                               now_ns=15, **self.args)
        self.assertEqual(result['state'], 'consumed-readback-held')

    def check(self, expected):
        """Check held diagnostic and all false authority flags."""
        result = phase.reconcile(self.store.fd, self.name, self.payload)
        self.assertEqual(result['state'], expected)
        for key, value in result.items():
            if key.endswith(('_allowed', '_verified')):
                self.assertIs(value, False)

    def append(self, label):
        """Append the exact next phase."""
        phase.record(self.store.fd, self.name, self.payload, label)

    def test_ordered_readback(self):
        self.check('unknown-held')
        self.reserve()
        self.check('reservation-only-held')
        for label, expected in zip(phase.PHASES, ('intent-only-held',
                'write-returned-held', 'terminal-claim-held')):
            self.append(label)
            self.check(expected)

    def test_order_and_replay(self):
        self.reserve()
        with self.assertRaises(ValueError):
            self.append('write-returned')
        self.append('intent')
        with self.assertRaises(ValueError):
            self.append('intent')
        self.check('intent-only-held')

    def test_gap_or_conflict(self):
        self.reserve()
        name, payload = phase._records(self.name, self.payload)[1]
        self.assertEqual(ledger._reserve(self.store.fd, name, payload),
                         'consumed-readback-held')
        self.check('unknown-held')
        with self.assertRaises(ValueError):
            self.append('intent')

    def test_aliases_and_special_files(self):
        self.reserve()
        leaf = self.store.root / phase._records(self.name, self.payload)[0][0]
        for kind in ('symlink', 'hardlink', 'fifo'):
            with self.subTest(kind=kind):
                target = self.store.root / self.name
                if kind == 'symlink':
                    leaf.symlink_to(target)
                elif kind == 'hardlink':
                    os.link(target, leaf)
                else:
                    os.mkfifo(leaf, 0o600)
                self.check('unknown-held')
                leaf.unlink()

    def test_reservation_substitution(self):
        self.reserve()
        altered = dict(self.args, raw=canonical({'other': True}))
        _, payload = gate._receipt(self.store.issue, altered, 15)
        self.assertEqual(phase.reconcile(self.store.fd, self.name, payload)['state'],
                         'unknown-held')

    def test_sync_failure_and_replay(self):
        self.reserve()
        with patch.object(ledger.os, 'fsync', side_effect=OSError('fault')):
            with self.assertRaises(OSError):
                self.append('intent')
        self.check('intent-only-held')
        with self.assertRaises(ValueError):
            self.append('intent')

    def test_child_exit_after_intent(self):
        self.reserve()
        code = ('import os,sys; import qa_gate_phase as p; '
                'p.record(int(sys.argv[1]),sys.argv[2],bytes.fromhex(sys.argv[3]),'
                '"intent"); os._exit(71)')
        env = dict(os.environ, PYTHONPATH=str(Path(phase.__file__).parent))
        result = subprocess.run([sys.executable, '-B', '-c', code,
                                 str(self.store.fd), self.name, self.payload.hex()],
                                env=env, pass_fds=(self.store.fd,), timeout=5)
        self.assertEqual(result.returncode, 71)
        self.check('intent-only-held')
        self.assertEqual(self.f.run_sequence()[1], 0)

    def test_sequence_short_write(self):
        result, writes = self.f.run_sequence(write=0)
        self.assertEqual((result['state'], writes), ('delivery-uncertain-held', 1))
        self.check('intent-only-held')
        self.assertEqual(self.f.run_sequence()[1], 0)

    def test_sequence_ack_failure(self):
        result, writes = self.f.run_sequence(ack=TimeoutError())
        self.assertEqual((result['state'], writes), ('acknowledgement-uncertain-held', 1))
        self.check('write-returned-held')
        self.assertEqual(self.f.run_sequence()[1], 0)

    def test_sequence_phase_failure(self):
        original = phase.record

        def fail_intent(*args):
            """Lose the response after the intent has been written."""
            original(*args)
            raise OSError('lost response')
        with patch.object(phase, 'record', side_effect=fail_intent):
            result, writes = self.f.run_sequence()
        self.assertEqual((result['state'], writes), ('reserved-no-gate-held', 0))
        self.check('intent-only-held')
        self.assertEqual(self.f.run_sequence()[1], 0)

    def test_sequence_terminal(self):
        result, writes = self.f.run_sequence()
        self.assertEqual((result['state'], writes), ('local-sequence-match-held', 1))
        self.check('terminal-claim-held')

    def test_terminal_record_response_lost(self):
        original = phase.record

        def fail_terminal(*args):
            """Simulate loss of response after actual terminal record creation."""
            original(*args)
            if args[-1] == 'terminal-match':
                raise OSError('lost response')

        with patch.object(phase, 'record', side_effect=fail_terminal):
            result, writes = self.f.run_sequence()
        self.assertEqual(writes, 1)
        self.assertEqual(result['state'], 'acknowledgement-uncertain-held')
        self.check('terminal-claim-held')
        self.assertEqual(self.f.run_sequence()[1], 0)

    def test_conflicting_phase_bytes(self):
        self.reserve()
        self.append('intent')
        leaf = self.store.root / phase._records(self.name, self.payload)[0][0]
        leaf.write_bytes(b'corrupted')
        self.check('unknown-held')
        with self.assertRaises(ValueError):
            self.append('write-returned')
