"""Test the Core refresh entry points without touching host files or services."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / 'source/pve9/pve-toolkit-core/usr/share/pve-toolkit'
WRAPPER = ROOT / 'source/pve9/pve-toolkit-core/usr/sbin/pve-toolkit-pve-refresh'

# Stand-in for integration.py and deferred_refresh.py: it only records its
# arguments, one line per call, in the file named by RECORD.
RECORDER = ('import json, os, sys\n'
            'with open(os.environ["RECORD"], "a") as handle:\n'
            '    call = [os.path.basename(sys.argv[0])] + sys.argv[1:]\n'
            '    handle.write(json.dumps(call) + "\\n")\n')


def load(name: str):
    """Load a private helper by its explicit path."""
    spec = importlib.util.spec_from_file_location(name, CORE / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class IntegrationMainTests(unittest.TestCase):
    """integration.py runs the chosen action under its lock."""

    def setUp(self):
        self.module = load('integration')

    def run_main(self, action, **actions):
        """Run main() with fake actions and return (exit code, status calls)."""
        fakes = {name: actions.get(name, lambda: None) for name in self.module.ACTIONS}
        with patch.dict(self.module.ACTIONS, fakes), \
                patch.object(self.module, '_integration_lock') as lock, \
                patch.object(self.module, 'record_integration_status') as record, \
                patch.object(sys, 'argv', ['integration.py', action]):
            code = self.module.main()
        lock.assert_called_once_with()
        return code, record.call_args_list

    def test_install_records_success(self):
        code, calls = self.run_main('install')
        self.assertEqual(code, 0)
        self.assertEqual(calls[0].args, (True,))

    def test_install_failure_is_recorded(self):
        def broken():
            raise RuntimeError('anchor not found')
        code, calls = self.run_main('install', install=broken)
        self.assertEqual(code, 1)
        self.assertEqual(calls[0].args, (False, 'anchor not found'))

    def test_verify_does_not_record(self):
        seen = []
        code, calls = self.run_main('verify', verify=lambda: seen.append(1))
        self.assertEqual((code, seen, calls), (0, [1], []))

    def test_unknown_action_is_refused(self):
        with patch.object(sys, 'argv', ['integration.py', 'upgrade']):
            with self.assertRaises(SystemExit) as error:
                self.module.main()
        self.assertEqual(error.exception.code, 2)


class DeferredMainTests(unittest.TestCase):
    """deferred_refresh.py dispatches each option to one function."""

    def setUp(self):
        self.module = load('deferred_refresh')

    def call(self, *args):
        """Run main() with the given arguments."""
        with patch.object(sys, 'argv', ['deferred_refresh.py', *args]):
            return self.module.main()

    def test_options_dispatch(self):
        with patch.object(self.module, 'worker', return_value=0) as worker, \
                patch.object(self.module, 'request', return_value=0) as request, \
                patch.object(self.module, 'status', return_value={'state': 'idle'}):
            self.assertEqual(self.call('--worker'), 0)
            self.assertEqual(self.call('--status'), 0)
            self.assertEqual(self.call('pveproxy.service'), 0)
        worker.assert_called_once_with()
        request.assert_called_once_with(['pveproxy.service'])

    def test_unknown_or_missing_unit_is_refused(self):
        with patch.object(self.module, 'request') as request:
            for args in ([], ['ssh.service']):
                with self.assertRaises(SystemExit) as error:
                    self.call(*args)
                self.assertEqual(error.exception.code, 2)
        request.assert_not_called()

    def test_check_jobs_exit_codes(self):
        with patch.object(self.module, 'sriov_jobs_busy', return_value=False):
            with patch.object(self.module, 'suite_tasks_busy', return_value=[]):
                self.assertEqual(self.call('--check-jobs'), 0)
            with patch.object(self.module, 'suite_tasks_busy', return_value=['UPID:x']):
                self.assertEqual(self.call('--check-jobs'), 1)
            error = RuntimeError('no pvesh')
            with patch.object(self.module, 'suite_tasks_busy', side_effect=error):
                self.assertEqual(self.call('--check-jobs'), 2)


class WrapperTests(unittest.TestCase):
    """pve-toolkit-pve-refresh calls the right helper for each option."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for name in ('integration.py', 'deferred_refresh.py'):
            (root / name).write_text(RECORDER)
        self.record = root / 'calls.jsonl'
        self.wrapper = root / 'pve-toolkit-pve-refresh'
        text = WRAPPER.read_text().replace('/usr/share/pve-toolkit', str(root))
        self.wrapper.write_text(text.replace('/usr/bin/python3', sys.executable))

    def run_wrapper(self, *args):
        """Return (exit code, recorded helper calls)."""
        result = subprocess.run(['/bin/sh', str(self.wrapper), *args], timeout=10,
                                env={**os.environ, 'RECORD': str(self.record)},
                                capture_output=True, text=True)
        calls = ([json.loads(line) for line in self.record.read_text().splitlines()]
                 if self.record.exists() else [])
        self.record.unlink(missing_ok=True)
        return result.returncode, calls

    def test_options(self):
        self.assertEqual(self.run_wrapper(), (0, [
            ['integration.py', 'install'],
            ['deferred_refresh.py', 'pvedaemon.service', 'pveproxy.service']]))
        self.assertEqual(self.run_wrapper('--no-restart'), (0, [['integration.py', 'install']]))
        self.assertEqual(self.run_wrapper('--dry-run'), (0, [['integration.py', 'verify']]))
        self.assertEqual(self.run_wrapper('--status'),
                         (0, [['deferred_refresh.py', '--status']]))
        self.assertEqual(self.run_wrapper('--help'), (0, []))

    def test_wrong_usage(self):
        for args in (['--bogus'], ['--status', '--dry-run']):
            self.assertEqual(self.run_wrapper(*args), (2, []))


class HelperFileTests(unittest.TestCase):
    """Shared helper copies and --help output."""

    def test_installer_task_helper_matches_core(self):
        self.assertEqual((ROOT / 'installer/standard/check-suite-tasks.py').read_bytes(),
                         (CORE / 'deferred_refresh.py').read_bytes())

    def test_python_help(self):
        for path in (CORE / 'integration.py', CORE / 'deferred_refresh.py',
                     ROOT / 'installer/standard/check-suite-tasks.py'):
            result = subprocess.run([sys.executable, str(path), '--help'],
                                    capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
