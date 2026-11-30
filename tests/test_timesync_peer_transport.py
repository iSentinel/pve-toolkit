"""Verify retired archive transport cannot relay arbitrary peer content."""
import io
import json
import unittest
from unittest.mock import patch

import test_timesync_state_contract as fixture
from pve_toolkit_timesync import peer_proxy


class Response(io.BytesIO):
    """Minimal HTTP response with observable bounded reads."""

    def __init__(self, content=b'{}', status=200, **headers):
        super().__init__(content)
        self.status = status
        self.headers = {'Content-Type': 'application/json', **headers}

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
