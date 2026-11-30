"""Verify that historical qualification cannot be reactivated by helpers."""
import argparse
import importlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
QA = next(ROOT.glob('addons/qa/*/usr/share/pve-toolkit-addon-qa/qualification'))
sys.path.insert(0, str(QA / 'tools'))
HOST = importlib.import_module('live_native_storage_acceptance')
CLUSTER = importlib.import_module('live_native_storage_cluster_acceptance')
WORKSPACE = importlib.import_module('live_rc_workspace')
BATCH = importlib.import_module('live_rc_lifecycle_batch')
READINESS = importlib.import_module('release_readiness')


class RetiredAcceptanceTests(unittest.TestCase):
    """Exercise direct helper calls and filesystem admission."""

    def test_host_never_accepts_old_inputs(self):
        self.assertFalse(HOST.evaluate({}, 'old', 'old')['ok'])
        self.assertFalse(HOST.final_result({'host_ok': True},
                                          {'verified': True})['ok'])
        self.assertFalse(HOST.browser_result(True, 'old')['verified'])

    def test_cluster_never_accepts_unverified_rows(self):
        rows = [{'node': 'node1', 'host_ok': True, 'platform': 'pve9'}]
        self.assertFalse(CLUSTER.aggregate(rows, 1, {'pve9': (True, '')})['ok'])
        self.assertFalse(CLUSTER.platform_result(rows, 1, True, '')['ok'])

    def test_cluster_does_not_read_old_evidence(self):
        with patch.object(Path, 'read_text') as read:
            with self.assertRaises(ValueError):
                CLUSTER.load_evidence(Path('old.json'))
            read.assert_not_called()

    def test_workspace_import_refuses_before_io(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work) / 'absent'
            with self.assertRaises(ValueError):
                WORKSPACE.import_native_storage(root, root / 'report.json')
            self.assertFalse(root.exists())

    def test_old_report_rejected(self):
        with self.assertRaises(ValueError):
            WORKSPACE.validate_native_storage_import({'ok': True})
        with self.assertRaises(ValueError):
            WORKSPACE.normalized_native_storage({'ok': True})

    def test_legacy_workspace_and_batch_refuse(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work) / 'absent'
            with self.assertRaises(ValueError):
                WORKSPACE.init(argparse.Namespace(root=root))
            for helper in (BATCH.prepare, BATCH.repair, BATCH.verify):
                with self.assertRaises(ValueError):
                    helper(root)
            self.assertFalse(root.exists())
        self.assertEqual(BATCH.operator_command('install-remove', 'removed'), '')

    def test_release_readiness_always_blocked(self):
        self.assertFalse(READINESS.readiness(argparse.Namespace())['ready'])

    def test_retired_manifest_removed(self):
        self.assertEqual([p.name for p in (QA / 'manifests').glob('*.json')],
                         ['pve9.json'])

    def test_qa_distribution_scope(self):
        self.assertEqual({p.name for p in (ROOT / 'addons/qa').iterdir()},
                         {'pve-toolkit-addon-qa'})
        self.assertEqual({p.name for p in (ROOT / 'installer').iterdir()},
                         {'standard', 'qa'})

    def test_release_cli_does_not_write(self):
        with tempfile.TemporaryDirectory() as work:
            out = Path(work) / 'result.json'
            result = subprocess.run([sys.executable, str(QA / 'tools/release_readiness.py'),
                                     '--root', work, '--output', str(out)],
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(json.loads(result.stdout)['ready'])
            self.assertFalse(out.exists())
