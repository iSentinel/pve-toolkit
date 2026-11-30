"""Validate dependency reduction without running APT or package lifecycle."""
import ast
import json
from pathlib import Path
import sys
import unittest

from tools.package_contract import parse_control

ROOT = Path(__file__).resolve().parents[1]
STORAGE = ROOT / 'source/pve9/pve-toolkit-storage'
CORE = ROOT / 'source/pve9/pve-toolkit-core/usr/share/pve-toolkit'


class MinimalStorageDependenciesTests(unittest.TestCase):
    """The storage observer needs Python stdlib and existing native PVE only."""

    def test_exact_direct_dependencies(self):
        fields = parse_control(STORAGE / 'DEBIAN/control')
        self.assertEqual(fields['Depends'].split(', '), [
            'python3 (>= 3.11)', 'pve-manager (>= 9.3)',
            'pve-manager (<< 10.0)', 'pve-toolkit-core (>= 0.1.0-1+pve9)'])
        for field in ('Recommends', 'Suggests', 'Pre-Depends'):
            self.assertNotIn(field, fields)

    def test_runtime_probes_minimal(self):
        path = STORAGE / 'usr/share/pve-toolkit/runtime/pve-toolkit-storage.json'
        policy = json.loads(path.read_text())
        self.assertEqual(policy['commands'], ['python3', 'pvesh'])
        self.assertEqual(policy['python'], [])
        self.assertEqual(policy['perl'], [])

    def test_packaged_clis_only_use_standard_library(self):
        for path in (STORAGE / 'usr/sbin').iterdir():
            tree = ast.parse(path.read_text())
            imports = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports.update(n.name.split('.')[0] for n in node.names)
                if isinstance(node, ast.ImportFrom):
                    imports.add(node.module.split('.')[0])
            self.assertLessEqual(imports, sys.stdlib_module_names |
                                 {"pve_toolkit_native_capture"}, str(path))

    def test_only_native_pvesh_subprocess(self):
        path = STORAGE / 'usr/sbin/pve-toolkit-storage-observe'
        tree = ast.parse(path.read_text())
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Name) and node.func.id == 'capture_json']
        self.assertEqual(len(calls), 1)
        self.assertEqual([n.value for n in calls[0].args[0].elts[:2]],
                         ['/usr/bin/pvesh', 'get'])
        helper = STORAGE / 'usr/lib/python3/dist-packages/pve_toolkit_native_capture.py'
        self.assertEqual(helper.read_bytes(),
                         (ROOT / 'tools' / helper.name).read_bytes())
        tree = ast.parse(helper.read_text())
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Attribute)
                 and isinstance(node.func.value, ast.Name)
                 and node.func.value.id == 'subprocess']
        self.assertEqual([call.func.attr for call in calls], ['Popen'])
        self.assertIsInstance(calls[0].args[0], ast.Name)
        self.assertEqual(calls[0].args[0].id, 'command')
