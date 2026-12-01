"""Ensure standalone legacy recovery and publication refuse before I/O."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
TOOLS = next(ROOT.glob('addons/qa/*/usr/share/pve-toolkit-addon-qa/'
                       'qualification/tools'))


def load(name):
    """Load an installed helper directly from its candidate source."""
    spec = importlib.util.spec_from_file_location(name, TOOLS / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StandaloneHoldTests(unittest.TestCase):
    """No approval claim bypasses the standalone HOLD."""

    def test_direct_recovery_refuses(self):
        module = load('qa_recover_reservation')
        with patch.object(Path, 'open') as opened, \
                patch.object(Path, 'mkdir') as mkdir, \
                patch('subprocess.Popen') as spawn:
            with self.assertRaisesRegex(RuntimeError, 'held'):
                module.recover('a' * 32, 'b' * 32, 'c' * 32, 'REFUSE ' + 'c' * 32)
        for operation in (opened, mkdir, spawn):
            operation.assert_not_called()

    def test_python_cli_refuses_both_paths(self):
        args = ['--campaign', 'a' * 32, '--round', 'b' * 32,
                '--job', 'c' * 32, '--confirmation', 'REFUSE ' + 'c' * 32]
        for suffix in ([], ['--inside-lock']):
            with self.subTest(suffix=suffix):
                result = subprocess.run(
                    [sys.executable, str(TOOLS / 'qa_recover_reservation.py'),
                     *args, *suffix], capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 1)
                self.assertFalse(json.loads(result.stdout)['ok'])
                self.assertIn('held', result.stdout)

    def test_perl_cli_does_not_require_pve(self):
        for payload in ('{}', json.dumps({'campaign': 'a' * 32,
                                          'round': 'b' * 32, 'job': 'c' * 32,
                                          'confirmation': 'REFUSE ' + 'c' * 32})):
            with self.subTest(payload=payload):
                result = subprocess.run(
                    ['perl', str(TOOLS / 'qa_recover_reservation.pl'), payload],
                    capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 1)
                self.assertIn('held', result.stderr)
                self.assertEqual(result.stdout, '')

    def test_direct_upload_refuses_before_read_or_network(self):
        module = load('publish_gitlab_package')
        with patch.object(Path, 'read_bytes') as read, \
                patch('urllib.request.urlopen') as request:
            with self.assertRaisesRegex(RuntimeError, 'held'):
                module.upload(Path('/unused'), 'https://invalid.example',
                              'project', 'dummy', 'package', '0.1.0')
        read.assert_not_called()
        request.assert_not_called()

    def test_upload_cli_refuses_missing_file(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'missing.deb'
            result = subprocess.run(
                [sys.executable, str(TOOLS / 'publish_gitlab_package.py'),
                 str(path), '--version', '0.1.0'], capture_output=True,
                text=True, timeout=5)
            self.assertEqual(result.returncode, 1)
            self.assertIn('held', result.stderr)
            self.assertFalse(path.exists())

    def test_help_remains_available(self):
        for interpreter, name in ((sys.executable, 'qa_recover_reservation.py'),
                                  ('perl', 'qa_recover_reservation.pl'),
                                  (sys.executable, 'publish_gitlab_package.py')):
            with self.subTest(name=name):
                result = subprocess.run([interpreter, str(TOOLS / name), '-h'],
                                        capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0)
                self.assertTrue(result.stdout)
