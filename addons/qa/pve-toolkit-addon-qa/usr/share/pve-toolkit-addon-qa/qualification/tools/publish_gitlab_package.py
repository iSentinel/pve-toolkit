#!/usr/bin/python3
"""Retired GitLab uploader; publication requires qualified release admission."""
from __future__ import annotations

import argparse
from pathlib import Path


HOLD = 'GitLab package publication is held pending release qualification'


def upload(path: Path, api: str, project: str, token: str,
           package: str, version: str) -> None:
    """Refuse direct uploads without reading artifacts or credentials."""
    raise RuntimeError(HOLD)


def main() -> int:
    """Preserve the CLI shape but never access CI credentials or the network."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='+', type=Path)
    parser.add_argument('--package', default='pve-toolkit')
    parser.add_argument('--version', default='')
    parser.parse_args()
    parser.exit(1, HOLD + '\n')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
