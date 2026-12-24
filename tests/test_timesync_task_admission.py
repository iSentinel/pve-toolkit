"""Exercise native-only admission without running any host or guest command."""
import unittest
from unittest.mock import patch

import test_timesync_state_contract as fixture

APP = fixture.TASK.ApiApplication
ERROR = fixture.TASK.ApiError
USER = fixture.USER


class TaskAdmission(unittest.TestCase):
    """Separate external observations from the native worker dispatch."""

    def setUp(self):
        self.app = APP()
        self.app.node = 'pve01'
        self.base = '/api/nodes/pve01/v1'

    def test_active_http_routes_refused_before_dispatch(self):
        """No host/VM mutation or active inspection through direct REST."""
        with patch.object(self.app, '_dispatch_authorized') as dispatch:
            for method, path in [('POST', '/host/configure'),
                                 ('POST', '/vms/101/configure'),
                                 ('POST', '/vms/101/disable'),
                                 ('POST', '/vms/101/inspect'),
                                 ('POST', '/support/bundle'),
                                 ('GET', '/vms?inspect=1'),
                                 ('GET', '/vms?inspect=0&inspect=1'),
                                 ('GET', '/vms?%69nspect=true')]:
                with self.subTest(path=path), self.assertRaises(ERROR) as exc:
                    self.app.dispatch(method, self.base + path, {}, USER)
                self.assertEqual(exc.exception.status, 409)
            dispatch.assert_not_called()

    def test_inventory_admitted(self):
        """Continue passive observations with unchanged authorization."""
        with patch.object(self.app, '_dispatch_authorized') as dispatch:
            for path in ('/vms', '/vms?inspect=0', '/host', '/status'):
                self.app.dispatch('GET', self.base + path, {}, USER)
            self.assertEqual(dispatch.call_count, 4)

    def test_host_report_starts_no_second_privilege_check(self):
        """PVE has checked the user. The other routes keep their own check."""
        with patch('pve_toolkit_timesync.api.application.authorize', return_value=False) as check, \
                patch.object(self.app, '_dispatch_local', return_value=(200, {})):
            self.assertEqual(self.app.dispatch('GET', self.base + '/host', {}, USER), (200, {}))
            check.assert_not_called()
            with self.assertRaises(ERROR) as exc:
                self.app.dispatch('GET', self.base + '/status', {}, USER)
            self.assertEqual(exc.exception.status, 403)

    def test_worker_fixed_action_rechecks_acl(self):
        """Worker uses only fixed actions and current authorization."""
        with patch('pve_toolkit_timesync.api.application.authorize', return_value=False), \
                patch.object(self.app, '_dispatch_local') as local:
            with self.assertRaises(ERROR) as exc:
                self.app.dispatch_task('vm.configure', '101', {}, USER)
            self.assertEqual(exc.exception.status, 403)
            with self.assertRaises(ERROR):
                self.app.dispatch_task('unknown', '', {}, USER)
            local.assert_not_called()

    def test_worker_dispatches_exact_route(self):
        """The local worker uses the existing scoped authorized handler."""
        with patch('pve_toolkit_timesync.api.application.authorize', return_value=True), \
                patch.object(self.app, '_dispatch_local', return_value=(200, {})) as local:
            self.assertEqual(self.app.dispatch_task('vm.inspect', '101', {}, USER), (200, {}))
            local.assert_called_once_with('POST', '/vms/101/inspect', {}, {}, USER)

    def test_archive_reads_held_before_local_or_peer_dispatch(self):
        """No retained archive discovery or download, including remote paths."""
        with patch.object(self.app, '_dispatch_authorized') as dispatch:
            for node in ('pve01', 'other'):
                for path in ('/support/bundle/last', '/support/bundle/download?filename=old'):
                    with self.assertRaises(ERROR) as exc:
                        self.app.dispatch('GET', f'/api/nodes/{node}/v1'+path, {}, USER)
                    self.assertEqual(exc.exception.status, 409)
            dispatch.assert_not_called()

    def test_archive_worker_action_refused_before_reservation(self):
        """Even retained archive task identities cannot start a new collection."""
        with patch.object(fixture.TASK, 'reserve') as reserve:
            with self.assertRaises(ValueError):
                fixture.TASK.execute('support.bundle', '', {}, USER.userid,
                                     fixture.TASK_ID, fixture.native_upid())
            reserve.assert_not_called()
        source = fixture.ROOT / ('source/pve9/pve-toolkit-timesync/usr/share/'
                              'perl5/PVE/API2/PVEToolkit/TimeSync.pm')
        self.assertNotIn("'support.bundle'", source.read_text())

    def test_archive_helpers_refuse_without_accessing_directory(self):
        """Old importable entry points cannot read, create or prune archives."""
        from pve_toolkit_timesync import logs_support
        for call in (logs_support.build_support_bundle,
                     logs_support.latest_support_bundle,
                     lambda: logs_support.get_support_bundle('old')):
            with self.assertRaises(RuntimeError):
                call()
        for helper in ('_ensure_bundle_dir', '_build_archive', '_validated_bundle'):
            self.assertFalse(hasattr(logs_support, helper))
