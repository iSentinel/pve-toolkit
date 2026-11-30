"""Retired SR-IOV diagnostic routes and JSON-only peer boundary."""
import importlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_module_http_auth import MODULES, ROOT

server = next(module for module, _, prefix in MODULES if prefix == 'PVETK_SRIOV')
app = importlib.import_module('pve_toolkit_sriov.api.application')
peer = importlib.import_module('pve_toolkit_sriov.peer_proxy')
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

    def test_http_refusal_precedes_peer_forwarding(self):
        handler = Mock(app=app.ApiApplication(jobs=Mock(), confirmations=Mock()),
                       path='/api/nodes/peer/v1/support-bundles/download/old.tar.gz')
        handler._authenticate.return_value = server.AuthUser('operator@pam')
        handler._decode_json.return_value = {}
        with patch.object(server, 'forward_to_peer') as forward:
            server.SriovRequestHandler._handle(handler, 'GET')
        forward.assert_not_called()
        self.assertEqual(handler._send_json.call_args.args[0], 409)
        handler._target_node.assert_not_called()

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

    def test_peer_json_bounded_and_archive_rejected(self):
        for content_type, disposition, payload in [
            ('application/gzip', None, b'{}'),
            ('application/json', 'attachment', b'{}'),
            ('application/json', None, b'[]'),
            ('application/json', None, b'invalid'),
            ('application/json', None, b' ' * 17),
        ]:
            with self.subTest(content_type=content_type, disposition=disposition, payload=payload):
                response = Mock(status=200)
                response.getheader.side_effect = {'Content-Type': content_type,
                                                  'Content-Disposition': disposition}.get
                response.read.return_value = payload
                with patch.object(peer, 'MAX_PEER_BYTES', 16), self.assertRaises(ValueError):
                    peer._json_response(response)
                if disposition or content_type != 'application/json':
                    response.read.assert_not_called()
                else:
                    response.read.assert_called_once_with(17)
        response = Mock(status=200)
        response.getheader.side_effect = {'Content-Type': 'application/json; charset=utf-8'}.get
        response.read.return_value = b'{"data":[]}'
        self.assertEqual(peer._json_response(response).body, b'{"data":[]}')
