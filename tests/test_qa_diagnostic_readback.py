"""Exercise the local artifact reader using real temporary files."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_qa_diagnostic_consumer import inputs
import qa_diagnostic_readback as reader


class ReadbackTests(unittest.TestCase):
    """No product runtime, remote access or live runner dependency."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pins = self.write()

    def write(self, **kwargs):
        pins, first, _ = inputs(**kwargs)
        for key, raw in first.items():
            (self.root / (key + '.json')).write_bytes(raw)
        return pins

    def review(self, root=None, pins=None):
        return reader.review(str(self.root if root is None else root),
                             **(self.pins if pins is None else pins))

    def assert_held(self, result):
        self.assertEqual(result['state'], 'diagnostic-local-acquisition-held')
        self.assertFalse(result['local_readback_matched'])

    def test_match(self):
        result = self.review()
        self.assertEqual(result['state'], reader.MATCH)
        self.assertTrue(result['local_readback_matched'])
        for key, value in result.items():
            if key.endswith(('_allowed', '_verified', '_authenticated', '_authority')):
                self.assertIs(value, False, key)

    def test_partial_and_uncertain(self):
        for fields, state in (
                ({'diagnostic': 'EVIDENCE_HOLD'}, 'diagnostic-incomplete-held'),
                ({'status': 'PERSISTENCE_UNCERTAIN'}, 'diagnostic-persistence-unconfirmed-held'),
                ({'cleanup': 'UNCERTAIN'}, 'diagnostic-cleanup-unconfirmed-held')):
            with self.subTest(fields=fields):
                result = self.review(pins=self.write(**fields))
                self.assertEqual(result['state'], state)
                self.assertTrue(result['local_readback_matched'])

    def test_bad_pin_no_file_access(self):
        with patch.object(reader.os, 'open', side_effect=AssertionError('I/O')):
            result = self.review(pins=dict(context_sha256='bad', receipt_sha256='x'))
        self.assertEqual(result['state'], 'diagnostic-pins-invalid-held')

    def test_foreign_pin(self):
        result = self.review(pins=dict(self.pins, receipt_sha256='0' * 64))
        self.assertEqual(result['state'], 'diagnostic-receipt-foreign-held')

    def test_missing(self):
        (self.root / 'report.json').unlink()
        self.assert_held(self.review())

    def test_symlink_file(self):
        target = self.root / 'report.json'
        other = self.root / 'other.json'
        target.rename(other)
        target.symlink_to(other)
        self.assert_held(self.review())

    def test_symlink_directory(self):
        link = self.root / 'link'
        link.symlink_to(self.root, target_is_directory=True)
        for path in (str(link), str(link) + '/', str(link) + '/.'):
            with self.subTest(path=path):
                self.assert_held(self.review(root=path))

    def test_hardlink(self):
        os.link(self.root / 'report.json', self.root / 'alias')
        self.assert_held(self.review())

    def test_fifo(self):
        target = self.root / 'report.json'
        target.unlink()
        os.mkfifo(target)
        self.assert_held(self.review())

    def test_bounds(self):
        for size in (0, reader.MAX_REPORT + 1):
            with self.subTest(size=size):
                (self.root / 'report.json').write_bytes(b'x' * size)
                self.assert_held(self.review())

    def test_equal_byte_replacement(self):
        original = reader._sample
        count = 0

        def replace(fd):
            nonlocal count
            sample = original(fd)
            count += 1
            if count == 1:
                target = self.root / 'report.json'
                new = self.root / 'new'
                new.write_bytes(target.read_bytes())
                new.replace(target)
            return sample

        with patch.object(reader, '_sample', side_effect=replace):
            self.assert_held(self.review())

    def test_pair_mutation(self):
        original = reader._read

        def change(fd, name, limit):
            result = original(fd, name, limit)
            if name == 'report.json':
                target = self.root / 'receipt.json'
                target.write_bytes(target.read_bytes() + b' ')
            return result

        with patch.object(reader, '_read', side_effect=change):
            self.assert_held(self.review())

    def test_tampered_report(self):
        (self.root / 'report.json').write_bytes(b'{}')
        self.assertEqual(self.review()['state'], 'diagnostic-report-invalid-held')

    def test_cli_status(self):
        args = [str(self.root), '--context-sha256', self.pins['context_sha256'],
                '--receipt-sha256', self.pins['receipt_sha256']]
        for expected in (0, 1):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(reader.main(args), expected)
            result = json.loads(out.getvalue())
            self.assertFalse(result['execution_authority'])
            (self.root / 'report.json').write_bytes(b'{}')


if __name__ == '__main__':
    unittest.main()
