"""Exercise the fixed local ready protocol and adverse observations."""
import unittest
from unittest.mock import patch

import qa_child_ready as ready


class ChildReadyTests(unittest.TestCase):
    """No native workloads or arbitrary subprocess inputs are admitted."""

    def test_real_child(self):
        row = ready.exercise()
        self.assertEqual(row['state'], 'local-ready-match-held', row)
        self.assertGreater(row['observed_mapped_files'], 0)
        self.assertTrue(row['direct_child_reaped'])
        for key, value in row.items():
            if key.endswith(('_verified', '_allowed')):
                self.assertIs(value, False)

    def test_sample_drift(self):
        with patch.object(ready, '_sample', side_effect=[(1,), (2,)]), \
                patch.object(ready.os, 'write') as release:
            row = ready.exercise()
        release.assert_not_called()
        self.assertEqual(row['state'], 'unavailable-held')
        self.assertTrue(row['direct_child_reaped'])

    def test_failed_observation(self):
        for error in (ValueError('private path'), OSError('private path'),
                      OverflowError('private path'), TimeoutError('private path')):
            with self.subTest(error=type(error).__name__), \
                    patch.object(ready, '_sample', side_effect=error), \
                    patch.object(ready.os, 'write') as release:
                row = ready.exercise()
                release.assert_not_called()
                self.assertTrue(row['direct_child_reaped'])
                self.assertNotIn('private path', str(row))
                self.assertEqual(row['observed_mapped_files'], 0)

    def test_late_ready(self):
        with patch.object(ready, 'BUDGET', 0):
            row = ready.exercise()
        self.assertEqual(row['state'], 'deadline-held')
        self.assertTrue(row['direct_child_reaped'])

    def test_bad_protocol(self):
        with patch.object(ready, 'CHILD', "print('wrong', flush=True)"), \
                patch.object(ready, '_sample') as sample:
            row = ready.exercise()
        sample.assert_not_called()
        self.assertEqual(row['state'], 'unavailable-held')
        self.assertTrue(row['direct_child_reaped'])

    def test_eof_before_ready(self):
        with patch.object(ready, 'CHILD', 'pass'):
            row = ready.exercise()
        self.assertEqual(row['state'], 'unavailable-held')
        self.assertTrue(row['direct_child_reaped'])

    def test_missing_ack(self):
        with patch.object(ready, 'CHILD', ready.CHILD.replace(
                "os.write(1, b'D')", 'pass')):
            row = ready.exercise()
        self.assertEqual(row['state'], 'unavailable-held')
        self.assertTrue(row['direct_child_reaped'])

    def test_extra_ack_output(self):
        with patch.object(ready, 'CHILD', ready.CHILD.replace(
                "os.write(1, b'D')", "os.write(1, b'DX')")):
            row = ready.exercise()
        self.assertEqual(row['state'], 'unavailable-held')
        self.assertTrue(row['direct_child_reaped'])

    def test_scope_mismatch(self):
        with patch.object(ready, '_scope', side_effect=[(1,), (2,)]):
            row = ready.exercise()
        self.assertEqual(row['state'], 'unavailable-held')
        self.assertTrue(row['direct_child_reaped'])

    def test_no_spawn(self):
        with patch.object(ready.subprocess, 'Popen', side_effect=OSError('x')):
            row = ready.exercise()
        self.assertEqual(row['state'], 'unavailable-held')
        self.assertFalse(row['direct_child_reaped'])
