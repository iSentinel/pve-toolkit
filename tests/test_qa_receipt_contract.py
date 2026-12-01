"""Use synthetic receipt and topology records; never launch/reset QA."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import qa_disposable_contract as scope
import qa_receipt_contract as receipt
from test_qa_disposable_contract import inputs as scope_inputs


def fixture():
    """Create exact receipt and census claims."""
    args = scope_inputs()
    nodes = args['pins']['nodes']
    row = dict(schema=receipt.SCHEMA, scope_sha256=args['scope_sha256'],
               generation='9'*32, revision=3, nodes=nodes,
               coordinator=nodes[0], jobs=[
                   dict(node=node, job=str(i)*32, phase='terminal')
                   for i, node in enumerate(nodes, 1)], reset_started=False,
               reset_nodes=[], retired=False)
    census = dict(scope_sha256=args['scope_sha256'], configured=nodes,
                  online=nodes, quorate=True, mounted=True)
    return args, row, census


def inputs(row=None, census=None):
    """Serialize the current claims with separately pinned receipt digest."""
    args, default_row, default_census = fixture()
    row = default_row if row is None else row
    census = default_census if census is None else census
    raw, topology = scope.canonical(row), scope.canonical(census)
    return dict(pins=args['pins'], scope_raw=args['scope_raw'],
                scope_sha256=args['scope_sha256'], generation='9'*32,
                receipt_sha256=scope.digest(raw), retained=raw, final=raw,
                topology_initial=topology, topology_final=topology)


class ReceiptTests(unittest.TestCase):
    """Retained receipts never prove actual job completion or cleanup."""

    def test_terminal(self):
        result = receipt.review(**inputs())
        self.assertEqual(result['state'], 'terminal-claims-held')
        for key, value in result.items():
            if key.endswith(('_allowed', '_verified', '_authenticated')):
                self.assertIs(value, False)
        self.assertNotIn('jobs', result)

    def test_receipt_drift(self):
        args = inputs()
        row = scope.decode(args['final'])
        row['revision'] += 1
        args['final'] = scope.canonical(row)
        self.assertEqual(receipt.review(**args)['state'],
                         'receipt-changed-held')

    def test_receipt_invalid(self):
        for key, value in [('generation', '0'*32), ('revision', True),
                           ('coordinator', 'lab-b'), ('retired', True),
                           ('reset_nodes', ['lab-a']), ('jobs', None)]:
            with self.subTest(key=key):
                _, row, _ = fixture()
                row[key] = value
                self.assertEqual(receipt.review(**inputs(row))['state'],
                                 'receipt-invalid-held')
        args = inputs()
        args['receipt_sha256'] = '0'*64
        self.assertEqual(receipt.review(**args)['state'],
                         'receipt-invalid-held')

    def test_job_alias(self):
        for key in ('node', 'job'):
            with self.subTest(key=key):
                _, row, _ = fixture()
                row['jobs'][1][key] = row['jobs'][0][key]
                self.assertEqual(receipt.review(**inputs(row))['state'],
                                 'receipt-invalid-held')

    def test_partial_and_active(self):
        _, row, _ = fixture()
        row['jobs'].pop()
        self.assertEqual(receipt.review(**inputs(row))['state'],
                         'partial-held')
        for phase in receipt.PHASES[:-1]:
            with self.subTest(phase=phase):
                _, row, _ = fixture()
                row['jobs'][0]['phase'] = phase
                self.assertEqual(receipt.review(**inputs(row))['state'],
                                 'active-or-unknown-held')

    def test_reset(self):
        _, row, _ = fixture()
        row.update(reset_started=True, reset_nodes=['lab-a'])
        self.assertEqual(receipt.review(**inputs(row))['state'],
                         'reset-incomplete-held')
        row.update(reset_nodes=['lab-a', 'lab-b'], retired=True)
        self.assertEqual(receipt.review(**inputs(row))['state'],
                         'retired-held')
        row['jobs'][0]['phase'] = 'partial-or-unknown'
        self.assertEqual(receipt.review(**inputs(row))['state'],
                         'receipt-invalid-held')

    def test_missing_job_during_reset(self):
        _, row, _ = fixture()
        row['jobs'].pop()
        row.update(reset_started=True, reset_nodes=['lab-a', 'lab-b'],
                   retired=True)
        self.assertEqual(receipt.review(**inputs(row))['state'],
                         'receipt-invalid-held')

    def test_topology(self):
        for key, value in [('online', ['lab-a']), ('quorate', False),
                           ('mounted', False)]:
            with self.subTest(key=key):
                args = inputs()
                row = scope.decode(args['topology_final'])
                row[key] = value
                args['topology_final'] = scope.canonical(row)
                self.assertEqual(receipt.review(**args)['state'],
                                 'topology-changed-held')
                args['topology_initial'] = args['topology_final']
                self.assertEqual(receipt.review(**args)['state'],
                                 'topology-incomplete-held')

    def test_topology_invalid(self):
        for value in (None, b'{}', b'{"a":1,"a":2}'):
            with self.subTest(value=value):
                args = inputs()
                args['topology_final'] = value
                self.assertEqual(receipt.review(**args)['state'],
                                 'topology-invalid-held')
