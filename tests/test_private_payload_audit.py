"""Test private archive payload admission and collision checks."""
import io
from pathlib import Path
import tarfile
import tempfile
import unittest

from tools.private_payload_audit import (
    check_collisions, check_conffiles, compare_archive, member_name,
)
from tools.private_build_check import EPOCH

ROOT = Path(__file__).resolve().parents[1]


class PrivatePayloadTests(unittest.TestCase):
    """Check rejection of overlapping and inconsistent payloads."""

    def test_current_package_set_has_no_collisions(self):
        packages = [*(ROOT / 'source/pve9').iterdir(),
                    *(ROOT / 'addons/qa').iterdir()]
        self.assertEqual(check_collisions(packages), 287)
        self.assertEqual(sum(check_conffiles(p) for p in packages), 3)

    def test_shared_directories_are_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / 'a', Path(tmp) / 'b'
            for package in (a, b):
                (package / 'usr').mkdir(parents=True)
                (package / 'usr' / package.name).touch()
            self.assertEqual(check_collisions([a, b]), 2)

    def test_file_collision_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / 'a', Path(tmp) / 'b'
            for package in (a, b):
                package.mkdir()
                (package / 'same').touch()
            with self.assertRaisesRegex(ValueError, 'collision'):
                check_collisions([a, b])

    def test_file_directory_collision_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / 'a', Path(tmp) / 'b'
            a.mkdir()
            b.mkdir()
            (a / 'same').touch()
            (b / 'same').mkdir()
            with self.assertRaisesRegex(ValueError, 'collision'):
                check_collisions([a, b])

    def test_missing_and_duplicate_conffile_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp)
            (package / 'DEBIAN').mkdir()
            config = package / 'DEBIAN/conffiles'
            config.write_text('/missing\n')
            with self.assertRaises(ValueError):
                check_conffiles(package)
            (package / 'existing').touch()
            config.write_text('/existing\n/existing\n')
            with self.assertRaises(ValueError):
                check_conffiles(package)

    def test_archive_traversal_rejected(self):
        for name in ('../outside', '/etc/passwd', './usr/../outside'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                member_name(tarfile.TarInfo(name))

    def test_archive_content_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp)
            (package / 'file').write_bytes(b'good')
            (package / 'file').chmod(0o644)
            raw = io.BytesIO()
            with tarfile.open(fileobj=raw, mode='w') as archive:
                root = tarfile.TarInfo('.')
                root.type = tarfile.DIRTYPE
                root.mode = 0o755
                root.mtime = int(EPOCH)
                archive.addfile(root)
                member = tarfile.TarInfo('./file')
                member.mode = 0o644
                member.mtime = int(EPOCH)
                member.size = 4
                archive.addfile(member, io.BytesIO(b'evil'))
            with self.assertRaisesRegex(ValueError, 'content mismatch'):
                compare_archive(package, raw.getvalue())
