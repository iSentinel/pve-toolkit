"""Verify held legacy workspace entry points and pure PVE9 inventory."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TOOLS = next(ROOT.glob(
    'addons/qa/*/usr/share/pve-toolkit-addon-qa/qualification/tools'))


def load(name):
    """Import an installed qualification module without invoking its CLI."""
    spec = importlib.util.spec_from_file_location(name, TOOLS / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


WORKSPACE = load('live_rc_workspace')
FAULT = load('live_rc_fault_campaign')
MODULE = load('live_rc_module_campaign')


class WorkspaceFaultBoundaryTests(unittest.TestCase):
    """Check that no historical workspace can confer admission."""

    def test_pure_inventory(self):
        with (patch.object(Path, 'read_text') as read,
              patch.object(subprocess, 'run') as run):
            result = FAULT.inventory()
        read.assert_not_called()
        run.assert_not_called()
        self.assertEqual(result['platform'], 'pve9')
        self.assertEqual(result['case_count'], 72)
        self.assertEqual(len({row['id'] for row in result['cases']}), 72)
        self.assertEqual(result['cases'], FAULT.inventory()['cases'])
        for field in ('execution_allowed', 'capability_verified',
                      'evidence_verified'):
            self.assertIs(result[field], False)
        self.assertEqual(result['admission'], 'held')

    def test_workspace_direct_refusals(self):
        root = Path('/unused')
        args = argparse.Namespace(root=root, force=True, auto_detect=True)
        calls = [(WORKSPACE.configure_sriov, (args,)),
                 (WORKSPACE.configure_modules, (args,)),
                 (WORKSPACE.load_sriov_probe, (root,)),
                 (WORKSPACE.create_layout, (root,)),
                 (WORKSPACE.write_if_same_or_new, (root, 'x', True)),
                 (WORKSPACE.validate_workspace_targets, ({root: 'x'}, True)),
                 (WORKSPACE.load_manifest, (root, 'pve9')),
                 (WORKSPACE.status, (root,)),
                 (WORKSPACE.discover_vms, ()),
                 (WORKSPACE.probe_sriov, ()),
                 (WORKSPACE.detect_local_platform, ()),
                 (WORKSPACE.resolve_init_expectations, (args,))]
        with (patch.object(Path, 'read_text') as read,
              patch.object(Path, 'mkdir') as mkdir,
              patch.object(subprocess, 'run') as run):
            for helper, params in calls:
                with self.subTest(helper=helper.__name__), self.assertRaises(ValueError):
                    helper(*params)
        read.assert_not_called()
        mkdir.assert_not_called()
        run.assert_not_called()

    def test_fault_direct_refusals(self):
        root = Path('/unused')
        case = FAULT.cases()[0]
        calls = [(FAULT.run_json, (['arbitrary'],)),
                 (FAULT.ensure_matrix, (root,)), (FAULT.matrix_report, (root,)),
                 (FAULT.capability_baseline,
                  (root, {'available': True}, 'id')),
                 (FAULT.fault_step_active, ({'results': []},)),
                 (FAULT.reconcile_session, (root, case)),
                 (FAULT.session_index, (root,)), (FAULT.session_preflight, (root,)),
                 (FAULT.case_action, (root, case)), (FAULT.summary, ({},))]
        with (patch.object(Path, 'read_text') as read,
              patch.object(Path, 'mkdir') as mkdir,
              patch.object(subprocess, 'run') as run):
            for helper, params in calls:
                with self.subTest(helper=helper.__name__), self.assertRaises(RuntimeError):
                    helper(*params)
            self.assertIsNone(FAULT.next_action(root)['next'])
        read.assert_not_called()
        mkdir.assert_not_called()
        run.assert_not_called()

    def test_claims_never_select_case(self):
        result = FAULT.capability_plan({'results': FAULT.cases()},
                                       {'stable_topology': True}, 'adaptive',
                                       {'baseline_verified': True})
        self.assertFalse(result['ok'])
        self.assertEqual(result['cases'], [])
        self.assertEqual(result['not_applicable'], 0)

    def test_module_campaign_direct_refusals(self):
        root = Path('/unused')
        with patch.object(Path, 'read_text') as read:
            for helper, params in [(MODULE.load_workspace, (root,)),
                                   (MODULE.actions_for, (root, 'pve9', {})),
                                   (MODULE.verify_platform, (root, 'pve9'))]:
                with self.subTest(helper=helper.__name__), self.assertRaises(ValueError):
                    helper(*params)
            self.assertFalse(MODULE.status(root)['ok'])
        read.assert_not_called()

    def test_cli_inventory_and_refusals(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work) / 'absent'
            commands_by_module = {
                'live_rc_fault_campaign': ('prepare', 'next', 'status'),
                'live_rc_module_campaign': ('status', 'verify'),
            }
            for module, commands in commands_by_module.items():
                for command in commands:
                    with self.subTest(module=module, command=command):
                        result = subprocess.run(
                            [sys.executable, str(TOOLS / f'{module}.py'),
                             command, '--root', str(root)],
                            capture_output=True, text=True, timeout=5)
                        self.assertEqual(result.returncode, 2)
                        self.assertFalse(json.loads(result.stdout)['ok'])
                        self.assertFalse(root.exists())
            result = subprocess.run(
                [sys.executable, str(TOOLS / 'live_rc_fault_campaign.py'),
                 'inventory'], capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout), FAULT.inventory())
