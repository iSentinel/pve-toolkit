#!/usr/bin/python3
"""Prepare and inspect all PVE8/PVE9 lifecycle qualification sessions."""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
from typing import Any

PLATFORMS = {"pve8": 8, "pve9": 9}
NODES = (2, 3)
PROFILES = ("install-remove", "upgrade")


def load_sibling(filename: str, name: str):
    """Import one sibling helper without relying on process sys.path."""
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LIFECYCLE = load_sibling("live_rc_lifecycle.py", "pve_toolkit_live_rc_lifecycle_batch")


def session_dir(root: Path, platform: str, nodes: int, profile: str) -> Path:
    """Return the canonical directory for one lifecycle session."""
    return root / platform / "lifecycle" / f"n{nodes}" / profile


def start_args(directory: Path, platform: str, nodes: int, profile: str) -> argparse.Namespace:
    """Build one immutable lifecycle start namespace."""
    return argparse.Namespace(
        directory=directory,
        profile=profile,
        expected_pve_major=PLATFORMS[platform],
        expected_nodes=nodes,
        force=False,
    )


def platform_names(platforms: tuple[str, ...] | None = None) -> tuple[str, ...]:
    """Return the requested platform set or both supported PVE majors."""
    return platforms or tuple(PLATFORMS)


def prepare(root: Path, platforms: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Reject retired qualification contracts before accessing host or evidence."""
    raise ValueError("Native SAN qualification is pending")




def repair(root: Path, platforms: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Reject retired qualification contracts before accessing host or evidence."""
    raise ValueError("Native SAN qualification is pending")


def session_status(root: Path, platform: str, nodes: int, profile: str) -> dict[str, Any]:
    """Return the status and next capture action for one lifecycle session."""
    directory = session_dir(root, platform, nodes, profile)
    state_path = directory / LIFECYCLE.STATE
    if not state_path.is_file():
        return {"state": "missing", "directory": str(directory), "next": "prepare"}
    state = LIFECYCLE.load_state(directory)
    summary = LIFECYCLE.summary(directory, state)
    if summary["complete"]:
        verified = LIFECYCLE.verify(directory)
        return {"state": verified["verdict"], "directory": str(directory), "verify": verified}
    command = f"python3 tools/live_rc_lifecycle.py capture --directory {directory}"
    phase = summary["next_phase"]
    return {
        "state": "incomplete",
        "directory": str(directory),
        "next_phase": phase,
        "capture_command": command,
        "operator_action": operator_action(profile, phase),
        "operator_command": operator_command(profile, phase),
    }


def operator_action(profile: str, phase: str | None) -> str:
    """Return the external state the operator must establish before capture."""
    actions = {
        ("install-remove", "preinstall"): "ensure Suite is absent on the target cluster",
        ("install-remove", "installed"): "install the current Suite on the target cluster",
        ("install-remove", "rebooted"): "reboot the qualified nodes and wait for cluster health",
        ("install-remove", "removed"): "remove the Suite from the target cluster",
        ("install-remove", "reinstalled"): "reinstall the current Suite on the target cluster",
        ("upgrade", "before-upgrade"): "install the approved previous Suite baseline",
        ("upgrade", "upgraded"): "upgrade to the current Suite candidate",
        ("upgrade", "rebooted"): "reboot the qualified nodes and wait for cluster health",
    }
    return actions.get((profile, phase), "establish the requested lifecycle phase")




def operator_command(profile: str, phase: str | None) -> str:
    """Do not emit unqualified package removal instructions."""
    return ""


def status(root: Path, platforms: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Reject retired qualification contracts before accessing host or evidence."""
    raise ValueError("Native SAN qualification is pending")


def verify(root: Path, platforms: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Reject retired qualification contracts before accessing host or evidence."""
    raise ValueError("Native SAN qualification is pending")


def parser() -> argparse.ArgumentParser:
    """Build the batch lifecycle CLI."""
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    for name in ("prepare", "status", "verify"):
        item = commands.add_parser(name)
        item.add_argument("--root", type=Path, required=True)
    return root


def main() -> int:
    """Disable the legacy lifecycle CLI before workspace changes."""
    parser().parse_args()
    print(json.dumps({"ok": False, "code": "QA_MIGRATION_PENDING"}))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
