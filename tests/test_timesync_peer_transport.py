"""Verify retired archive transport cannot relay arbitrary peer content."""
import io
import http.client
import ssl
import subprocess
from email.message import Message
import socket
import tempfile
import threading
import time
from pathlib import Path
import json
import unittest
from unittest.mock import Mock, patch

import test_timesync_state_contract as fixture
from pve_toolkit_timesync import peer_proxy


class Response(io.BytesIO):
    """Minimal HTTP response with observable bounded reads."""

    def __init__(self, content=b'{}', status=200, **headers):
        super().__init__(content)
        self.status = status
        self.headers = Message()
        for key, value in {'Content-Type': 'application/json', **headers}.items():
            self.headers[key] = value

    def getheader(self, key):
        """Return a supplied response header."""
        return self.headers.get(key)


class PeerTransport(unittest.TestCase):
    """Test JSON-only peer observations without network access."""

    def test_json_object(self):
        """Preserve the successful observation and status."""
        result = peer_proxy._json_response('node', Response(b'{"data":[]}'))
        self.assertEqual((result.status, json.loads(result.body)), (200, {'data': []}))

    def test_archive_headers(self):
        """Reject attachment and old streaming headers before reading."""
        for name in ('Content-Disposition', 'X-PVE-Toolkit-TimeSync-Stream'):
            response = Response(**{name: '1'})
            with self.assertRaises(ValueError):
                peer_proxy._json_response('node', response)
            self.assertEqual(response.tell(), 0)

    def test_non_json_unavailable(self):
        """Do not return or read a missing peer's raw response body."""
        for status in (404, 501):
            response = Response(b'private', status, **{'Content-Type': 'text/html'})
            result = peer_proxy._json_response('node', response)
            self.assertEqual(json.loads(result.body)['error']['code'], 'plugin_unavailable')
            self.assertNotIn(b'private', result.body)
            self.assertEqual(response.tell(), 0)

    def test_invalid_and_large_response(self):
        """Reject wrong MIME, malformed/non-object JSON and oversized data."""
        with patch.object(peer_proxy, 'MAX_PEER_BYTES', 16):
            for response in (Response(b'[]'), Response(b'{'), Response(b'{' + b' ' * 20),
                             Response(**{'Content-Type': 'application/gzip'})):
                with self.assertRaises(ValueError):
                    peer_proxy._json_response('node', response)
                self.assertLessEqual(response.tell(), 17)

    def test_strict_json(self):
        """Reject ambiguous nested objects, invalid encoding and nonfinite numbers."""
        for raw in (b'{"a":1,"a":2}', b'{"a":[{"b":1,"b":2}]}',
                    b'{"a":NaN}', b'{"a":Infinity}', b'{"a":-Infinity}',
                    b'{"a":1e999}', b'{"a":-1e999}', b'{"a":"\xff"}',
                    b'{"a":' + b'[' * 1200 + b'0' + b']' * 1200 + b'}'):
            with self.subTest(raw=raw[:40]), self.assertRaises(ValueError):
                peer_proxy._json_response('node', Response(raw))
        self.assertEqual(peer_proxy._strict_json(b'{"a":1.5}'), {'a': 1.5})

    def test_membership_validation(self):
        """Check bounded membership and strict numeric destination identity."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'members'
            with patch.object(peer_proxy, 'MEMBERS_FILE', path):
                for value in ('192.0.2.1', '2001:db8::1'):
                    path.write_text(json.dumps({'nodelist': {'peer': {'ip': value}}}))
                    self.assertEqual(peer_proxy._peer_address('peer'), value)
                for value in (123, True, 'localhost', '::ffff:127.0.0.1',
                              '::', '127.0.0.1', '224.0.0.1', 'fe80::1%eth0'):
                    path.write_text(json.dumps({'nodelist': {'peer': {'ip': value}}}))
                    with self.subTest(value=value), self.assertRaises(ValueError):
                        peer_proxy._peer_address('peer')
                path.write_text('{"nodelist":{"peer":{"ip":"192.0.2.1","ip":"192.0.2.2"}}}')
                with self.assertRaises(ValueError):
                    peer_proxy._peer_address('peer')
                with patch.object(peer_proxy, 'MAX_MEMBERS_BYTES', 8):
                    with self.assertRaises(ValueError):
                        peer_proxy._peer_address('peer')

    def test_peer_snapshot_change(self):
        """Reject observed changes in either selected address or leaf."""
        for address, cert in (('192.0.2.2', b'leaf'), ('192.0.2.1', b'new')):
            with self.subTest(address=address, cert=cert), \
                 patch.object(peer_proxy, '_peer_address', return_value=address), \
                 patch.object(peer_proxy, '_expected_certificate', return_value=cert):
                with self.assertRaises(ValueError):
                    peer_proxy._check_peer_snapshot('peer', '192.0.2.1', b'leaf')

    def test_change_before_and_after_request(self):
        """A changed peer never sends credentials or returns stale evidence."""
        for after in (False, True):
            conn = Mock()
            conn.getresponse.return_value.__enter__ = Mock(return_value=Response())
            conn.getresponse.return_value.__exit__ = Mock(return_value=False)
            checks = [None, ValueError('changed')] if after else [ValueError('changed')]
            with self.subTest(after=after), \
                 patch.object(peer_proxy, 'validate_peer', return_value='192.0.2.1'), \
                 patch.object(peer_proxy, '_expected_certificate', return_value=b'leaf'), \
                 patch.object(peer_proxy.ssl, 'create_default_context'), \
                 patch.object(peer_proxy.http.client, 'HTTPSConnection', return_value=conn), \
                 patch.object(peer_proxy, '_connect_verified'), \
                 patch.object(peer_proxy, '_check_peer_snapshot', side_effect=checks):
                with self.assertRaises(ValueError):
                    peer_proxy.forward_to_peer('peer', 'GET', '/api', b'', {'Cookie': 'fixture'})
            self.assertEqual(conn.request.call_count, int(after))
            conn.close.assert_called_once()

    def test_absolute_deadline_on_dripping_response(self):
        """Slow headers and bodies cannot extend an established I/O deadline."""
        header = b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n'
        for initial in (b'', header):
            with self.subTest(headers_sent=bool(initial)):
                self._assert_drip_timeout(initial, header if not initial else b'{}' * 100)

    def _assert_drip_timeout(self, initial, drip):
        """Use a real socketpair, not a mocked timeout or live PVE request."""
        left, right = socket.socketpair()
        stop = threading.Event()
        left.settimeout(2)

        def writer():
            try:
                right.sendall(initial)
                for byte in drip:
                    if stop.wait(0.035):
                        break
                    right.sendall(bytes([byte]))
            except OSError:
                pass

        thread = threading.Thread(target=writer, daemon=True)
        thread.start()
        response = http.client.HTTPResponse(left)
        start = time.monotonic()
        try:
            with self.assertRaises(TimeoutError):
                with peer_proxy._network_deadline(left, start + 0.05):
                    response.begin()
                    peer_proxy._json_response('peer', response)
            self.assertLess(time.monotonic() - start, 1.0)
        finally:
            stop.set()
            response.close()
            left.close()
            right.close()
            thread.join(1)

    def test_truncated_and_encoded_response(self):
        """A complete JSON prefix is insufficient when HTTP framing is incomplete."""
        with self.assertRaises(ValueError):
            peer_proxy._json_response('peer', Response(**{'Content-Encoding': 'gzip'}))
        left, right = socket.socketpair()
        try:
            right.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n'
                          b'Content-Length: 9\r\n\r\n{}')
            right.shutdown(socket.SHUT_WR)
            with http.client.HTTPResponse(left) as response:
                response.begin()
                with self.assertRaises(ValueError):
                    peer_proxy._json_response('peer', response)
        finally:
            left.close()
            right.close()

    def test_ambiguous_response_framing(self):
        """Reject duplicate headers, conflicting framing and invalid lengths."""
        for headers in ({'Content-Length': '-1'}, {'Content-Length': '1, 1'},
                        {'Content-Length': '2', 'Transfer-Encoding': 'chunked'},
                        {'Transfer-Encoding': 'gzip'}, {'Content-Length': '999999999'}):
            with self.subTest(headers=headers), self.assertRaises(ValueError):
                peer_proxy._json_response('peer', Response(**headers))
        response = Response()
        response.headers['Content-Type'] = 'text/plain'
        with self.assertRaises(ValueError):
            peer_proxy._json_response('peer', response)

    def test_tls_deadline_after_connection_close(self):
        """Exercise TLS shutdown with an HTTP response retaining a socket file."""
        with tempfile.TemporaryDirectory() as tmp:
            key, cert = Path(tmp) / 'key.pem', Path(tmp) / 'cert.pem'
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048',
                            '-nodes', '-keyout', str(key), '-out', str(cert),
                            '-days', '1', '-subj', '/CN=fixture'], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=10)
            server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.load_cert_chain(cert, key)
            client = ssl.create_default_context(cafile=str(cert))
            self._assert_tls_timeout(server, client)

    def _assert_tls_timeout(self, server, client):
        left, right = socket.socketpair()
        left.settimeout(2)
        right.settimeout(2)
        stop = threading.Event()

        def writer():
            try:
                with server.wrap_socket(right, server_side=True) as peer:
                    peer.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n'
                                 b'Connection: close\r\nContent-Length: 2\r\n\r\n{')
                    stop.wait(2)
            except OSError:
                pass

        thread = threading.Thread(target=writer, daemon=True)
        thread.start()
        try:
            with client.wrap_socket(left, server_hostname='fixture') as peer:
                with http.client.HTTPResponse(peer) as response:
                    response.begin()
                    peer.close()  # HTTPConnection closes its reference on will_close.
                    start = time.monotonic()
                    with self.assertRaises(TimeoutError):
                        with peer_proxy._network_deadline(peer, start + 0.05):
                            peer_proxy._json_response('peer', response)
                    self.assertLess(time.monotonic() - start, 1.0)
        finally:
            stop.set()
            left.close()
            right.close()
            thread.join(2)

    def test_hop_header(self):
        """Use a valid HTTP field name consistently in both transports."""
        self.assertEqual(peer_proxy._forward_headers({})['X-PVE-Toolkit-Forwarded'], '1')
        with self.assertRaises(ValueError):
            peer_proxy.validate_peer('other', 'local', {'X-PVE-Toolkit-Forwarded': '1'})
        root = fixture.ROOT / 'source/pve9/pve-toolkit-timesync'
        proxy = root / 'usr/lib/pve-toolkit-timesync/pve-integration/perl/PVEToolkitTimeSyncProxy.pm'
        self.assertIn('X-PVE-Toolkit-Forwarded', proxy.read_text())

    def test_purge_has_no_retained_data_removal(self):
        """Do not ship the dormant destructive purge body."""
        script = fixture.ROOT / 'source/pve9/pve-toolkit-timesync/DEBIAN/postrm'
        text = script.read_text()
        self.assertNotIn('rm -', text)
        self.assertIn('exit 2', text)
