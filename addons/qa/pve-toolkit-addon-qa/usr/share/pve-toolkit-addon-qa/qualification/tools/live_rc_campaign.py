#!/usr/bin/python3
"""Coordinate the complete resumable PVE Toolkit live RC campaign."""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
from typing import Any

PLATFORMS = ("pve9",)


def load_sibling(filename: str, name: str):
    """Import one sibling campaign helper without relying on sys.path."""
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


WORKSPACE = load_sibling("live_rc_workspace.py", "pve_toolkit_campaign_workspace")
LIFECYCLE = load_sibling("live_rc_lifecycle_batch.py", "pve_toolkit_campaign_lifecycle")
FAULT = load_sibling("live_rc_fault_campaign.py", "pve_toolkit_campaign_fault")
MODULES = load_sibling("live_rc_module_campaign.py", "pve_toolkit_campaign_modules")
ACCEPTANCE = load_sibling("live_rc_acceptance.py", "pve_toolkit_campaign_acceptance")
BUNDLE = load_sibling("build_live_rc_evidence_bundle.py", "pve_toolkit_campaign_bundle")


def prepare(root: Path, platforms: tuple[str, ...]) -> dict[str, Any]:
    """Refuse unqualified historical evidence acquisition or mutation."""
    raise PermissionError("Historical evidence workspace held")


def fault_status(root: Path, platforms: tuple[str, ...]) -> dict[str, Any]:
    """Return compact fault-campaign state for selected platforms."""
    rows = {}
    for platform in platforms:
        directory = root / platform / "fault-matrix"
        try:
            rows[platform] = FAULT.next_action(directory)
        except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
            rows[platform] = {"ok": False, "error": str(exc), "complete": False}
    return rows


def workspace_next(root: Path, platforms: tuple[str, ...]) -> dict[str, Any] | None:
    """Return first selected-platform configuration/native-storage action."""
    report = WORKSPACE.status(root)
    for row in report.get("next_actions", []):
        section = row.get("section", "")
        selected = row.get("platform") in platforms or row.get("platform") == "all"
        if selected and (section.endswith("-config") or section == "native-storage"):
            return row
    return None


def actionable_module_next(modules: dict[str, Any]) -> dict[str, Any] | None:
    """Return one real module evidence action that is not blocked on configuration."""
    row = dict(modules.get("next") or {})
    section = str(row.get("section") or "")
    actionable = section.startswith("modules/") and not section.endswith("-config")
    return row if row and actionable else None


def choose_next(root: Path, platforms: tuple[str, ...], lifecycle: dict[str, Any],
                faults: dict[str, Any], modules: dict[str, Any],
                defer_lifecycle: bool = False) -> dict[str, Any] | None:
    """Choose one next action without letting a config gap hide independent work."""
    module = actionable_module_next(modules)
    if module:
        return {"campaign": "modules", **module}
    lifecycle_next = lifecycle.get("next")
    if lifecycle_next and not defer_lifecycle:
        return {"campaign": "lifecycle", **lifecycle_next}
    for platform in platforms:
        row = faults.get(platform) or {}
        if not row.get("complete") and row.get("next"):
            return {"campaign": "fault-matrix", "platform": platform, **row["next"]}
    config = workspace_next(root, platforms)
    if config:
        return {"campaign": "workspace", **config}
    if modules.get("next"):
        return {"campaign": "modules", **modules["next"]}
    if lifecycle_next:
        return {"campaign": "lifecycle", "external_controller_required": True, **lifecycle_next}
    return None


def scoped_acceptance(report: dict[str, Any], platforms: tuple[str, ...]) -> dict[str, Any]:
    """Return local-platform acceptance detail while preserving overall readiness."""
    if set(platforms) == set(PLATFORMS):
        return report
    selected = {name: (report.get("platforms") or {}).get(name, {}) for name in platforms}
    failed = [name for name, row in selected.items() if not row.get("ok")]
    native = report.get("native_storage") or {}
    if not native.get("ok"):
        failed.append("native-storage")
    return {
        "schema": report.get("schema"), "kind": report.get("kind"),
        "ok": not failed, "overall_ok": bool(report.get("ok")),
        "failed_sections": failed, "platforms": selected, "native_storage": native,
    }


def status(root: Path, platforms: tuple[str, ...],
           defer_lifecycle: bool = False) -> dict[str, Any]:
    """Refuse unqualified historical evidence acquisition or mutation."""
    raise PermissionError("Historical evidence workspace held")


def platform_scope(value: str) -> tuple[str, ...]:
    """Resolve local, explicit, or all-platform campaign scope."""
    if value == "all":
        return tuple(PLATFORMS)
    if value == "local":
        return (WORKSPACE.detect_local_platform(),)
    if value not in PLATFORMS:
        raise ValueError(f"unsupported platform scope: {value}")
    return (value,)


def recovery_command(root: Path) -> str:
    """Refuse unqualified historical evidence acquisition or mutation."""
    raise PermissionError("Historical evidence workspace held")


def doctor(root: Path) -> dict[str, Any]:
    """Refuse unqualified historical evidence acquisition or mutation."""
    raise PermissionError("Historical evidence workspace held")


def seal(root: Path, output: Path, verify: bool) -> dict[str, Any]:
    """Refuse unqualified historical evidence acquisition or mutation."""
    raise PermissionError("Historical evidence workspace held")


def parser() -> argparse.ArgumentParser:
    """Build the unified live RC campaign CLI."""
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    for name in ("prepare", "status", "verify", "doctor"):
        item = commands.add_parser(name)
        item.add_argument("--root", type=Path, required=True)
        if name in ("prepare", "status"):
            item.add_argument("--platform", choices=("local", "all", "pve9"),
                              default="local")
    item = commands.add_parser("seal")
    item.add_argument("--root", type=Path, required=True)
    item.add_argument("--output", type=Path, required=True)
    item.add_argument("--verify-reproducible", action="store_true")
    return root


def main() -> int:
    """Prepare, inspect, verify, or seal the complete live RC campaign."""
    parser().parse_args()
    print(json.dumps({"ok": False, "error": "Historical evidence workspace held"}))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
