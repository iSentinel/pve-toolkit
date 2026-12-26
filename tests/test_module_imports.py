"""Every name that a shipped Python file takes from its neighbour exists.

An import inside a function fails only when the function runs, so a moved
function can break a page without any other test noticing it.
"""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = sorted({path.parent for base in ('source', 'addons')
                  for path in (ROOT / base).rglob('*.py')})


def known_names(path: Path) -> set[str]:
    """Return the names that a file defines or imports."""
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update(item.asname or item.name.split('.')[0] for item in node.names)
    return names


def missing_names(path: Path) -> list[str]:
    """Return the imports of a file that its neighbour files do not define."""
    missing = []
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if not isinstance(node, ast.ImportFrom) or node.level > 1 or not node.module:
            continue
        neighbour = path.with_name(node.module + '.py')
        if neighbour.is_file():
            known = known_names(neighbour)
            missing += [f'{path.name}:{node.lineno}: {node.module}.{item.name}'
                        for item in node.names if item.name not in known]
    return missing


class ModuleImportTests(unittest.TestCase):
    """Check the imports without running the files."""

    def test_every_imported_name_exists(self):
        files = [path for folder in FOLDERS for path in folder.glob('*.py')]
        self.assertGreater(len(files), 100)
        self.assertEqual([name for path in files for name in missing_names(path)], [])


if __name__ == '__main__':
    unittest.main()
