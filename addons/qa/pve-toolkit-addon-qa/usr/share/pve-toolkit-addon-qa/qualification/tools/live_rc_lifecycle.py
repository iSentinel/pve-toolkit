#!/usr/bin/python3
"""Run resumable read-only release-candidate lifecycle evidence sessions."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import time
from typing import Any
import uuid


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
    """Atomically persist one sealed lifecycle session state."""
    state[STATE_DIGEST] = state_digest(state)
    PREFLIGHT.atomic_write(directory / STATE, json.dumps(state, indent=2, sort_keys=True) + "\n")


def load_state(directory: Path) -> dict[str, Any]:
    """Load and integrity-check one lifecycle session state file."""
    data = json.loads((directory / STATE).read_text())
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise ValueError("invalid lifecycle session state")
    if data.get(STATE_DIGEST) != state_digest(data):
        raise ValueError("lifecycle session state digest does not match its content")
    return data


def plan(profile: str) -> list[dict[str, str]]:
    """Return the immutable lifecycle plan for one named profile."""
    return [{"phase": phase, "expect_suite": expect} for phase, expect in PROFILES[profile]]


def start(args: argparse.Namespace) -> dict[str, Any]:
    """Create a new lifecycle session without changing host state."""
    directory = args.directory.resolve()
    if (directory / STATE).exists() and not args.force:
        raise ValueError(f"session already exists: {directory / STATE}")
    directory.mkdir(parents=True, exist_ok=True)
    state = {
        "schema": 1,
        "session_id": str(uuid.uuid4()),
        "created_at": time.time(),
        "profile": args.profile,
        "expected_pve_major": args.expected_pve_major,
        "expected_nodes": args.expected_nodes,
        "next_index": 0,
        "plan": plan(args.profile),
        "evidence": [],
    }
    save_state(directory, state)
    return summary(directory, state)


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
    """Capture one read-only lifecycle observation and persist its integrity hash."""
    step = state["plan"][step_index]
    report = PREFLIGHT.evaluate(preflight_args(state, step))
    attempt = attempts(state, step_index)
    record = {
        "schema": 1, "phase": step["phase"], "expected_suite": step["expect_suite"],
        "captured_at": time.time(), "preflight": report,
    }
    filename = f"{step_index:02d}-{step['phase']}-a{attempt:02d}.json"
    PREFLIGHT.atomic_write(directory / filename, json.dumps(record, indent=2, sort_keys=True) + "\n")
    state.setdefault("evidence", []).append({
        "file": filename, "sha256": digest(record), "ok": bool(report.get("ok")),
        "step_index": step_index, "attempt": attempt, "phase": step["phase"],
    })
    ok = bool(report.get("ok"))
    if advance and ok:
        state["next_index"] = step_index + 1
    state["updated_at"] = time.time()
    save_state(directory, state)
    result = summary(directory, state)
    if not ok:
        result["waiting_for_operator"] = True
        result["operator_errors"] = list(report.get("errors") or [])
        result["expected_suite"] = step["expect_suite"]
    return result, ok


def latest_attempts(state: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """Return the newest evidence entry for every lifecycle step."""
    latest: dict[int, dict[str, Any]] = {}
    for row in state.get("evidence", []):
        latest[int(row["step_index"])] = row
    return latest


def capture(directory: Path) -> tuple[dict[str, Any], bool]:
    """Capture the next planned lifecycle phase and advance session state."""
    directory = directory.resolve()
    state = load_state(directory)
    index = int(state["next_index"])
    if index >= len(state["plan"]):
        raise ValueError("lifecycle session is already complete")
    return capture_step(directory, state, index, True)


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
    """Retry the current failed lifecycle phase without skipping it."""
    directory = directory.resolve()
    state = load_state(directory)
    return capture_step(directory, state, retry_index(state), True)


def repair_failed_advance(directory: Path) -> dict[str, Any]:
    """Rewind legacy state that advanced past a failed lifecycle capture."""
    directory = directory.resolve()
    state = load_state(directory)
    current = int(state["next_index"])
    failed = [index for index, row in latest_attempts(state).items()
              if not row.get("ok") and index < current]
    if not failed:
        return {"ok": True, "repaired": False, "next_index": current}
    state["next_index"] = min(failed)
    state["updated_at"] = time.time()
    save_state(directory, state)
    return {"ok": True, "repaired": True, "from_index": current,
            "next_index": int(state["next_index"])}


def summary(directory: Path, state: dict[str, Any]) -> dict[str, Any]:
    """Return compact resumable lifecycle session status."""
    index = int(state["next_index"])
    steps = state["plan"]
    latest = latest_attempts(state)
    failed = [row["file"] for row in latest.values() if not row.get("ok")]
    next_phase = steps[index]["phase"] if index < len(steps) else None
    return {
        "ok": not failed, "directory": str(directory), "profile": state["profile"],
        "complete": index >= len(steps), "next_index": index, "next_phase": next_phase,
        "failed_steps": failed, "attempts": len(state.get("evidence", [])),
    }


def evidence_issues(directory: Path, state: dict[str, Any]) -> list[str]:
    """Return missing, malformed, or hash-mismatched evidence issues."""
    issues = []
    for row in state.get("evidence", []):
        path = directory / row["file"]
        try:
            record = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            issues.append(f"{row['file']}: {exc}")
            continue
        if digest(record) != row.get("sha256"):
            issues.append(f"{row['file']}: sha256 mismatch")
    return issues


def verify(directory: Path) -> dict[str, Any]:
    """Verify lifecycle evidence integrity, completeness, and latest verdicts."""
    directory = directory.resolve()
    state = load_state(directory)
    issues = evidence_issues(directory, state)
    latest = latest_attempts(state)
    complete = int(state["next_index"]) >= len(state["plan"])
    failed = [row["file"] for row in latest.values() if not row.get("ok")]
    verdict = "pass" if complete and not issues and not failed else ("fail" if complete else "incomplete")
    return {
        "ok": verdict == "pass", "verdict": verdict, "profile": state["profile"],
        "complete": complete, "failed_steps": failed, "integrity_errors": issues,
        "attempts": len(state.get("evidence", [])),
    }


def build_parser() -> argparse.ArgumentParser:
    """Create the lifecycle-session command-line parser."""
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    item = commands.add_parser("start", help="create an immutable lifecycle plan")
    item.add_argument("--directory", type=Path, required=True)
    item.add_argument("--profile", choices=tuple(PROFILES), required=True)
    item.add_argument("--expected-pve-major", type=int, choices=(8, 9), required=True)
    item.add_argument("--expected-nodes", type=int, choices=(1, 2, 3), required=True)
    item.add_argument("--force", action="store_true")
    for name in ("capture", "retry", "repair", "status", "verify"):
        command = commands.add_parser(name)
        command.add_argument("--directory", type=Path, required=True)
    return root


def dispatch(args: argparse.Namespace) -> tuple[dict[str, Any], bool]:
    """Execute one lifecycle command and return its report and exit verdict."""
    if args.command == "start":
        return start(args), True
    if args.command == "capture":
        return capture(args.directory)
    if args.command == "retry":
        return retry(args.directory)
    if args.command == "verify":
        report = verify(args.directory)
        return report, bool(report["ok"])
    if args.command == "repair":
        return repair_failed_advance(args.directory), True
    directory = args.directory.resolve()
    return summary(directory, load_state(directory)), True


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
