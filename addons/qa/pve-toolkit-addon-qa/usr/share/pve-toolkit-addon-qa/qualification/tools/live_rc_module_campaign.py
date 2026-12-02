#!/usr/bin/python3
"""Plan and verify SR-IOV, Time Sync, and Virtual NVMe live qualification."""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
from typing import Any

PLATFORMS = ("pve9",)


def load_sibling(filename: str, name: str):
    """Import one sibling helper without relying on process sys.path."""
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


WORKSPACE = load_sibling("live_rc_workspace.py", "pve_toolkit_live_rc_workspace_modules")
ACCEPTANCE = load_sibling("live_rc_acceptance.py", "pve_toolkit_live_rc_acceptance_modules")


def load_workspace(root: Path) -> dict[str, Any]:
    """Refuse unqualified module campaign access before I/O."""
    raise ValueError("QA module campaign qualification is pending")


def actions_for(root: Path, platform: str, config: dict[str, Any]) -> list[dict[str, str]]:
    """Refuse unqualified module campaign access before I/O."""
    raise ValueError("QA module campaign qualification is pending")


def operator_instruction(action: dict[str, str]) -> str:
    """Refuse unqualified module campaign access before I/O."""
    raise ValueError("QA module campaign qualification is pending")


def verify_platform(root: Path, platform: str) -> dict[str, Any]:
    """Refuse unqualified module campaign access before I/O."""
    raise ValueError("QA module campaign qualification is pending")


def status(root: Path, selected: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Return held status without acquiring legacy module evidence."""
    return {"ok": False, "platforms": {}, "next": None,
            "code": "QA_MIGRATION_PENDING"}


def parser() -> argparse.ArgumentParser:
    """Build the module campaign CLI."""
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    for name in ("status", "verify"):
        item = commands.add_parser(name)
        item.add_argument("--root", type=Path, required=True)
    return root


def main() -> int:
    """Refuse legacy module campaign CLI operations before I/O."""
    args = parser().parse_args()
    print(json.dumps(status(args.root), sort_keys=True))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
