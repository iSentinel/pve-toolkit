"""Verify that the retired role registry and history have no runtime entry."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
SHARE = ROOT / 'source/pve9/pve-toolkit-core/usr/share'
CORE = SHARE / 'pve-toolkit'


class RetiredRoleTests(unittest.TestCase):
    """Keep the new product independent of historical role and history records."""

    def test_runtime_namespace_current(self):
        from tools.source_scope_audit import audit_tree
        self.assertEqual(audit_tree(ROOT, working_tree=True), [])

    def test_old_history_entry_absent(self):
        self.assertFalse((CORE / 'history_inventory.py').exists())
        api = SHARE / 'perl5/PVE/API2/Storage/PVEToolkitScan.pm'
        self.assertNotIn('pve-toolkit-history', api.read_text())
        js = SHARE / 'pve-manager/js/pve-toolkit-pve-diagnostics.js'
        self.assertNotIn('pveToolkitHistory', js.read_text())
        self.assertNotIn('maintenance_report()', (CORE / 'suite_doctor.py').read_text())

    def test_qa_resource_admission_refuses_before_query(self):
        path = next(ROOT.glob('addons/qa/**/qa_lab_resources.py'))
        spec = importlib.util.spec_from_file_location('qa_retired_roles', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        query = Mock(side_effect=AssertionError('unexpected host query'))
        with self.assertRaises(PermissionError):
            module.validate_resources(query, {})
        query.assert_not_called()

    def test_support_history_cli_refused(self):
        result = subprocess.run([sys.executable, str(CORE / 'suite_support.py'),
                                 'history'], capture_output=True, text=True,
                                timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn('invalid choice', result.stderr)
