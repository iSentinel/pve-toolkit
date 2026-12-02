#!/usr/bin/python3
"""Create a deterministic release-signoff record from a passing live RC campaign."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import tarfile
from typing import Any


def load_sibling(filename: str, name: str):
    """Import one sibling verifier without relying on process sys.path."""
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ACCEPTANCE = load_sibling("live_rc_acceptance.py", "pve_toolkit_live_rc_promotion_acceptance")
PREFLIGHT = load_sibling("live_rc_preflight.py", "pve_toolkit_live_rc_promotion_write")


def canonical(data: Any) -> bytes:
    """Return stable JSON bytes used by promotion digests."""
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def sha256_file(path: Path) -> str:
    """Return SHA-256 for one file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def bundle_records(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Refuse unqualified historical evidence acquisition or mutation."""
    raise PermissionError("Historical evidence workspace held")


def package_versions(root: Path) -> dict[str, dict[str, str]]:
    """Refuse unqualified historical evidence acquisition or mutation."""
    raise PermissionError("Historical evidence workspace held")


def promotion(root: Path, evidence: Path) -> dict[str, Any]:
    """Refuse unqualified historical evidence acquisition or mutation."""
    raise PermissionError("Historical evidence workspace held")


def markdown(record: dict[str, Any]) -> str:
    """Render a compact release-signoff handoff summary."""
    lines = [
        "# PVE Toolkit live RC promotion",
        "",
        f"Status: **{record['status']}**",
        f"Suite: `{record['suite_version']}`",
        f"Evidence SHA-256: `{record['evidence_bundle']['sha256']}`",
        "",
        "External steps still required:",
    ]
    lines.extend(f"- {item}" for item in record["external_steps"])
    return "\n".join(lines) + "\n"


def parser() -> argparse.ArgumentParser:
    """Build the promotion CLI."""
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--root", type=Path, required=True)
    root.add_argument("--evidence-bundle", type=Path, required=True)
    root.add_argument("--output", type=Path, required=True)
    root.add_argument("--markdown", type=Path)
    return root


def main() -> int:
    """Write a signoff-ready promotion record only after verified live PASS."""
    parser().parse_args()
    print(json.dumps({"ok": False, "error": "Historical evidence workspace held"}))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
