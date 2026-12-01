"""Direct qualification entry points cannot bypass the held CLI."""
import argparse
import importlib
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
TOOLS = next(ROOT.glob('addons/qa/*/usr/share/pve-toolkit-addon-qa/'
                       'qualification/tools'))
sys.path.insert(0, str(TOOLS))
FINAL = importlib.import_module('pve_toolkit_suite_final_qualification')
AUTHORITY = importlib.import_module('qa_lab_resources')


class DispatcherHoldTests(unittest.TestCase):
    """Exercise direct helpers without running a native command."""

    def test_dispatch_never_executes_or_reads_baseline(self):
        commands = ('/tmp/python3 tools/fake.py', 'python3 -c "print(1)"',
                    'python3 tools/live_sriov_qualification.py --phase baseline '
                    '--output /tmp/evidence.json')
        with patch.object(Path, 'read_bytes') as read, \
                patch.object(Path, 'mkdir') as mkdir, \
                patch.object(subprocess, 'run') as run:
            for command in commands:
                with self.subTest(command=command):
                    row = {'campaign': 'modules', 'command': command}
                    self.assertFalse(FINAL.auto_safe_action(row))
                    with self.assertRaisesRegex(PermissionError, 'held'):
                        FINAL.execute_internal_action(row)
        for operation in (read, mkdir, run):
            operation.assert_not_called()

    def test_direct_run_and_release_never_touch_workspace(self):
        args = argparse.Namespace()
        with patch.object(FINAL, 'ensure_workspace') as ensure, \
                patch.object(FINAL.WORKSPACE, 'load_workspace') as load, \
                patch.object(FINAL, 'read_policy') as policy:
            for function in (FINAL.run, FINAL.run_release_only):
                with self.subTest(function=function.__name__):
                    with self.assertRaisesRegex(PermissionError, 'held'):
                        function(args)
        for operation in (ensure, load, policy):
            operation.assert_not_called()

    def test_promotion_refuses_before_workspace_or_seal(self):
        with patch.object(FINAL, 'require_current_workspace') as workspace, \
                patch.object(FINAL.CAMPAIGN, 'seal') as seal:
            with self.assertRaisesRegex(PermissionError, 'held'):
                FINAL.seal_and_promote(None, {'complete': True})
        workspace.assert_not_called()
        seal.assert_not_called()

    def test_manifest_cannot_claim_ready(self):
        with patch.object(FINAL, 'artifact_record') as artifact, \
                patch.object(FINAL, 'load_external_json') as read:
            result = FINAL.publication_manifest(None, {}, {}, {'ready': True},
                                                {'ok': True})
        self.assertFalse(result['ready'])
        self.assertFalse(result['published'])
        self.assertIsNone(result['artifact_set_sha256'])
        self.assertEqual(result['release_artifacts'], [])
        artifact.assert_not_called()
        read.assert_not_called()

    def test_publication_refuses_even_empty_ready_manifest(self):
        with patch.object(FINAL.os.environ, 'get') as env, \
                patch.object(FINAL, 'load_sibling') as load:
            for manifest in ({'ready': True}, {'ready': False}, {}):
                with self.subTest(manifest=manifest):
                    with self.assertRaisesRegex(PermissionError, 'held'):
                        FINAL.gitlab_publish(argparse.Namespace(publish_gitlab=True),
                                             manifest)
            self.assertEqual(FINAL.gitlab_publish(
                argparse.Namespace(publish_gitlab=False), {}),
                {'requested': False, 'published': False})
        env.assert_not_called()
        load.assert_not_called()

    def test_authority_refuses_before_subprocess(self):
        run = Mock(side_effect=AssertionError('unexpected native invocation'))
        with self.assertRaisesRegex(PermissionError, 'held'):
            AUTHORITY.require_authority({}, 'root@pam', run)
        run.assert_not_called()

    def test_native_authority_cli_refuses_without_pve(self):
        for args, code in ((['{}'], 1), (['--help'], 0)):
            with self.subTest(args=args):
                result = subprocess.run(['perl', str(TOOLS / 'qa_authority.pl'), *args],
                                        capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, code)
                self.assertIn('held', result.stderr if code else result.stdout)
                self.assertNotIn('ok', result.stdout)
