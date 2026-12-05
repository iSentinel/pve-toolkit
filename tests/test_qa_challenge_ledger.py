"""Test disposable local consume-once challenge semantics and refusals."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import qa_challenge_ledger as ledger
from qa_disposable_contract import canonical, digest


class ChallengeLedgerTests(unittest.TestCase):
    """Local writes are synthetic and can never enable execution."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)
        self.external = dict(challenge='a' * 64, plan_sha256='b' * 64,
                             policy_sha256='c' * 64, manifest_sha256='d' * 64)
        self.boot = 'e' * 32
        self.issue = dict(schema=ledger.SCHEMA, boot_id=self.boot,
                          issued_ns=10, expires_ns=20,
                          **{k: v for k, v in self.external.items()
                             if k != 'manifest_sha256'})
        self.target = self.root / (self.external['challenge'] + '.json')

    def consume(self, **kwargs):
        raw = canonical(self.issue)
        args = dict(issue_sha256=digest(raw), external=self.external,
                    boot_id=self.boot, now_ns=15)
        args.update(kwargs)
        result = ledger.consume_local(self.fd, raw, **args)
        for key, value in result.items():
            if key.endswith(('_verified', '_allowed')):
                self.assertIs(value, False)
        return result['state']

    def test_consumed_and_replayed(self):
        self.assertEqual(self.consume(), 'consumed-readback-held')
        before = self.target.stat()
        self.assertEqual(self.consume(), 'already-consumed-held')
        self.assertEqual(before.st_ino, self.target.stat().st_ino)
        self.assertEqual(before.st_mtime_ns, self.target.stat().st_mtime_ns)

    def test_manifest_conflict(self):
        self.assertEqual(self.consume(), 'consumed-readback-held')
        before = self.target.read_bytes()
        self.external['manifest_sha256'] = 'f' * 64
        self.assertEqual(self.consume(), 'existing-conflict-held')
        self.assertEqual(before, self.target.read_bytes())

    def test_pins_and_time(self):
        for kwargs in (dict(issue_sha256='0'*64), dict(boot_id='0'*32),
                       dict(now_ns=9), dict(now_ns=20), dict(now_ns=True),
                       dict(external={}), dict(now_ns=-1)):
            with self.subTest(kwargs=kwargs):
                self.assertEqual(self.consume(**kwargs), 'invalid-issuance-held')
                self.assertFalse(self.target.exists())

    def test_window_bound(self):
        self.issue['expires_ns'] = 10 + ledger.MAX_WINDOW_NS + 1
        self.assertEqual(self.consume(), 'invalid-issuance-held')
        self.assertFalse(self.target.exists())

    def test_parallel_consume(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            states = list(pool.map(lambda _: self.consume(), range(8)))
        self.assertEqual(states.count('consumed-readback-held'), 1)
        self.assertTrue(set(states) <= {'consumed-readback-held',
                                       'already-consumed-held',
                                       'existing-conflict-held', 'unknown-held'})

    def test_fsync_failure_keeps_reservation(self):
        with patch.object(ledger.os, 'fsync', side_effect=OSError('fault')):
            self.assertEqual(self.consume(), 'unknown-held')
        self.assertTrue(self.target.exists())
        self.assertEqual(self.consume(), 'already-consumed-held')

    def test_empty_reservation_is_not_retried(self):
        self.target.touch(mode=0o600)
        self.assertEqual(self.consume(), 'existing-conflict-held')
        self.assertEqual(self.target.read_bytes(), b'')

    def test_symlink(self):
        self.target.symlink_to('absent')
        self.assertEqual(self.consume(), 'existing-conflict-held')
        self.assertTrue(self.target.is_symlink())

    def test_hardlink(self):
        self.assertEqual(self.consume(), 'consumed-readback-held')
        os.link(self.target, self.root / 'alias')
        self.assertEqual(self.consume(), 'existing-conflict-held')

    def test_fifo(self):
        os.mkfifo(self.target, 0o600)
        self.assertEqual(self.consume(), 'existing-conflict-held')

    def test_insecure_store(self):
        self.root.chmod(0o755)
        self.assertEqual(self.consume(), 'invalid-store-held')
        self.assertFalse(self.target.exists())

    def test_expired_consumption_never_reopens(self):
        self.assertEqual(self.consume(), 'consumed-readback-held')
        self.assertEqual(self.consume(now_ns=20), 'invalid-issuance-held')
        self.issue.update(issued_ns=20, expires_ns=30)
        self.assertEqual(self.consume(now_ns=25), 'existing-conflict-held')

    def test_signed_composition(self):
        import qa_native_provenance as provenance
        from test_qa_native_provenance import ProvenanceTests

        fixture = ProvenanceTests('test_match')
        fixture.setUp()
        raw = canonical(fixture.row)
        args = fixture.args
        args['external']['manifest_sha256'] = digest(raw)
        args['signatures'] = {role: key.sign(provenance.signed_message(raw, role))
                              for role, key in fixture.private.items()}
        issue = canonical(dict(schema=ledger.SCHEMA, issued_ns=10,
                               expires_ns=20, boot_id=args['identity']['boot_id'],
                               **{k: v for k, v in args['external'].items()
                                  if k != 'manifest_sha256'}))
        kwargs = dict(issue_sha256=digest(issue), now_ns=15,
                      provenance_raw=raw, provenance_args=args)
        role = next(iter(args['signatures']))
        signature = args['signatures'][role]
        args['signatures'][role] = b'\0' * 64
        result = ledger.review_and_consume_local(self.fd, issue, **kwargs)
        self.assertEqual(result['state'], 'provenance-mismatch-held')
        self.assertEqual(list(self.root.iterdir()), [])
        args['signatures'][role] = signature
        for expected in ('consumed-readback-held', 'already-consumed-held'):
            result = ledger.review_and_consume_local(self.fd, issue, **kwargs)
            self.assertEqual(result['state'], expected)
            self.assertIs(result['execution_allowed'], False)
            self.assertIs(result['native_replay_verified'], False)

    def test_lost_create_response(self):
        original = ledger.os.open

        def lost(*args, **kwargs):
            fd = original(*args, **kwargs)
            os.close(fd)
            raise OSError('lost response after reservation')

        with patch.object(ledger.os, 'open', side_effect=lost):
            self.assertEqual(self.consume(), 'unknown-held')
        self.assertEqual(self.consume(), 'existing-conflict-held')
        self.assertEqual(self.target.read_bytes(), b'')
