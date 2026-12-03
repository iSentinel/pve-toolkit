"""Exercise real local filesystem behavior using fixed disposable fixtures."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import qa_synthetic_publication as publication


class SyntheticPublicationTests(unittest.TestCase):
    """Never use a native job directory or an external path."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)
        self.target = self.root / publication.TARGET
        self.staging = self.root / publication.STAGING

    def run_fixture(self, expected):
        result = publication._exercise(self.fd)
        self.assertEqual(result['state'], expected)
        for key, value in result.items():
            if key.endswith(('_verified', '_allowed')):
                self.assertIs(value, False)
        return result

    def test_create_and_existing(self):
        self.run_fixture('created-readback-held')
        self.assertEqual(self.target.read_bytes(), publication.PAYLOAD)
        before = self.target.stat()
        self.run_fixture('exists-held')
        self.assertEqual(before.st_ino, self.target.stat().st_ino)
        self.assertEqual(before.st_mtime_ns, self.target.stat().st_mtime_ns)
        self.assertFalse(self.staging.exists())

    def test_conflict(self):
        self.target.write_bytes(b'foreign')
        self.run_fixture('conflict-held')
        self.assertEqual(self.target.read_bytes(), b'foreign')

    def test_symlink(self):
        other = self.root / 'other'
        other.write_bytes(publication.PAYLOAD)
        self.target.symlink_to(other)
        self.run_fixture('conflict-held')
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(other.read_bytes(), publication.PAYLOAD)

    def test_fifo(self):
        os.mkfifo(self.target)
        self.run_fixture('conflict-held')
        self.assertFalse(self.staging.exists())

    def test_hardlink(self):
        other = self.root / 'other'
        other.write_bytes(publication.PAYLOAD)
        os.link(other, self.target)
        self.run_fixture('conflict-held')
        self.assertEqual(other.stat().st_nlink, 2)

    def test_stale_stage(self):
        self.staging.write_bytes(b'foreign-stage')
        self.run_fixture('unknown-held')
        self.assertEqual(self.staging.read_bytes(), b'foreign-stage')
        self.assertFalse(self.target.exists())

    def test_file_sync_failure(self):
        with patch.object(publication.os, 'fsync', side_effect=OSError):
            self.run_fixture('unknown-held')
        self.assertFalse(self.target.exists())
        self.assertFalse(self.staging.exists())

    def test_directory_sync_failure(self):
        original = os.fsync

        def sync(fd):
            if fd == self.fd:
                raise OSError('injected directory sync failure')
            return original(fd)

        with patch.object(publication.os, 'fsync', side_effect=sync):
            self.run_fixture('unknown-held')
        self.assertEqual(self.target.read_bytes(), publication.PAYLOAD)
        self.assertFalse(self.staging.exists())

    def test_racing_create(self):
        original = os.link

        def link(*args, **kwargs):
            self.target.write_bytes(b'other-writer')
            return original(*args, **kwargs)

        with patch.object(publication.os, 'link', side_effect=link):
            self.run_fixture('exists-race-held')
        self.assertEqual(self.target.read_bytes(), b'other-writer')
        self.assertFalse(self.staging.exists())

    def test_lost_link_response(self):
        original = os.link

        def link(*args, **kwargs):
            original(*args, **kwargs)
            raise OSError('injected lost response')

        with patch.object(publication.os, 'link', side_effect=link):
            self.run_fixture('unknown-held')
        self.assertEqual(self.target.read_bytes(), publication.PAYLOAD)
        before = self.target.stat()
        self.run_fixture('exists-held')
        self.assertEqual(before.st_ino, self.target.stat().st_ino)
        self.assertFalse(self.staging.exists())

    def test_changed_readback(self):
        with patch.object(publication, '_readback', return_value=False):
            self.run_fixture('conflict-held')
        self.assertTrue(self.target.exists())

    def test_invalid_scope(self):
        self.root.chmod(0o755)
        self.run_fixture('scope-invalid-held')
        self.assertFalse(self.target.exists())

    def test_fresh_scope(self):
        self.assertEqual(publication.exercise()['state'],
                         'created-readback-held')
