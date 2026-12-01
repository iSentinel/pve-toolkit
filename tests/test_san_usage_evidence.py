"""Positive SAN usage and path-count evidence is advisory, never clearance."""
import json
import unittest
from unittest.mock import patch

from tools import native_device_observation as native
from tools import storage_preflight as preflight

PATH = '/dev/sda'
BASE = {'devpath': PATH, 'usage': 'unused', 'state': 'optimal',
        'paths-total': 2, 'paths-active': 2, 'paths-expected': 2}


class SanUsageEvidenceTests(unittest.TestCase):
    """Verify field projection, redaction, and conservative preflight."""

    def report(self, **extra):
        with patch.object(native, 'read_rows', side_effect=[[], [{**BASE, **extra}]] * 2):
            return preflight.preflight('pve01', PATH, 'lvm')

    def test_reported_storage_process_guest(self):
        result = self.report(**{'used-by-storage': 'private-store',
                                'used-by-process': '999 (private-process)',
                                'used-by-guest': 987654})
        self.assertIn('usage_reported', result['reported_risk_indicators'])
        self.assertEqual(set(result['observation']['san']['usage_hints'].values()),
                         {'reported'})
        for value in ('private-store', 'private-process', '987654'):
            self.assertNotIn(value, json.dumps(result))
        self.assertFalse(result['apply_allowed'])

    def test_missing_hints_never_clear(self):
        result = self.report()
        self.assertEqual(set(result['observation']['san']['usage_hints'].values()),
                         {'unknown'})
        self.assertFalse(result['advisory']['apply_allowed'])
        self.assertFalse(result['observation']['ownership_verified'])

    def test_invalid_hint(self):
        result = self.report(**{'used-by-guest': True, 'used-by-storage': []})
        self.assertIn('invalid_native_usage_hint', result['reported_risk_indicators'])
        self.assertFalse(result['apply_allowed'])

    def test_active_greater_than_total(self):
        result = self.report(**{'paths-active': 3})
        self.assertEqual(result['observation']['san']['path_count_state'], 'inconsistent')
        self.assertFalse(result['observation']['complete'])
        self.assertIn('san_path_count_adverse', result['reported_risk_indicators'])

    def test_expected_more_than_active(self):
        result = self.report(**{'paths-expected': 3})
        self.assertEqual(result['observation']['san']['path_count_state'], 'below_expected')
        self.assertIn('san_path_count_adverse', result['reported_risk_indicators'])

    def test_missing_path_count(self):
        result = self.report(**{'paths-expected': None})
        self.assertEqual(result['observation']['san']['path_count_state'], 'unknown')
        self.assertFalse(result['apply_allowed'])

    def test_zero_paths(self):
        result = self.report(**{'paths-total': 0, 'paths-active': 0, 'paths-expected': 0})
        self.assertEqual(result['observation']['san']['path_count_state'], 'no_active_paths')
        self.assertIn('san_path_count_adverse', result['reported_risk_indicators'])

    def test_counts_match_not_qualification(self):
        result = self.report()
        self.assertEqual(result['observation']['san']['path_count_state'], 'counts_match')
        self.assertFalse(result['live_preflight_verified'])
        self.assertFalse(result['apply_allowed'])

    def test_inactive_paths_even_when_expected_met(self):
        result = self.report(**{'paths-total': 3})
        self.assertEqual(result['observation']['san']['path_count_state'], 'not_all_active')
        self.assertIn('san_path_count_adverse', result['reported_risk_indicators'])

    def test_zero_active_even_when_other_counts_unknown(self):
        result = self.report(**{'paths-total': None, 'paths-active': 0,
                                'paths-expected': None})
        self.assertEqual(result['observation']['san']['path_count_state'], 'no_active_paths')
        self.assertIn('san_path_count_adverse', result['reported_risk_indicators'])

    def test_adverse_ana_even_when_counts_match(self):
        result = self.report(**{'path-list': [
            {'device': 'nvme1', 'state': 'live', 'ana-state': 'optimized'},
            {'device': 'nvme2', 'state': 'live', 'ana-state': 'inaccessible'}]})
        self.assertIn('san_path_list_adverse', result['reported_risk_indicators'])
        self.assertFalse(result['apply_allowed'])

    def test_missing_list_is_unknown(self):
        result = self.report()
        self.assertEqual(result['observation']['san']['path_observation']['state'], 'unknown')
        self.assertFalse(result['apply_allowed'])
