"""Check the disk usage scan with small files in a temporary folder."""
import errno
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'source/pve9/pve-toolkit-core/usr/share/pve-toolkit'))
import perf_state  # noqa: E402
import perf_storage  # noqa: E402

GIB = 1024 ** 3


class DiskScanTests(unittest.TestCase):
    """Scan real files. Folders without access are simulated."""

    def setUp(self) -> None:
        """Create the folder to scan."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def add(self, name: str, data: bytes = b'x' * 8192) -> Path:
        """Create one file and the folders above it."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def scan(self, depth: int = 2) -> dict:
        """Return the report for the folder."""
        return perf_storage.do_disk_usage(str(self.root), depth, 5)

    def sizes(self, rows: list[dict]) -> dict[str, tuple[int, int]]:
        """Return the space and the length for each path."""
        return {str(Path(row['path']).relative_to(self.root)):
                (row['allocated'], row['bytes']) for row in rows}

    def deny(self, *names: str) -> None:
        """Refuse to list these folders."""
        paths, original = {self.root / name for name in names}, os.scandir

        def scandir(path: Path) -> object:
            if Path(path) in paths:
                raise PermissionError(errno.EACCES, 'Permission denied')
            return original(path)

        self.enterContext(patch.object(perf_storage.os, 'scandir', scandir))

    def test_sparse_file(self) -> None:
        """An empty 1 GiB image takes no space and does not come first."""
        with self.add('images/sparse.raw', b'').open('r+b') as handle:
            handle.truncate(GIB)
        full = self.add('data/full.bin')
        report = self.scan()
        space = full.stat().st_blocks * 512
        self.assertEqual(self.sizes(report['directories']),
                         {'data': (space, 8192), 'images': (0, GIB)})
        self.assertEqual([Path(row['path']).name for row in report['files']],
                         ['full.bin', 'sparse.raw'])

    def test_several_names_of_one_file(self) -> None:
        """A file with two names counts once, also in two folders."""
        first = self.add('one/file')
        (self.root / 'two').mkdir()
        os.link(first, self.root / 'two/file')
        os.link(first, self.root / 'one/again')
        report = self.scan()
        self.assertEqual(len(report['files']), 1)
        self.assertEqual([row['bytes'] for row in report['directories']], [8192])
        self.assertFalse(report['links_truncated'])

    def test_too_many_names(self) -> None:
        """If the memory for names is full, the report says so."""
        for name in ('a', 'b'):
            os.link(self.add(name), self.root / f'{name}2')
        with patch.object(perf_storage, 'DISK_SCAN_LINK_LIMIT', 1):
            report = self.scan()
        self.assertTrue(report['links_truncated'])
        self.assertEqual(len(report['files']), 3)

    def test_depth(self) -> None:
        """Deeper folders count for the ones above them."""
        self.add('a/b/c/file')
        self.assertEqual(set(self.sizes(self.scan(2)['directories'])),
                         {'a', 'a/b'})
        self.assertEqual(set(self.sizes(self.scan(1)['directories'])), {'a'})

    def test_folder_without_access(self) -> None:
        """A folder that cannot be read is counted and named."""
        self.add('open/file')
        self.add('closed/file')
        self.deny('closed')
        report = self.scan()
        self.assertEqual((report['skipped'], report['skipped_paths']),
                         (1, [str(self.root / 'closed')]))
        self.assertEqual(set(self.sizes(report['directories'])), {'open'})

    def test_root_without_access(self) -> None:
        """An unreadable folder is an error, an empty one is a result."""
        report = self.scan()
        self.assertEqual((report['entries'], report['skipped']), (0, 0))
        self.deny('.')
        with self.assertRaisesRegex(RuntimeError, 'cannot be read: Permission'):
            self.scan()

    def test_entry_that_cannot_be_read(self) -> None:
        """A refused entry counts as skipped, a deleted one does not."""
        for error, skipped in ((PermissionError(errno.EACCES, 'no'), 1),
                               (FileNotFoundError(errno.ENOENT, 'gone'), 0)):
            with self.subTest(error=error):
                scan = perf_storage.DiskScan(self.root, 2, 5)
                scan.skip('/path', error)
                self.assertEqual(scan.skipped, skipped)
                self.assertEqual(len(scan.skipped_paths), skipped)

    def test_limit_of_entries(self) -> None:
        """The scan stops at its limit and says so."""
        for name in 'abc':
            self.add(name)
        with patch.object(perf_storage, 'DISK_SCAN_ENTRY_LIMIT', 2):
            report = self.scan()
        self.assertTrue(report['truncated'])
        self.assertEqual(len(report['files']), 2)

    def test_cancelled(self) -> None:
        """A cancelled job ends the scan."""
        self.add('file')
        with patch.object(perf_state, '_raise_if_cancelled',
                          side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.scan()

    def test_only_reads(self) -> None:
        """Links to other places are not followed and nothing changes."""
        self.add('file')
        (self.root / 'link').symlink_to('/')
        before = sorted(path.name for path in self.root.iterdir())
        self.assertEqual(len(self.scan()['files']), 1)
        self.assertEqual(
            sorted(path.name for path in self.root.iterdir()), before)


if __name__ == '__main__':
    unittest.main()
