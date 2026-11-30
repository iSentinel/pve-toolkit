"""Require exact peer certificate identity before forwarding credentials."""
import importlib
from pathlib import Path
import ssl
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_module_http_auth import MODULES, ROOT

PEERS = [importlib.import_module(module.__package__.rsplit('.', 1)[0] + '.peer_proxy')
         for module, _, _ in MODULES]


class PeerCertificateBinding(unittest.TestCase):
    """Verify both peer transports without contacting a live cluster."""

    def test_matching_leaf_disables_implicit_reconnect(self):
        for peer in PEERS:
            conn = Mock()
            conn.sock.getpeercert.return_value = b'expected'
            peer._connect_verified(conn, b'expected')
            conn.connect.assert_called_once_with()
            conn.sock.getpeercert.assert_called_once_with(binary_form=True)
            self.assertEqual(conn.auto_open, 0)

    def test_mismatch_never_sends_cookie(self):
        for peer in PEERS:
            for actual in (None, b'other-node'):
                with self.subTest(peer=peer.__name__, actual=actual):
                    conn = Mock()
                    conn.sock.getpeercert.return_value = actual
                    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                    with patch.object(peer, 'validate_peer'), \
                         patch.object(peer, '_expected_certificate', return_value=b'expected'), \
                         patch.object(peer, '_peer_address', return_value='192.0.2.1'), \
                         patch.object(peer.ssl, 'create_default_context', return_value=context), \
                         patch.object(peer.http.client, 'HTTPSConnection', return_value=conn):
                        with self.assertRaises(ValueError):
                            peer.forward_to_peer('peer', 'GET', '/api', b'', {'Cookie': 'fixture'})
                    conn.request.assert_not_called()
                    conn.close.assert_called_once_with()
                    self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)

    def test_certificate_read_and_custom_refusal(self):
        for peer in PEERS:
            with tempfile.TemporaryDirectory() as tmp, \
                 patch.object(peer, 'NODES_ROOT', Path(tmp)):
                directory = Path(tmp) / 'node-1'
                directory.mkdir()
                (directory / 'pve-ssl.pem').write_text(ssl.DER_cert_to_PEM_cert(b'leaf'))
                self.assertEqual(peer._expected_certificate('node-1'), b'leaf')
                with self.assertRaises(ValueError):
                    peer._expected_certificate('../node-1')
                (directory / 'pveproxy-ssl.pem').touch()
                with self.assertRaises(ValueError):
                    peer._expected_certificate('node-1')

    def test_sriov_hop_header(self):
        peer = next(peer for peer in PEERS if 'sriov' in peer.__name__)
        self.assertEqual(peer._forward_headers({})['X-PVE-Toolkit-Forwarded'], '1')
        path = next((ROOT / 'source').rglob('PVEToolkitSriovProxy.pm'))
        self.assertIn('X-PVE-Toolkit-Forwarded', path.read_text())
        self.assertNotIn('X-PVE Toolkit-Forwarded', path.read_text())
