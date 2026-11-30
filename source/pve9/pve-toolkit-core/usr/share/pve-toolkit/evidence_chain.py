#!/usr/bin/python3
"""Shared tamper-evident evidence helpers for PVE Toolkit live qualification."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Any
import uuid


DIGEST_FIELD = "evidence_sha256"


def digest_record(record: dict[str, Any]) -> str:
    """Return a stable SHA-256 for a JSON evidence object."""
    clean = dict(record)
    clean.pop(DIGEST_FIELD, None)
    payload = json.dumps(clean, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def seal(record: dict[str, Any]) -> dict[str, Any]:
    """Set the canonical self-digest and return the same evidence object."""
    record[DIGEST_FIELD] = digest_record(record)
    return record


def verify_record(record: dict[str, Any], label: str = "evidence") -> list[str]:
    """Return integrity errors for one evidence object."""
    claimed = str(record.get(DIGEST_FIELD) or "")
    if not claimed:
        return [f"{label}: missing {DIGEST_FIELD}"]
    actual = digest_record(record)
    return [] if claimed == actual else [f"{label}: evidence digest does not match its content"]


def load_verified(path: Path) -> tuple[dict[str, Any] | None, list[str]]:
    """Load one JSON evidence file and require a valid self-digest."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, [f"{path}: cannot read evidence: {exc}"]
    if not isinstance(record, dict):
        return None, [f"{path}: evidence is not a JSON object"]
    return record, verify_record(record, str(path))


def chain_link(previous: dict[str, Any] | None, kind: str) -> dict[str, Any]:
    """Return chain metadata for the next immutable qualification record."""
    old_chain = (previous or {}).get("chain") or {}
    chain_id = str(old_chain.get("id") or uuid.uuid4())
    return {
        "id": chain_id,
        "kind": kind,
        "index": int(old_chain.get("index", -1)) + 1,
        "previous_sha256": str((previous or {}).get(DIGEST_FIELD) or ""),
    }


def _fsync_directory(path: Path) -> None:
    """Persist a completed atomic rename when the filesystem supports fsync."""
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_json_atomic(path: Path, record: dict[str, Any]) -> None:
    """Write JSON through fsync + atomic replace to avoid partial evidence files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False,
    ) as handle:
        temporary = Path(handle.name)
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def verify_chain(records: list[tuple[Path, dict[str, Any]]]) -> list[str]:
    """Verify digest, index, chain-id, and previous-hash continuity."""
    errors: list[str] = []
    ordered = sorted(records, key=lambda item: int((item[1].get("chain") or {}).get("index", -1)))
    previous: dict[str, Any] | None = None
    for expected_index, (path, record) in enumerate(ordered):
        errors.extend(_link_errors(path, record, previous, expected_index))
        previous = record
    return errors



def _requires_named_chain(record: dict[str, Any]) -> bool:
    """Return True for schemas that require the named-chain contract."""
    try:
        schema = int(record.get("schema", 0))
    except (TypeError, ValueError):
        return False
    if "scenario" in record:
        return schema >= 3
    if "phase" in record and "vmid" not in record:
        return schema >= 2
    return False

def _link_errors(path: Path, record: dict[str, Any], previous: dict[str, Any] | None,
                 expected_index: int) -> list[str]:
    """Return continuity errors for one position in a hash-linked evidence chain."""
    chain = record.get("chain") or {}
    errors = []
    if int(chain.get("index", -1)) != expected_index:
        errors.append(f"{path}: chain index is not contiguous")
    if _requires_named_chain(record) and not str(chain.get("id") or ""):
        errors.append(f"{path}: chain id is missing")
    if _requires_named_chain(record) and not str(chain.get("kind") or ""):
        errors.append(f"{path}: chain kind is missing")
    expected_previous = str((previous or {}).get(DIGEST_FIELD) or "")
    if str(chain.get("previous_sha256") or "") != expected_previous:
        errors.append(f"{path}: previous_sha256 does not match prior evidence")
    if previous and chain.get("id") != (previous.get("chain") or {}).get("id"):
        errors.append(f"{path}: chain id changed")
    if previous and chain.get("kind") != (previous.get("chain") or {}).get("kind"):
        errors.append(f"{path}: chain kind changed")
    return errors
