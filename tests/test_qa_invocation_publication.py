"""Test modeled create-only publication and cancellation; no real QA jobs."""
import unittest

from test_qa_runner_result_contract import inputs as result_inputs, change_report
import qa_invocation_publication as publication
from qa_disposable_contract import canonical, decode, digest


def inputs(**changes):
    """Construct independent synthetic retained and publication claims."""
    result_args = result_inputs()
    change_report(result_args, live_pass=False)
    jobs = result_args['job_args']
    receipt = jobs['receipt_args']
    provenance = decode(jobs['provenance_raw'])
    report_pin = result_args['evidence']['report_sha256']
    row = dict(schema=publication.SCHEMA,
               receipt_sha256=receipt['receipt_sha256'],
               generation=receipt['generation'],
               job_sha256=jobs['job_pins'][result_args['node']],
               invocation_sha256=result_args['invocation_sha256'],
               executable_sha256=provenance['runner_sha256'],
               report_sha256=report_pin, prior_report_sha256=None,
               readback_sha256=report_pin, create_status='created',
               cancellation='none-observed')
    raw = canonical(dict(row, **changes))
    return dict(result_args=result_args, observation_raw=raw,
                observation_sha256=digest(raw), final_raw=raw)


class InvocationPublicationTests(unittest.TestCase):
    """Matching claims remain held even with consistent local readback."""

    def test_match(self):
        result = publication.review(**inputs())
        self.assertEqual(result['state'], 'publication-claims-match-held')
        for key, value in result.items():
            if key.endswith(('_allowed', '_verified', '_authenticated')):
                self.assertIs(value, False)
        self.assertEqual(result['runner_claim_state'], 'runner-adverse-held')
        self.assertNotIn('generation', result)
        self.assertNotIn('sha256', str(result))

    def test_context_mismatch(self):
        for key in ('receipt_sha256', 'generation', 'job_sha256',
                    'invocation_sha256', 'executable_sha256', 'report_sha256'):
            with self.subTest(key=key):
                self.assertEqual(publication.review(**inputs(**{key: '0'*64}))
                                 ['state'], 'publication-invalid-held')

    def test_bad_pin_and_changed_readback(self):
        args = inputs()
        args['observation_sha256'] = '0'*64
        self.assertEqual(publication.review(**args)['state'],
                         'publication-invalid-held')
        args = inputs()
        args['final_raw'] = b'{}'
        self.assertEqual(publication.review(**args)['state'],
                         'publication-changed-held')

    def test_existing_report(self):
        pin = decode(inputs()['observation_raw'])['report_sha256']
        for status, expected in (
                ('exists', 'publication-already-held'),
                ('created', 'publication-contradictory-held'),
                ('unknown', 'publication-unknown-held')):
            with self.subTest(status=status):
                self.assertEqual(publication.review(**inputs(
                    prior_report_sha256=pin, create_status=status))['state'],
                    expected)

    def test_conflict(self):
        for changes in (dict(prior_report_sha256='0'*64, create_status='exists'),
                        dict(readback_sha256='0'*64)):
            with self.subTest(changes=changes):
                self.assertEqual(publication.review(**inputs(**changes))['state'],
                                 'publication-conflict-held')

    def test_unknown(self):
        for changes in (dict(create_status='unknown'), dict(create_status='exists'),
                        dict(readback_sha256=None)):
            with self.subTest(changes=changes):
                self.assertEqual(publication.review(**inputs(**changes))['state'],
                                 'publication-unknown-held')

    def test_cancellation(self):
        for state in ('requested', 'unknown'):
            with self.subTest(state=state):
                self.assertEqual(publication.review(**inputs(cancellation=state))
                                 ['state'], 'cancellation-unresolved-held')

    def test_schema(self):
        for changes in (dict(extra=True), dict(cancellation=False),
                        dict(create_status=[]), dict(readback_sha256=True)):
            with self.subTest(changes=changes):
                self.assertEqual(publication.review(**inputs(**changes))['state'],
                                 'publication-invalid-held')

    def test_underlying_drift(self):
        args = inputs()
        args['result_args']['evidence']['final_report'] = b'{}'
        self.assertEqual(publication.review(**args)['state'], 'report-changed-held')
        args = inputs()
        args['result_args']['job_args']['final']['lab-a'] = b'{}'
        self.assertEqual(publication.review(**args)['state'], 'job-changed-held')

    def test_no_raw_leak(self):
        args = inputs(extra='private test canary')
        result = publication.review(**args)
        self.assertNotIn('private test canary', str(result))
        self.assertFalse(result['replay_allowed'])
