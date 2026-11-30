#!/usr/bin/python3
"""Report final external release blockers after live RC promotion."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

PACKAGE_NAMES = (
    "pve-toolkit-core",
    "pve-toolkit-storage",
    "pve-toolkit-sriov",
    "pve-toolkit-timesync",
    "pve-toolkit-vnvme",
)


def load_json(path: Path | None, label: str) -> tuple[dict[str, Any] | None, str | None]:
    """Load one optional external release record."""
    if path is None:
        return None, f"{label} record is missing"
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"{label} record is invalid: {exc}"
    return data, None


def package_copyrights(root: Path) -> tuple[bool, list[str]]:
    """Check package-owned Debian copyright files for all five components."""
    missing = []
    package_roots = list((root / "source" / "packages").glob("*_all"))
    for package in PACKAGE_NAMES:
        matches = [base for base in package_roots if base.name.startswith(f"{package}_")]
        if not matches:
            missing.append(f"{package}: package tree missing")
            continue
        path = matches[0] / "usr" / "share" / "doc" / package / "copyright"
        if not path.is_file() or not path.read_text(errors="ignore").strip():
            missing.append(f"{package}: Debian copyright metadata missing")
    return not missing, missing


def promotion_check(path: Path | None) -> tuple[str, list[str]]:
    """Validate the final live-RC promotion record when supplied."""
    data, error = load_json(path, "promotion")
    if error:
        return "", [error]
    errors = []
    if data.get("kind") != "pve-toolkit-live-rc-promotion":
        errors.append("promotion record kind is invalid")
    if data.get("status") != "ready-for-release-signoff":
        errors.append("promotion status is not ready-for-release-signoff")
    return str(data.get("suite_version") or ""), errors


def external_record(path: Path | None, label: str, key: str, expected: Any,
                    suite_version: str) -> list[str]:
    """Validate one optional signing/publication authorization record."""
    data, error = load_json(path, label)
    if error:
        return [error]
    errors = []
    if data.get(key) != expected:
        errors.append(f"{label} record does not set {key}={expected!r}")
    if suite_version and str(data.get("suite_version") or "") != suite_version:
        errors.append(f"{label} Suite version differs from promotion")
    return errors




def qualification_suite_version(root: Path) -> str:
    """Read only the retained platform manifest."""
    try:
        data = json.loads((root / "manifests/pve9.json").read_text())
        return str(data.get("suite_version") or "")
    except (OSError, ValueError):
        return ""


def source_tree(root: Path) -> bool:
    """Return whether one root contains the package source tree used by readiness checks."""
    return (root / "source" / "packages").is_dir()

def readiness(args: argparse.Namespace) -> dict[str, Any]:
    """Reject release promotion until the new contract is qualified."""
    return {"schema": 3, "kind": "pve-toolkit-release-readiness",
            "ready": False, "blockers": ["QA migration pending",
            "Publication hold", "License and provenance verification pending"]}


def parser() -> argparse.ArgumentParser:
    """Build the final release-readiness CLI."""
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--root", type=Path, required=True)
    root.add_argument("--source-root", type=Path)
    root.add_argument("--promotion", type=Path)
    root.add_argument("--signatures", type=Path)
    root.add_argument("--publication-auth", type=Path)
    root.add_argument("--output", type=Path)
    return root


def main() -> int:
    """Report pending without persisting old release evidence."""
    args = parser().parse_args()
    print(json.dumps(readiness(args), indent=2))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
