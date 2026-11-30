"""Test modeled collisions and retained intent without native publication."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import unittest

from tools import vnvme_publication_model as publication
from tools import vnvme_recovery_contract as recovery


def records(identifier='1', vmid=101):
    """Return independent synthetic intent and observation claims."""
    intent = {'schema': recovery.SCHEMA, 'operation_id': identifier * 32,
              'vmid': vmid, 'node': 'node1', 'owner': 'fixture@pam!token',
              'upid': f'UPID:node1:00000001:00000002:00000003:vnvmeattach:{vmid}:fixture@pam!token:',
              'action': 'attach', 'config_sha256': 'a' * 64,
              'backing_sha256': 'b' * 64, 'request_sha256': 'c' * 64}
    before = {'schema': publication.authority.SCHEMA,
              'intent_sha256': recovery.digest(intent), 'sequence': 1,
              'mounted': True, 'quorate': True, 'local_node': 'node1',
              'vm_node': 'node1', 'vm_type': 'qemu', 'vmid': vmid,
              'upid': intent['upid'], 'owner': intent['owner'],
              'worker_current': True, 'acl_current': True,
              'cluster_epoch': 'd' * 64, 'config_sha256': 'a' * 64,
              'backing_sha256': 'b' * 64, 'request_sha256': 'c' * 64,
              'journal_state': 'absent-observed'}
    return intent, before, dict(before, sequence=2)


class PublicationModelTests(unittest.TestCase):
    """In-memory exclusion is never a claim of native cluster safety."""

    def test_model_create_and_same_intent(self):
        journal = publication.MemoryJournal()
        args = records()
        first = journal.attempt(*args)
        self.assertEqual(first['state'], 'model-create-held')
        self.assertEqual(journal.read(101), recovery.canonical(args[0]))
        self.assertEqual(journal.attempt(*args)['state'], 'already-held')
        for key, value in first.items():
            if key.endswith(('_allowed', '_verified')):
                self.assertIs(value, False, key)

    def test_conflicting_record_never_replaced(self):
        journal = publication.MemoryJournal()
        journal.attempt(*records())
        original = journal.read(101)
        report = journal.attempt(*records('2'))
        self.assertEqual(report['state'], 'conflict-held')
        self.assertFalse(report['model_record_matches'])
        self.assertEqual(journal.read(101), original)

    def test_corrupt_and_cross_vm_bytes(self):
        for raw in (b'', b'{', b'x' * (recovery.MAX_BYTES + 1),
                    recovery.canonical(records(vmid=102)[0])):
            with self.subTest(size=len(raw)):
                self.assertEqual(publication.decision(*records(), raw), 'corrupt-held')

    def test_inconsistent_claims_do_not_create(self):
        journal = publication.MemoryJournal()
        intent, before, after = records()
        for change in ({'quorate': False}, {'acl_current': False},
                       {'journal_state': 'unknown'}, {'vm_node': 'node2'}):
            with self.subTest(change=change):
                result = journal.attempt(intent, before, dict(after, **change))
                self.assertEqual(result['state'], 'observation-held')
                self.assertIsNone(journal.read(101))

    def test_two_competitors_only_one_model_create(self):
        journal = publication.MemoryJournal()
        gate = Barrier(2, timeout=5)

        def compete(identifier):
            gate.wait()
            return journal.attempt(*records(identifier))

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(compete, ['1', '2']))
        self.assertCountEqual([result['state'] for result in results],
                              ['model-create-held', 'conflict-held'])
        self.assertIn(journal.read(101), [recovery.canonical(records(i)[0])
                                          for i in ('1', '2')])

    def test_different_vm_records_independent(self):
        journal = publication.MemoryJournal()
        for vmid in (101, 102):
            self.assertEqual(journal.attempt(*records(vmid=vmid))['state'],
                             'model-create-held')
            self.assertEqual(journal.read(vmid), recovery.canonical(records(vmid=vmid)[0]))

    def test_readback_never_authorizes_retry(self):
        intent = records()[0]
        cases = ((None, 'unknown-held'), (b'', 'corrupt-held'),
                 (recovery.canonical(intent), 'matching-held'),
                 (recovery.canonical(records('2')[0]), 'conflict-held'))
        for raw, state in cases:
            with self.subTest(state=state):
                report = publication.observe_readback(intent, raw)
                self.assertEqual(report['state'], state)
                for key, value in report.items():
                    if key.endswith(('_allowed', '_verified')):
                        self.assertIs(value, False, key)

    def test_model_restart_is_not_durable(self):
        intent, before, after = records()
        journal = publication.MemoryJournal()
        journal.attempt(intent, before, after)
        restarted = publication.MemoryJournal()
        report = publication.observe_readback(intent, restarted.read(101))
        self.assertEqual(report['state'], 'unknown-held')
        self.assertFalse(report['replay_allowed'])
