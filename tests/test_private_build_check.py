"""Check package build admission and isolated archive construction."""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools.private_build_check import build, check, check_guard, validate_tree

ROOT = Path(__file__).resolve().parents[1]
STORAGE = ROOT / 'source/pve9/pve-toolkit-storage'


class PrivateBuildTests(unittest.TestCase):
    """Verify package guards and deterministic archive behavior offline."""

    def test_reject_missing_hold(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, 'marker'):
                check(Path(tmp))

    def test_reject_altered_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'preinst'
            path.write_text('#!/bin/sh\n# PRIVATE CHECKPOINT LIFECYCLE HOLD\nexit 0\n')
            path.chmod(0o755)
            with self.assertRaisesRegex(ValueError, 'refusal'):
                check_guard(path)

    def test_reject_payload_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / STORAGE.name
            shutil.copytree(STORAGE, package)
            (package / 'unsafe-link').symlink_to('/etc/passwd')
            with self.assertRaisesRegex(ValueError, 'payload entry'):
                validate_tree(package)

    def test_reject_extra_control_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / STORAGE.name
            shutil.copytree(STORAGE, package)
            (package / 'DEBIAN/config').write_text('#!/bin/sh\nexit 0\n')
            with self.assertRaisesRegex(ValueError, 'control entry'):
                validate_tree(package)

    def test_all_existing_package_trees_are_admitted_for_build_only(self):
        for scope in ('source/pve9', 'addons/qa', 'addons/ups'):
            for package in (ROOT / scope).iterdir():
                validate_tree(package)

    @unittest.skipUnless(Path('/usr/bin/dpkg-deb').is_file(), 'dpkg-deb required')
    def test_storage_archive_reproducible(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            self.assertEqual(build(STORAGE, Path(a)), build(STORAGE, Path(b)))

    def test_build_refuses_unexpected_tree_before_archive_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / 'PUBLICATION_HOLD').touch()
            with patch('tools.private_build_check.run') as command:
                with self.assertRaises(ValueError):
                    check(path)
                command.assert_not_called()
