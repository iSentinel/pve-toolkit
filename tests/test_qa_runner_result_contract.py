"""Check runner binding using synthetic records, not native jobs."""
import unittest

from test_qa_job_evidence_contract import inputs as job_inputs
import qa_runner_result_contract as runner
from qa_disposable_contract import canonical, decode, digest


def inputs():
    """Build an independently pinned invocation and synthetic report."""
    args = job_inputs()
    node = 'lab-a'
    raw = args['initial'][node]
    job = decode(raw)
    worker = job['worker']
    identity = dict(worker, pid=43, start_ticks=124)
    invocation = canonical(dict(schema=runner.SCHEMA, invocation='a'*32,
                                job_sha256=digest(raw), worker=worker,
                                runner=identity,
                                candidate_sha256=job['candidate_sha256'],
                                provenance_sha256=job['provenance_sha256']))
    pin = digest(invocation)
    stdout, stderr = b'sensitive test output', b''
    output = runner._output(stdout, stderr)
    result = canonical(dict(schema=runner.SCHEMA, invocation_sha256=pin,
                            exit_code=0, complete=True, live_pass=True, **output))
    exit_raw = canonical(dict(invocation_sha256=pin, runner=identity,
                              exit_code=0, capture_complete=True, **output))
    return dict(job_args=args, node=node, invocation_raw=invocation,
                invocation_sha256=pin, evidence=dict(
                    stdout=stdout, stderr=stderr, report=result,
                    report_sha256=digest(result), final_report=result,
                    initial_exit=exit_raw, final_exit=exit_raw))


def change_report(args, **changes):
    """Change both report observations and the external test pin."""
    evidence = args['evidence']
    raw = canonical(dict(decode(evidence['report']), **changes))
    evidence.update(report=raw, final_report=raw, report_sha256=digest(raw))


class RunnerResultTests(unittest.TestCase):
    """Keep matched, adverse and incomplete runner claims held."""

    def test_match_redacted(self):
        result = runner.review(**inputs())
        self.assertEqual(result['state'], 'runner-claims-match-held')
        self.assertNotIn('sensitive', str(result))
        for key, value in result.items():
            if key.endswith(('_allowed', '_verified', '_authenticated')):
                self.assertIs(value, False)

    def test_invocation_mismatch(self):
        for key, value in [('job_sha256', '0'*64), ('candidate_sha256', '0'*64),
                           ('provenance_sha256', '0'*64), ('worker', None),
                           ('runner', None), ('invocation', 'bad')]:
            with self.subTest(key=key):
                args = inputs()
                raw = canonical(dict(decode(args['invocation_raw']), **{key: value}))
                args.update(invocation_raw=raw, invocation_sha256=digest(raw))
                self.assertEqual(runner.review(**args)['state'],
                                 'invocation-invalid-held')

    def test_runner_incarnation(self):
        for changes in (dict(pid=42), dict(start_ticks=122),
                        dict(boot_id='00000000-0000-0000-0000-000000000000')):
            with self.subTest(changes=changes):
                args = inputs()
                row = decode(args['invocation_raw'])
                row['runner'].update(changes)
                raw = canonical(row)
                args.update(invocation_raw=raw, invocation_sha256=digest(raw))
                self.assertEqual(runner.review(**args)['state'],
                                 'invocation-invalid-held')

    def test_report_pin_and_drift(self):
        args = inputs()
        args['evidence']['report_sha256'] = '0'*64
        self.assertEqual(runner.review(**args)['state'],
                         'runner-evidence-invalid-held')
        args = inputs()
        args['evidence']['final_report'] = b'{}'
        self.assertEqual(runner.review(**args)['state'], 'report-changed-held')

    def test_output_and_shape(self):
        for changes in (dict(stdout=b'changed'), dict(stderr=b'x'*(runner.MAX_STREAM+1)),
                        dict(stdout='not bytes')):
            with self.subTest(keys=tuple(changes)):
                args = inputs()
                args['evidence'].update(changes)
                self.assertEqual(runner.review(**args)['state'],
                                 'runner-evidence-invalid-held')
        for changes in (dict(stderr_bytes=False), dict(exit_code=False),
                        dict(live_pass='true'), dict(extra='secret')):
            with self.subTest(keys=tuple(changes)):
                args = inputs()
                change_report(args, **changes)
                self.assertEqual(runner.review(**args)['state'],
                                 'runner-evidence-invalid-held')

    def test_exit_drift_and_incomplete(self):
        args = inputs()
        evidence = args['evidence']
        raw = canonical(dict(decode(evidence['initial_exit']), capture_complete=False))
        evidence['final_exit'] = raw
        self.assertEqual(runner.review(**args)['state'], 'exit-changed-held')
        evidence['initial_exit'] = raw
        self.assertEqual(runner.review(**args)['state'], 'capture-incomplete-held')

    def test_conflicting_or_adverse_result(self):
        args = inputs()
        change_report(args, exit_code=1)
        self.assertEqual(runner.review(**args)['state'], 'exit-conflict-held')
        for changes in (dict(complete=False), dict(live_pass=False)):
            with self.subTest(changes=changes):
                args = inputs()
                change_report(args, **changes)
                self.assertEqual(runner.review(**args)['state'], 'runner-adverse-held')

    def test_job_drift_and_unknown_node(self):
        args = inputs()
        args['job_args']['final']['lab-a'] = b'{}'
        self.assertEqual(runner.review(**args)['state'], 'job-changed-held')
        args = inputs()
        args['node'] = 'unknown'
        self.assertEqual(runner.review(**args)['state'], 'invocation-invalid-held')
