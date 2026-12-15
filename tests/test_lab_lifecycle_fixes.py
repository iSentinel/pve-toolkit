"""Tests for package lifecycle problems found on the PVE 9.3.1 lab node.

Three problems are covered:

* the background service refresh held the dpkg lock for too long right
  after an install, so a following ``apt-get`` failed at once;
* removal left ``/usr/share/pve-toolkit/__pycache__`` and worker scripts
  in ``/run`` behind;
* the package builder kept file modes from the checkout, so a checkout
  made with umask 002 could not be built.
"""
import importlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from test_core_integration_admission import CORE, load
from test_module_socket_bridge import MODULES  # noqa: F401  (sets sys.path)
from tools.private_build_check import (build, package_mode, run,
                                       validate_tree)
from tools.private_payload_audit import compare_archive

ROOT = Path(__file__).resolve().parents[1]
STORAGE = ROOT / 'source/pve9/pve-toolkit-storage'
CORE_POSTRM = ROOT / 'source/pve9/pve-toolkit-core/DEBIAN/postrm'
PACKAGE_SCOPES = ('source/pve9', 'addons/qa', 'addons/ups')


class DeferredRefreshLockTests(unittest.TestCase):
    """The refresh worker keeps the APT/dpkg locks for as short as possible."""

    def setUp(self):
        self.module = load('deferred_refresh')
        self.rows = [(Path('/nonexistent/request-1.json'),
                      ['pvedaemon.service', 'pveproxy.service'])]

    def test_pve_daemons_are_reloaded_like_pve_manager_does(self):
        """pvedaemon and pveproxy reload; other units keep a restart."""
        action = self.module.service_action
        self.assertEqual(action('pvedaemon.service'), 'reload-or-try-restart')
        self.assertEqual(action('pveproxy.service'), 'reload-or-try-restart')
        self.assertEqual(action('pve-toolkit-sriovd.service'), 'restart')

    def test_busy_toolkit_task_does_not_take_the_locks(self):
        """While a Toolkit task runs, the worker waits without any lock."""
        module = self.module
        with patch.object(module, 'pending', side_effect=[self.rows, []]), \
                patch.object(module, 'suite_tasks_busy', return_value=['x']), \
                patch.object(module, 'record_status'), \
                patch.object(module, 'transaction_locks') as locks, \
                patch.object(module.time, 'sleep'), \
                tempfile.TemporaryDirectory() as queue, \
                patch.object(module, 'QUEUE', Path(queue)):
            self.assertEqual(module.worker_loop(), 0)
        locks.assert_not_called()

    def test_task_checks_are_not_repeated_under_the_locks(self):
        """apply_requests() only audits dpkg and changes the services."""
        module = self.module
        done = subprocess.CompletedProcess([], 0, '', '')
        with tempfile.TemporaryDirectory() as queue:
            request = Path(queue) / 'request-1.json'
            request.write_text('{}')
            rows = [(request, self.rows[0][1])]
            with patch.object(module.subprocess, 'run',
                              return_value=done) as run, \
                    patch.object(module, 'suite_tasks_busy') as tasks, \
                    patch.object(module, 'record_status'):
                self.assertEqual(module.apply_requests(rows), 0)
            self.assertFalse(request.exists())
        tasks.assert_not_called()
        commands = [call.args[0] for call in run.call_args_list[1:]]
        self.assertEqual(commands, [
            ['deb-systemd-invoke', 'reload-or-try-restart', unit]
            for unit in ('pvedaemon.service', 'pveproxy.service')])


class WorkerCleanupTests(unittest.TestCase):
    """Worker copies of the refresh script do not stay in /run."""

    def setUp(self):
        self.module = load('deferred_refresh')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.queue = Path(self.temp.name)

    def test_only_worker_copies_in_the_queue_are_deleted(self):
        """The installed script and other files are never deleted."""
        copy = self.queue / 'worker-abc.py'
        other = self.queue / 'status.json'
        copy.write_text('')
        other.write_text('{}')
        with patch.object(self.module, 'QUEUE', self.queue):
            self.module.remove_worker_copy(copy)
            self.module.remove_worker_copy(other)
            self.module.remove_worker_copy(CORE / 'deferred_refresh.py')
        self.assertFalse(copy.exists())
        self.assertTrue(other.exists())
        self.assertTrue((CORE / 'deferred_refresh.py').exists())

    def test_worker_deletes_its_copy_even_when_it_fails(self):
        """The copy goes away on every exit path of the worker."""
        copy = self.queue / 'worker-abc.py'
        copy.write_text('')
        with patch.object(self.module, 'QUEUE', self.queue), \
                patch.object(self.module, '__file__', str(copy)), \
                patch.object(self.module, 'worker_loop',
                             side_effect=RuntimeError('fixture')):
            with self.assertRaises(RuntimeError):
                self.module.worker()
        self.assertFalse(copy.exists())


class CorePurgeTests(unittest.TestCase):
    """Core postrm removes Python bytecode that dpkg does not know about."""

    def run_postrm(self, share: Path, action: str):
        """Run the postrm body, without the lifecycle hold, in a folder."""
        lines = CORE_POSTRM.read_text().splitlines()
        body = '\n'.join(lines[5:]).replace('/usr/share/pve-toolkit',
                                            str(share))
        subprocess.run(['sh', '-c', body, 'postrm', action], check=True)

    def test_remove_deletes_bytecode_and_the_empty_folder(self):
        """After remove nothing of Core stays in /usr/share/pve-toolkit."""
        with tempfile.TemporaryDirectory() as tmp:
            share = Path(tmp) / 'pve-toolkit'
            (share / '__pycache__').mkdir(parents=True)
            (share / '__pycache__/integration.cpython-313.pyc').write_text('')
            self.run_postrm(share, 'remove')
            self.assertFalse(share.exists())

    def test_files_of_other_modules_stay(self):
        """A module that is still installed keeps its files."""
        with tempfile.TemporaryDirectory() as tmp:
            share = Path(tmp) / 'pve-toolkit'
            (share / '__pycache__').mkdir(parents=True)
            (share / 'runtime').mkdir()
            (share / 'runtime/module.json').write_text('{}')
            self.run_postrm(share, 'remove')
            self.assertFalse((share / '__pycache__').exists())
            self.assertTrue((share / 'runtime/module.json').exists())

    def test_only_core_ships_python_files_in_the_shared_folder(self):
        """postrm relies on this when it deletes the whole cache folder."""
        for scope in PACKAGE_SCOPES:
            for package in sorted((ROOT / scope).glob('*')):
                if package.name == 'pve-toolkit-core':
                    continue
                shared = package / 'usr/share/pve-toolkit'
                with self.subTest(package=package.name):
                    self.assertEqual(list(shared.rglob('*.py')), [])


class BuilderModeTests(unittest.TestCase):
    """Package file modes do not depend on the umask of the checkout."""

    def copy_with_group_write(self, target: Path) -> Path:
        """Copy the storage package as a checkout with umask 002 would."""
        package = target / STORAGE.name
        shutil.copytree(STORAGE, package)
        for path in [package, *package.rglob('*')]:
            path.chmod(path.stat().st_mode | 0o020)
        return package

    def test_group_writable_checkout_is_accepted(self):
        """Modes 0664 and 0775 are accepted for the source tree."""
        with tempfile.TemporaryDirectory() as tmp:
            validate_tree(self.copy_with_group_write(Path(tmp)))

    def test_setuid_file_is_still_refused(self):
        """Unusual modes are refused as before."""
        with tempfile.TemporaryDirectory() as tmp:
            package = self.copy_with_group_write(Path(tmp))
            (package / 'DEBIAN/control').chmod(0o4755)
            with self.assertRaisesRegex(ValueError, 'payload mode'):
                validate_tree(package)

    def test_package_modes(self):
        """Folders and executable files get 0755, other files 0644."""
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'script'
            text = Path(tmp) / 'text'
            script.write_text('')
            text.write_text('')
            script.chmod(0o775)
            text.chmod(0o664)
            self.assertEqual(package_mode(Path(tmp)), 0o755)
            self.assertEqual(package_mode(script), 0o755)
            self.assertEqual(package_mode(text), 0o644)

    @unittest.skipUnless(Path('/usr/bin/dpkg-deb').is_file(),
                         'dpkg-deb required')
    def test_same_archive_for_any_umask(self):
        """A group-writable checkout builds the very same archive."""
        with tempfile.TemporaryDirectory() as a, \
                tempfile.TemporaryDirectory() as b, \
                tempfile.TemporaryDirectory() as c:
            package = self.copy_with_group_write(Path(c))
            self.assertEqual(build(STORAGE, Path(a)), build(package, Path(b)))
            tar = run(['/usr/bin/dpkg-deb', '--fsys-tarfile',
                       str(Path(b) / 'private.deb')])
            self.assertGreater(compare_archive(package, tar), 0)


class AptLockTimeoutTests(unittest.TestCase):
    """SR-IOV package installs wait for the dpkg lock instead of failing."""

    def test_install_timeout_covers_the_lock_wait(self):
        """The whole command may run longer than the lock wait."""
        # preflight imports the terminal UI (rich), which is not needed
        # here, so a small stand-in module is used instead.
        stand_in = types.ModuleType('pve_toolkit_sriov.ui')
        stand_in.confirm = None
        with patch.dict(sys.modules, {'pve_toolkit_sriov.ui': stand_in}):
            preflight = importlib.import_module('pve_toolkit_sriov.preflight')
        core = importlib.import_module('pve_toolkit_sriov.preflight_core')
        system = importlib.import_module('pve_toolkit_sriov.system')
        done = subprocess.CompletedProcess([], 0, '', '')
        with patch.object(system.subprocess, 'run',
                          return_value=done) as call, \
                patch.object(preflight, '_find_missing_packages',
                             return_value=['mstflint']), \
                patch.object(preflight, 'confirm', return_value=True), \
                patch.object(core, 'guard_write'):
            preflight.check_packages()
            core.install_missing_packages.__wrapped__(['mstflint'])
        timeouts = [item.kwargs['timeout'] for item in call.call_args_list]
        self.assertEqual(len(timeouts), 2)
        for timeout in timeouts:
            self.assertGreaterEqual(timeout, 600 + 300)

    def test_install_command_waits_for_the_lock(self):
        """The shared install command sets a dpkg lock timeout."""
        constants = importlib.import_module('pve_toolkit_sriov.constants')
        command = constants.APT_INSTALL_COMMAND
        self.assertEqual(command[0], 'apt-get')
        self.assertIn('DPkg::Lock::Timeout=600', command)

    def test_no_install_without_the_shared_command(self):
        """No SR-IOV source calls apt-get install directly."""
        source = ROOT / ('source/pve9/pve-toolkit-sriov/usr/lib/python3/'
                         'dist-packages/pve_toolkit_sriov')
        for path in source.rglob('*.py'):
            with self.subTest(path=path.name):
                self.assertNotIn('["apt-get", "install"', path.read_text())


if __name__ == '__main__':
    unittest.main()
