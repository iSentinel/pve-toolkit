"""Verify synthetic per-node QA claims, never native job execution."""
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import qa_disposable_contract as scope
import qa_job_evidence_contract as job
from test_qa_receipt_contract import inputs as receipt_inputs


def fixture():
    """Build pinned provenance and independently named job records."""
    args = receipt_inputs()
    candidate = args['pins']['candidate_sha256']
    provenance = scope.canonical(dict(candidate_sha256=candidate,
                                      manifest_sha256='1'*64,
                                      runner_sha256='2'*64,
                                      qualification_payload_sha256='3'*64,
                                      core_sha256='4'*64))
    sha = scope.digest(provenance)
    rows = {}
    for entry in scope.decode(args['retained'])['jobs']:
        rows[entry['node']] = dict(
            schema=job.SCHEMA, scope_sha256=args['scope_sha256'],
            generation=args['generation'], candidate_sha256=candidate,
            provenance_sha256=sha, kind='qualification', **{
                k: entry[k] for k in ('node', 'job')}, status='done',
            phase='terminal', worker=dict(pid=42, start_ticks=123,
                boot_id='12345678-1234-1234-1234-123456789abc'),
            outcome='pass', cleanup='reported-complete')
    return args, provenance, rows


def inputs(rows=None):
    """Serialize matching observations and separate digest pins."""
    args, provenance, default = fixture()
    records = {node: scope.canonical(row) for node, row in
               (default if rows is None else rows).items()}
    return dict(receipt_args=args, provenance_raw=provenance,
                provenance_sha256=scope.digest(provenance),
                job_pins={n: scope.digest(r) for n, r in records.items()},
                initial=records, final=records.copy())


class JobEvidenceTests(unittest.TestCase):
    """Matching job evidence never proves cleanup or resource release."""

    def test_match(self):
        result = job.review(**inputs())
        self.assertEqual(result['state'], 'job-terminal-claims-held')
        for key, value in result.items():
            if key.endswith(('_allowed', '_verified', '_authenticated')):
                self.assertIs(value, False)
        self.assertNotIn('jobs', result)

    def test_prewrite(self):
        _, _, rows = fixture()
        rows['lab-a'].update(status='error', phase='prewrite-refused',
                             worker=None, outcome='not-started',
                             cleanup='unknown')
        self.assertEqual(job.review(**inputs(rows))['state'],
                         'prewrite-refused-held')
        rows['lab-a']['cleanup'] = 'reported-complete'
        self.assertEqual(job.review(**inputs(rows))['state'],
                         'job-invalid-held')

    def test_adverse(self):
        for changes in (dict(status='error', outcome='fail'),
                        dict(status='cancelled', outcome='unknown'),
                        dict(cleanup='unknown')):
            with self.subTest(changes=changes):
                _, _, rows = fixture()
                rows['lab-a'].update(changes)
                self.assertEqual(job.review(**inputs(rows))['state'],
                                 'terminal-adverse-or-unknown-held')

    def test_foreign(self):
        for key, val in [('job', '0'*32), ('node', 'lab-b'),
                         ('generation', '0'*32), ('scope_sha256', '0'*64),
                         ('candidate_sha256', '0'*64),
                         ('provenance_sha256', '0'*64), ('kind', 'archive')]:
            with self.subTest(key=key):
                _, _, rows = fixture()
                rows['lab-a'][key] = val
                self.assertEqual(job.review(**inputs(rows))['state'],
                                 'job-invalid-held')

    def test_bad_worker(self):
        for changes in (dict(pid=True), dict(pid=1), dict(start_ticks=0),
                        dict(boot_id='foreign')):
            with self.subTest(changes=changes):
                _, _, rows = fixture()
                rows['lab-a']['worker'].update(changes)
                self.assertEqual(job.review(**inputs(rows))['state'],
                                 'job-invalid-held')

    def test_drift(self):
        args = inputs()
        row = scope.decode(args['final']['lab-a'])
        row['worker']['start_ticks'] += 1
        args['final']['lab-a'] = scope.canonical(row)
        self.assertEqual(job.review(**args)['state'], 'job-changed-held')

    def test_pins_and_census(self):
        args = inputs()
        args['job_pins']['lab-a'] = '0'*64
        self.assertEqual(job.review(**args)['state'], 'job-invalid-held')
        for key in ('initial', 'final', 'job_pins'):
            with self.subTest(key=key):
                args = inputs()
                args[key].pop('lab-a')
                self.assertEqual(job.review(**args)['state'],
                                 'jobs-incomplete-held')

    def test_provenance(self):
        args = inputs()
        args['provenance_sha256'] = '0'*64
        self.assertEqual(job.review(**args)['state'],
                         'provenance-invalid-held')
        row = scope.decode(args['provenance_raw'])
        row['candidate_sha256'] = '0'*64
        args['provenance_raw'] = scope.canonical(row)
        args['provenance_sha256'] = scope.digest(args['provenance_raw'])
        self.assertEqual(job.review(**args)['state'],
                         'provenance-invalid-held')

    def test_receipt_and_status(self):
        args = inputs()
        args['receipt_args']['receipt_sha256'] = '0'*64
        self.assertEqual(job.review(**args)['state'], 'receipt-invalid-held')
        _, _, rows = fixture()
        rows['lab-a'].update(status='running', phase='active',
                             outcome='unknown', cleanup='unknown')
        self.assertEqual(job.review(**inputs(rows))['state'],
                         'job-invalid-held')

    def test_malformed(self):
        for raw in (b'{}', b'{"x":1,"x":2}', b' '*4097):
            with self.subTest(raw=raw[:10]):
                args = inputs()
                args['initial']['lab-a'] = raw
                args['job_pins']['lab-a'] = scope.digest(raw)
                self.assertEqual(job.review(**args)['state'],
                                 'job-invalid-held')
