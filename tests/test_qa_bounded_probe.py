"""Exercise read-only QA capture with disposable Python children only."""
import sys
import time
import unittest
from unittest.mock import patch

from test_qa_migration_boundary import READINESS as readiness


class BoundedProbeTests(unittest.TestCase):
    """Prove bounded read and strict decoding, not native containment."""

    def capture(self, code, limit=64, seconds=2):
        """Run a local synthetic child, never PVE or hardware tools."""
        return readiness._capture_probe(
            [sys.executable, '-c', code], time.monotonic() + seconds, limit)

    def test_exact_limit_and_stderr(self):
        self.assertEqual(self.capture(
            "import sys; sys.stderr.write('x'*1000000); print('[]', end='')",
            limit=2), b'[]')

    def test_overflow(self):
        with self.assertRaises(ValueError):
            self.capture("print('x'*1000000)")

    def test_timeout(self):
        with self.assertRaises(TimeoutError):
            self.capture('import time; time.sleep(10)', seconds=0.1)

    def test_nonzero(self):
        with self.assertRaisesRegex(ValueError, '^Preparation probe command failed$'):
            self.capture("print('sensitive'); raise SystemExit(1)")

    def test_denied_routes_never_spawn(self):
        for argv in (['pvesh', 'set', '/nodes/a/qemu'],
                     ['pvesh', 'get', '/nodes/a/../san/luns',
                      '--output-format', 'json'],
                     ['pve-toolkit-sriovctl', 'apply'],
                     ['pve-toolkit-sriovctl', 'status', '--extra']):
            with self.subTest(argv=argv), patch.object(
                    readiness, '_capture_probe') as capture:
                with self.assertRaises(ValueError):
                    readiness.probe(argv, time.monotonic() + 8)
                capture.assert_not_called()

    def test_strict_response_and_redaction(self):
        for raw in (b'{"a":{"b":1,"b":2}}', b'{"a":NaN}',
                    b'{"a":1e999}', b'"sensitive"', b'\xff',
                    b'[' + b'0,'*4096 + b'0]'):
            with self.subTest(raw=raw[:20]), patch.object(
                    readiness, '_capture_probe', return_value=raw):
                with self.assertRaisesRegex(RuntimeError,
                                            '^Preparation probe unavailable or invalid$'):
                    readiness.probe(['pve-toolkit-sriovctl', 'status'],
                                    time.monotonic() + 8)

    def test_valid_and_late_response(self):
        with patch.object(readiness, '_capture_probe', return_value=b'[]'):
            self.assertEqual(readiness.probe(
                ['pve-toolkit-sriovctl', 'status'], time.monotonic() + 8), [])
            with self.assertRaises(RuntimeError):
                readiness.probe(['pve-toolkit-sriovctl', 'status'],
                                time.monotonic() - 1)

    def test_spawn_error_redaction(self):
        with patch.object(readiness, '_capture_probe',
                          side_effect=OSError('sensitive path')):
            with self.assertRaisesRegex(RuntimeError,
                                        '^Preparation probe unavailable or invalid$'):
                readiness.probe(['pve-toolkit-sriovctl', 'status'],
                                time.monotonic() + 8)
