"""Test package migration inventory without building or installing packages."""
from pathlib import Path
import tempfile
import unittest

from tools.package_contract import describe, parse_control, TARGETS

ROOT = Path(__file__).resolve().parents[1]


class PackageContractTests(unittest.TestCase):
    """Check exact package set and fail-closed metadata parsing."""

    def test_current_identity_inventory(self):
        report = describe(ROOT)
        self.assertTrue(report['inventory_complete'])
        self.assertFalse(report['migration_complete'])
        self.assertTrue(report['package_metadata_complete'])
        self.assertEqual({row['version'] for row in report['packages']}, {'0.1.0-1+pve9'})
        self.assertFalse(report['apply_allowed'])
        self.assertEqual(len(report['packages']), 7)
        self.assertEqual({row['target'] for row in report['packages']}, set(TARGETS))
        self.assertEqual(sum(row['scope'] == 'source/pve9' for row in report['packages']), 5)

    def test_empty_root_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                describe(Path(tmp))

    def test_duplicate_field_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'control'
            path.write_text('Package: first\nPackage: second\n')
            with self.assertRaises(ValueError):
                parse_control(path)

    def test_continuation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'control'
            path.write_text('Package: sample\nDescription: short\n long text\n')
            self.assertEqual(parse_control(path)['Description'], 'short long text')
