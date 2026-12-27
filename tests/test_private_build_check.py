"""Check package build admission and isolated archive construction."""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools.private_build_check import build, check, check_script, deb_name, validate_tree

ROOT = Path(__file__).resolve().parents[1]
STORAGE = ROOT / 'source/pve9/pve-toolkit-storage'


class PrivateBuildTests(unittest.TestCase):
    """Verify package checks and deterministic archive behavior offline."""

    def test_reject_other_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, 'not a source folder'):
                check(Path(tmp))

    def test_reject_script_without_shell_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'preinst'
            path.write_text('exit 0\n')
            path.chmod(0o755)
            with self.assertRaisesRegex(ValueError, 'shell line'):
                check_script(path)

    def test_reject_script_that_cannot_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'postinst'
            path.write_text('#!/bin/sh\nexit 0\n')
            path.chmod(0o644)
            with self.assertRaisesRegex(ValueError, 'mode 0755'):
                check_script(path)

    def test_deb_name(self):
        self.assertEqual(deb_name(STORAGE), 'pve-toolkit-storage_0.1.0-1+pve9_all.deb')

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

    @unittest.skipUnless(Path('/usr/bin/dpkg-deb').is_file(), 'dpkg-deb required')
    def test_output_keeps_one_deb_per_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = check(ROOT, Path(tmp))
            names = sorted(p.name for p in Path(tmp).iterdir())
        self.assertTrue(result['reproducible'])
        self.assertTrue(result['archives_retained'])
        self.assertFalse(result['publication_allowed'])
        published = [*(ROOT / 'source/pve9').iterdir(), ROOT / 'addons/ups/pve-toolkit-ups']
        self.assertEqual(names, sorted(deb_name(p) for p in published))
        self.assertFalse(any('addon-qa' in name for name in names))

    def test_build_refuses_unexpected_tree_before_archive_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / 'VERSION').touch()
            with patch('tools.private_build_check.run') as command:
                with self.assertRaises(ValueError):
                    check(path)
                command.assert_not_called()
