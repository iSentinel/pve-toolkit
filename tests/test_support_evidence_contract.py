"""Corroborate support completion claims using synthetic evidence only."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import support_archive_contract as archive
import support_evidence_contract as contract
from test_support_job_contract import (ABSENT, PINS, WORKER, cancellation,
                                       record)
from test_support_retention_contract import fixture


def evidence():
    """Build a completed job and two independent archive claims."""
    observed = fixture()
    expected = archive.digest(observed['data'])
    job = record('completed', 2, 13, WORKER, archive_sha256=expected)
    named = dict(generation=PINS['generation'],
                 name=f"summary-{PINS['generation']}-{expected}.tar.gz",
                 observation=observed)
    return dict(pins=copy.deepcopy(PINS), worker=copy.deepcopy(WORKER),
                retained=job, initial_job=copy.deepcopy(job),
                final_job=copy.deepcopy(job),
                cancel_before=copy.deepcopy(ABSENT),
                cancel_after=copy.deepcopy(ABSENT),
                archive_initial=named, archive_final=copy.deepcopy(named))


def review(**changes):
    """Apply explicit changes to fresh evidence."""
    args = evidence()
    args.update(changes)
    return contract.review_completion(**args)


class SupportEvidenceTests(unittest.TestCase):
    """Even exact matching claims do not convey operation authority."""

    def test_match_redacted(self):
        report = review()
        self.assertEqual(report['state'], 'completion-match-held')
        self.assertTrue(report['observations_match'])
        for key, value in report.items():
            if key.endswith(('_allowed', '_verified', '_authenticated',
                             '_confirmed')):
                self.assertIs(value, False)
        self.assertNotIn('archive_sha256', report)
        self.assertNotIn('caller', report)
        self.assertNotIn('worker', report)

    def test_final_job_drift(self):
        for key in ('initial_job', 'final_job'):
            for field in ('ino', 'directory_ino', 'ctime_ns'):
                with self.subTest(key=key, field=field):
                    args = evidence()
                    args[key]['metadata'][field] += 1
                    state = contract.review_completion(**args)['state']
                    self.assertEqual(state, 'changed-held')

    def test_cancel_drift(self):
        for before, after, expected in (
                (ABSENT, cancellation(), 'cancellation-unknown-held'),
                (cancellation(), ABSENT, 'cancellation-unknown-held'),
                (None, ABSENT, 'cancellation-unknown-held'),
                (ABSENT, None, 'cancellation-unknown-held'),
                (cancellation(), cancellation(), 'cancellation-intent-held')):
            with self.subTest(expected=expected, before=before, after=after):
                self.assertEqual(review(cancel_before=before,
                                        cancel_after=after)['state'], expected)

    def test_noncompletion_and_worker(self):
        digest = archive.digest(fixture()['data'])
        for job in (record(), record('running', 1, 13, WORKER),
                    record('completed', 1, 13, WORKER, archive_sha256=digest),
                    record('completed', 2, 13, {**WORKER, 'pid': 777},
                           archive_sha256=digest)):
            with self.subTest(job=job):
                self.assertEqual(review(retained=job, initial_job=job,
                                        final_job=job)['state'],
                                 'invalid-completion-held')

    def test_named_archive_scope(self):
        for key in ('archive_initial', 'archive_final'):
            for field, value in (('name', '../other.tar.gz'),
                                 ('generation', 'f' * 32)):
                with self.subTest(key=key, field=field):
                    args = evidence()
                    args[key][field] = value
                    state = contract.review_completion(**args)['state']
                    self.assertEqual(state, 'archive-foreign-held')

    def test_archive_drift_and_absence(self):
        for field in ('ino', 'directory_ino', 'mtime_ns', 'ctime_ns'):
            with self.subTest(field=field):
                args = evidence()
                args['archive_final']['observation'][field] += 1
                self.assertEqual(contract.review_completion(**args)['state'],
                                 'archive-changed-held')
        self.assertEqual(review(archive_final=None)['state'],
                         'archive-unknown-held')

    def test_foreign_bytes_and_invalid_archive(self):
        for raw, pinned, state in ((b'foreign', False, 'archive-foreign-held'),
                                   (b'invalid', True, 'archive-invalid-held')):
            with self.subTest(state=state):
                args = evidence()
                for key in ('archive_initial', 'archive_final'):
                    args[key]['observation']['data'] = raw
                if pinned:
                    sha = archive.digest(raw)
                    job = record('completed', 2, 13, WORKER,
                                 archive_sha256=sha)
                    for key in ('retained', 'initial_job', 'final_job'):
                        args[key] = job
                    for key in ('archive_initial', 'archive_final'):
                        args[key]['name'] = (
                            f"summary-{PINS['generation']}-{sha}.tar.gz")
                self.assertEqual(contract.review_completion(**args)['state'],
                                 state)

    def test_same_inode_conflict(self):
        args = evidence()
        for key in ('archive_initial', 'archive_final'):
            args[key]['observation']['ino'] = (
                args['retained']['metadata']['ino'])
        self.assertEqual(contract.review_completion(**args)['state'],
                         'archive-identity-conflict-held')
