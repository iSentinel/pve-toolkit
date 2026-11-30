"""Test direct Core entry-point refusal without touching host files or services."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / 'source/pve9/pve-toolkit-core/usr/share/pve-toolkit'
WRAPPER = ROOT / 'source/pve9/pve-toolkit-core/usr/sbin/pve-toolkit-pve-refresh'


def load(name: str):
    """Load a private helper by its explicit path."""
    spec = importlib.util.spec_from_file_location(name, CORE / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CoreIntegrationAdmissionTests(unittest.TestCase):
    """Confirm refusal before any integration or queue operations."""

    def test_direct_integration_refusal(self):
        module = load('integration')
        with patch.object(module, '_integration_lock') as lock, \
                patch.object(module, 'verify_installed') as verify:
            for action in ('install', 'verify', 'remove', 'rollback'):
                with patch.object(sys, 'argv', ['integration.py', action]):
                    with self.assertRaises(SystemExit) as error:
                        module.main()
                    self.assertEqual(error.exception.code, 2)
            lock.assert_not_called()
            verify.assert_not_called()

    def test_direct_deferred_refusal(self):
        module = load('deferred_refresh')
        with patch.object(module, 'worker') as worker, \
                patch.object(module, 'request') as request, \
                patch.object(module, 'status') as status, \
                patch.object(module, 'suite_tasks_busy') as tasks:
            for args in (['--worker'], ['--status'], ['--check-jobs'], ['pveproxy.service']):
                with patch.object(sys, 'argv', ['deferred_refresh.py', *args]):
                    with self.assertRaises(SystemExit) as error:
                        module.main()
                    self.assertEqual(error.exception.code, 2)
            for mock in (worker, request, status, tasks):
                mock.assert_not_called()

    def test_wrapper_does_not_dispatch_host_helper(self):
        for args in ([], ['--status'], ['--dry-run'], ['--no-restart'], ['--help', '--status']):
            result = subprocess.run(['/bin/sh', str(WRAPPER), *args],
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 2)
            self.assertIn('not qualified', result.stderr)
        self.assertEqual(subprocess.run(['/bin/sh', str(WRAPPER), '--help'],
                                       capture_output=True, timeout=5).returncode, 0)

    def test_installer_task_helper_matches_core(self):
        self.assertEqual((ROOT / 'installer/standard/check-suite-tasks.py').read_bytes(),
                         (CORE / 'deferred_refresh.py').read_bytes())

    def test_python_help(self):
        for path in (CORE / 'integration.py', CORE / 'deferred_refresh.py',
                     ROOT / 'installer/standard/check-suite-tasks.py'):
            result = subprocess.run([sys.executable, str(path), '--help'],
                                    capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
