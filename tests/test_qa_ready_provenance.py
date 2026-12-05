"""Exercise held ready/provenance binding with ephemeral signature keys."""
import copy
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import qa_challenge_ledger as ledger
import qa_native_provenance as provenance
import qa_ready_provenance as ready
from qa_disposable_contract import canonical, digest
import test_qa_native_provenance as fixtures


class ReadyProvenanceTests(unittest.TestCase):
    """A matching supplied claim must never authorize native execution."""

    def setUp(self):
        fixture = fixtures.ProvenanceTests('test_match')
        fixture.setUp()
        self.fixture = fixture
        manifest = canonical(fixture.row)
        fixture.args['external']['manifest_sha256'] = digest(manifest)
        fixture.args['signatures'] = {
            r: k.sign(provenance.signed_message(manifest, r))
            for r, k in fixture.private.items()}
        self.issue = canonical(dict(schema=ledger.SCHEMA, issued_ns=10,
                                    expires_ns=20, boot_id='b' * 32,
                                    **{k: v for k, v in fixture.args['external'].items()
                                       if k != 'manifest_sha256'}))
        artifacts = fixture.args['artifacts']
        exe = (1, 2, stat.S_IFREG | 0o555, 0, 0, len(artifacts['bin/python']), 1, 1)
        dep = (1, 3, stat.S_IFREG | 0o444, 0, 0, len(artifacts['lib/dep.py']), 1, 1)
        self.sample = ((b'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb', 1, 10, 2, 11),
                       ((1, 1), (1, 2), (1, 3)), exe,
                       (('/bin/python', exe, digest(artifacts['bin/python'])),
                        ('/lib/dep.py', dep, digest(artifacts['lib/dep.py']))))
        self.row = dict(schema=ready.SCHEMA, manifest_sha256=digest(manifest),
                        issue_sha256=digest(self.issue), challenge=fixture.row['challenge'],
                        pins=copy.deepcopy(fixture.row['pins']),
                        observation=ready.observation(self.sample),
                        mapping={'/bin/python': 'bin/python', '/lib/dep.py': 'lib/dep.py'})
        self.args = dict(first=self.sample, second=self.sample, provenance_raw=manifest,
                         provenance_args=fixture.args, issue_sha256=digest(self.issue))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.fd = os.open(temp.name, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)

    def arguments(self):
        """Produce separately role-signed exact ready bytes for the test."""
        raw = canonical(self.row)
        return dict(raw=raw, ready_sha256=digest(raw), **self.args,
                    signatures={r: k.sign(ready.signed_message(raw, r))
                                for r, k in self.fixture.private.items()})

    def check(self, expected, *, consume=False, **changes):
        args = self.arguments()
        args.update(changes)
        if consume:
            result = ready.review_and_consume_local(self.fd, self.issue, now_ns=15, **args)
        else:
            result = ready.review(**args)
        self.assertEqual(result['state'], expected)
        for key, value in result.items():
            if key.endswith(('_verified', '_allowed')):
                self.assertIs(value, False)
        return result

    def test_match_and_replay(self):
        self.check('ready-claims-match-held')
        self.check('consumed-readback-held', consume=True)
        record = next(self.root.iterdir())
        before = record.read_bytes()
        self.check('already-consumed-held', consume=True)
        self.assertEqual(record.read_bytes(), before)

    def test_drift(self):
        identity, scope, exe, rows = self.sample
        for other in ((identity[:-1] + (12,), scope, exe, rows),
                      (identity, ((1, 9), *scope[1:]), exe, rows),
                      (identity, scope, exe, rows[:-1])):
            with self.subTest(other=other):
                self.check('observation-drift-held', consume=True, second=other)
                self.assertEqual(list(self.root.iterdir()), [])

    def test_binding_fields(self):
        for key in ('manifest_sha256', 'issue_sha256', 'challenge', 'pins', 'observation'):
            with self.subTest(key=key):
                saved = self.row[key]
                self.row[key] = None
                self.check('ready-mismatch-held', consume=True)
                self.assertEqual(list(self.root.iterdir()), [])
                self.row[key] = saved

    def test_mapping(self):
        for mapping in ({}, {'/bin/python': 'runner.py', '/lib/dep.py': 'lib/dep.py'},
                        {'/bin/python': 'bin/python', '/lib/dep.py': 'bin/python'},
                        {'/bin/python': 'bin/python', '/lib/dep.py': 'missing'}):
            with self.subTest(mapping=mapping):
                self.row['mapping'] = mapping
                self.check('ready-mismatch-held')

    def test_pinned_digest_and_signatures(self):
        self.check('ready-mismatch-held', ready_sha256='0' * 64)
        self.check('signature-mismatch-held', signatures=self.fixture.args['signatures'])
        args = self.arguments()
        self.check('signature-mismatch-held', signatures=dict(
            operator=args['signatures']['reviewer'], reviewer=args['signatures']['operator']))

    def test_boot_mismatch(self):
        identity, scope, exe, rows = self.sample
        other = ((b'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa', *identity[1:]), scope, exe, rows)
        self.row['observation'] = ready.observation(other)
        self.check('ready-mismatch-held', first=other, second=other)

    def test_mapped_metadata_and_alias(self):
        identity, scope, exe, rows = self.sample
        for changed in (rows + (('/z', exe, rows[0][2]),),
                        (('/bin/python', exe[:-1] + (99,), rows[0][2]), rows[1]),
                        (('/bin/python', exe, 'bad'), rows[1]),
                        tuple(reversed(rows))):
            with self.subTest(changed=changed):
                with self.assertRaises(ValueError):
                    ready.observation((identity, scope, exe, changed))

    def test_changed_file_bytes_even_when_resigned(self):
        identity, scope, exe, rows = self.sample
        other = (identity, scope, exe, (rows[0], (*rows[1][:2], '0' * 64)))
        self.row['observation'] = ready.observation(other)
        self.check('ready-mismatch-held', first=other, second=other)

    def test_conflicting_incarnation(self):
        self.check('consumed-readback-held', consume=True)
        identity, scope, exe, rows = self.sample
        other = (identity[:-1] + (12,), scope, exe, rows)
        self.row['observation'] = ready.observation(other)
        self.check('existing-conflict-held', consume=True, first=other, second=other)

    def test_legacy_reservation_conflicts(self):
        result = ledger.review_and_consume_local(
            self.fd, self.issue, issue_sha256=digest(self.issue), now_ns=15,
            provenance_raw=self.args['provenance_raw'], provenance_args=self.fixture.args)
        self.assertEqual(result['state'], 'consumed-readback-held')
        self.check('existing-conflict-held', consume=True)

    def test_expired_and_uncertain(self):
        args = self.arguments()
        result = ready.review_and_consume_local(self.fd, self.issue, now_ns=20, **args)
        self.assertEqual(result['state'], 'invalid-issuance-held')
        self.assertEqual(list(self.root.iterdir()), [])
        with patch.object(ledger.os, 'fsync', side_effect=OSError('private fault')):
            self.check('unknown-held', consume=True)
        self.check('already-consumed-held', consume=True)

    def test_actual_local_sample_projection(self):
        import qa_child_ready as child
        import subprocess
        import sys
        import time
        deadline = time.monotonic() + child.BUDGET
        proc = subprocess.Popen([sys.executable, '-I', '-S', '-B', '-c', child.CHILD],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, close_fds=True, env={'LC_ALL': 'C'})
        try:
            child._byte(proc, b'R', deadline)
            first = child._sample(proc, deadline)
            self.assertEqual(ready.observation(first),
                             ready.observation(child._sample(proc, deadline)))
            self.assertGreater(len(ready.observation(first)['files']), 0)
            # The test never sends the gate: it only observes and reaps.
        finally:
            self.assertTrue(child._reap(proc))
