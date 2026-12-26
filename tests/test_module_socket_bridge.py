"""Tests for the local socket channel between the PVE API and services.

The native PVE API (Perl, inside pvedaemon) authenticates every caller and
then hands the request to a Toolkit service over a root-only Unix socket.
These tests check the Python side of that channel without touching the
host: request validation, error mapping and one real socket round trip.

Other test modules import ``ROOT`` and ``MODULES`` from here, so this file
also puts every package source folder on the Python import path.
"""

import importlib
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ROOT / 'source/pve9'
# The bridge itself ships in Core; the services ship in their own packages.
sys.path.insert(
    0, str(PACKAGES / 'pve-toolkit-core/usr/lib/python3/dist-packages')
)
for _name in ('timesync', 'sriov'):
    sys.path.insert(
        0, str(PACKAGES / f'pve-toolkit-{_name}/usr/lib/python3/dist-packages')
    )

bridge = importlib.import_module('pve_toolkit_bridge')
# (service module, short name) for every socket service.
MODULES = [
    (importlib.import_module(f'pve_toolkit_{name}.api.server'), name)
    for name in ('timesync', 'sriov')
]


def _line(**fields):
    """Return one encoded request line with sensible defaults."""
    request = {
        'method': 'GET',
        'path': '/api/nodes/n1/v1/status',
        'body': {},
        'userid': 'operator@pam',
    }
    request.update(fields)
    return json.dumps(request).encode() + b'\n'


class ParseRequest(unittest.TestCase):
    """Malformed requests never reach a service."""

    def test_valid_request(self):
        self.assertEqual(
            bridge.parse_request(_line()),
            ('GET', '/api/nodes/n1/v1/status', {}, 'operator@pam'),
        )

    def test_rejects_bad_fields(self):
        cases = [
            (b'not json\n', 400),
            (b'[]\n', 400),
            (_line(method='DELETE'), 405),
            (_line(path='/etc/passwd'), 400),
            (_line(body=[]), 400),
            (_line(userid=''), 400),
            (_line(userid='a\nb'), 400),
        ]
        for raw, status in cases:
            with self.subTest(raw=raw), self.assertRaises(
                bridge.BridgeError
            ) as error:
                bridge.parse_request(raw)
            self.assertEqual(error.exception.status, status)


class RunDispatcher(unittest.TestCase):
    """Service errors keep their status; unexpected errors become 500."""

    def test_passes_identity_and_result(self):
        calls = []

        def dispatch(method, path, body, userid):
            calls.append((method, path, body, userid))
            return 200, {'data': {'ok': True}}

        status, payload = bridge.run_dispatcher(dispatch, _line(body={'a': 1}))
        self.assertEqual((status, payload), (200, {'data': {'ok': True}}))
        self.assertEqual(
            calls,
            [('GET', '/api/nodes/n1/v1/status', {'a': 1}, 'operator@pam')],
        )

    def test_maps_errors(self):
        class Refused(Exception):
            status = 409

        for error, status in (
            (Refused('busy'), 409),
            (RuntimeError('boom'), 500),
        ):

            def dispatch(*_args, error=error):
                raise error

            with self.subTest(status=status):
                result = bridge.run_dispatcher(dispatch, _line())
                self.assertEqual(result[0], status)
                self.assertEqual(result[1]['error']['message'], str(error))


class SocketRoundTrip(unittest.TestCase):
    """One real request over a temporary Unix socket."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / 'api.sock')

    def _start(self, allowed_uid):
        server = bridge.make_server(
            self.path, lambda *args: (200, {'data': list(args)}), allowed_uid
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def test_allowed_caller_gets_answer(self):
        self._start(os.geteuid())
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        status, payload = bridge.request(
            self.path, '/api/nodes/n1/v1/status', 'operator@pam'
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload['data'][3], 'operator@pam')

    def test_other_caller_is_refused(self):
        self._start(os.geteuid() + 1)
        status, _payload = bridge.request(self.path, '/api/nodes/n1/v1/status')
        self.assertEqual(status, 403)

    def test_a_slow_caller_reads_the_refusal(self):
        """The service must not close before the caller has sent all."""
        self._start(os.geteuid() + 1)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(5)
            client.connect(self.path)
            time.sleep(0.2)
            client.sendall(_line())
            with client.makefile('rb') as stream:
                self.assertEqual(json.loads(stream.readline())['status'], 403)

    def test_refuses_to_replace_regular_file(self):
        Path(self.path).write_text('keep')
        with self.assertRaises(RuntimeError):
            bridge.make_server(self.path, lambda *args: (200, {}))
        self.assertEqual(Path(self.path).read_text(), 'keep')


class ServiceModules(unittest.TestCase):
    """Services keep no HTTP listener and no own ticket checks."""

    def test_socket_only_services(self):
        for module, name in MODULES:
            with self.subTest(service=name):
                self.assertTrue(
                    module.DEFAULT_SOCKET.startswith(
                        f'/run/pve-toolkit-{name}d/'
                    )
                )
                self.assertFalse(hasattr(module, 'ThreadingHTTPServer'))
                auth = importlib.import_module(f'pve_toolkit_{name}.pve_auth')
                self.assertFalse(hasattr(auth, 'authenticate_ticket'))
                self.assertFalse(hasattr(auth, 'validate_csrf'))

    def test_dispatch_wraps_userid(self):
        for module, name in MODULES:
            with self.subTest(service=name), patch.object(
                module.APP, 'dispatch', return_value=(200, {})
            ) as call:
                module.dispatch(
                    'GET', '/api/nodes/n1/v1/status', {}, 'operator@pam'
                )
                user = call.call_args.args[3]
                self.assertEqual(user.userid, 'operator@pam')

    def test_cli_help_mentions_socket(self):
        for module, name in MODULES:
            with self.subTest(service=name):
                self.assertIn('--socket', module.build_parser().format_help())


if __name__ == '__main__':
    unittest.main()
