"""Exercise retained diagnostic observations with no operational dependencies."""
import copy
import unittest

from test_qa_diagnostic_report_contract import CONTEXT, fixture
from qa_disposable_contract import canonical, digest
import qa_diagnostic_consumer as consumer


def inputs(status='PERSISTED', diagnostic='EVIDENCE_COMPLETE', cleanup='COMPLETE'):
    raw, envelope = fixture(status, diagnostic)
    envelope['receipt']['cleanup'] = cleanup
    retained = canonical(envelope)
    pins = dict(context_sha256=CONTEXT, receipt_sha256=digest(retained))
    initial = dict(receipt=retained, report=raw)
    return pins, initial, copy.deepcopy(initial)


class ConsumerTests(unittest.TestCase):
    def test_nominal(self):
        result = consumer.review(*inputs())
        self.assertEqual(result['state'], 'diagnostic-observations-match-held')
        self.assertTrue(result['observations_match'])
        for k, v in result.items():
            if k.endswith(('_allowed', '_verified', '_authenticated', '_authority')):
                self.assertIs(v, False, k)

    def test_partial(self):
        result = consumer.review(*inputs(diagnostic='EVIDENCE_HOLD'))
        self.assertEqual(result['state'], 'diagnostic-incomplete-held')
        self.assertEqual(result['diagnostic_claim'], 'EVIDENCE_HOLD')

    def test_persistence(self):
        for status in ('NOT_PUBLISHED', 'PERSISTENCE_UNCERTAIN'):
            with self.subTest(status=status):
                result = consumer.review(*inputs(status=status))
                self.assertEqual(result['state'], 'diagnostic-persistence-unconfirmed-held')
                self.assertTrue(result['report_bytes_matched'])

    def test_cleanup(self):
        result = consumer.review(*inputs(cleanup='UNCERTAIN'))
        self.assertEqual(result['state'], 'diagnostic-cleanup-unconfirmed-held')

    def test_bad_pins(self):
        _, first, last = inputs()
        for pins in (None, {}, {'context_sha256': CONTEXT},
                     {'context_sha256': CONTEXT, 'receipt_sha256': True}):
            with self.subTest(pins=pins):
                self.assertEqual(consumer.review(pins, first, last)['state'],
                                 'diagnostic-pins-invalid-held')

    def test_foreign_receipt(self):
        pins, first, last = inputs()
        pins['receipt_sha256'] = '0' * 64
        self.assertEqual(consumer.review(pins, first, last)['state'],
                         'diagnostic-receipt-foreign-held')

    def test_foreign_context(self):
        pins, first, last = inputs()
        pins['context_sha256'] = '0' * 64
        self.assertEqual(consumer.review(pins, first, last)['state'],
                         'diagnostic-receipt-invalid-held')

    def test_changed_observation(self):
        for key in ('report', 'receipt'):
            with self.subTest(key=key):
                pins, first, last = inputs()
                last[key] += b' '
                self.assertEqual(consumer.review(pins, first, last)['state'],
                                 'diagnostic-observation-changed-held')

    def test_missing_observation(self):
        pins, first, _ = inputs()
        for last in (None, {}, {'receipt': first['receipt']},
                     {'receipt': first['receipt'], 'report': 'path'}):
            with self.subTest(last=last):
                self.assertEqual(consumer.review(pins, first, last)['state'],
                                 'diagnostic-observation-incomplete-held')

    def test_oversize(self):
        pins, first, last = inputs()
        for key, length in (('receipt', 65537), ('report', 1048577)):
            with self.subTest(key=key):
                last[key] = b'x' * length
                self.assertEqual(consumer.review(pins, first, last)['state'],
                                 'diagnostic-observation-incomplete-held')

    def test_identical_corruption(self):
        pins, first, last = inputs()
        first['report'] += b' '
        last['report'] = first['report']
        self.assertEqual(consumer.review(pins, first, last)['state'],
                         'diagnostic-report-invalid-held')

    def test_no_raw_data_in_result(self):
        pins, first, last = inputs()
        result = consumer.review(pins, first, last)
        self.assertNotIn(pins['receipt_sha256'], str(result))
        self.assertNotIn(pins['context_sha256'], str(result))
        self.assertNotIn('receipt', result)
        self.assertNotIn('report', result)
