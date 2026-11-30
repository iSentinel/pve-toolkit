"""Private support admission must not access historical archives."""
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SHARE = ROOT / 'source/pve9/pve-toolkit-core/usr/share'
CORE = SHARE / 'pve-toolkit'


class SupportScopeTests(unittest.TestCase):
    """Check the CLI and both removed web entry points."""

    def test_collection_commands_refuse_before_backend(self):
        spec = importlib.util.spec_from_file_location('support_hold', CORE / 'suite_support.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        commands = [['bundle'], ['bundle-start'], ['bundle-status', '--job', 'a'*32],
                    ['bundle-cancel', '--job', 'a'*32],
                    ['bundle-worker', '--job', 'a'*32, '--node', 'node'],
                    ['cluster-bundle', '--members-json', '[]'], ['last']]
        helpers = ['create_bundle', 'start_bundle_job', 'bundle_job_status',
                   'cancel_bundle_job', 'run_bundle_worker', 'create_cluster_bundle',
                   'latest_bundle']
        for command, helper in zip(commands, helpers):
            with self.subTest(command=command), patch.object(module, helper) as call, \
                    patch.object(sys, 'argv', ['support', *command]), patch('builtins.print'):
                self.assertEqual(module.main(), 2)
                call.assert_not_called()

    def test_broad_bundle_routes_and_download_controls_absent(self):
        api = (SHARE / 'perl5/PVE/API2/Storage/PVEToolkitScan.pm').read_text()
        ui = (SHARE / 'pve-manager/js/pve-toolkit-pve-diagnostics.js').read_text()
        for token in ('pve-toolkit-support-bundle', 'pve-toolkit-support-cluster-bundle'):
            self.assertNotIn(token, api)
            self.assertNotIn(token, ui)
        for token in ('downloadLast:function', 'collectClusterBundles:function', 'pollBundle:function'):
            self.assertNotIn(token, ui)
        self.assertIn('downloadVisibleLog:function', ui)
