"""Offline tests of the new QA contract and admission boundaries."""
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
QA = next(ROOT.glob('addons/qa/*/usr/share/pve-toolkit-addon-qa/qualification'))
sys.path.insert(0, str(QA / 'tools'))
CONTRACT = importlib.import_module('qa_automation_contract')
BROWSER = importlib.import_module('qa_browser_evidence')
PREFLIGHT = importlib.import_module('live_rc_preflight')
ACCEPTANCE = importlib.import_module('live_rc_acceptance')
FINAL = importlib.import_module('pve_toolkit_suite_final_qualification')
AUTOMATION = importlib.import_module('pve_toolkit_qa_automation')


class SinglePlatformTests(unittest.TestCase):
    """Verify platform and historical evidence refusal without host access."""

    def test_manifest_five_standard_packages(self):
        _, versions = ACCEPTANCE.manifest_versions(QA / 'manifests/pve9.json')
        self.assertEqual(set(versions), set(PREFLIGHT.SUITE_PACKAGES))
        self.assertEqual(len(versions), 5)

    def test_manifest_rejects_extra_package(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'manifest.json'
            data = json.loads((QA / 'manifests/pve9.json').read_text())
            data['modules']['unexpected'] = {'file': 'extra_1_all.deb'}
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                ACCEPTANCE.manifest_versions(path)

    def test_manifest_rejects_wrong_platform(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'manifest.json'
            data = json.loads((QA / 'manifests/pve9.json').read_text())
            data['platform']['flavor'] = 'pve8'
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                ACCEPTANCE.manifest_versions(path)

    @patch.object(PREFLIGHT, 'pve_major', return_value=8)
    @patch.object(PREFLIGHT, 'cluster_nodes')
    def test_preflight_rejects_before_cluster_query(self, nodes, major):
        self.assertFalse(PREFLIGHT.evaluate(None)['ok'])
        nodes.assert_not_called()

    def test_preflight_flavor_check(self):
        self.assertTrue(PREFLIGHT.revision_expectation({}, 8))
        self.assertEqual(PREFLIGHT.revision_expectation({}, 9), [])

    def test_contract_matches_browser_assertions(self):
        data = json.loads((QA / 'automation-contract.json').read_text())
        self.assertEqual(data['schema'], CONTRACT.SCHEMA)
        self.assertEqual(data['policy_schema'], CONTRACT.POLICY_SCHEMA)
        self.assertEqual(tuple(data['browser_assertions']), BROWSER.BROWSER_ASSERTIONS)
        self.assertIn('native_san_inventory', BROWSER.BROWSER_ASSERTIONS)
        self.assertNotIn('service_tokens_pve8', data)

    def test_old_policy_schema_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Unsupported lab policy'):
            CONTRACT.validate_policy({'schema': 'pve-toolkit-suite/qa-lab-policy/1'})

    def test_old_native_report_cannot_pass(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            path = root / 'native-storage/native-storage-cluster-acceptance.json'
            path.parent.mkdir()
            path.write_text(json.dumps({'ok': True, 'platforms': {'pve9': {'ok': True}}}))
            self.assertFalse(ACCEPTANCE.native_storage_result(root)['ok'])

    @patch.object(FINAL, 'run')
    @patch.object(FINAL, 'run_release_only')
    def test_standalone_runner_refuses_before_workspace_write(self, release, run):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'never-created'
            with patch.object(sys, 'argv', ['runner', '--root', str(path)]):
                self.assertEqual(FINAL.main(), 2)
            self.assertFalse(path.exists())
            run.assert_not_called()
            release.assert_not_called()

    @patch.object(AUTOMATION, 'read_policy')
    def test_automation_refuses_before_policy_access(self, read_policy):
        with patch.object(sys, 'argv', ['qa', 'run', '--request', 'x', '--policy', 'x']):
            self.assertEqual(AUTOMATION.main(), 2)
        read_policy.assert_not_called()
