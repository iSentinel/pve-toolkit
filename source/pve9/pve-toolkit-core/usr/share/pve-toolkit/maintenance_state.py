"""Private durable receipts for explicitly requested maintenance operations."""
from __future__ import annotations
import hashlib
import json
import os
import uuid


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def read(path, limit=1048576):
    if path.is_symlink():
        raise ValueError('Symlink is not an operation record')
    with path.open('rb') as stream:
        raw = stream.read(limit+1)
    if len(raw)>limit:
        raise ValueError('Operation record exceeds limit')
    return json.loads(raw)


def write(path, value):
    payload = (json.dumps(value, sort_keys=True)+"\n").encode()
    if len(payload)>1048576:
        raise ValueError("Operation record exceeds limit; no metadata was written")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError('Unsafe maintenance path')
    tmp = path.parent / ('.'+uuid.uuid4().hex+'.tmp')
    fd = os.open(tmp, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'wb') as output:
            output.write(payload)
            output.flush(); os.fsync(output.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
