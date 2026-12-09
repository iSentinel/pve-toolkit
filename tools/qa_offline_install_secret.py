"""Bounded credential ingress primitive for a future reviewed install runner."""
from __future__ import annotations

from typing import BinaryIO, Callable

SIZE = 64
ALPHABET = b'0123456789abcdef'


def review_ingress(stream: BinaryIO, consumer: Callable[[memoryview], None]) -> str:
    """Use a 64-character lowercase hex secret once; never emit its contents.

    The consumer is an injected local test/review component, not a QMP adapter.
    This function alone provides no installation or credential-send authority.
    The caller must bound the stream lifetime and prohibit consumer logging.
    """
    buffer = bytearray(SIZE + 1)
    view = memoryview(buffer)
    offset = 0
    try:
        while offset < len(buffer):
            count = stream.readinto(view[offset:])
            if type(count) is not int or not 0 <= count <= len(buffer) - offset:
                return 'invalid-ingress-held'
            if count == 0:
                break
            offset += count
        if offset != SIZE or any(value not in ALPHABET for value in view[:SIZE]):
            return 'invalid-ingress-held'
        consumer(view[:SIZE].toreadonly())
        return 'ingress-consumer-returned-held'
    except Exception:
        return 'ingress-uncertain-held'
    finally:
        buffer[:] = b'\0' * len(buffer)
        view.release()
