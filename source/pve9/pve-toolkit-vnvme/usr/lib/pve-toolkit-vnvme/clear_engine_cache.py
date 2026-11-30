#!/usr/bin/python3
"""Remove stale bytecode from this package's private engine without following symlinks."""

import argparse
import os
from pathlib import Path


def clear_cache(root):
    """Implement the clear cache operation used by this module."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise RuntimeError('Private engine directory is missing or is a symlink')
    for directory, subdirs, files in os.walk(root, followlinks=False):
        base = Path(directory)
        subdirs[:] = [name for name in subdirs if not (base/name).is_symlink()]
        for name in files:
            path = base/name
            if path.suffix in {'.pyc', '.pyo'} and not path.is_symlink():
                path.unlink()


def main() -> int:
    """Remove private-engine bytecode using a safe package-local default path."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parent / "engine",
        help="private engine directory to clean",
    )
    args = parser.parse_args()
    clear_cache(args.root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
