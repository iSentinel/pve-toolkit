"""Offline report/receipt contract tests."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import qa_diagnostic_report_contract as contract
from qa_disposable_contract import canonical, digest

CONTEXT = 'a' * 64


def fixture(status='PERSISTED', diagnostic='EVIDENCE_COMPLETE'):
    """Build a synthetic producer claim using the exact report encoding."""
    row = dict(status=diagnostic, execution_authority=False,
               semantic_result_verified=False)
    raw = (json.dumps(row, sort_keys=True, indent=2) + '\n').encode()
    receipt = dict(status=status, issues=[], cleanup='COMPLETE', bytes=len(raw),
                   sha256=digest(raw), execution_authority=False)
    return raw, dict(schema=contract.SCHEMA, context_sha256=CONTEXT, receipt=receipt)


def review(raw, envelope, context=CONTEXT, pin=None):
    """Use an explicitly supplied pin or the test fixture's independent pin."""
    encoded = canonical(envelope)
    return contract.review(context, pin or digest(encoded), encoded, raw)


class DiagnosticContractTests(unittest.TestCase):
    def test_nominal(self):
        result = review(*fixture())
        self.assertEqual(result['state'], 'diagnostic-claims-held')
        self.assertTrue(result['report_bytes_matched'])
        for key, value in result.items():
            if key.endswith(('_allowed', '_verified', '_authenticated', '_authority')):
                self.assertIs(value, False, key)

    def test_partial(self):
        self.assertEqual(review(*fixture(diagnostic='EVIDENCE_HOLD'))['diagnostic_claim'],
                         'EVIDENCE_HOLD')

    def test_uncertain(self):
        for status in ('NOT_PUBLISHED', 'PERSISTENCE_UNCERTAIN'):
            with self.subTest(status=status):
                result = review(*fixture(status=status))
                self.assertEqual(result['state'], 'diagnostic-persistence-unconfirmed-held')
                self.assertEqual(result['persistence_claim'], status)

    def test_foreign_context(self):
        self.assertEqual(review(*fixture(), context='b'*64)['state'],
                         'diagnostic-receipt-invalid-held')

    def test_receipt_pin(self):
        self.assertEqual(review(*fixture(), pin='b'*64)['state'],
                         'diagnostic-receipt-invalid-held')

    def test_report_drift(self):
        raw, env = fixture()
        self.assertEqual(review(raw+b' ', env)['state'], 'diagnostic-report-invalid-held')

    def test_receipt_mutations(self):
        for key, value in [('status', []), ('bytes', True), ('bytes', 2**40),
                           ('sha256', 'x'), ('cleanup', 'NOT_APPLICABLE'),
                           ('execution_authority', True), ('issues', ['SYNC_FAILED']),
                           ('staging_name', '../bad')]:
            with self.subTest(key=key):
                raw, env = fixture()
                env['receipt'][key] = value
                self.assertEqual(review(raw, env)['state'], 'diagnostic-receipt-invalid-held')

    def test_report_mutations(self):
        for raw in (b'{"status":"EVIDENCE_COMPLETE","status":"EVIDENCE_HOLD"}',
                    b'[]', b'\xff', b'{"execution_authority":true}', b'{"x":NaN}'):
            with self.subTest(raw=raw):
                _, env = fixture()
                env['receipt'].update(bytes=len(raw), sha256=digest(raw))
                self.assertEqual(review(raw, env)['state'], 'diagnostic-report-invalid-held')

    def test_cleanup_uncertainty(self):
        raw, env = fixture()
        env['receipt'].update(cleanup='UNCERTAIN', staging_name='.report-'+'a'*32+'.tmp')
        self.assertEqual(review(raw, env)['cleanup_claim'], 'UNCERTAIN')

    def test_report_authority(self):
        raw, env = fixture()
        row = json.loads(raw)
        row['semantic_result_verified'] = True
        raw = (json.dumps(row, sort_keys=True, indent=2)+'\n').encode()
        env['receipt'].update(bytes=len(raw), sha256=digest(raw))
        self.assertEqual(review(raw, env)['state'], 'diagnostic-report-invalid-held')
