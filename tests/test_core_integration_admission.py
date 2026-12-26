"""Test the Core refresh entry points without touching host files or services."""
import importlib.util
import json
import os
from pathlib import Path
import shlex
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

    def test_rollback_tells_how_to_load_the_restored_files(self):
        with patch.object(self.module.logger, 'info') as info:
            code, calls = self.run_main('rollback')
        self.assertEqual((code, calls), (0, []))
        self.assertIn('reload-or-restart pvedaemon pveproxy',
                      info.call_args_list[-1].args[0])

    def test_unknown_action_is_refused(self):
        with patch.object(sys, 'argv', ['integration.py', 'upgrade']):
            with self.assertRaises(SystemExit) as error:
                self.module.main()
        self.assertEqual(error.exception.code, 2)


class SnapshotTests(unittest.TestCase):
    """A failed change restores the PVE files; the copy is kept if that fails."""

    def setUp(self):
        self.module = load('integration')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.snapshot = Path(self.temp.name) / 'snapshot'

    def make_snapshot(self, paths):
        """Stand-in for _snapshot(): only creates the folder."""
        self.snapshot.mkdir()
        return self.snapshot

    def run_failing(self, function, step, restore_error=None):
        """Run install_all() or remove_all() with a failing step."""
        restore = patch.object(self.module, '_restore', side_effect=restore_error)
        with patch.object(self.module, '_patched_files', return_value=()), \
                patch.object(self.module, '_guard_orphan_temps'), \
                patch.object(self.module, '_snapshot', side_effect=self.make_snapshot), \
                patch.object(self.module, step, side_effect=OSError('step failed')), \
                restore as restored:
            with self.assertRaises(Exception) as error:
                getattr(self.module, function)()
        restored.assert_called_once_with(self.snapshot)
        return error.exception

    def test_restored_snapshot_is_deleted(self):
        for function, step in (('install_all', 'install_ui'), ('remove_all', 'remove')):
            with self.subTest(function=function):
                error = self.run_failing(function, step)
                self.assertIsInstance(error, OSError)
                self.assertFalse(self.snapshot.exists())

    def test_snapshot_kept_when_restore_fails(self):
        for function, step in (('install_all', 'install_ui'), ('remove_all', 'remove')):
            with self.subTest(function=function):
                error = self.run_failing(function, step, OSError('disk full'))
                self.assertIn(str(self.snapshot), str(error))
                self.assertTrue(self.snapshot.is_dir())
                self.snapshot.rmdir()


class RestoreTests(unittest.TestCase):
    """A rollback checks its snapshot and replaces whole files."""

    def setUp(self):
        self.module = load('integration')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        folder = Path(self.temp.name)
        self.files = (folder / 'first.pm', folder / 'second.pm')
        for path in self.files:
            path.write_text('stock ' + path.name)
        for name, value in (('BACKUP_ROOT', folder / 'backups'),
                            ('_patched_files', lambda: self.files)):
            patcher = patch.object(self.module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.snapshot = self.module._snapshot(self.files)
        for path in self.files:
            path.write_text('patched')

    def manifest(self):
        """Return the manifest path and its decoded content."""
        path = self.snapshot / 'manifest.json'
        return path, json.loads(path.read_text())

    def test_restore_puts_saved_bytes_back(self):
        self.module._restore(self.snapshot)
        for path in self.files:
            self.assertEqual(path.read_text(), 'stock ' + path.name)
        names = sorted(item.name for item in self.files[0].parent.iterdir())
        self.assertEqual(names, ['backups', 'first.pm', 'second.pm'])

    def test_changed_copy_restores_nothing(self):
        (self.snapshot / '1.bak').write_text('damaged')
        with self.assertRaisesRegex(RuntimeError, 'recorded digest'):
            self.module._restore(self.snapshot)
        self.assertEqual(self.files[0].read_text(), 'patched')

    def test_foreign_path_or_copy_name_is_refused(self):
        path, data = self.manifest()
        for key, value in (('path', '/etc/example.invalid'),
                           ('copy', '../first.pm')):
            with self.subTest(key=key):
                changed = json.loads(json.dumps(data))
                changed['files'][0][key] = value
                path.write_text(json.dumps(changed))
                with self.assertRaisesRegex(RuntimeError, 'unexpected entry'):
                    self.module._restore(self.snapshot)
                self.assertEqual(self.files[1].read_text(), 'patched')


    def test_empty_or_repeated_manifest_is_refused(self):
        path, data = self.manifest()
        repeated = {'files': [data['files'][0], data['files'][0]]}
        for changed in ({'files': []}, repeated):
            with self.subTest(rows=len(changed['files'])):
                path.write_text(json.dumps(changed))
                with self.assertRaisesRegex(RuntimeError, 'empty or repeated'):
                    self.module._restore(self.snapshot)
                self.assertEqual(self.files[0].read_text(), 'patched')

    def test_linked_copy_or_manifest_is_refused(self):
        outside = Path(self.temp.name) / 'outside'
        outside.write_text('stock first.pm')
        copy = self.snapshot / '0.bak'
        copy.unlink()
        copy.symlink_to(outside)
        with self.assertRaisesRegex(RuntimeError, 'unexpected entry'):
            self.module._restore(self.snapshot)
        path, data = self.manifest()
        outside.write_text(json.dumps(data))
        path.unlink()
        path.symlink_to(outside)
        with self.assertRaisesRegex(RuntimeError, 'no plain manifest'):
            self.module._restore(self.snapshot)
        self.assertEqual(self.files[0].read_text(), 'patched')

    def test_copy_changed_after_the_check_restores_nothing(self):
        rows = self.module._snapshot_rows(self.snapshot)
        (self.snapshot / '1.bak').write_text('damaged later')
        with patch.object(self.module, '_snapshot_rows', return_value=rows):
            with self.assertRaisesRegex(RuntimeError, 'changed during restore'):
                self.module._restore(self.snapshot)
        for path in self.files:
            self.assertEqual(path.read_text(), 'patched')
        names = sorted(item.name for item in self.files[0].parent.iterdir())
        self.assertEqual(names, ['backups', 'first.pm', 'second.pm'])

    def test_existing_link_at_an_old_temporary_name_is_not_followed(self):
        victim = Path(self.temp.name) / 'victim'
        victim.write_text('keep')
        link = self.files[0].with_name(f'.first.pm.restore{os.getpid()}')
        link.symlink_to(victim)
        self.module._restore(self.snapshot)
        self.assertEqual(victim.read_text(), 'keep')
        self.assertEqual(self.files[0].read_text(), 'stock first.pm')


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


class WorkerRaceTests(unittest.TestCase):
    """A request written while another worker holds the lock is not lost."""

    def test_request_during_last_check_is_run(self):
        module = load('deferred_refresh')
        with tempfile.TemporaryDirectory() as tmp:
            module.QUEUE = Path(tmp)
            request = module.QUEUE / 'request-late.json'
            real_pending = module.pending
            second = []

            def pending(quarantine=True):
                rows = real_pending(quarantine)
                if not second:
                    # Second request arrives after the first worker found an
                    # empty queue; its own worker cannot get the lock.
                    request.write_text(json.dumps({'units': ['pveproxy.service']}))
                    second.append(module.worker_loop())
                return rows

            def apply(rows):
                for path, _units in rows:
                    path.unlink()
                applied.extend(units for _path, units in rows)
                return 0

            applied = []
            # LOCKS=(): never open the real APT/dpkg lock files.
            with patch.object(module, 'pending', side_effect=pending), \
                    patch.object(module, 'LOCKS', ()), \
                    patch.object(module, 'toolkit_work_busy', return_value=False), \
                    patch.object(module, 'apply_requests', side_effect=apply):
                self.assertEqual(module.worker_loop(), 0)
        self.assertEqual(second, [0])
        self.assertEqual(applied, [['pveproxy.service']])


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
        # Quote both paths: a folder name may contain spaces.
        text = WRAPPER.read_text().replace('/usr/share/pve-toolkit', shlex.quote(str(root)))
        self.wrapper.write_text(text.replace('/usr/bin/python3', shlex.quote(sys.executable)))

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
