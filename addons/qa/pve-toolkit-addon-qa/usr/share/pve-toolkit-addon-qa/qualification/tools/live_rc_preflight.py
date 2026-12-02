#!/usr/bin/python3
"""Held legacy release-candidate preflight interface."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
from typing import Any

SUITE_PACKAGES = (
    "pve-toolkit-core",
    "pve-toolkit-storage",
    "pve-toolkit-sriov",
    "pve-toolkit-timesync",
    "pve-toolkit-vnvme",
)
SUITE_SERVICES = (
    "pve-toolkit-sriovd.service",
    "pve-toolkit-sriov-restore.service",
    "pve-toolkit-timesyncd.service",
    "pve-toolkit-vnvme-activate.service",
)


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Native preflight acquisition and publication held')


def command_text(command: list[str]) -> str:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Native preflight acquisition and publication held')


def pve_major() -> int:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Native preflight acquisition and publication held')


def cluster_nodes() -> list[dict[str, Any]]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Native preflight acquisition and publication held')


def package_states() -> dict[str, dict[str, str]]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Native preflight acquisition and publication held')


def service_states() -> dict[str, dict[str, str]]:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Native preflight acquisition and publication held')


def doctor_result() -> dict[str, Any] | None:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Native preflight acquisition and publication held')


def package_expectation(states: dict[str, dict[str, str]], expectation: str) -> list[str]:
    """Return package-state expectation failures."""
    installed = [name for name, row in states.items() if row["status"].startswith("ii")]
    if expectation == "present" and len(installed) != len(SUITE_PACKAGES):
        return [f"expected all Suite packages installed, observed {len(installed)}/{len(SUITE_PACKAGES)}"]
    if expectation == "absent" and installed:
        return ["expected Suite packages absent: " + ", ".join(sorted(installed))]
    return []


def revision_expectation(states: dict[str, dict[str, str]], major: int) -> list[str]:
    """Return package revision/flavor mismatches for the detected PVE major."""
    if major != 9:
        return ["Unsupported Proxmox VE major"]
    suffix = "+pve9"
    failures = []
    for package, row in states.items():
        if not row["status"].startswith("ii"):
            continue
        if suffix not in row["version"]:
            failures.append(f"{package} version {row['version']} does not contain {suffix}")
    return failures


def evaluate(args: argparse.Namespace) -> dict[str, Any]:
    """Return held preflight without native acquisition."""
    return {"ok": False, "code": "QA_PREFLIGHT_HELD",
            "native_verified": False, "publication_allowed": False}


def atomic_write(path: Path, payload: str) -> None:
    """Refuse unqualified legacy operation before host or workspace I/O."""
    raise ValueError('Native preflight acquisition and publication held')


def build_parser() -> argparse.ArgumentParser:
    """Create the command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-pve-major", type=int, choices=(9,), required=True)
    parser.add_argument("--expected-nodes", type=int, choices=(1, 2, 3), required=True)
    parser.add_argument("--expect-suite", choices=("present", "absent", "any"), default="present")
    parser.add_argument("--output", type=Path, help="Legacy output path (held; never written)")
    return parser


def main() -> int:
    """Refuse legacy preflight, including caller-selected output."""
    args = build_parser().parse_args()
    print(json.dumps(evaluate(args), sort_keys=True))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
