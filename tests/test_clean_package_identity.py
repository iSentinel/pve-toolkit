"""Check the clean product identity and package content boundaries."""
from pathlib import Path
import gzip
import re
import unittest
import tempfile

from tools.source_scope_audit import audit_tree

ROOT = Path(__file__).resolve().parents[1]


class CleanPackageIdentityTests(unittest.TestCase):
    """Reject retired identifiers from distributable trees."""

    def test_package_identity(self):
        controls = list(ROOT.glob('source/**/DEBIAN/control'))
        controls += list(ROOT.glob('addons/**/DEBIAN/control'))
        self.assertEqual(len(controls), 7)
        self.assertEqual({re.search(r'^Package: (.+)$', p.read_text(), re.M)[1]
                          for p in controls}, {
            'pve-toolkit-core', 'pve-toolkit-storage', 'pve-toolkit-sriov',
            'pve-toolkit-timesync', 'pve-toolkit-vnvme', 'pve-toolkit-addon-qa',
            'pve-toolkit-ups',
        })
        for control in controls:
            with self.subTest(path=control):
                text = control.read_text()
                package = re.search(r'^Package: (.+)$', text, re.M)[1]
                version = re.search(r'^Version: (.+)$', text, re.M)[1]
                self.assertTrue(package.startswith('pve-toolkit-'))
                self.assertTrue(version.startswith('0.1.0-'))
                self.assertIn('Maintainer: PVE Toolkit Maintainer <noreply@localhost>', text)
                changelog = control.parent.parent / 'usr/share/doc' / package / 'changelog'
                self.assertTrue(changelog.read_text().startswith(f'{package} ({version}) '))
                self.assertEqual(changelog.read_text().count('urgency='), 1)
                compressed = changelog.with_name('changelog.Debian.gz')
                self.assertEqual(gzip.decompress(compressed.read_bytes()),
                                 changelog.read_bytes())

    def test_source_scope_is_clean(self):
        self.assertEqual(audit_tree(ROOT, working_tree=True), [])

    def test_audit_detects_foreign_policy_and_nested_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'example.txt').write_text('foreign-example')
            (base / 'foreign-example.txt').write_text('neutral')
            (base / 'changelog').write_bytes(b'neutral')
            (base / 'changelog.Debian.gz').write_bytes(gzip.compress(b'foreign-example'))
            (base / 'nested.zip').write_bytes(b'PK')
            findings = audit_tree(base, re.compile(rb'foreign-example'))
            self.assertEqual({item['path'] for item in findings}, {
                'example.txt', 'foreign-example.txt', 'changelog.Debian.gz',
                'nested.zip',
            })

    def test_git_worktree_and_export_admission(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / '.git').mkdir()
            (base / '.git' / 'config').write_text('local metadata')
            self.assertEqual(audit_tree(base, working_tree=True), [])
            self.assertEqual(audit_tree(base), [
                {'path': '.git', 'reason': 'unexpected working metadata'}])
            (base / 'nested').mkdir()
            (base / 'nested/.git').mkdir()
            self.assertEqual(audit_tree(base, working_tree=True), [
                {'path': 'nested/.git', 'reason': 'unexpected working metadata'}])

    def test_no_versioned_recovery_manuals(self):
        for directory in ('source', 'addons'):
            for path in (ROOT / directory).rglob('*.md'):
                self.assertIsNone(re.search(r'\b1\.0\.\d+', path.name), str(path))
                self.assertIsNone(re.search(r'\b1\.0\.\d+', path.read_text()), str(path))
