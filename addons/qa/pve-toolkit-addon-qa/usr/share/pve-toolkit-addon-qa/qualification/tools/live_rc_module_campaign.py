#!/usr/bin/python3
"""Plan and verify SR-IOV, Time Sync, and Virtual NVMe live qualification."""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
from typing import Any

PLATFORMS = ("pve8", "pve9")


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
    """Load one configured live RC workspace."""
    data = json.loads((root / "workspace.json").read_text())
    if not isinstance(data, dict) or data.get("schema") not in (1, 2):
        raise ValueError("invalid live RC workspace metadata")
    return data


def actions_for(root: Path, platform: str, config: dict[str, Any]) -> list[dict[str, str]]:
    """Return only module-related next actions for one platform."""
    actions: list[dict[str, str]] = []
    WORKSPACE.append_module_actions(actions, root, platform, config)
    return [row for row in actions if row.get("section", "").startswith("modules/")]


def operator_instruction(action: dict[str, str]) -> str:
    """Return the explicit external action required before selected evidence phases."""
    if action.get("operator_instruction"):
        return action["operator_instruction"]
    command = action.get("command", "")
    section = action.get("section", "")
    if section == "modules/sriov" and "--phase baseline" in command:
        return "verify SR-IOV preflight (boot parameters, IOMMU and configured VFs); capture a healthy baseline before reboot testing"
    if section == "modules/sriov" and "after-reboot" in command:
        return "reboot the qualified host and wait for SR-IOV services and VFs to recover"
    if section == "modules/timesync" and "after-reboot" in command:
        return "reboot the qualified host/guest set and wait for time synchronization to recover"
    phase_actions = {
        "after-storage-move": "move the Virtual NVMe backing storage using the supported offline workflow",
        "after-offline-migration": "perform the supported offline VM migration",
        "after-restore": "restore the VM/backing state required by the qualification scenario",
        "after-interrupted-operation": "perform and recover the documented interrupted-operation scenario",
    }
    for phase, text in phase_actions.items():
        if f"--phase {phase}" in command:
            return text
    return "run the read-only evidence command when the requested lab state is ready"


def verify_platform(root: Path, platform: str) -> dict[str, Any]:
    """Verify all mandatory module evidence for one PVE platform."""
    return ACCEPTANCE.module_results(root / platform)


def status(root: Path, selected: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Return module verification and next action for requested PVE majors."""
    config = load_workspace(root)
    platforms = {}
    pending = []
    for platform in selected or PLATFORMS:
        actions = actions_for(root, platform, config)
        verified = verify_platform(root, platform)
        row = {"ok": verified.get("sriov", {}).get("ok", False)
               and verified.get("timesync", {}).get("ok", False)
               and verified.get("virtual_nvme", {}).get("ok", False),
               "verify": verified, "actions": actions}
        platforms[platform] = row
        if actions:
            next_row = dict(actions[0])
            next_row["operator_instruction"] = operator_instruction(next_row)
            pending.append({"platform": platform, **next_row})
    return {"ok": all(row["ok"] for row in platforms.values()),
            "platforms": platforms, "next": pending[0] if pending else None}


def parser() -> argparse.ArgumentParser:
    """Build the module campaign CLI."""
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    for name in ("status", "verify"):
        item = commands.add_parser(name)
        item.add_argument("--root", type=Path, required=True)
    return root


def main() -> int:
    """Inspect or verify the module qualification campaign."""
    args = parser().parse_args()
    try:
        report = status(args.root.resolve())
        if args.command == "verify":
            report = {"ok": report["ok"], "platforms": report["platforms"]}
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        report = {"ok": False, "error": str(exc)}
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report.get("ok") or args.command == "status" else 1


if __name__ == "__main__":
    raise SystemExit(main())
