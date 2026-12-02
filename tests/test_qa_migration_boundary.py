"""Test QA migration without launching campaigns or touching the host."""
import importlib.util
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
QA = next((ROOT / 'addons/qa').glob('*/usr/share/pve-toolkit-addon-qa'))


def load(path):
    """Load one QA module in isolation."""
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


READINESS = load(QA / 'qa_readiness.py')
FAULT = load(QA / 'qualification/tools/live_rc_fault_campaign.py')
SUPPORT = load(QA / 'qa_support.py')


class QaMigrationBoundaryTests(unittest.TestCase):
    """Check read-only readiness and unqualified fault blocking."""

    @patch.object(READINESS, 'probe', return_value=[{}])
    def test_raw_san_not_qualified(self, probe):
        result = READINESS.observe_san('pve', 10)
        self.assertTrue(result['available'])
        self.assertFalse(result['qualified'])
        self.assertEqual(result['raw_rows'], 1)
        self.assertEqual(probe.call_args.args[0], [
            'pvesh', 'get', '/nodes/pve/san/luns', '--output-format', 'json'])

    @patch.object(READINESS, 'probe', return_value=[])
    def test_empty_san_not_qualified(self, probe):
        result = READINESS.observe_san('pve', 10)
        self.assertEqual(result['raw_rows'], 0)
        self.assertFalse(result['qualified'])

    @patch.object(READINESS, 'probe', return_value={})
    def test_wrong_shape(self, probe):
        result = READINESS.observe_san('pve', 10)
        self.assertFalse(result['available'])
        self.assertIsNone(result['raw_rows'])

    @patch.object(READINESS, 'probe')
    def test_invalid_node(self, probe):
        self.assertFalse(READINESS.observe_san('pve/other', 10)['available'])
        probe.assert_not_called()

    @patch.object(FAULT.subprocess, 'run')
    def test_fault_topology_fail_closed(self, run):
        result = FAULT.topology_inventory()
        self.assertFalse(result['available'])
        self.assertFalse(result['stable_topology'])
        run.assert_not_called()

    def test_qa_pve9_manifest_matches_standard(self):
        qa = json.loads((QA / 'qualification/manifests/pve9.json').read_text())
        standard = json.loads((ROOT / 'installer/standard/manifest.json').read_text())
        self.assertEqual(qa['modules'], standard['modules'])
        self.assertEqual(qa['profiles'], standard['profiles'])
        self.assertEqual(qa['platform'], standard['platform'])

    @patch.object(FAULT, 'matrix_report', return_value={'results': []})
    @patch.object(FAULT, 'capability_baseline')
    def test_fault_planner_never_reuses_stale_baseline(self, baseline, matrix):
        result = FAULT.next_action(Path('/unused'))
        self.assertFalse(result['ok'])
        self.assertFalse(result['complete'])
        self.assertIsNone(result['next'])
        baseline.assert_not_called()

    @patch.object(SUPPORT, 'pve_major', return_value=8)
    def test_qa_rejects_unsupported_platform(self, major):
        with self.assertRaises(RuntimeError):
            SUPPORT.local_manifest()

    @patch.object(SUPPORT, 'pve_major', return_value=9)
    @patch.object(SUPPORT, 'MANIFEST_ROOT', QA / 'qualification/manifests')
    @patch.object(SUPPORT, 'QUALIFICATION_ROOT', QA / 'qualification')
    def test_migration_guard_blocks_even_matching_packages(self, major):
        import qa_readiness
        manifest = json.loads((QA / 'qualification/manifests/pve9.json').read_text())
        wanted = qa_readiness.package_matrix(manifest)
        installed = {name: ('install ok installed', version)
                     for name, version in wanted.items()}
        with patch.object(qa_readiness, 'observe_packages', return_value=installed):
            meta = SUPPORT.compatibility()
            self.assertTrue(meta['observation_matched'])
            self.assertFalse(meta['ok'])
            with self.assertRaisesRegex(RuntimeError, 'QA migration incomplete'):
                SUPPORT.require_compatible()
