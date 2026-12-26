"""Check conservative TCP port observations without connecting or probing."""
import socket
import unittest
from unittest.mock import patch

import test_performance_listener_contract as fixture
import perf_listener
import perf_sockets


class ExternalConflictTests(unittest.TestCase):
    """Use isolated state and disposable local sockets."""

    setUp = fixture.ListenerContractTests.setUp
    reserve = fixture.ListenerContractTests.reserve
    claim = fixture.ListenerContractTests.claim

    def test_ipv4_wildcard_conflict(self):
        """A wildcard listener blocks an explicit IPv4 reservation."""
        with socket.socket() as listener:
            listener.bind(('0.0.0.0', 0))
            listener.listen()
            with self.assertRaisesRegex(ValueError, 'External TCP port conflict'):
                self.reserve(listener.getsockname()[1])
        self.assertEqual(list(self.root.glob('*.json')), [])

    def test_ipv6_wildcard_even_v6only_conflicts(self):
        """Do not infer IPV6_V6ONLY or dual-stack compatibility from proc."""
        try:
            listener = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        except OSError as exc:
            self.skipTest(str(exc))
        with listener:
            try:
                listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                listener.bind(('::', 0))
                listener.listen()
            except OSError as exc:
                self.skipTest(str(exc))
            with self.assertRaisesRegex(ValueError, 'External TCP port conflict'):
                self.reserve(listener.getsockname()[1])
        self.assertEqual(list(self.root.glob('*.json')), [])

    def test_conflict_appearing_after_reservation_blocks_claim(self):
        """A later external socket must not permit worker claim."""
        with socket.socket() as temporary:
            temporary.bind(('127.0.0.1', 0))
            port = temporary.getsockname()[1]
        state = self.reserve(port)
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', port))
            listener.listen()
            with self.assertRaisesRegex(ValueError, 'External TCP port conflict'):
                self.claim(state)
        self.assertEqual(perf_listener.load_listener_reservation(state['job'], self.owner), state)

    def test_missing_or_malformed_family_fails_closed(self):
        """An unreadable family or malformed endpoint is not an empty table."""
        header = b'local_address inode\n'
        for response in (OSError('unavailable'), header + b'0: broken 0:0 0A 0 0 0 0 0 123\n'):
            with patch.object(perf_sockets, '_read_tcp_table', side_effect=[header, response]):
                with self.assertRaisesRegex(ValueError, 'observation unavailable'):
                    self.reserve()
        self.assertEqual(list(self.root.glob('*.json')), [])

    def test_parser_same_port_all_addresses_and_states(self):
        """Conservatively count all LISTEN addresses, not established flows."""
        table = (b'local_address inode\n'
                 b'0: 00000000000000000000000000000000:2694 0:0 0A 0 0 0 0 0 11\n'
                 b'1: 00000000000000000000000001000000:2694 0:0 0A 0 0 0 0 0 12\n'
                 b'2: 00000000000000000000000001000000:2694 0:0 01 0 0 0 0 0 13\n'
                 b'3: 00000000000000000000000001000000:2695 0:0 0A 0 0 0 0 0 14\n')
        self.assertEqual(perf_sockets._tcp_port_listeners(table, 9876, 32), {'11', '12'})
        with patch.object(perf_sockets, 'MAX_SOCKET_TABLE_BYTES', 8):
            with self.assertRaises(ValueError):
                perf_sockets._tcp_port_listeners(table, 9876, 32)
