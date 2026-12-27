"""Offline restore status observations; no hardware or writes."""
from dataclasses import asdict
import unittest
from unittest.mock import Mock, patch

from test_sriov_retired_diagnostics import app  # source imports
from pve_toolkit_sriov import health, restore_status as status
from pve_toolkit_sriov.state import PersistedAdapterConfig


class RestoreObservation(unittest.TestCase):
    """Exercise current desired scope and independent readback."""

    def setUp(self):
        self.config = PersistedAdapterConfig('01:00.0', 'eth0', 1, '02:01:02:03:04')
        self.expected = {0: '02:01:02:03:04:00'}
        for module, name, value in (
            (status, 'list_configs', [self.config]),
            (status, 'load_config', self.config),
            (status, 'local_node', 'node1'),
            (status.runtime_recovery, 'read', None),
            (status.runtime, '_resolve_iface', 'eth0'),
            (status.runtime, '_vf_count', 1),
            (status.runtime, 'observe_runtime', self.expected),
            (status, 'restore_service_state',
             {'ok': True, 'observation': 'completed'}),
        ):
            ctx = patch.object(module, name, return_value=value)
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_short_report_asks_no_hardware_inventory(self):
        """The overview asks often, so slow programs must not run."""
        service = app.ApiApplication(jobs=Mock(), confirmations=Mock())
        status.runtime._vf_count.return_value = 0
        reboot = {'required': False, 'reasons': []}
        with (patch.object(app, 'reboot_state', return_value=reboot),
              patch.object(app, 'inspect_preflight') as preflight,
              patch.object(app, 'hardware_cache') as hardware,
              patch.object(app, 'vf_cache') as guests):
            code, answer = service._route_get('/attention', None)
        self.assertEqual((code, answer['data']['reboot']), (200, reboot))
        drift = answer['data']['restore']['runtime_drift']
        self.assertEqual(drift[0]['observation'], 'count-drift')
        self.assertEqual(preflight.mock_calls + hardware.mock_calls
                         + guests.mock_calls, [])

    def test_short_report_starts_no_second_privilege_check(self):
        """PVE has checked the user. The other routes keep their own check."""
        service = app.ApiApplication(jobs=Mock(), confirmations=Mock())
        base = f'/api/nodes/{service.node}/v1'
        with (patch.object(app, 'authorize', return_value=False) as check,
              patch.object(service, '_attention', return_value={})):
            answer = service.dispatch('GET', base + '/attention', {}, Mock())
            check.assert_not_called()
            for method, path in (('GET', '/status'), ('POST', '/attention')):
                with self.subTest(path=path), self.assertRaises(app.ApiError) as error:
                    service.dispatch(method, base + path, {}, Mock())
                self.assertEqual(error.exception.status, 403)
        self.assertEqual(answer, (200, {'data': {}}))

    def test_matching_counts_and_macs(self):
        self.assertEqual(status.runtime_drift([]), [])
        status.runtime.observe_runtime.assert_called_once_with(self.config, 'eth0', 1)

    def test_same_count_mac_drift_not_safe_fix(self):
        status.runtime.observe_runtime.return_value = {0: '02:00:00:00:00:00'}
        result = status.restore_attention([])
        self.assertFalse(result['ok'])
        self.assertFalse(result['safe_fix_available'])
        self.assertEqual(result['runtime_drift'][0]['observation'], 'mac-drift')

    def test_reasons_of_each_service_state(self):
        """Only a failed or an unknown service needs attention."""
        for state, count, level in (('completed', 0, 'ok'), ('failed', 1, 'error'),
                                    ('unconfirmed', 0, 'warning'),
                                    ('unknown', 1, 'warning')):
            with self.subTest(state=state):
                status.restore_service_state.return_value = {
                    'ok': state == 'completed', 'observation': state,
                    'detail': state}
                result = status.restore_attention([])
                self.assertEqual(len(result['reasons']), count)
                checks = []
                health._add_restore_checks(checks, result)
                self.assertEqual(checks[0]['level'], level)
                self.assertEqual(checks[0]['ok'], state == 'completed')

    def test_fresh_count_not_cached_inventory(self):
        status.runtime._vf_count.return_value = 0
        status.runtime.observe_runtime.return_value = {}
        row = status.runtime_drift([{'current_vfs': 1}])[0]
        self.assertEqual(row['observation'], 'count-drift')
        self.assertEqual(row['current_vfs'], 0)

    def test_unavailable_readback(self):
        status.runtime.observe_runtime.side_effect = status.CommandError('private detail')
        row = status.runtime_drift([])[0]
        self.assertEqual(row['observation'], 'unknown')
        self.assertNotIn('private detail', row['message'])

    def test_retained_receipt_identity(self):
        receipt = {'node': 'node1', 'desired': asdict(self.config), 'phase': 'VERIFIED'}
        status.runtime_recovery.read.return_value = receipt
        self.assertEqual(status.runtime_drift([]), [])
        for node, phase, state in [('other', 'VERIFIED', 'unknown'),
                                   ('node1', 'WRITING', 'recovery-held')]:
            with self.subTest(node=node, phase=phase):
                status.runtime_recovery.read.return_value = dict(receipt, node=node, phase=phase)
                self.assertEqual(status.runtime_drift([])[0]['observation'], state)

    def test_observation_changed(self):
        status.load_config.return_value = None
        self.assertEqual(status.runtime_drift([])[0]['observation'], 'unknown')
        status.load_config.return_value = self.config
        status.runtime_recovery.read.side_effect = [None, {'phase': 'WRITING'}]
        self.assertEqual(status.runtime_drift([])[0]['observation'], 'unknown')

    def test_scope_failure(self):
        status.list_configs.return_value = [self.config, self.config]
        self.assertEqual(status.runtime_drift([])[0]['observation'], 'unknown')
        status.list_configs.side_effect = ValueError('invalid')
        self.assertEqual(status.runtime_drift([])[0]['observation'], 'unknown')


class RestoreServiceObservation(unittest.TestCase):
    """Never present unexecuted or missing boot evidence as completed."""

    def _observe(self, text, returncode=0):
        from subprocess import CompletedProcess
        result = CompletedProcess([], returncode, text, 'private detail')
        with patch.object(status, 'run', return_value=result) as run:
            row = status.restore_service_state()
            run.assert_called_once_with(status._show_command(), check=False,
                                        timeout=5)
            return row

    def test_completed(self):
        row = self._observe('ActiveState=active\nSubState=exited\n'
                            'Result=success\nExecMainStatus=0\n')
        self.assertTrue(row['ok'])
        self.assertEqual(row['observation'], 'completed')

    def test_inactive_or_in_progress(self):
        for active, sub in [('inactive', 'dead'), ('activating', 'start'),
                            ('active', 'running')]:
            with self.subTest(active=active, sub=sub):
                row = self._observe(f'ActiveState={active}\nSubState={sub}\n'
                                    'Result=success\nExecMainStatus=0\n')
                self.assertFalse(row['ok'])
                self.assertEqual(row['observation'], 'unconfirmed')

    def test_failed_service(self):
        for active, result, code in [('failed', 'success', 0),
                                      ('inactive', 'exit-code', 1),
                                      ('active', 'success', 1)]:
            with self.subTest(active=active, result=result, code=code):
                row = self._observe(f'ActiveState={active}\nSubState=dead\n'
                                    f'Result={result}\nExecMainStatus={code}\n')
                self.assertFalse(row['ok'])
                self.assertEqual(row['observation'], 'failed')

    def test_missing_invalid_or_duplicate_fields(self):
        valid = ('ActiveState=active\nSubState=exited\n'
                 'Result=success\nExecMainStatus=0\n')
        for text in ('', valid.replace('ExecMainStatus=0\n', ''),
                     valid + 'Result=success\n', valid.replace('Status=0', 'Status=x'),
                     valid.replace('Result=success', 'Result='), 'x' * 16385):
            with self.subTest(length=len(text)):
                row = self._observe(text)
                self.assertFalse(row['ok'])
                self.assertEqual(row['observation'], 'unknown')

    def test_command_failure(self):
        self.assertNotIn('private detail', self._observe('', 1)['detail'])
        with patch.object(status, 'run', side_effect=status.CommandError('secret')):
            row = status.restore_service_state()
        self.assertFalse(row['ok'])
        self.assertNotIn('secret', row['detail'])
