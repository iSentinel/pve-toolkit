"""Exercise an independent outer deadline against fixed non-forking children."""
import math
import subprocess
import sys
import time

from qa_native_lab_plan import LIMITS

LOCAL_SECONDS = 1.0
LOCAL_CLEANUP_SECONDS = 1.0
FIXTURES = {'complete': 'pass', 'nonzero': 'raise SystemExit(7)',
            'stall': 'import time; time.sleep(10)'}


def phase_deadline(start: float, now: float, cleanup: bool = False) -> float:
    """Allocate a phase deadline without extending the absolute round budget."""
    if (type(start) not in (float, int) or type(now) not in (float, int)
            or not math.isfinite(start) or not math.isfinite(now)
            or start < 0 or now < start or type(cleanup) is not bool):
        raise ValueError('invalid monotonic observation')
    end = start + LIMITS['round_seconds']
    if not math.isfinite(end) or now >= end:
        raise TimeoutError('round expired')
    reserve = 0 if cleanup else LIMITS['cleanup_seconds']
    cap = LIMITS['cleanup_seconds' if cleanup else 'case_seconds']
    deadline = min(now + cap, end - reserve)
    if deadline <= now:
        raise TimeoutError('no remaining phase budget')
    return deadline


def _wait(proc: subprocess.Popen, deadline: float) -> int:
    """Recheck elapsed time even when the child returns successfully."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    code = proc.wait(timeout=remaining)
    if time.monotonic() >= deadline:
        raise TimeoutError
    return code


def _stop(proc: subprocess.Popen, deadline: float) -> bool:
    """Stop/reap the known direct child only; an unknown outcome is held."""
    try:
        if proc.poll() is None:
            proc.kill()
        _wait(proc, deadline)
        return True
    except (OSError, TimeoutError, subprocess.TimeoutExpired):
        return False


def exercise(case: str) -> dict:
    """Run fixed local child with no native dispatch or retained output."""
    if type(case) is not str or case not in FIXTURES:
        raise ValueError('unknown watchdog fixture')
    deadline = time.monotonic() + LOCAL_SECONDS
    proc = None
    state, code, reaped = 'unavailable', None, False
    try:
        proc = subprocess.Popen([sys.executable, '-I', '-S', '-c', FIXTURES[case]],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, close_fds=True,
                                env={'LC_ALL': 'C'})
        code = _wait(proc, deadline)
        state, reaped = ('complete' if code == 0 else 'nonzero'), True
    except (TimeoutError, subprocess.TimeoutExpired):
        state = 'deadline'
    except OSError:
        pass
    finally:
        if proc is not None and not reaped:
            reaped = _stop(proc, deadline + LOCAL_CLEANUP_SECONDS)
    expected = {'complete': ('complete', 0), 'nonzero': ('nonzero', 7),
                'stall': ('deadline', None)}
    return {'case': case, 'state': state, 'exit_code': code,
            'direct_child_reaped': reaped,
            'fixture_pass': reaped and (state, code) == expected[case],
            'hard_deadline_verified': False, 'containment_verified': False,
            'execution_allowed': False, 'release_allowed': False}
