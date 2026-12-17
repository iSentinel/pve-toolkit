"""The provisional profile is not a deployable installer answer."""
import hashlib
import json
import unittest
from pathlib import Path

import qa_unattended_profile_review as profile


class UnattendedProfileTests(unittest.TestCase):
    def setUp(self):
        docs = Path(__file__).resolve().parents[1] / 'docs'
        self.data = json.loads((docs /
                               'QA_NATIVE_LAB_UNATTENDED_INSTALL_REVIEW_V1.json'
                               ).read_bytes())
        self.host = json.loads((docs /
                               'QA_NATIVE_LAB_OFFLINE_INSTALLATION_HOST_SAMPLE_V1.json'
                               ).read_bytes())

    def check(self, valid=False, pin=None):
        raw = json.dumps(self.data).encode()
        host = json.dumps(self.host).encode()
        result = profile.review(raw, pin or hashlib.sha256(raw).hexdigest(),
                                host, hashlib.sha256(host).hexdigest())
        expected = 'PROVISIONAL_PROFILE_MATCH_HELD' if valid else 'PROFILE_REJECTED_HELD'
        self.assertEqual(result['status'], expected)
        self.assertTrue(all(value is False for key, value in result.items()
                            if key != 'status'))

    def test_original(self):
        self.check(True)

    def test_wrong_pin(self):
        self.check(pin='0' * 64)

    def test_provisional_field_drift(self):
        changes = {'target_guest_disk': '*', 'disk_bytes': 64 * 1024**3,
                   'cidr': '198.51.100.117/24', 'network_source': 'from-dhcp',
                   'root_password_hash': 'synthetic-not-a-secret',
                   'nic_mac': '02:00:00:00:01:18', 'filesystem': 'zfs'}
        for key, value in changes.items():
            with self.subTest(key=key):
                old = self.data['candidate_profile'][key]
                self.data['candidate_profile'][key] = value
                self.check()
                self.data['candidate_profile'][key] = old

    def test_extra_profile_field(self):
        self.data['candidate_profile']['answer_url'] = 'https://example.invalid/'
        self.check()

    def test_host_drift(self):
        self.host['target_volume_count'] = 2
        self.check()

    def test_host_network_drift(self):
        self.host['argv'] += ['-nic', 'user']
        self.check()

    def test_source_drift(self):
        self.data['source_iso_sha256'] = '0' * 64
        self.check()

    def test_authority_flags(self):
        for key in profile.HELD_FIELDS:
            with self.subTest(key=key):
                self.data[key] = True
                self.check()
                self.data[key] = False
