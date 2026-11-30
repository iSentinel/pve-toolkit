"""Exercise observation of retained listener state without release or replay."""
import unittest
from unittest.mock import patch

import test_performance_listener_contract as fixture

PERF = fixture.PERF


class ListenerReconciliationTests(unittest.TestCase):
    """Reconciliation reports uncertainty and never modifies saved state."""

    setUp = fixture.ListenerContractTests.setUp
    reserve = fixture.ListenerContractTests.reserve
    claim = fixture.ListenerContractTests.claim

    def test_expired_claim_is_read_only(self):
        """An expired claim and clear port never prove cleanup or permit release."""
        state = self.claim(self.reserve())
        path = PERF.state_file(state['job'])
        original = path.read_bytes()
        with patch.object(PERF, '_listener_clock_ns', return_value=state['lease']['end_ns']), \
                patch.object(PERF, '_observed_tcp_port_listeners', return_value=set()), \
                patch.object(PERF.os, 'kill') as kill, patch.object(PERF.os, 'killpg') as killpg:
            report = PERF.observe_listener_reconciliation(state['job'], self.owner)
        self.assertEqual(report['lease'], 'expired')
        self.assertEqual(report['worker'], 'identity-observed')
        self.assertEqual(report['child'], 'not-recorded')
        self.assertEqual(report['port'], 'no-listener-observed')
        for key in ('cleanup_verified', 'release_allowed', 'measurement_allowed'):
            self.assertIs(report[key], False)
        kill.assert_not_called()
        killpg.assert_not_called()
        self.assertEqual(path.read_bytes(), original)

    def test_foreign_boot_and_unavailable_proc(self):
        """A foreign boot or inaccessible process is not proof of cleanup."""
        state = self.claim(self.reserve())
        with patch.object(PERF, '_listener_boot_id', return_value='other-boot'), \
                patch.object(PERF, 'process_identity', side_effect=PermissionError()), \
                patch.object(PERF, '_observed_tcp_port_listeners', side_effect=OSError()):
            report = PERF.observe_listener_reconciliation(state['job'], self.owner)
        self.assertEqual(report['lease'], 'foreign-boot')
        self.assertEqual(report['worker'], 'unavailable')
        self.assertEqual(report['port'], 'unavailable')
        self.assertFalse(report['release_allowed'])

    def test_owner_and_missing_record(self):
        """No cross-principal reads or state creation on missing record."""
        with self.assertRaises(OSError):
            PERF.observe_listener_reconciliation('a' * 32, self.owner)
        self.assertFalse(self.root.exists())
        state = self.reserve()
        with self.assertRaises(ValueError):
            PERF.observe_listener_reconciliation(state['job'], 'qa@pve')

    def test_malformed_identity_never_reads_proc(self):
        """Malformed identity is explicit and cannot trigger a process lookup."""
        state = self.claim(self.reserve())
        state['worker_pid'] = -1
        state['lease'] = {}
        PERF.write_state(state['job'], state)
        with patch.object(PERF, 'process_identity') as lookup, \
                patch.object(PERF, '_observed_tcp_port_listeners', return_value={'123'}):
            report = PERF.observe_listener_reconciliation(state['job'], self.owner)
        lookup.assert_not_called()
        self.assertEqual(report['worker'], 'invalid')
        self.assertEqual(report['lease'], 'invalid')
        self.assertEqual(report['port'], 'listener-observed')
        self.assertFalse(report['release_allowed'])

    def test_changed_record_withholds_reconciliation(self):
        """Same-byte replacement during port observation invalidates report."""
        state = self.claim(self.reserve())
        path = PERF.state_file(state['job'])

        def observe(port):
            replacement = self.root / 'replacement'
            replacement.write_bytes(path.read_bytes())
            replacement.chmod(0o600)
            replacement.replace(path)
            return set()

        with patch.object(PERF, '_observed_tcp_port_listeners', side_effect=observe):
            with self.assertRaisesRegex(ValueError, 'changed during reconciliation'):
                PERF.observe_listener_reconciliation(state['job'], self.owner)
