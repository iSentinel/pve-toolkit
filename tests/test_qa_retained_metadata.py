"""Exercise retained QA acquisition on disposable local directories only."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_qa_migration_boundary import SUPPORT as support

JOB = 'a' * 32
OTHER = 'b' * 32


class RetainedMetadataTests(unittest.TestCase):
    """Check stable absence, identity, limits and mutation refusal."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'state'
        self.root.mkdir(mode=0o700)
        self.jobs = self.root / 'jobs'
        self.jobs.mkdir(mode=0o700)
        self.addCleanup(patch.stopall)
        patch.object(support, 'STATE_ROOT', self.root).start()
        patch.object(support, 'JOB_ROOT', self.jobs).start()

    def write(self, job=JOB, **fields):
        """Create a synthetic private retained file."""
        path = self.jobs / f'{job}.json'
        path.write_text(json.dumps({'job': job, 'status': 'done', **fields}))
        path.chmod(0o600)
        return path

    def test_missing_and_unavailable_are_distinct(self):
        with self.assertRaises(FileNotFoundError):
            support.read_job(JOB)
        self.assertIsNone(support.active_job())
        self.jobs.rmdir()
        with self.assertRaises(FileNotFoundError):
            support.read_job(JOB)
        self.root.rmdir()
        with self.assertRaisesRegex(RuntimeError, 'unavailable or invalid'):
            support.read_job(JOB)
        with self.assertRaises(RuntimeError):
            support.latest()

    def test_stable_legacy_record_and_active_observation(self):
        self.write()
        self.write(OTHER, status='running')
        self.assertEqual(support.read_job(JOB)['status'], 'done')
        with patch.object(support, 'terminate_job_processes') as terminate:
            result = support.active_job()
            self.assertEqual(result['job'], OTHER)
            self.assertFalse(result['lifecycle_verified'])
            self.assertFalse(support.refresh_job(OTHER)['lifecycle_verified'])
            terminate.assert_not_called()

    def test_malformed_record_blocks_entire_scan(self):
        self.write(OTHER, status='running')
        path = self.write()
        for raw in ('{"job":"' + JOB + '","status":"done","status":"running"}',
                    '{', '[]', 'null', '{"job":"wrong","status":"done"}'):
            with self.subTest(raw=raw):
                path.write_text(raw)
                with self.assertRaises(RuntimeError):
                    support.active_job()
                with self.assertRaises(RuntimeError):
                    support.latest()

    def test_unsafe_file_types_and_permissions(self):
        path = self.write()
        path.chmod(0o644)
        with self.assertRaises(RuntimeError):
            support.read_job(JOB)
        path.chmod(0o600)
        alias = self.jobs / f'{OTHER}.json'
        os.link(path, alias)
        with self.assertRaises(RuntimeError):
            support.read_job(JOB)
        alias.unlink()
        path.unlink()
        path.symlink_to('/dev/null')
        with self.assertRaises(RuntimeError):
            support.read_job(JOB)
        path.unlink()
        os.mkfifo(path, 0o600)
        with self.assertRaises(RuntimeError):
            support.read_job(JOB)

    def test_same_byte_replacement_is_refused(self):
        path = self.write()
        decode = support._decode_job

        def replace(raw, job):
            """Replace the entry with identical bytes during acquisition."""
            temp = self.jobs / 'replacement'
            temp.write_bytes(raw)
            temp.chmod(0o600)
            temp.replace(path)
            return decode(raw, job)

        with patch.object(support, '_decode_job', side_effect=replace):
            with self.assertRaises(RuntimeError):
                support.read_job(JOB)

    def test_directory_replacement_is_refused(self):
        self.write()
        read = support._read_job_entry

        def replace(*args):
            """Rename the observed directory and introduce another one."""
            result = read(*args)
            self.jobs.rename(self.root / 'old')
            self.jobs.mkdir(mode=0o700)
            return result

        with patch.object(support, '_read_job_entry', side_effect=replace):
            with self.assertRaises(RuntimeError):
                support.read_job(JOB)

    def test_scan_limits_fail_closed(self):
        self.write()
        self.write(OTHER)
        for field, limit in [('MAX_JOB_ENTRIES', 1), ('MAX_JOB_BYTES', 1),
                             ('MAX_JOB_SCAN_BYTES', 80), ('JOB_SCAN_SECONDS', 0)]:
            with self.subTest(field=field), patch.object(support, field, limit):
                with self.assertRaises(RuntimeError):
                    support.latest()
        (self.jobs / 'unrecognized').touch()
        with self.assertRaises(RuntimeError):
            support.latest()

    def test_mutations_refuse_before_io(self):
        path = self.write(status='running')
        original = path.read_bytes()
        with patch.object(support, 'job_lock') as lock, patch.object(
                support, 'terminate_job_processes') as terminate:
            for function, args in [(support.cancel, (JOB,)),
                                   (support.persist_job, ({},)),
                                   (support.reset_campaign, ('RESET',)),
                                   (support.finish_job, ({}, 0, {})),
                                   (support.close_stale_job, ({}, 'lost'))]:
                with self.subTest(function=function.__name__):
                    with self.assertRaisesRegex(RuntimeError, 'held'):
                        function(*args)
            support.prune_jobs()
            result = support.maintenance()
            self.assertTrue(result['retention_held'])
            lock.assert_not_called()
            terminate.assert_not_called()
        self.assertEqual(path.read_bytes(), original)
