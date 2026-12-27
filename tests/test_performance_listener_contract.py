"""Test the held TCP listener contract in a disposable local fixture."""
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'source/pve9/pve-toolkit-core/usr/share/pve-toolkit'))

import perf_inventory  # noqa: E402
import perf_listener  # noqa: E402
import perf_network  # noqa: E402
import perf_process  # noqa: E402
import perf_sockets  # noqa: E402
import perf_state  # noqa: E402
import performance  # noqa: E402


class ListenerContractTests(unittest.TestCase):
    """Reserve without spawning and verify an owned socket without connecting."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'state'
        self.owner = 'qa@pve!test'
        self.guard = {'bind': '127.0.0.1', 'ifname': 'lo', 'fingerprint': 'a' * 64}
        for name, value in [('STATE_DIR', self.root), ('LEGACY_STATE_DIR', Path(temp.name) / 'old')]:
            mock = patch.object(perf_state, name, value)
            mock.start()
            self.addCleanup(mock.stop)

    def reserve(self, port=9876):
        """Use a synthetic endpoint observation; no production network access."""
        with patch.object(perf_network, 'ensure_local_address'), \
                patch.object(perf_inventory, 'validate_endpoint_guard'):
            return perf_listener.reserve_tcp_listener('127.0.0.1', port, self.owner, self.guard)

    def test_reservation_precedes_any_spawn(self):
        """The internal reservation has a distinct schema and no process side effects."""
        with patch.object(subprocess, 'Popen') as spawn:
            state = self.reserve()
            spawn.assert_not_called()
        self.assertEqual(perf_listener.load_listener_reservation(state['job'], self.owner), state)
        self.assertEqual(state['status'], 'reserved')
        self.assertEqual(perf_state.state_file(state['job']).stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            perf_state.load_state(state['job'], self.owner)

    def test_owner_and_expiry(self):
        """Other principals and stale reservations cannot observe the record."""
        state = self.reserve()
        for owner in ('qa@pve', 'qa@pve!other'):
            with self.assertRaises(ValueError):
                perf_listener.load_listener_reservation(state['job'], owner)
        with patch.object(perf_listener, '_listener_clock_ns', return_value=state['lease']['end_ns']):
            with self.assertRaises(ValueError):
                perf_listener.load_listener_reservation(state['job'], self.owner)

    def test_wall_clock_drift_does_not_extend_or_expire_lease(self):
        """Wall-clock corrections do not determine admission."""
        state = self.reserve()
        for wall in (0, state['expires'] + 1000000):
            with patch.object(time, 'time', return_value=wall):
                self.assertEqual(perf_listener.load_listener_reservation(state['job'], self.owner), state)
        with patch.object(perf_listener, '_listener_clock_ns', return_value=state['lease']['end_ns']):
            with self.assertRaises(ValueError):
                self.claim(state)

    def test_foreign_boot_and_legacy_lease_refused(self):
        """Neither old-format nor foreign-boot reservations are replayed."""
        state = self.reserve()
        with patch.object(perf_listener, '_listener_boot_id', return_value='other-boot'):
            with self.assertRaises(ValueError):
                perf_listener.load_listener_reservation(state['job'], self.owner)
        state.pop('lease')
        perf_state.write_state(state['job'], state)
        with self.assertRaisesRegex(ValueError, 'reconciliation'):
            self.claim(state)

    def test_port_conflict_across_owners_and_expiry(self):
        """Expired records do not prove that an endpoint is safe to reuse."""
        state = self.reserve()
        with patch.object(perf_network, 'ensure_local_address'), \
                patch.object(perf_inventory, 'validate_endpoint_guard'), \
                patch.object(perf_listener, '_listener_clock_ns', return_value=state['lease']['end_ns']):
            with self.assertRaisesRegex(ValueError, 'port reservation'):
                perf_listener.reserve_tcp_listener('127.0.0.1', 9876, 'other@pve', self.guard)
            other = perf_listener.reserve_tcp_listener('127.0.0.1', 9877, 'other@pve', self.guard)
        self.assertNotEqual(state['job'], other['job'])

    def test_malformed_retained_state_blocks_reservation(self):
        """Do not ignore unreadable or unknown records during conflict review."""
        state = self.reserve()
        perf_state.write_state(state['job'], {'schema': 'unknown'})
        with self.assertRaisesRegex(ValueError, 'reconciliation'):
            self.reserve(9877)

    def test_guard_and_legacy_barrier(self):
        """No reservation for wildcard endpoints, stale guard or old state."""
        with self.assertRaises(ValueError):
            perf_listener.reserve_tcp_listener('0.0.0.0', 9876, self.owner, self.guard)
        with self.assertRaises(ValueError):
            perf_listener.reserve_tcp_listener('127.0.0.2', 9876, self.owner, self.guard)
        perf_state.LEGACY_STATE_DIR.mkdir()
        with self.assertRaisesRegex(ValueError, 'Old performance job records'):
            self.reserve()
        self.assertFalse(self.root.exists())

    def test_parser_exact_address_state_and_limits(self):
        """Only the requested explicit LISTEN address and port qualify."""
        header = b'local_address inode\n'
        def row(address, status, inode):
            return f'0: {address}:2694 0:0 {status} 0 0 0 0 0 {inode}\n'.encode()
        endpoint = f'{int.from_bytes(socket.inet_aton("127.0.0.1"), sys.byteorder):08X}'
        table = header + row(endpoint, '0A', 123) + row(endpoint, '01', 456)
        table += row('00000000', '0A', 789)
        self.assertEqual(perf_sockets._tcp_listen_inodes(table, '127.0.0.1', 9876), {'123'})
        with patch.object(perf_sockets, 'MAX_SOCKET_TABLE_BYTES', 8), self.assertRaises(ValueError):
            perf_sockets._tcp_listen_inodes(table, '127.0.0.1', 9876)
        with self.assertRaises(ValueError):
            perf_sockets._tcp_listen_inodes(header + b'broken\n', '127.0.0.1', 9876)

    def claim(self, state):
        """Revalidate a synthetic endpoint and persist the worker claim."""
        with patch.object(perf_inventory, 'validate_endpoint_guard'):
            return perf_listener.claim_listener_reservation(state['job'], self.owner)

    def test_claim_single_use_and_guard_revalidation(self):
        """A failed guard check changes nothing; a successful claim is exclusive."""
        state = self.reserve()
        with patch.object(perf_inventory, 'validate_endpoint_guard', side_effect=ValueError('drift')):
            with self.assertRaises(ValueError):
                perf_listener.claim_listener_reservation(state['job'], self.owner)
        self.assertEqual(perf_listener.load_listener_reservation(state['job'], self.owner), state)
        claimed = self.claim(state)
        self.assertEqual(claimed['status'], 'claimed')
        with self.assertRaisesRegex(ValueError, 'already claimed'):
            self.claim(state)
        self.assertEqual(perf_listener.load_listener_reservation(state['job'], self.owner), claimed)

    def test_association_requires_current_claiming_worker(self):
        """Unclaimed or replaced workers cannot attach a process to the record."""
        state = self.reserve()
        with patch.object(perf_process, 'process_identity') as identity:
            with self.assertRaises(ValueError):
                perf_listener.associate_listener_child(state['job'], self.owner, None)
            identity.assert_not_called()
        claimed = self.claim(state)
        with patch.object(perf_process, 'process_identity', return_value={'boot_id': 'replaced'}):
            with self.assertRaisesRegex(ValueError, 'identity changed'):
                perf_listener.associate_listener_child(state['job'], self.owner, None)
        self.assertEqual(perf_listener.load_listener_reservation(state['job'], self.owner), claimed)

    def test_association_write_failure_preserves_claim(self):
        """A failed publish does not permit a second worker to claim the reservation."""
        from unittest.mock import Mock
        state = self.reserve()
        claimed = self.claim(state)
        child = Mock(pid=12345)
        with patch.object(perf_listener, '_listener_child_current', return_value=True), \
                patch.object(perf_process, 'process_identity',
                             side_effect=lambda pid: claimed['worker_identity']), \
                patch.object(perf_state, 'write_state', side_effect=OSError('fixture')):
            with self.assertRaises(OSError):
                perf_listener.associate_listener_child(state['job'], self.owner, child)
        self.assertEqual(perf_listener.load_listener_reservation(state['job'], self.owner), claimed)
        with self.assertRaises(ValueError):
            self.claim(state)

    def test_owned_loopback_listener_without_connection(self):
        """Observe a real disposable child socket; never send a TCP probe."""
        # Choose a fixture port, release it, reserve and claim before spawning.
        with socket.socket() as temporary:
            temporary.bind(('127.0.0.1', 0))
            port = temporary.getsockname()[1]
        state = self.reserve(port)
        self.claim(state)
        code = ('import socket,time,sys; s=socket.socket(); '
                's.bind(("127.0.0.1",int(sys.argv[1]))); s.listen(); '
                'print("ready",flush=True); time.sleep(15)')
        proc = subprocess.Popen([sys.executable, '-c', code, str(port)], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
            self.assertEqual(proc.stdout.readline(), b'ready\n')
            identity = perf_process.process_identity(proc.pid)
            before = perf_listener.observe_tcp_listener(state['job'], self.owner, proc, identity)
            self.assertFalse(before['socket_observed'])
            associated = perf_listener.associate_listener_child(state['job'], self.owner, proc)
            report = perf_listener.observe_tcp_listener(state['job'], self.owner, proc, identity)
            self.assertTrue(report['socket_observed'], report)
            self.assertFalse(report['measurement_allowed'])
            self.assertNotIn('owner', report)
            report = perf_listener.observe_tcp_listener(state['job'], self.owner, proc, {'boot_id': 'wrong'})
            self.assertFalse(report['socket_observed'])
            with self.assertRaises(ValueError):
                perf_listener.associate_listener_child(state['job'], self.owner, proc)
            other = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(15)'],
                                     start_new_session=True)
            try:
                report = perf_listener.observe_tcp_listener(state['job'], self.owner, other,
                                                            perf_process.process_identity(other.pid))
                self.assertFalse(report['socket_observed'])
            finally:
                other.kill()
                other.wait(timeout=5)
        finally:
            proc.kill()
            proc.wait(timeout=5)
            proc.stdout.close()
        self.assertEqual(perf_listener.load_listener_reservation(state['job'], self.owner), associated)

    def test_listener_admission_remains_held(self):
        """Neither reservation helpers nor readiness expose an execution route."""
        args = performance.build_parser().parse_args(
            ['--owner', self.owner, 'iperf-server', '--bind', '127.0.0.1'])
        with patch.object(os, 'geteuid', return_value=0), \
                patch.object(subprocess, 'Popen') as spawn, self.assertRaisesRegex(ValueError, 'held'):
            performance.dispatch(args)
        spawn.assert_not_called()
        self.assertFalse(self.root.exists())
