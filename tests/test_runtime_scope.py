"""Offline checks of current runtime and removal boundaries."""
import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / 'source/pve9/pve-toolkit-core/usr/share/pve-toolkit'
SPEC = importlib.util.spec_from_file_location('scope_integration', CORE / 'integration.py')
INTEGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INTEGRATION)


class RuntimeScopeTests(unittest.TestCase):
    """Check that retired integration is outside the current runtime scope."""

    def test_standard_runtime_no_retired_integration(self):
        self.assertEqual({path.name for path in (ROOT / 'source/pve9').iterdir()},
                         {'pve-toolkit-core', 'pve-toolkit-storage',
                          'pve-toolkit-sriov', 'pve-toolkit-timesync', 'pve-toolkit-vnvme'})

    def test_unrelated_loader_and_hook_preserved(self):
        text = '<script src="foreign.js"></script>\n# >>> Foreign hook\nbody\n# <<< Foreign hook\n'
        self.assertEqual(INTEGRATION.strip_block(text, INTEGRATION.UI_BEGIN,
                                                 INTEGRATION.UI_END), text)
        self.assertFalse(hasattr(INTEGRATION, '_remove_legacy_lines'))
        self.assertFalse(hasattr(INTEGRATION, '_strip_blocks'))

    @patch.object(INTEGRATION, '_platform_flavor', return_value='pve8')
    def test_legacy_integration_adapter_rejected(self, flavor):
        with self.assertRaisesRegex(RuntimeError, 'unsupported integration adapter'):
            INTEGRATION._adapter()

    def test_remove_scope_excludes_retired_integration(self):
        for name in ('remove-pve-toolkit-suite.sh', 'check-suite-tasks.py'):
            content = (ROOT / 'installer/standard' / name).read_text()
            self.assertNotIn('pve-toolkit-proxmox-plugin', content.lower())

    def test_private_removal_refuses_before_root_or_reports(self):
        path = ROOT / 'installer/standard/remove-pve-toolkit-suite.sh'
        result = subprocess.run(['bash', str(path), '--execute', '--yes'],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn('removal is not qualified', result.stderr)
