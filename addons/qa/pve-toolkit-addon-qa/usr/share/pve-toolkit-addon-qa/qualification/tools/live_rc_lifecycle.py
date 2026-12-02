#!/usr/bin/python3
"""Review supplied lifecycle phase claims; legacy sessions are held."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
from pathlib import Path
from typing import Any


def load_preflight():
    """Import the sibling RC preflight tool without relying on sys.path."""
    path = Path(__file__).with_name("live_rc_preflight.py")
    spec = importlib.util.spec_from_file_location("pve_toolkit_live_rc_preflight", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load preflight helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PREFLIGHT = load_preflight()

STATE = "session.json"
STATE_DIGEST = "state_sha256"
PROFILES = {
    "install-remove": (
        ("preinstall", "absent"),
        ("installed", "present"),
        ("rebooted", "present"),
        ("removed", "absent"),
        ("reinstalled", "present"),
    ),
    "upgrade": (
        ("before-upgrade", "present"),
        ("upgraded", "present"),
        ("rebooted", "present"),
    ),
}


def canonical(data: Any) -> bytes:
    """Return stable UTF-8 JSON bytes used by integrity digests."""
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def digest(data: Any) -> str:
    """Return a SHA-256 digest of stable JSON data."""
    return hashlib.sha256(canonical(data)).hexdigest()


def state_digest(state: dict[str, Any]) -> str:
    """Return the session digest without its self-digest field."""
    clean = dict(state)
    clean.pop(STATE_DIGEST, None)
    return digest(clean)


def save_state(directory: Path, state: dict[str, Any]) -> None:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Legacy lifecycle evidence acquisition and publication held')


def load_state(directory: Path) -> dict[str, Any]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Legacy lifecycle evidence acquisition and publication held')


def plan(profile: str) -> list[dict[str, str]]:
    """Return the immutable lifecycle plan for one named profile."""
    return [{"phase": phase, "expect_suite": expect} for phase, expect in PROFILES[profile]]


def start(args: argparse.Namespace) -> dict[str, Any]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Legacy lifecycle evidence acquisition and publication held')


def preflight_args(state: dict[str, Any], step: dict[str, str]) -> argparse.Namespace:
    """Build one stored preflight expectation namespace."""
    return argparse.Namespace(
        expected_pve_major=int(state["expected_pve_major"]),
        expected_nodes=int(state["expected_nodes"]),
        expect_suite=step["expect_suite"],
        output=None,
    )


def attempts(state: dict[str, Any], step_index: int) -> int:
    """Return the next attempt number for one lifecycle plan step."""
    return 1 + sum(1 for row in state.get("evidence", []) if row["step_index"] == step_index)


def capture_step(directory: Path, state: dict[str, Any], step_index: int, advance: bool) -> tuple[dict[str, Any], bool]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Legacy lifecycle evidence acquisition and publication held')


def latest_attempts(state: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """Return the newest evidence entry for every lifecycle step."""
    latest: dict[int, dict[str, Any]] = {}
    for row in state.get("evidence", []):
        latest[int(row["step_index"])] = row
    return latest


def capture(directory: Path) -> tuple[dict[str, Any], bool]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Legacy lifecycle evidence acquisition and publication held')


def retry_index(state: dict[str, Any]) -> int:
    """Return the failed lifecycle step that is safe to retry."""
    index = int(state["next_index"])
    latest = latest_attempts(state)
    current = latest.get(index)
    if current and not current.get("ok"):
        return index
    previous = index - 1
    row = latest.get(previous)
    if previous >= 0 and row and not row.get("ok"):
        return previous
    raise ValueError("no captured lifecycle phase is available to retry")


def retry(directory: Path) -> tuple[dict[str, Any], bool]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Legacy lifecycle evidence acquisition and publication held')


def repair_failed_advance(directory: Path) -> dict[str, Any]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Legacy lifecycle evidence acquisition and publication held')


def summary(directory: Path, state: dict[str, Any]) -> dict[str, Any]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Legacy lifecycle evidence acquisition and publication held')


def evidence_issues(directory: Path, state: dict[str, Any]) -> list[str]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Legacy lifecycle evidence acquisition and publication held')


def verify(directory: Path) -> dict[str, Any]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Legacy lifecycle evidence acquisition and publication held')



MAX_PHASE_RECORD = 4096


def _hex(value: Any, length: int) -> bool:
    """Validate a pinned lowercase hexadecimal identifier."""
    return (type(value) is str and len(value) == length and
            re.fullmatch(r"[0-9a-f]+", value) is not None)


def _phase_claim(raw: bytes, expected: str, pins: dict,
                 index: int, step: dict) -> bool:
    """Check exact canonical bytes and phase identity; return claimed outcome."""
    if (type(raw) is not bytes or not 0 < len(raw) <= MAX_PHASE_RECORD or
            not _hex(expected, 64) or hashlib.sha256(raw).hexdigest() != expected):
        raise ValueError("Phase digest or size mismatch")
    value = json.loads(raw.decode("ascii"))
    if type(value) is not dict or json.dumps(
            value, sort_keys=True, separators=(",", ":"),
            allow_nan=False).encode("ascii") != raw:
        raise ValueError("Noncanonical phase record")
    required = {**pins, "schema": "pve-toolkit/lifecycle-claim/1",
                "platform": "pve9", "index": index, **step}
    if (set(value) != set(required) | {"outcome", "observation_sha256"} or
            type(value.get("index")) is not int or
            any(value.get(k) != v for k, v in required.items()) or
            not _hex(value.get("observation_sha256"), 64) or
            value.get("outcome") not in ("match", "adverse", "unknown")):
        raise ValueError("Invalid phase claim")
    return value["outcome"] == "match"


def review_sequence(profile: str, session: str, candidate: str,
                    phase_digests: tuple[str, ...],
                    records: tuple[bytes, ...]) -> dict:
    """Reconcile complete ordered supplied claims against independent pins.

    The observation digests are claims, not verified observation contents.
    No result authorizes installation, upgrade, reboot, removal or promotion.
    """
    report = {"state": "invalid-held", "ok": False,
              "phase_claims_match": False, "native_verified": False,
              "lifecycle_verified": False, "publication_allowed": False}
    if (type(profile) is not str or profile not in PROFILES or
            not _hex(session, 32) or not _hex(candidate, 64) or
            type(phase_digests) is not tuple or type(records) is not tuple):
        return report
    steps = plan(profile)
    if len(records) != len(steps) or len(phase_digests) != len(steps):
        return report
    pins = {"profile": profile, "session": session,
            "candidate_sha256": candidate}
    try:
        results = [_phase_claim(raw, expected, pins, i, step)
                   for i, (raw, expected, step) in
                   enumerate(zip(records, phase_digests, steps))]
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        return report
    report["phase_claims_match"] = all(results)
    report["state"] = ("phase-claims-match-held" if all(results)
                       else "phase-adverse-or-unknown-held")
    return report


def build_parser() -> argparse.ArgumentParser:
    """Create the lifecycle-session command-line parser."""
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    item = commands.add_parser("start", help="legacy session creation (held)")
    item.add_argument("--directory", type=Path, required=True)
    item.add_argument("--profile", choices=tuple(PROFILES), required=True)
    item.add_argument("--expected-pve-major", type=int, choices=(9,), required=True)
    item.add_argument("--expected-nodes", type=int, choices=(1, 2, 3), required=True)
    item.add_argument("--force", action="store_true")
    for name in ("capture", "retry", "repair", "status", "verify"):
        command = commands.add_parser(name)
        command.add_argument("--directory", type=Path, required=True)
    return root


def dispatch(args: argparse.Namespace) -> tuple[dict[str, Any], bool]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Legacy lifecycle evidence acquisition and publication held')


def main() -> int:
    """Create, capture, retry, inspect, or verify a lifecycle session."""
    args = build_parser().parse_args()
    try:
        report, ok = dispatch(args)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        report, ok = {"ok": False, "error": str(exc)}, False
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
