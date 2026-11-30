"""Exercise the offline-only intent contract without any host mutation."""
import json
import unittest

from tools import vnvme_recovery_contract as contract


def fixture(action='attach'):
    """Return a complete synthetic native task intent."""
    worker = contract.ACTIONS[action]
    return {'schema': contract.SCHEMA, 'operation_id': '1' * 32,
            'vmid': 101, 'node': 'node1', 'owner': 'fixture@pam!token',
            'upid': f'UPID:node1:00000001:100000002:00000003:{worker}:101:fixture@pam!token:',
            'action': action, 'config_sha256': 'a' * 64,
            'backing_sha256': 'b' * 64, 'request_sha256': 'c' * 64}


class RecoveryContractTests(unittest.TestCase):
    """Keep even structurally consistent evidence in a held state."""

    def test_all_operations_round_trip(self):
        for action in contract.ACTIONS:
            with self.subTest(action=action):
                record = fixture(action)
                self.assertEqual(contract.decode_intent(contract.canonical(record)), record)

    def test_strict_fields(self):
        for field in fixture():
            with self.subTest(field=field), self.assertRaises(ValueError):
                record = fixture()
                del record[field]
                contract.validate_intent(record)
        with self.assertRaises(ValueError):
            contract.validate_intent(dict(fixture(), release_allowed=True))

    def test_worker_binding(self):
        for key, value in [('node', 'node2'), ('owner', 'fixture@pam'),
                           ('vmid', 102), ('action', 'detach'), ('vmid', True),
                           ('vmid', 99), ('upid', 'invalid')]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                contract.validate_intent(dict(fixture(), **{key: value}))
        for field in ('00000001', '100000002', '00000003'):
            record = fixture()
            record['upid'] = record['upid'].replace(field, '00000000')
            with self.subTest(field=field), self.assertRaises(ValueError):
                contract.validate_intent(record)

    def test_digest_format(self):
        for key in ('config_sha256', 'backing_sha256', 'request_sha256', 'operation_id'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                contract.validate_intent(dict(fixture(), **{key: 'F' * 64}))

    def test_ambiguous_records_rejected(self):
        raw = contract.canonical(fixture())
        for invalid in (raw + b'\n', b'{"vmid":101,' + raw[1:], raw[:-1],
                        b'x' * (contract.MAX_BYTES + 1), b'\xff', b'[]',
                        b'[' * 2000 + b']' * 2000, json.dumps(fixture()).encode()):
            with self.subTest(size=len(invalid)), self.assertRaises(ValueError):
                contract.decode_intent(invalid)

    def test_intent_and_outcome_never_authorize(self):
        intent = fixture()
        for state in (None, 'unknown-held', 'verified-held'):
            outcome = contract.held_outcome(intent, state, 'd' * 64) if state else None
            report = contract.observe(intent, outcome)
            self.assertEqual(report['state'], state or 'intent-held')
            for key, value in report.items():
                if key.endswith(('_verified', '_allowed')):
                    self.assertIs(value, False, key)

    def test_forbidden_transitions_and_cross_intent_outcome(self):
        for state in ('released', 'committed', 'rollback', 'retry', None, []):
            with self.subTest(state=state), self.assertRaises(ValueError):
                contract.held_outcome(fixture(), state, 'd' * 64)
        outcome = contract.held_outcome(fixture(), 'verified-held', 'd' * 64)
        for changed in (dict(fixture(), operation_id='2' * 32),
                        dict(fixture(), request_sha256='e' * 64), fixture('detach')):
            with self.assertRaises(ValueError):
                contract.observe(changed, outcome)
        with self.assertRaises(ValueError):
            contract.observe(fixture(), dict(outcome, release_allowed=True))
