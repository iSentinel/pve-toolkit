"""Check cancellation reconciliation with bounded synthetic claim pairs."""
import unittest

from test_qa_invocation_publication import inputs as publication_inputs
import qa_cancellation_readback as cancel
from qa_disposable_contract import canonical, decode, digest


def inputs(state='none-observed', ack=None):
    """Build exact publication and two independently pinned observations."""
    args = publication_inputs(cancellation=state)
    request = 'a' * 32 if state == 'requested' else None
    raw = canonical(dict(schema=cancel.SCHEMA,
                         publication_sha256=args['observation_sha256'],
                         invocation_sha256=args['result_args']['invocation_sha256'],
                         request_id=request, request_status=state,
                         acknowledged_request_id=ack))
    return dict(publication_args=args, initial_raw=raw, initial_sha256=digest(raw),
                final_raw=raw, final_sha256=digest(raw))


def replace(args, side, **changes):
    """Replace one observation with an independently pinned mutation."""
    raw = canonical(dict(decode(args[side + '_raw']), **changes))
    args.update({side + '_raw': raw, side + '_sha256': digest(raw)})


class CancellationReadbackTests(unittest.TestCase):
    """Acknowledgement is a claim, not a completed cancellation."""

    def test_states(self):
        for state, ack, expected in (
                ('none-observed', None, 'none-observed'),
                ('unknown', None, 'unknown'),
                ('requested', None, 'pending'),
                ('requested', 'a'*32, 'ack-claim')):
            with self.subTest(state=state, ack=ack):
                result = cancel.review(**inputs(state, ack))
                self.assertEqual(result['state'], 'cancellation-'+expected+'-held')
                for key, value in result.items():
                    if key.endswith(('_allowed', '_verified', '_acknowledged')):
                        self.assertIs(value, False)

    def test_foreign_or_malformed(self):
        for changes in (dict(request_id=True), dict(request_status=[]),
                        dict(publication_sha256='0'*64),
                        dict(invocation_sha256='0'*64), dict(extra='canary'),
                        dict(acknowledged_request_id='b'*32)):
            with self.subTest(changes=changes):
                args = inputs('requested')
                replace(args, 'initial', **changes)
                result = cancel.review(**args)
                self.assertEqual(result['state'], 'cancellation-invalid-held')
                self.assertNotIn('canary', str(result))

    def test_changed_readback(self):
        args = inputs('requested')
        replace(args, 'final', acknowledged_request_id='a'*32)
        self.assertEqual(cancel.review(**args)['state'], 'cancellation-changed-held')

    def test_bad_pin(self):
        args = inputs()
        args['final_sha256'] = '0'*64
        self.assertEqual(cancel.review(**args)['state'], 'cancellation-invalid-held')

    def test_conflicting_publication(self):
        args = inputs()
        for side in ('initial', 'final'):
            replace(args, side, request_status='requested', request_id='a'*32)
        self.assertEqual(cancel.review(**args)['state'], 'cancellation-conflict-held')

    def test_underlying_conflict(self):
        args = inputs()
        args['publication_args']['final_raw'] = b'{}'
        self.assertEqual(cancel.review(**args)['state'], 'publication-changed-held')

    def test_cancellation_keeps_publication_conflict(self):
        args = inputs('requested', 'a'*32)
        observed = args['publication_args']
        raw = canonical(dict(decode(observed['observation_raw']),
                             readback_sha256='0'*64))
        observed.update(observation_raw=raw, final_raw=raw,
                        observation_sha256=digest(raw))
        for side in ('initial', 'final'):
            replace(args, side, publication_sha256=digest(raw))
        result = cancel.review(**args)
        self.assertEqual(result['state'], 'cancellation-ack-claim-held')
        self.assertEqual(result['publication_claim_state'],
                         'publication-conflict-held')
        self.assertEqual(result['runner_claim_state'], 'runner-adverse-held')
        self.assertFalse(result['cancellation_acknowledged'])
