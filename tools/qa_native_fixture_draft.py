"""Fixed source candidates for review only; no native execution entrypoint."""
from hashlib import sha256

# No interpolation, external input, paths, shell or network. These source
# candidates must never be released without independently qualified scope.
SOURCES = {
    'detached-descendant': b'''import os, time
pid = os.fork()
if pid == 0:
    os.setsid()
    os.write(1, b"detached-ready\\n")
    time.sleep(4)
    os._exit(0)
os._exit(0)
''',
    'inherited-pipe-holder': b'''import os, time
pid = os.fork()
if pid == 0:
    os.write(2, b"holder-ready\\n")
    time.sleep(4)
    os._exit(0)
os._exit(0)
''',
    'resource-limit': b'''import errno, os, time
children = []
try:
    for _ in range(16):
        try:
            pid = os.fork()
        except OSError as exc:
            if exc.errno != errno.EAGAIN:
                raise
            os.write(1, b"fork-refused\\n")
            break
        if pid == 0:
            time.sleep(4)
            os._exit(0)
        children.append(pid)
    else:
        os.write(1, b"fork-cap-not-observed\\n")
finally:
    for pid in children:
        os.waitpid(pid, 0)
''',
}


def inventory() -> dict:
    """Return exact candidate digests, never a runtime admission decision."""
    return {'cases': {name: {'bytes': len(raw), 'sha256': sha256(raw).hexdigest()}
                      for name, raw in SOURCES.items()},
            'execution_allowed': False, 'containment_verified': False,
            'resource_limits_verified': False, 'release_allowed': False}
