"""Exercise cluster authority claims without performing native operations."""
import unittest

from tools import vnvme_cluster_authority as authority
from tools import vnvme_recovery_contract as recovery


def fixture():
    """Return a synthetic bound attach intent."""
    return {'schema': recovery.SCHEMA, 'operation_id': '1' * 32,
            'vmid': 101, 'node': 'node1', 'owner': 'fixture@pam!token',
            'upid': 'UPID:node1:00000001:00000002:00000003:vnvmeattach:101:fixture@pam!token:',
            'action': 'attach', 'config_sha256': 'a' * 64,
            'backing_sha256': 'b' * 64, 'request_sha256': 'c' * 64}


def snapshot(sequence=1):
    """Return synthetic claims, never a native observation."""
    intent = fixture()
    return {'schema': authority.SCHEMA, 'intent_sha256': recovery.digest(intent),
            'sequence': sequence, 'mounted': True, 'quorate': True,
            'local_node': 'node1', 'vm_node': 'node1', 'vm_type': 'qemu',
            'vmid': 101, 'upid': intent['upid'], 'owner': intent['owner'],
            'worker_current': True, 'acl_current': True,
            'cluster_epoch': 'd' * 64, 'config_sha256': intent['config_sha256'],
            'backing_sha256': intent['backing_sha256'],
            'request_sha256': intent['request_sha256'],
            'journal_state': 'absent-observed'}


class ClusterAuthorityTests(unittest.TestCase):
    """Assert that consistent observations remain non-authoritative."""

    def test_consistent_claims_remain_held(self):
        report = authority.compare(fixture(), snapshot(), snapshot(2))
        self.assertTrue(report['claims_consistent'])
        for key, value in report.items():
            if key.endswith(('_verified', '_allowed')):
                self.assertIs(value, False, key)

    def test_changes_in_native_claims(self):
        changes = {'mounted': False, 'quorate': False, 'worker_current': False,
                   'acl_current': False, 'vm_node': 'node2', 'local_node': 'node2',
                   'vm_type': 'lxc', 'vmid': 102, 'owner': 'fixture@pam',
                   'upid': 'other', 'config_sha256': 'e' * 64,
                   'backing_sha256': 'e' * 64, 'request_sha256': 'e' * 64,
                   'intent_sha256': 'e' * 64, 'journal_state': 'present',
                   'cluster_epoch': 'e' * 64, 'sequence': 3}
        for key, value in changes.items():
            with self.subTest(key=key):
                report = authority.compare(fixture(), snapshot(),
                                           dict(snapshot(2), **{key: value}))
                self.assertFalse(report['claims_consistent'])
                self.assertFalse(report['publication_allowed'])

    def test_before_must_also_be_consistent(self):
        report = authority.compare(fixture(), dict(snapshot(), quorate=False),
                                   snapshot(2))
        self.assertIn('before:quorate:not-confirmed', report['issues'])
        self.assertFalse(report['claims_consistent'])

    def test_incomplete_records(self):
        for key in snapshot():
            with self.subTest(key=key), self.assertRaises(ValueError):
                record = snapshot()
                del record[key]
                authority.validate_snapshot(record)
        with self.assertRaises(ValueError):
            authority.validate_snapshot(dict(snapshot(), publication_allowed=True))

    def test_invalid_types(self):
        for key, value in (('mounted', 1), ('quorate', 'true'), ('sequence', True),
                           ('sequence', 0), ('vmid', True), ('owner', ''),
                           ('cluster_epoch', 'F' * 64), ('journal_state', {})):
            with self.subTest(key=key), self.assertRaises(ValueError):
                authority.validate_snapshot(dict(snapshot(), **{key: value}))

    def test_unknown_journal_and_replayed_observations(self):
        for after in (snapshot(), snapshot(3), dict(snapshot(2), journal_state='unknown')):
            with self.subTest(after=after):
                report = authority.compare(fixture(), snapshot(), after)
                self.assertFalse(report['claims_consistent'])
                self.assertFalse(report['mutation_allowed'])
