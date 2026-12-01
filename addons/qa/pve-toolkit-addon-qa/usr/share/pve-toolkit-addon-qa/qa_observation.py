"""Bounded passive observations; no native filesystem authority is implied."""
import os
from pathlib import Path
import stat


def metadata(info: os.stat_result) -> tuple:
    """Capture identity and metadata, excluding access time."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _entry(fd: int, name: str, limit: int) -> tuple:
    """Read only regular files and corroborate bytes and directory entry."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=fd), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError('Invalid observation file')
        before = metadata(info)
        raw = stream.read(info.st_size + 1)
        if len(raw) != info.st_size or metadata(os.fstat(stream.fileno())) != before:
            raise ValueError('Observation changed')
        stream.seek(0)
        if stream.read(info.st_size + 1) != raw:
            raise ValueError('Observation changed')
        if (metadata(os.fstat(stream.fileno())) != before or
                metadata(os.stat(name, dir_fd=fd, follow_symlinks=False)) != before):
            raise ValueError('Observation changed')
    return raw, before


def stable_read(path: Path, limit: int) -> tuple:
    """Return bytes and identity, or stable missing leaf; never follow leaf links."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.parent, flags)
    try:
        parent = metadata(os.fstat(fd))
        try:
            result = _entry(fd, path.name, limit)
        except FileNotFoundError:
            try:
                os.stat(path.name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                result = (None, None)
            else:
                raise ValueError('Observation changed') from None
        if (metadata(os.fstat(fd)) != parent or
                metadata(path.parent.lstat()) != parent):
            raise ValueError('Observation directory changed')
        return (*result, parent)
    finally:
        os.close(fd)
