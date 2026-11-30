"""Inject retained listener identity races without admitting measurements."""
import unittest
from unittest.mock import Mock, patch

import test_performance_listener_contract as fixture

PERF = fixture.PERF


class ListenerSnapshotTests(unittest.TestCase):
    """Changed state must not be overwritten or reported as ready."""

    setUp = fixture.ListenerContractTests.setUp
    reserve = fixture.ListenerContractTests.reserve
    claim = fixture.ListenerContractTests.claim

    def replace_record(self, job):
        """Replace a retained record with byte-identical contents."""
        path = PERF.state_file(job)
        replacement = self.root / 'replacement'
        replacement.write_bytes(path.read_bytes())
        replacement.chmod(0o600)
        replacement.replace(path)

    def test_claim_rejects_replacement(self):
        state = self.reserve()
        with patch.object(PERF, 'validate_endpoint_guard',
                          side_effect=lambda _: self.replace_record(state['job'])):
            with self.assertRaisesRegex(ValueError, 'reservation changed'):
                PERF.claim_listener_reservation(state['job'], self.owner)
        self.assertEqual(PERF.load_listener_reservation(state['job'], self.owner), state)

    def test_association_rejects_replaced_claim(self):
        state = self.reserve()
        with patch.object(PERF, 'validate_endpoint_guard'):
            claimed, snapshot = PERF._claim_listener(state['job'], self.owner)
        self.replace_record(state['job'])
        with patch.object(PERF, 'process_identity') as identity:
            with self.assertRaisesRegex(ValueError, 'claim changed'):
                PERF.associate_listener_child(state['job'], self.owner, Mock(pid=123),
                                             expected=snapshot)
            identity.assert_not_called()
        self.assertEqual(PERF.load_listener_reservation(state['job'], self.owner), claimed)

    def test_readiness_rejects_replacement_during_observation(self):
        state = self.claim(self.reserve())

        def observe(*args):
            self.replace_record(state['job'])
            return {'socket_observed': True, 'measurement_allowed': False}

        with patch.object(PERF, '_observe_tcp_socket', side_effect=observe):
            report = PERF.observe_tcp_listener(state['job'], self.owner, Mock(), {})
        self.assertFalse(report['socket_observed'])
        self.assertEqual(report['observation'], 'unavailable')

    def test_create_only_collision_after_admission(self):
        state = self.reserve()
        original = PERF.state_file(state['job']).read_bytes()
        # Force the same UUID but a different port so only the ID guard matters.
        with patch.object(PERF.uuid, 'uuid4', return_value=Mock(hex=state['job'])), \
                patch.object(PERF.os.path, 'lexists', return_value=False):
            with self.assertRaises(FileExistsError):
                self.reserve(9877)
        self.assertEqual(PERF.state_file(state['job']).read_bytes(), original)
