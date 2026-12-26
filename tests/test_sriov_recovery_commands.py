"""Recovery commands and refusals found with an emulated SR-IOV card."""
import os
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from test_sriov_root_local_admission import DisposableNode
from pve_toolkit_sriov import (ctl, intent_review, native_fence, persisted_restore,
                               planner, runtime, runtime_recovery, state, writer_lock)
from pve_toolkit_sriov.api import application
from pve_toolkit_sriov.api.application import ApiApplication, ApiError
from pve_toolkit_sriov.models import AdapterRequest
from pve_toolkit_sriov.pve_auth import AuthUser
from pve_toolkit_sriov.state import PersistedAdapterConfig

SNAPSHOT = (Path(__file__).resolve().parents[1] / 'source/pve9/pve-toolkit-sriov/usr/lib'
            / 'pve-toolkit-sriov/pve-integration/native-vm-snapshot.pl')


class RecoveryCommands(DisposableNode):
    """Use the disposable node state of the admission tests."""

    def setUp(self):
        super().setUp()
        self.stack.enter_context(patch.object(
            intent_review, 'restore_attention', return_value={'ok': False}))
        self.stack.enter_context(patch.object(state, 'STATE_DIR', self.root / 'adapters'))

    def command(self, *words):
        """Run one command the way the command line does."""
        return ctl._dispatch(ctl.build_parser().parse_args(words))

    def leave(self, text):
        """Leave the note of an interrupted change."""
        self.manager.marker.write_text(text)
        self.manager.marker.chmod(0o600)

    def test_nothing_to_release(self):
        self.assertFalse(self.command('recovery')['held'])
        self.assertIsNone(self.command('recovery', '--release', '--confirm')['released'])

    def test_reviewed_release_allows_the_next_restore(self):
        self.leave('root-local:restore-all\n')
        report = self.command('recovery')
        self.assertEqual((report['held'], report['operation']), (True, 'restore-all'))
        with self.assertRaisesRegex(ValueError, '--confirm'):
            self.command('recovery', '--release')
        self.assertTrue(self.manager.marker.exists())
        self.command('recovery', '--release', '--confirm')
        with patch.object(ctl, 'restore_all', return_value={'ok': True}):
            self.assertEqual(ctl._restore_cli(), {'ok': True})

    def test_job_note_and_unresolved_job_stay(self):
        self.leave('')
        with self.assertRaisesRegex(RuntimeError, 'root-local'):
            self.command('recovery', '--release', '--confirm')
        self.leave('root-local:adapter-apply\n')
        self.record(0, 'running')
        with self.assertRaisesRegex(RuntimeError, 'Unresolved'):
            self.command('recovery', '--release', '--confirm')
        self.assertTrue(self.manager.marker.exists())

    def test_forget_only_a_missing_adapter(self):
        config = PersistedAdapterConfig('02:00.0', 'eth9', 1, '02:01:02:03:04')
        state.save_config(config)
        with patch.object(ctl, 'get_netdevs', return_value=['eth9']):
            with self.assertRaisesRegex(ValueError, 'is present'):
                self.command('forget', '02:00.0', '--confirm')
        with patch.object(ctl, 'get_netdevs', return_value=[]):
            with self.assertRaisesRegex(ValueError, '--confirm'):
                self.command('forget', '02:00.0')
            self.assertEqual(state.list_configs(), [config])
            self.command('forget', '0000:02:00.0', '--confirm')
        self.assertEqual(state.list_configs(), [])


class Refusals(unittest.TestCase):
    """Check single decisions without a node."""

    def test_native_lock_file_of_pve_is_accepted(self):
        with tempfile.TemporaryDirectory() as name:
            lock = Path(name) / 'lock-101.conf'
            lock.touch()
            with patch.object(native_fence, 'LOCK_DIR', Path(name)):
                os.chmod(lock, 0o644)
                with native_fence.native_vm_fence([101]) as fence:
                    fence.check()
                os.chmod(lock, 0o666)
                with self.assertRaisesRegex(RuntimeError, 'Unsafe'):
                    with native_fence.native_vm_fence([101]):
                        pass
            os.chmod(lock, 0o644)
            with self.assertRaisesRegex(RuntimeError, 'Unsafe'):
                writer_lock._open_lock(lock)

    def test_finished_restore_does_not_block_a_new_vf_count(self):
        config = PersistedAdapterConfig('01:00.0', 'eth0', 3, '02:01:02:03:04')
        old = {'phase': 'VERIFIED', 'node': 'a', 'desired': {'vf_count': 2}}
        with patch.object(runtime_recovery, 'read', return_value=old), \
             patch.object(runtime, 'local_node', return_value='a'):
            runtime._check_retained_receipt(config, None)
            self.assertIsNone(runtime_recovery.pending('01:00.0', 'a', asdict(config)))
            old['phase'] = 'FAILED'
            with self.assertRaisesRegex(RuntimeError, 'identity'):
                runtime._check_retained_receipt(config, None)

    def test_resize_needs_reset(self):
        for wanted, reset, refused in ((3, False, True), (3, True, False),
                                       (2, False, False), (0, False, False)):
            request = AdapterRequest('01:00.0', wanted, reset_vfs=reset)
            with self.subTest(wanted=wanted, reset=reset):
                if refused:
                    with self.assertRaisesRegex(ValueError, 'reset to 0'):
                        planner._require_reset_for_resize(request, 2)
                else:
                    planner._require_reset_for_resize(request, 2)

    def test_sufficient_firmware_capacity_is_kept(self):
        for wanted, firmware, result in ((3, '7', (True, 7)), (9, '7', (True, 9)),
                                         (3, '', (True, 3)), (0, '7', (False, 0))):
            with self.subTest(wanted=wanted, firmware=firmware):
                request = AdapterRequest('01:00.0', wanted)
                self.assertEqual(planner._desired_firmware(request, 7, firmware), result)

    def test_missing_adapter_is_named(self):
        config = PersistedAdapterConfig('02:00.0', 'eth9', 1, '02:01:02:03:04')
        with patch.object(runtime, 'get_netdevs', return_value=[]):
            with self.assertRaisesRegex(persisted_restore.RestoreDrift,
                                        r'02:00\.0 \(eth9\) is not available'):
                persisted_restore._topology(config)

    def test_running_vm_with_mapping_is_shown_but_blocks_a_change(self):
        row = {'vmid': 101, 'name': 'a', 'status': 'running', 'lock': '',
               'hostpci': {'hostpci0': 'mapping=net'}}
        data = {'vmids': [101], 'rows': [row]}
        with patch.object(persisted_restore, 'native_snapshot', return_value=data), \
             patch.object(persisted_restore, '_mapping_paths',
                          return_value={'net': ['01:10.0']}):
            owners = persisted_restore.owners_snapshot('a', observation=True)
            self.assertEqual(owners['01:10.0'][0]['vmid'], 101)
            with self.assertRaisesRegex(RuntimeError, 'resource mapping'):
                persisted_restore.owners_snapshot('a')

    def test_unresolved_mapping_is_never_shown_as_free(self):
        row = {'vmid': 101, 'name': 'a', 'status': 'running', 'lock': '',
               'hostpci': {'hostpci0': 'mapping=net', 'hostpci1': 'mapping=elsewhere'}}
        data = {'vmids': [101], 'rows': [row]}
        for paths in ({'net': ['01:10.0']}, {'net': ['01:10.0'], 'elsewhere': []}):
            with self.subTest(paths=paths), \
                 patch.object(persisted_restore, 'native_snapshot', return_value=data), \
                 patch.object(persisted_restore, '_mapping_paths', return_value=paths), \
                 patch.object(application, 'authorize', return_value=True), \
                 self.assertRaises(ApiError) as caught:
                app = ApiApplication()
                app.node = 'a'
                app.dispatch('GET', '/api/nodes/a/v1/vf-usage', {}, AuthUser('root@pam'))
            self.assertEqual(caught.exception.status, 409)
            self.assertIn('PCI mapping elsewhere has no device', str(caught.exception))


@unittest.skipUnless(shutil.which('perl'), 'Perl is required')
class EmptyNode(unittest.TestCase):
    """A cluster without guests is empty, an unread cluster is unknown."""

    def run_snapshot(self, inventory):
        """Run the real script with small stand-ins for the PVE modules."""
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name) / 'PVE'
            folder.mkdir()
            code = {'Cluster': f'sub cfs_update {{}} sub get_vmlist {{ return {inventory}; }}',
                    'INotify': "sub nodename { return 'pve1'; }",
                    'QemuConfig': '', 'QemuServer': ''}
            for module, body in code.items():
                (folder / f'{module}.pm').write_text(f'package PVE::{module};\n{body}\n1;\n')
            return subprocess.run(
                ['perl', '-I', name, str(SNAPSHOT), '--node', 'pve1'],
                capture_output=True, text=True, timeout=20, check=False)

    def test_inventory(self):
        for inventory, code in (('{version => 1}', 0), ('{version => 1, ids => {}}', 0),
                                ('{}', 1), ('undef', 1)):
            with self.subTest(inventory=inventory):
                result = self.run_snapshot(inventory)
                self.assertEqual(result.returncode != 0, bool(code), result.stderr)
                if not code:
                    self.assertIn('"rows":[]', result.stdout)


if __name__ == '__main__':
    unittest.main()
