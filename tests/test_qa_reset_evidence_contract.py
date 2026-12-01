"""Review synthetic first reset steps without touching real workspaces."""
import unittest

from test_qa_job_evidence_contract import inputs as job_inputs
import qa_disposable_contract as scope
import qa_reset_evidence_contract as reset


def fixture():
    """Build matching pre/post receipt and archive claims."""
    before = job_inputs()
    after = before['receipt_args'].copy()
    row = scope.decode(after['retained'])
    row.update(revision=row['revision']+1, reset_started=True,
               reset_nodes=['lab-a'])
    raw = scope.canonical(row)
    after.update(retained=raw, final=raw, receipt_sha256=scope.digest(raw))
    observation = dict(schema=reset.SCHEMA, scope_sha256=row['scope_sha256'],
                       generation=row['generation'], node='lab-a',
                       job=row['jobs'][0]['job'],
                       before_receipt_sha256=before['receipt_args'][
                           'receipt_sha256'],
                       after_receipt_sha256=after['receipt_sha256'],
                       workspace_sha256='a'*64, archive_sha256='a'*64,
                       source_absent=True, archive_present=True,
                       worker_absent=True, job_marker=True)
    return before, after, observation


def inputs():
    """Serialize and separately pin exact observation bytes."""
    before, after, observation = fixture()
    raw = scope.canonical(observation)
    return dict(job_args=before, after_args=after, initial=raw, final=raw,
                observation_sha256=scope.digest(raw))


def update_observation(args, **changes):
    """Replace a synthetic observation and its digest."""
    row = scope.decode(args['initial'])
    row.update(changes)
    raw = scope.canonical(row)
    args.update(initial=raw, final=raw, observation_sha256=scope.digest(raw))


class ResetEvidenceTests(unittest.TestCase):
    """No reset claim is permission to clean up a lab."""

    def test_match(self):
        result = reset.review(**inputs())
        self.assertEqual(result['state'], 'first-reset-claims-held')
        for key, value in result.items():
            if key.endswith(('_allowed', '_verified', '_authenticated')):
                self.assertIs(value, False)

    def test_incomplete(self):
        for key in reset.FLAGS:
            with self.subTest(key=key):
                args = inputs()
                update_observation(args, **{key: False})
                self.assertEqual(reset.review(**args)['state'],
                                 'reset-evidence-incomplete-held')

    def test_foreign(self):
        for key, value in [('job', '0'*32), ('node', 'lab-b'),
                           ('archive_sha256', 'b'*64),
                           ('before_receipt_sha256', '0'*64),
                           ('after_receipt_sha256', '0'*64),
                           ('job_marker', 1)]:
            with self.subTest(key=key):
                args = inputs()
                update_observation(args, **{key: value})
                self.assertEqual(reset.review(**args)['state'],
                                 'reset-evidence-invalid-held')

    def test_drift(self):
        args = inputs()
        args['final'] = b'{}'
        self.assertEqual(reset.review(**args)['state'],
                         'reset-evidence-changed-held')

    def test_skip_revision(self):
        args = inputs()
        row = scope.decode(args['after_args']['retained'])
        row['revision'] += 1
        raw = scope.canonical(row)
        args['after_args'].update(retained=raw, final=raw,
                                  receipt_sha256=scope.digest(raw))
        self.assertEqual(reset.review(**args)['state'],
                         'reset-evidence-invalid-held')

    def test_missing_prior(self):
        args = inputs()
        args['job_args']['initial'].pop('lab-a')
        self.assertEqual(reset.review(**args)['state'],
                         'prior-jobs-unqualified-held')
