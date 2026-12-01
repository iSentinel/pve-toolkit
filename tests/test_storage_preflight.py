"""Check the native observation to advisory boundary with synthetic API data."""
import json
import unittest
from unittest.mock import patch

from tools import storage_preflight as preflight

PATH = '/dev/nvme0n1'
NODE = 'pve01'
LOCAL = {'devpath': PATH, 'used': '', 'gpt': 0, 'mounted': 0, 'serial': 'secret'}
SAN = {'devpath': PATH, 'usage': 'unused', 'state': 'optimal', 'serial': 'secret'}


class StoragePreflightTests(unittest.TestCase):
    """No test issues an actual PVE command or opens a device."""

    def report(self, local, san):
        with patch.object(preflight.native, 'read_rows', side_effect=[local, san] * 2) as read:
            result = preflight.preflight(NODE, PATH, 'lvm')
            self.assertEqual(read.call_count, 4)
            return result

    def assert_blocked(self, result):
        self.assertEqual(result['advisory']['workflow'], 'blocked')
        self.assertFalse(result['advisory']['apply_allowed'])
        for key in ('apply_allowed', 'evidence_authenticated', 'live_preflight_verified'):
            self.assertIs(result[key], False)

    def test_unused_local_never_authorizes(self):
        result = self.report([LOCAL], [])
        self.assert_blocked(result)
        evidence = preflight.advisory_evidence(NODE, PATH, result['observation'])
        self.assertIsNone(evidence.in_use)
        self.assertIsNone(evidence.has_signatures)
        self.assertFalse(evidence.identity_verified)
        self.assertFalse(evidence.inventory_complete)
        self.assertNotIn('secret', json.dumps(result))

    def test_unused_san_never_authorizes(self):
        result = self.report([], [SAN])
        self.assert_blocked(result)
        evidence = preflight.advisory_evidence(NODE, PATH, result['observation'])
        self.assertEqual(evidence.kind, 'san')
        self.assertIsNone(evidence.exclusive_access_verified)
        self.assertEqual(evidence.owner, 'unknown')

    def test_partitioned_local_is_adverse(self):
        result = self.report([{**LOCAL, 'used': 'partitions', 'gpt': 1}], [])
        self.assert_blocked(result)
        self.assertIn('usage_reported', result['reported_risk_indicators'])
        self.assertIn('partition_or_gpt_reported', result['reported_risk_indicators'])
        evidence = preflight.advisory_evidence(NODE, PATH, result['observation'])
        self.assertIs(evidence.in_use, True)
        self.assertIs(evidence.has_signatures, True)

    def test_san_degraded_and_used(self):
        result = self.report([], [{**SAN, 'usage': 'lvm', 'state': 'degraded'}])
        self.assert_blocked(result)
        self.assertIn('usage_reported', result['reported_risk_indicators'])
        self.assertIn('san_path_health_not_optimal_or_unknown',
                      result['reported_risk_indicators'])

    def test_overlap(self):
        result = self.report([LOCAL], [SAN])
        self.assert_blocked(result)
        self.assertIn('overlapping_device_labels', result['reported_risk_indicators'])
        self.assertEqual(preflight.advisory_evidence(NODE, PATH,
                         result['observation']).kind, 'unknown')

    def test_partial_and_missing(self):
        result = self.report(None, [])
        self.assert_blocked(result)
        self.assertIn('native_observation_incomplete', result['reported_risk_indicators'])
        self.assertIn('device_label_not_observed', result['reported_risk_indicators'])

    def test_invalid_scope_before_get(self):
        with patch.object(preflight.native, 'observe') as observe:
            for args in (('pve/01', PATH, 'lvm'), (NODE, '/etc/passwd', 'lvm'),
                         (NODE, PATH, 'unsupported')):
                with self.assertRaises(ValueError):
                    preflight.preflight(*args)
            observe.assert_not_called()

    def test_planner_is_called_without_trusted_claims(self):
        with patch.object(preflight.planner, 'select_provisioning',
                          wraps=preflight.planner.select_provisioning) as select:
            result = self.report([LOCAL], [])
        self.assert_blocked(result)
        evidence, request = select.call_args.args
        self.assertFalse(evidence.identity_verified)
        self.assertFalse(evidence.native_workflow_available)
        self.assertEqual(request.nodes, (NODE,))
        self.assertFalse(request.shared)

    def test_final_adverse_evidence_is_preserved(self):
        final = {**SAN, 'used-by-guest': 765432, 'used-by-process': 'private-pid',
                 'state': 'degraded'}
        with patch.object(preflight.native, 'read_rows', side_effect=[
                [], [SAN], [{**LOCAL, 'gpt': 1}], [final]]):
            result = preflight.preflight(NODE, PATH, 'lvm')
        self.assert_blocked(result)
        self.assertFalse(result['observation']['complete'])
        for reason in ('usage_reported', 'partition_or_gpt_reported',
                       'san_path_health_not_optimal_or_unknown', 'overlapping_device_labels'):
            self.assertIn(reason, result['reported_risk_indicators'])
        self.assertNotIn('765432', json.dumps(result))
        self.assertNotIn('private-pid', json.dumps(result))
        evidence = preflight.advisory_evidence(NODE, PATH, result['observation'])
        self.assertIs(evidence.in_use, True)
        self.assertIs(evidence.has_signatures, True)
        self.assertEqual(evidence.kind, 'unknown')

    def test_redaction_on_final_read_does_not_erase_usage(self):
        with patch.object(preflight.native, 'read_rows', side_effect=[
                [], [{**SAN, 'used-by-guest': 765432}], [], [SAN]]):
            result = preflight.preflight(NODE, PATH, 'lvm')
        self.assert_blocked(result)
        self.assertIn('usage_reported', result['reported_risk_indicators'])
        self.assertEqual(result['observation']['final_san']['usage_hints']['used-by-guest'],
                         'unknown')
        self.assertNotIn('765432', json.dumps(result))

    def test_final_only_device_not_reported_absent(self):
        with patch.object(preflight.native, 'read_rows', side_effect=[
                [], [], [LOCAL], []]):
            result = preflight.preflight(NODE, PATH, 'lvm')
        self.assert_blocked(result)
        self.assertTrue(result['observation']['device_observed'])
        self.assertNotIn('device_label_not_observed', result['reported_risk_indicators'])
        self.assertIn('native_observation_incomplete', result['reported_risk_indicators'])

    def test_final_capacity_mismatch_is_adverse(self):
        with patch.object(preflight.native, 'read_rows', side_effect=[
                [{**LOCAL, 'size': 4096}], [{**SAN, 'size': 4096}],
                [{**LOCAL, 'size': 4096}], [{**SAN, 'size': 8192}]]):
            result = preflight.preflight(NODE, PATH, 'lvm')
        self.assert_blocked(result)
        self.assertIn('reported_device_size_mismatch', result['reported_risk_indicators'])
