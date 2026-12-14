"""Review explicitly retained local diagnostic files; no live acquisition."""
from __future__ import annotations

import argparse
import json
import os
import stat

import qa_diagnostic_consumer as consumer
from qa_diagnostic_report_contract import MAX_REPORT
from qa_disposable_contract import MAX_RECORD, SHA, pattern

DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
FILES = {'receipt': ('receipt.json', MAX_RECORD),
         'report': ('report.json', MAX_REPORT)}
MATCH = 'diagnostic-observations-match-held'


def _identity(info: os.stat_result) -> tuple:
    """Capture local file identity and mutation-sensitive metadata."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
            info.st_uid, info.st_gid, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns)


def _named(directory: int, name: str) -> os.stat_result:
    """Observe a named file without following a symbolic link."""
    return os.stat(name, dir_fd=directory, follow_symlinks=False)


def _read(directory: int, name: str, limit: int) -> tuple[bytes, tuple]:
    """Read one regular bounded file and corroborate local identity."""
    named = _named(directory, name)
    if (not stat.S_ISREG(named.st_mode) or named.st_nlink != 1
            or not 0 < named.st_size <= limit):
        raise ValueError('invalid file')
    expected = _identity(named)
    fd = os.open(name, FILE_FLAGS, dir_fd=directory)
    try:
        if _identity(os.fstat(fd)) != expected:
            raise ValueError('entry changed')
        with os.fdopen(os.dup(fd), 'rb') as stream:
            raw = stream.read(limit + 1)
        if (len(raw) != named.st_size or len(raw) > limit
                or _identity(os.fstat(fd)) != expected
                or _identity(_named(directory, name)) != expected):
            raise ValueError('read changed')
        return raw, expected
    finally:
        os.close(fd)


def _sample(directory: int) -> tuple[dict, dict]:
    """Read both named artifacts and recheck their metadata as a pair."""
    data, identities = {}, {}
    for key, (name, limit) in FILES.items():
        data[key], identities[key] = _read(directory, name, limit)
    for key, (name, _) in FILES.items():
        if _identity(_named(directory, name)) != identities[key]:
            raise ValueError('pair changed')
    return data, identities


def _result(claim: dict, matched: bool) -> dict:
    """Distinguish local byte observations from operational authentication."""
    return dict(claim, local_readback_matched=matched,
                independent_acquisition_verified=False,
                source_authenticated=False, durability_verified=False,
                retention_verified=False, execution_authority=False)


def review(directory: str, context_sha256: str, receipt_sha256: str) -> dict:
    """Read caller-selected local artifacts twice; never generate pins."""
    pins = dict(context_sha256=context_sha256, receipt_sha256=receipt_sha256)
    if not all(pattern(value, SHA) for value in pins.values()):
        return _result(consumer.review(pins, {}, {}), False)
    try:
        if type(directory) is not str or not directory:
            raise ValueError('directory required')
        directory = directory.rstrip('/')
        if directory.rsplit('/', 1)[-1] in ('', '.', '..'):
            raise ValueError('explicit directory required')
        fd = os.open(directory, DIR_FLAGS)
        try:
            root = _identity(os.fstat(fd))
            first, first_ids = _sample(fd)
            final, final_ids = _sample(fd)
            if (first_ids != final_ids or root != _identity(os.fstat(fd))
                    or root != _identity(os.stat(directory, follow_symlinks=False))):
                raise ValueError('directory or file identity changed')
        finally:
            os.close(fd)
    except (OSError, ValueError, TypeError, OverflowError):
        return _result(consumer._held('diagnostic-local-acquisition-held'), False)
    return _result(consumer.review(pins, first, final), first == final)


def main(argv: list[str] | None = None) -> int:
    """Emit a fixed JSON result and a stable local-readback exit status."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', help='trusted offline artifact directory')
    parser.add_argument('--context-sha256', required=True)
    parser.add_argument('--receipt-sha256', required=True)
    args = parser.parse_args(argv)
    result = review(args.directory, args.context_sha256, args.receipt_sha256)
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return 0 if result['state'] == MATCH else 1


if __name__ == '__main__':
    raise SystemExit(main())
