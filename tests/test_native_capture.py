"""Real subprocess capture tests, using only disposable Python children."""
import subprocess
import sys
import unittest
from unittest.mock import patch

from tools import pve_toolkit_native_capture as capture
from tools import storage_node_observation as storage


class NativeCaptureTests(unittest.TestCase):
    """No PVE command, network or device access is required."""

    def child(self, code, **kwargs):
        return capture.capture_json([sys.executable, '-c', code], **kwargs)

    def test_valid_json(self):
        self.assertEqual(self.child("print('[{\"x\": 1}]')"), [{'x': 1}])

    def test_duplicate_nested_keys(self):
        with self.assertRaises(ValueError):
            capture.decode_json(b'[{"a":{"x":1,"x":2}}]')

    def test_nonfinite_and_bad_encoding(self):
        for raw in (b'NaN', b'Infinity', b'-Infinity', b'1e999', b'"\xff"'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                capture.decode_json(raw)

    def test_output_limit(self):
        with self.assertRaises(ValueError):
            self.child("import sys; sys.stdout.write('x' * 1000000)", limit=64)

    def test_exact_limit(self):
        self.assertEqual(self.child("print('[]', end='')", limit=2), [])

    def test_timeout(self):
        with self.assertRaises((TimeoutError, subprocess.TimeoutExpired)):
            self.child('import time; time.sleep(10)', timeout=0.1)

    def test_child_nonzero(self):
        with self.assertRaises(ValueError):
            self.child("print('[]'); raise SystemExit(1)")

    def test_stderr_discarded(self):
        self.assertEqual(self.child("import sys; sys.stderr.write('x'*1000000); print('[]')"), [])

    def test_invalid_route_never_dispatches(self):
        with patch.object(storage, 'capture_json') as call:
            with self.assertRaises(ValueError):
                storage.read_list('/nodes/a/../storage')
            call.assert_not_called()

    def test_large_list_rejected(self):
        with patch.object(storage, 'capture_json', return_value=[{}] * 4097):
            self.assertIsNone(storage.read_list('/nodes'))
