"""Tests for the native PVE API methods of SR-IOV and Time Sync.

The Perl modules are loaded with small stand-ins for the PVE base classes
(see ``tests/perl_stubs``), so no Proxmox host is needed. The tests check:

* every route has a known access level, a unique name and a node proxy;
* path values never clash in the native path tree;
* parameters reach the service with the right JSON types;
* a real request travels from the Perl method to a Python socket service.
"""

import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time
import unittest

from test_module_socket_bridge import PACKAGES, bridge

STUBS = Path(__file__).resolve().parent / 'perl_stubs'
PERL_PATHS = [STUBS] + [
    PACKAGES / f'pve-toolkit-{name}/usr/share/perl5'
    for name in ('core', 'sriov', 'timesync')
]
MODULES = {
    'sriov': 'PVE::API2::PVEToolkit::SRIOV',
    'timesync': 'PVE::API2::PVEToolkit::TimeSync',
}

# Loads both modules and prints what they registered as JSON.
LIST_ROUTES = r'''
use JSON::PP;
require PVE::API2::PVEToolkit::SRIOV;
require PVE::API2::PVEToolkit::TimeSync;
my @rows = map { {
    class => $_->{class}, name => $_->{name}, path => $_->{path},
    method => $_->{method}, protected => $_->{protected} // 0,
    proxyto => $_->{proxyto} // '', permissions => $_->{permissions},
    params => [sort keys %{$_->{parameters}->{properties} // {}}],
} } @PVE::RESTHandler::REGISTERED;
print JSON::PP->new->canonical->encode(\@rows);
'''

# Calls one registered method; prints its result or error as JSON.
CALL_METHOD = r'''
use JSON::PP;
my ($class, $name, $socket, $param, $timeout) = @ARGV;
(my $file = "$class.pm") =~ s{::}{/}g;
require $file;
$PVE::PVEToolkit::Bridge::TIMEOUT = $timeout if defined($timeout);
# Send every request to the test socket instead of the real one.
my $real_call = \&PVE::PVEToolkit::Bridge::call;
{ no warnings 'redefine';
  *PVE::PVEToolkit::Bridge::call = sub { $real_call->($socket, $_[1]) }; }
my ($method) = grep { ($_->{name} // '') eq $name }
    @PVE::RESTHandler::REGISTERED;
my $result = eval { $method->{code}->(decode_json($param)) };
my $error = $@;
$error = { code => $error->{code}, msg => $error->{msg} } if ref($error);
print JSON::PP->new->canonical->allow_nonref->encode(
    { result => $result, error => $error || undef });
'''


# The same call, with a no-op alarm signal arriving 0.5 seconds in.
CALL_WITH_SIGNAL = r'''
use Time::HiRes ();
$SIG{ALRM} = sub { };
Time::HiRes::alarm(0.5);
''' + CALL_METHOD


def perl(script, *args):
    """Run a Perl snippet with the stand-ins and package module paths."""
    command = ['perl'] + [f'-I{path}' for path in PERL_PATHS] + ['-e', script]
    result = subprocess.run(
        command + list(args),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class RouteTables(unittest.TestCase):
    """Static properties of every registered method."""

    @classmethod
    def setUpClass(cls):
        cls.rows = perl(LIST_ROUTES)

    def test_both_modules_register_methods(self):
        classes = {row['class'] for row in self.rows}
        self.assertEqual(classes, set(MODULES.values()))

    def test_names_are_unique_per_class(self):
        for class_name in MODULES.values():
            names = [
                row['name'] for row in self.rows if row['class'] == class_name
            ]
            self.assertEqual(len(names), len(set(names)), class_name)

    def test_service_methods_are_protected_and_proxied(self):
        for row in self.rows:
            if row['name'] == 'index':
                continue
            with self.subTest(name=row['name']):
                self.assertEqual(row['protected'], 1)
                self.assertEqual(row['proxyto'], 'node')
                self.assertIn('node', row['params'])

    def test_vm_routes_check_vm_privileges(self):
        for row in self.rows:
            if '{vmid}' not in row['path']:
                continue
            with self.subTest(path=row['path']):
                text = json.dumps(row['permissions'])
                self.assertIn('/vms/{vmid}', text)
                self.assertIn('vmid', row['params'])
                if row['method'] == 'POST':
                    self.assertIn('VM.Config.HWType', text)
                    self.assertIn('Sys.Modify', text)

    def test_reports_without_a_second_check_need_node_read(self):
        """The services trust the native check for these two reports."""
        for module, path in (('sriov', 'attention'), ('timesync', 'host')):
            rows = [row for row in self.rows if row['path'] == path
                    and row['class'] == MODULES[module]]
            with self.subTest(path=path):
                self.assertEqual([row['method'] for row in rows], ['GET'])
                self.assertEqual(rows[0]['permissions'], {'check': [
                    'perm', '/nodes/{node}', ['Sys.Audit', 'Sys.Modify'],
                    'any', 1]})

    def test_mutations_need_sys_modify(self):
        # The Time Sync task method also starts read-only inspections, so it
        # checks Sys.Modify in its code, only for the host change action.
        for row in self.rows:
            if (
                row['method'] == 'POST'
                and row['name'] != 'pve_toolkit_timesync_task'
            ):
                with self.subTest(path=row['path']):
                    self.assertIn('Sys.Modify', json.dumps(row['permissions']))

    def test_path_values_never_clash(self):
        """The native API refuses two value names at one tree position."""
        for class_name in MODULES.values():
            seen = {}
            for row in self.rows:
                if row['class'] != class_name:
                    continue
                parts = row['path'].split('/')
                for depth, part in enumerate(parts):
                    if part.startswith('{'):
                        key = '/'.join(parts[:depth])
                        self.assertEqual(
                            seen.setdefault(key, part), part, row['path']
                        )

    def test_values_and_names_never_share_a_level(self):
        """The native API refuses a value part next to fixed names.

        PVE::RESTHandler stops with "path match error - regex and fixed
        items" when, for example, "backups/{id}" and "backups/restore" are
        both registered. The whole module then fails to load.
        """
        for class_name in MODULES.values():
            levels = {}
            for row in self.rows:
                if row['class'] != class_name or not row['path']:
                    continue
                parts = row['path'].split('/')
                for depth, part in enumerate(parts):
                    key = '/'.join(parts[:depth])
                    levels.setdefault(key, set()).add(part.startswith('{'))
            for key, kinds in levels.items():
                with self.subTest(module=class_name, level=key):
                    self.assertEqual(len(kinds), 1, key)

    def test_services_know_every_route(self):
        """Each native route starts with a path the service handles."""
        for module, class_name in MODULES.items():
            source = (
                PACKAGES
                / f'pve-toolkit-{module}/usr/lib/python3/dist-packages'
                / f'pve_toolkit_{module}/api/application.py'
            ).read_text()
            for row in self.rows:
                if row['class'] != class_name or row['name'] in (
                    'index',
                    'pve_toolkit_timesync_task',
                ):
                    continue
                first = '/' + row['path'].split('/')[0]
                with self.subTest(path=row['path']):
                    self.assertIn(first, source)


class ServiceRoundTrip(unittest.TestCase):
    """A Perl method call reaches a Python socket service and returns."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.socket = str(Path(self.temp.name) / 'api.sock')
        self.calls = []

    def _serve(self, status, payload):
        def dispatch(method, path, body, userid):
            self.calls.append((method, path, body, userid))
            return status, payload

        server = bridge.make_server(self.socket, dispatch, os.geteuid())
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def _call(self, module, name, param):
        return perl(
            CALL_METHOD, MODULES[module], name, self.socket, json.dumps(param)
        )

    def test_post_body_types_and_identity(self):
        self._serve(200, {'data': {'ok': 1}, 'confirm_token': 'abc'})
        answer = self._call(
            'sriov',
            'sriov_post_vms_vmid_sriov_apply',
            {
                'node': 'n1',
                'vmid': '101',
                'vf_pcis': '0000:01:00.1,0000:01:00.2',
                'confirm_token': 'abc',
            },
        )
        self.assertIsNone(answer['error'])
        self.assertEqual(
            answer['result'], {'data': {'ok': 1}, 'confirm_token': 'abc'}
        )
        method, path, body, userid = self.calls[0]
        self.assertEqual(
            (method, path, userid),
            ('POST', '/api/nodes/n1/v1/vms/101/sriov/apply', 'operator@pam'),
        )
        self.assertEqual(body['vf_pcis'], ['0000:01:00.1', '0000:01:00.2'])

    def test_service_path_can_differ_from_native_path(self):
        self._serve(200, {'data': {}})
        self._call('sriov', 'sriov_get_backups_readiness_backup_id_',
                   {'node': 'n1', 'backup_id': 'b-1'})
        self.assertEqual(self.calls[0][1], '/api/nodes/n1/v1/backups/b-1/readiness')

    def test_get_arguments_go_to_query(self):
        self._serve(200, {'data': []})
        self._call('timesync', 'timesync_vms', {'node': 'n1'})
        self.assertEqual(
            self.calls[0][:3], ('GET', '/api/nodes/n1/v1/vms', {})
        )

    def test_task_vm_id_mistakes_are_request_errors(self):
        """A wrong or missing VM ID is the caller's mistake: HTTP 400."""
        cases = (({'action': 'host.inspect', 'vmid': 100}, 'Unexpected VM ID'),
                 ({'action': 'vm.inspect'}, 'VM ID required'))
        for param, text in cases:
            with self.subTest(action=param['action']):
                answer = perl(
                    CALL_METHOD, MODULES['timesync'],
                    'pve_toolkit_timesync_task', self.socket,
                    json.dumps({'node': 'n1', **param}))
                self.assertEqual(answer['error'],
                                 {'code': 400, 'msg': text + '\n'})
        self.assertEqual(self.calls, [])

    def test_service_error_keeps_status(self):
        self._serve(409, {'error': {'message': 'busy'}})
        answer = self._call('timesync', 'timesync_status', {'node': 'n1'})
        self.assertEqual(answer['error'], {'code': 409, 'msg': 'busy\n'})

    def test_missing_service_is_503(self):
        answer = self._call('timesync', 'timesync_status', {'node': 'n1'})
        self.assertEqual(answer['error']['code'], 503)


# Prints the time limit Bridge.pm uses for one service call.
PRINT_TIMEOUT = r'''
require PVE::PVEToolkit::Bridge;
print $PVE::PVEToolkit::Bridge::TIMEOUT;
'''

# Seconds pveproxy waits for pvedaemon before it answers HTTP 596 itself
# (proxy_request in PVE/APIServer/AnyEvent.pm, PVE 9).
PVEPROXY_TIMEOUT = 30


class ServiceTimeouts(unittest.TestCase):
    """A stuck service never holds a pvedaemon worker past the limit."""

    def test_limit_ends_before_pveproxy_gives_up(self):
        """The user must get the Toolkit 504 message, not pveproxy's 596.

        A few seconds are kept free for pvedaemon to pick up the request
        and for pveproxy to pass the answer on.
        """
        limit = perl(PRINT_TIMEOUT)
        self.assertLessEqual(limit, PVEPROXY_TIMEOUT - 5)

    LIMIT = 1  # seconds, passed to the Perl call as its whole time limit

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.socket = str(Path(self.temp.name) / 'api.sock')
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(self.listener.close)
        self.listener.bind(self.socket)

    def _call(self):
        """Call one read method and return (answer, seconds taken)."""
        started = time.monotonic()
        answer = perl(CALL_METHOD, MODULES['timesync'], 'timesync_status',
                      self.socket, json.dumps({'node': 'n1'}),
                      str(self.LIMIT))
        return answer, time.monotonic() - started

    def _fill_queue(self):
        """Open connections nobody accepts until the queue is full."""
        self.listener.listen(0)
        for _ in range(64):
            client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(client.close)
            client.setblocking(False)
            try:
                client.connect(self.socket)
            except BlockingIOError:
                return
        self.fail('the socket queue never filled up')

    def test_full_queue_fails_fast_without_sending(self):
        self._fill_queue()
        answer, seconds = self._call()
        self.assertEqual(answer['error']['code'], 503)
        self.assertIn('nothing was sent', answer['error']['msg'])
        self.assertLess(seconds, self.LIMIT + 2)

    def test_signal_does_not_end_the_wait(self):
        """A signal during the wait must not turn into an early 504.

        pvedaemon workers get signals, for example when the daemon
        reloads. The service here answers after 1.5 seconds; an alarm
        signal reaches the Perl call after 0.5 seconds.
        """
        self.listener.listen(1)

        def answer_late():
            connection, _ = self.listener.accept()
            with connection:
                connection.recv(65536)
                time.sleep(1.5)
                reply = {'status': 200, 'payload': {'data': {'ok': 1}}}
                connection.sendall(json.dumps(reply).encode() + b'\n')

        threading.Thread(target=answer_late, daemon=True).start()
        started = time.monotonic()
        answer = perl(CALL_WITH_SIGNAL, MODULES['timesync'],
                      'timesync_status', self.socket,
                      json.dumps({'node': 'n1'}), '5')
        self.assertIsNone(answer['error'])
        self.assertEqual(answer['result'], {'data': {'ok': 1}})
        self.assertGreater(time.monotonic() - started, 1.4)

    def test_silent_service_times_out(self):
        self.listener.listen(1)
        accepted = []

        def accept_and_wait():
            connection, _ = self.listener.accept()
            accepted.append(connection)

        threading.Thread(target=accept_and_wait, daemon=True).start()
        answer, seconds = self._call()
        for connection in accepted:
            connection.close()
        self.assertEqual(answer['error']['code'], 504)
        self.assertIn('check its state', answer['error']['msg'])
        self.assertLess(seconds, self.LIMIT + 2)


if __name__ == '__main__':
    unittest.main()
