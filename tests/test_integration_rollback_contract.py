"""Exercise the held rollback model with synthetic bytes only."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import integration_rollback_contract as contract


class RollbackContractTests(unittest.TestCase):
    """No actual PVE anchor is opened, replaced or removed."""

    def setUp(self):
        self.paths = list(contract.ANCHORS)
        self.backups = {copy: f'original {i}'.encode()
                        for i, (_, copy) in enumerate(contract.ANCHORS.values())}
        self.candidates = {p: f'candidate {i}'.encode()
                           for i, p in enumerate(self.paths)}
        self.manifest = {'schema': contract.SCHEMA, 'files': [
            {'path': p, 'copy': copy,
             'original_sha256': contract.digest(self.backups[copy]),
             'candidate_sha256': contract.digest(self.candidates[p])}
            for p, (_, copy) in contract.ANCHORS.items()]}
        self.initial = {p: self.observation(self.candidates[p], i + 1)
                        for i, p in enumerate(self.paths)}
        self.final = {p: row.copy() for p, row in self.initial.items()}

    @staticmethod
    def observation(data, ino):
        return dict(data=data, dev=1, ino=ino, directory_dev=1,
                    directory_ino=100, mode=0o100644, uid=0, gid=0,
                    mtime_ns=10, ctime_ns=11)

    def review(self):
        raw = json.dumps(self.manifest, sort_keys=True,
                         separators=(',', ':')).encode('ascii')
        return contract.review(raw, contract.digest(raw), self.backups,
                               self.candidates, self.initial, self.final)

    def test_candidate_matches_never_authorize(self):
        report = self.review()
        self.assertTrue(report['all_matches_observed'])
        self.assertEqual(set(report['anchors'].values()), {'candidate-match-held'})
        for key in ('rollback_allowed', 'apply_allowed', 'cleanup_allowed',
                    'source_authenticated', 'freshness_verified',
                    'writer_exclusion_verified'):
            self.assertFalse(report[key])
        self.assertNotIn('candidate 0', json.dumps(report))

    def test_mixed_original_and_candidate(self):
        p = self.paths[0]
        self.initial[p]['data'] = self.final[p]['data'] = self.backups['0.bak']
        self.assertEqual(self.review()['anchors'][p], 'original-match-held')

    def test_foreign_content(self):
        p = self.paths[0]
        self.initial[p]['data'] = self.final[p]['data'] = b'foreign'
        report = self.review()
        self.assertEqual(report['anchors'][p], 'foreign-held')
        self.assertFalse(report['all_matches_observed'])

    def test_metadata_drift_even_same_bytes(self):
        p = self.paths[0]
        for key in ('ino', 'dev', 'directory_ino', 'directory_dev', 'mtime_ns',
                    'ctime_ns', 'uid', 'gid', 'mode'):
            with self.subTest(key=key):
                self.final[p] = self.initial[p].copy()
                self.final[p][key] += 1
                self.assertEqual(self.review()['anchors'][p], 'changed-held')

    def test_unknown_observation(self):
        p = self.paths[0]
        for value in (None, {}, self.observation(b'x', 0),
                      dict(self.initial[p], mode=0o120777),
                      dict(self.initial[p], ino=True)):
            with self.subTest(value=value):
                self.final[p] = value
                self.assertEqual(self.review()['anchors'][p], 'unknown-held')

    def test_backup_and_candidate_tampering(self):
        p = self.paths[0]
        self.backups['0.bak'] += b'!'
        with self.assertRaises(ValueError):
            self.review()
        self.backups['0.bak'] = b'original 0'
        self.candidates[p] += b'!'
        with self.assertRaises(ValueError):
            self.review()

    def test_allowlist_and_copy_identity(self):
        row = self.manifest['files'][0]
        original = row.copy()
        for key, value in (('path', '/etc/passwd'), ('copy', '../0.bak'),
                           ('copy', '1.bak'), ('original_sha256', 'A' * 64)):
            with self.subTest(key=key, value=value):
                row.update(original)
                row[key] = value
                with self.assertRaises(ValueError):
                    self.review()

    def test_incomplete_or_foreign_scope(self):
        self.final.pop(self.paths[0])
        with self.assertRaises(ValueError):
            self.review()
        self.final[self.paths[0]] = self.initial[self.paths[0]]
        self.final['/foreign'] = None
        with self.assertRaises(ValueError):
            self.review()

    def test_digest_duplicate_and_noncanonical(self):
        raw = json.dumps(self.manifest, sort_keys=True,
                         separators=(',', ':')).encode('ascii')
        with self.assertRaises(ValueError):
            contract.decode_manifest(raw, '0' * 64)
        for value in (raw + b'\n', b'{"schema":0,' + raw[1:],
                      b'x' * (contract.MAX_MANIFEST + 1), b'\xff'):
            with self.subTest(length=len(value)), self.assertRaises(ValueError):
                contract.decode_manifest(value, contract.digest(value))

    def test_oversize_evidence(self):
        p = self.paths[0]
        limit = contract.ANCHORS[p][0]
        self.final[p] = self.observation(b'x' * (limit + 1), 1)
        self.assertEqual(self.review()['anchors'][p], 'unknown-held')
