"""Every name that a shipped Python file takes from its neighbour exists.

An import inside a function fails only when the function runs, so a moved
function can break a page without any other test noticing it.
"""
import ast
import importlib
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / 'source/pve9/pve-toolkit-core/usr/share/pve-toolkit'
FOLDERS = sorted({path.parent for base in ('source', 'addons')
                  for path in (ROOT / base).rglob('*.py')})


def known_names(source: str) -> set[str]:
    """Return the names that a file offers to others.

    Blocks such as "if" and "try" count, the inside of functions and classes
    does not: a method cannot be imported by its name.
    """
    names, waiting = set(), list(ast.parse(source).body)
    while waiting:
        node = waiting.pop()
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            names.add(node.name)
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update(item.asname or item.name.split('.')[0] for item in node.names)
        waiting += ast.iter_child_nodes(node)
    return names


def missing_names(path: Path) -> list[str]:
    """Return the imports of a file that its neighbour files do not define."""
    missing = []
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if not isinstance(node, ast.ImportFrom) or node.level > 1 or not node.module:
            continue
        neighbour = path.with_name(node.module + '.py')
        if neighbour.is_file():
            known = known_names(neighbour.read_text(encoding='utf-8'))
            missing += [f'{path.name}:{node.lineno}: {node.module}.{item.name}'
                        for item in node.names if item.name not in known]
    return missing


class ModuleImportTests(unittest.TestCase):
    """Check the imports without running the files."""

    def test_every_imported_name_exists(self):
        files = [path for folder in FOLDERS for path in folder.glob('*.py')]
        self.assertGreater(len(files), 100)
        self.assertEqual([name for path in files for name in missing_names(path)], [])

    def test_only_names_of_the_module_count(self):
        source = ('try:\n    import json as data\nexcept ImportError:\n    data = None\n'
                  'class Example:\n    def run(self):\n        inner = 1\n')
        self.assertEqual(known_names(source), {'data', 'Example'})

    def test_ssh_trust_runs_a_command(self):
        sys.path.insert(0, str(CORE))
        self.addCleanup(sys.path.remove, str(CORE))
        result = importlib.import_module('ssh_trust').run(['/usr/bin/printf', 'OK'])
        self.assertEqual((result.returncode, result.stdout), (0, 'OK'))


if __name__ == '__main__':
    unittest.main()
