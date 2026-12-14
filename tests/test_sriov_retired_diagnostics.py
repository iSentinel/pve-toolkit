"""Retired SR-IOV diagnostic routes stay refused."""
import importlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_module_socket_bridge import MODULES

server = next(module for module, name in MODULES if name == 'sriov')
app = importlib.import_module('pve_toolkit_sriov.api.application')
support = importlib.import_module('pve_toolkit_sriov.support')
jobs = importlib.import_module('pve_toolkit_sriov.jobs')


class RetiredDiagnosticsTests(unittest.TestCase):
    """Refuse old data paths without reading or mutating retained files."""

    def test_local_dispatch_before_authorization_or_state_access(self):
        application = app.ApiApplication(jobs=Mock(), confirmations=Mock())
        for method, route in [('GET', '/logs'), ('GET', '/logs/download'),
                              ('GET', '/support-bundles'),
                              ('GET', '/support-bundles/download/old.tar.gz'),
                              ('POST', '/support-bundle'), ('POST', '/support/bundle')]:
            with self.subTest(route=route), patch.object(app, 'authorize') as acl:
                with self.assertRaises(app.ApiError) as error:
                    application.dispatch(method, f'/api/nodes/{application.node}/v1{route}',
                                         {}, server.AuthUser('operator@pam'))
                self.assertEqual(error.exception.status, 409)
                acl.assert_not_called()
                application.jobs.submit.assert_not_called()

    def test_no_collection_or_resolution_and_no_queue(self):
        with tempfile.TemporaryDirectory() as temp:
            old = Path(temp) / 'old.tar.gz'
            old.write_bytes(b'evidence')
            manager = jobs.JobManager(Path(temp) / 'jobs')
            with self.assertRaises(ValueError):
                manager.submit('support-bundle', 'operator@pam', Mock())
            for fn, args in [(support.generate_support_bundle, ('node',)),
                             (support.list_support_bundles, ()),
                             (support.resolve_support_bundle, (str(old),))]:
                with self.assertRaises(ValueError):
                    fn(*args)
            self.assertEqual(old.read_bytes(), b'evidence')
            self.assertFalse(manager.directory.exists())
            manager.executor.shutdown()

    def test_retained_archive_job_not_returned(self):
        manager = Mock()
        manager.get.return_value = Mock(kind='support-bundle')
        application = app.ApiApplication(jobs=manager, confirmations=Mock())
        with self.assertRaises(app.ApiError) as error:
            application._job('/jobs/' + 'a' * 32, server.AuthUser('operator@pam'))
        self.assertEqual(error.exception.status, 404)
