"""Exercise narrow cleanup claims and fail-closed lifetime reconciliation."""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import qa_challenge_ledger as ledger
import qa_gate_phase as phase
import qa_gate_sequence as gate
import test_qa_gate_phase as fixtures


class CleanupTests(unittest.TestCase):
    """Keep all execution and resource-release authority withheld."""

    def setUp(self):
        self.f = fixtures.PhaseTests('test_ordered_readback')
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.store = self.f.store
        self.leaf = self.store.root / phase._cleanup_leaf(self.f.name)

    def record(self, reaped=True):
        """Persist one exact claim for the reservation's current prefix."""
        phase.record_cleanup(self.store.fd, self.f.name, self.f.payload, reaped)

    def state(self, expected):
        """Read back the claim without allowing execution or resource release."""
        result = phase.reconcile(self.store.fd, self.f.name, self.f.payload)
        self.assertEqual(result['cleanup_state'], expected)
        for key, value in result.items():
            if key.endswith(('_allowed', '_verified')):
                self.assertIs(value, False)

    def test_success_and_replay(self):
        result, writes = self.f.f.run_sequence()
        self.assertEqual((result['cleanup_record'], writes), ('recorded-held', 1))
        self.state('direct-reap-claim-held')
        before = self.leaf.read_bytes()
        self.assertEqual(self.f.f.run_sequence()[1], 0)
        self.assertEqual(self.leaf.read_bytes(), before)

    def test_uncertain_reap(self):
        result, writes = self.f.f.run_sequence(cleanup=False)
        self.assertEqual((result['state'], writes), ('cleanup-uncertain-held', 1))
        self.state('reap-uncertain-held')
        with self.assertRaises(ValueError):
            self.record(True)

    def test_reservation_only(self):
        self.f.reserve()
        self.state('not-recorded-held')
        self.record()
        self.state('direct-reap-claim-held')
        with self.assertRaises(ValueError):
            self.f.append('intent')

    def test_partial_delivery(self):
        _, writes = self.f.f.run_sequence(write=0)
        self.assertEqual(writes, 1)
        self.f.check('intent-only-held')
        self.state('direct-reap-claim-held')
        with self.assertRaises(ValueError):
            self.f.append('write-returned')

    def test_wrong_prefix(self):
        self.f.reserve()
        self.record()
        name, payload = phase._records(self.f.name, self.f.payload)[0]
        ledger._reserve(self.store.fd, name, payload)
        self.state('unknown-held')
        self.f.check('unknown-held')

    def test_invalid_claim_and_missing_reservation(self):
        with self.assertRaises((ValueError, OSError)):
            self.record()
        self.f.reserve()
        with self.assertRaises(ValueError):
            self.record(1)
        self.assertFalse(self.leaf.exists())

    def test_link_and_fifo_refusal(self):
        self.f.reserve()
        for kind in ('symlink', 'hardlink', 'fifo'):
            with self.subTest(kind=kind):
                if kind == 'symlink':
                    self.leaf.symlink_to(self.store.root / self.f.name)
                elif kind == 'hardlink':
                    os.link(self.store.root / self.f.name, self.leaf)
                else:
                    os.mkfifo(self.leaf, 0o600)
                self.state('unknown-held')
                with self.assertRaises(ValueError):
                    self.record()
                self.leaf.unlink()

    def test_cleanup_sync_failure(self):
        self.f.reserve()
        with patch.object(ledger.os, 'fsync', side_effect=OSError('fault')):
            with self.assertRaises(OSError):
                self.record()
        self.state('direct-reap-claim-held')
        with self.assertRaises(ValueError):
            self.record()

    def test_lost_cleanup_response(self):
        original = phase.record_cleanup

        def lose(*args):
            """Write the exact claim, then simulate a lost response."""
            original(*args)
            raise OSError('response lost')

        with patch.object(phase, 'record_cleanup', side_effect=lose):
            result, writes = self.f.f.run_sequence()
        self.assertEqual((result['cleanup_record'], writes), ('unknown-held', 1))
        self.state('direct-reap-claim-held')
        self.assertEqual(self.f.f.run_sequence()[1], 0)

    def test_abrupt_exit_after_cleanup_record(self):
        self.f.reserve()
        code = ('import os,sys; import qa_gate_phase as p; '
                'p.record_cleanup(int(sys.argv[1]),sys.argv[2],'
                'bytes.fromhex(sys.argv[3]),False); os._exit(72)')
        env = dict(os.environ, PYTHONPATH=str(Path(phase.__file__).parent))
        result = subprocess.run([sys.executable, '-B', '-c', code,
                                 str(self.store.fd), self.f.name,
                                 self.f.payload.hex()], env=env,
                                pass_fds=(self.store.fd,), timeout=5)
        self.assertEqual(result.returncode, 72)
        self.state('reap-uncertain-held')
        self.assertEqual(self.f.f.run_sequence()[1], 0)

    def test_corrupted_record(self):
        self.f.reserve()
        self.record()
        self.leaf.write_bytes(b'corrupted')
        self.state('unknown-held')
        with self.assertRaises(ValueError):
            self.f.append('intent')
