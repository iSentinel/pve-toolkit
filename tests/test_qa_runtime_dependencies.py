"""Local read-only dependency claims never admit native execution."""
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import qa_runtime_dependencies as deps


def row(path='/test/lib.so', inode=12, mode='r-xp', start='1000', end='2000',
        device='00:01'):
    """Construct a small maps record."""
    return f'{start}-{end} {mode} 00000000 {device} {inode} {path}\n'.encode()


class RuntimeDependenciesTests(unittest.TestCase):
    """Fail closed on unknown, changed or excessive observations."""

    def test_mapped_files(self):
        raw = row() + row(start='2000', end='3000', mode='r--p')
        self.assertEqual(deps.mapped_files(raw), {'/test/lib.so': (os.makedev(0, 1), 12)})

    def test_bad_maps(self):
        for raw in (b'', b'broken\n', row()[:-1], row('/test/lib.so (deleted)'),
                    row('/test/../lib.so'), row('/test/\\012'), row(''),
                    row(inode=0, device='00:00', path=''), row()+row(),
                    row()+row(inode=13, start='2000', end='3000')):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                deps.mapped_files(raw)

    def test_known_anon(self):
        self.assertEqual(deps.mapped_files(row('[vdso]', 0, device='00:00')), {})
        self.assertEqual(deps.mapped_files(row('[heap]', 0, 'rw-p', device='00:00')), {})
        with self.assertRaises(ValueError):
            deps.mapped_files(row('[heap]', 0, device='00:00'))

    def test_anonymous_padding(self):
        raw = b'1000-2000 rw-p 00000000 00:00 0 \n'
        self.assertEqual(deps.mapped_files(raw), {})

    def test_module_origin(self):
        builtin = SimpleNamespace(__spec__=SimpleNamespace(origin='built-in'))
        file = SimpleNamespace(__spec__=SimpleNamespace(origin='/a.py'),
                               __file__='/a.py')
        with patch.object(deps.sys, 'modules', {'builtin': builtin, 'file': file}):
            self.assertEqual(deps.module_files(), {'file': '/a.py'})
        for origin in (None, '/other.py', 'relative.py'):
            with self.subTest(origin=origin):
                file.__spec__.origin = origin
                with patch.object(deps.sys, 'modules', {'file': file}):
                    with self.assertRaises(ValueError):
                        deps.module_files()

    def test_limits(self):
        for name, value in (('MAX_MAPS', 1), ('MAX_ROWS', 0), ('MAX_FILES', 0)):
            with self.subTest(name=name), patch.object(deps, name, value):
                with self.assertRaises(ValueError):
                    deps.mapped_files(row())

    def test_hash_identity_and_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'data'
            path.write_bytes(b'abc')
            info = path.stat()
            ident, size, pin = deps._hash_file(str(path), (info.st_dev, info.st_ino), 3)
            self.assertEqual((size, pin), (3, deps.digest(b'abc')))
            self.assertEqual(ident[:2], (info.st_dev, info.st_ino))
            for mapped, cap in (((info.st_dev, info.st_ino + 1), 3), (None, 2)):
                with self.subTest(mapped=mapped, cap=cap), self.assertRaises(ValueError):
                    deps._hash_file(str(path), mapped, cap)

    def test_links_and_fifo(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'data'
            path.write_bytes(b'x')
            link, fifo = Path(tmp) / 'link', Path(tmp) / 'fifo'
            link.symlink_to(path)
            os.mkfifo(fifo)
            for item in (link, fifo):
                with self.subTest(item=item), self.assertRaises((OSError, ValueError)):
                    deps._hash_file(str(item), None, 10)

    def test_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'data'
            path.write_bytes(b'x')
            with patch.object(deps.os, 'stat', return_value=Path(tmp).stat()):
                with self.assertRaises(ValueError):
                    deps._hash_file(str(path), None, 10)

    def test_sample_rejects_module_drift(self):
        with patch.object(deps, 'module_files', side_effect=[{'a': '/a'}, {'b': '/a'}]), \
             patch.object(deps, '_read', return_value=row('/a')), \
             patch.object(deps, '_hash_file', return_value=((1, 12), 1, 'a'*64)):
            with self.assertRaises(ValueError):
                deps._sample()

    def test_review_held(self):
        pin = 'a'*64
        for samples, state in ((((pin, 3), (pin, 3)), 'local-observations-match-held'),
                               (((pin, 3), ('b'*64, 3)), 'mismatch-or-late-held'),
                               ((OSError(),), 'unavailable-held')):
            with self.subTest(state=state), patch.object(deps, '_sample', side_effect=samples):
                result = deps.review(pin)
                self.assertEqual(result['state'], state)
                for key, value in result.items():
                    if key.endswith(('_verified', '_allowed')):
                        self.assertIs(value, False)
                self.assertNotIn(pin, str(result))

    def test_review_invalid_and_late(self):
        self.assertEqual(deps.review(None)['state'], 'invalid-pin-held')
        with patch.object(deps, '_sample', return_value=('a'*64, 1)), \
             patch.object(deps.time, 'monotonic_ns', side_effect=[0, deps.MAX_SPAN+1]):
            self.assertEqual(deps.review('a'*64)['state'], 'mismatch-or-late-held')
