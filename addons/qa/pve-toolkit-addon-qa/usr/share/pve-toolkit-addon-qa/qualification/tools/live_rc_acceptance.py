#!/usr/bin/python3
"""Aggregate PVE 9 live evidence into one fail-closed RC acceptance report."""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PLATFORMS = ("pve9",)
LIFECYCLE_PROFILES = ("install-remove", "upgrade")
LIFECYCLE_NODES = (2, 3)


def load_sibling(filename: str, name: str):
    """Import one sibling release tool without relying on process sys.path."""
    path = Path(__file__).parent / filename
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LIFECYCLE = load_sibling("live_rc_lifecycle.py", "pve_toolkit_live_rc_lifecycle")
SRIOV = load_sibling("live_sriov_qualification.py", "pve_toolkit_live_sriov")
TIMESYNC = load_sibling("live_timesync_qualification.py", "pve_toolkit_live_timesync")
VNVME = load_sibling("live_virtual_nvme_acceptance.py", "pve_toolkit_live_vnvme")
PREFLIGHT = LIFECYCLE.PREFLIGHT
OBSERVATION = load_sibling("../../qa_observation.py", "pve_toolkit_acceptance_observation")
HOLD_CODE = "QA_ACCEPTANCE_QUALIFICATION_PENDING"
MAX_MANIFEST = 65536


def held() -> dict:
    """Return an explicit non-authoritative acceptance state."""
    return {"ok": False, "complete": False, "state": "held",
            "code": HOLD_CODE, "errors": [HOLD_CODE],
            "native_verified": False, "publication_allowed": False,
            "release_allowed": False}


def unique(pairs: list[tuple]) -> dict:
    """Reject duplicate JSON keys at every depth."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate manifest key")
        result[key] = value
    return result


def reject_constant(value: str) -> None:
    """Reject nonfinite JSON constants."""
    raise ValueError("Invalid manifest constant")


def package_identity(filename: str) -> tuple[str, str]:
    """Parse a bare PVE9 package filename for diagnostic use only."""
    if type(filename) is not str or len(filename) > 256:
        raise ValueError("Invalid package filename")
    match = re.fullmatch(
        r"([a-z0-9][a-z0-9+.-]+)_([0-9][A-Za-z0-9.+:~-]*)_all\.deb",
        filename)
    if not match:
        raise ValueError("Invalid package filename")
    return match.group(1), match.group(2)


def manifest_versions(path: Path) -> tuple[str, dict[str, str]]:
    """Read bounded package claims without treating them as provenance."""
    try:
        raw, _, _ = OBSERVATION.stable_read(path, MAX_MANIFEST)
        if raw is None:
            raise ValueError("Missing manifest")
        data = json.loads(raw, object_pairs_hook=unique,
                          parse_constant=reject_constant)
        if (type(data) is not dict or data.get("suite_version") != "0.1.0"
                or type(data.get("platform")) is not dict
                or data["platform"].get("flavor") != "pve9"
                or type(data.get("modules")) is not dict
                or len(data["modules"]) != 4):
            raise ValueError("Invalid manifest")
        entries = [package_identity(data.get("core_package"))]
        for row in data["modules"].values():
            if type(row) is not dict:
                raise ValueError("Invalid module")
            name, version = package_identity(row.get("file"))
            if row.get("package") != name:
                raise ValueError("Invalid module identity")
            entries.append((name, version))
        versions = dict(entries)
        if (entries[0][0] != "pve-toolkit-core" or len(versions) != 5
                or set(versions) != set(PREFLIGHT.SUITE_PACKAGES)
                or any(v != "0.1.0-1+pve9" for v in versions.values())):
            raise ValueError("Invalid package scope")
        return "0.1.0", versions
    except (OSError, ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError("Invalid or unavailable PVE9 manifest claims") from None


def latest_records(directory: Path) -> list[dict[str, Any]]:
    """Refuse legacy historical acquisition before I/O."""
    raise ValueError(HOLD_CODE)


def version_issues(directory: Path, expected: dict[str, str]) -> list[str]:
    """Refuse legacy historical acquisition before I/O."""
    raise ValueError(HOLD_CODE)


def lifecycle_result(
    directory: Path, expected: dict[str, str], expected_major: int, expected_nodes: int
) -> dict[str, Any]:
    """Return held lifecycle status without workspace acquisition."""
    return held()


def matrix_result(path: Path, suite_version: str) -> dict[str, Any]:
    """Reject aggregate counters as fault qualification evidence."""
    return held()


def platform_paths(root: Path, platform: str) -> dict[str, Path]:
    """Return canonical workspace paths for one platform's RC evidence."""
    base = root / platform
    return {
        "manifest": base / "manifest.json",
        "fault-matrix": base / "fault-matrix" / "qualification-report.json",
    }


def sealed_pair_result(
    baseline_path: Path, after_path: Path, module, stable_key: str, label: str
) -> dict[str, Any]:
    """Reject self-digest legacy module qualification evidence."""
    return held()


def virtual_nvme_result(modules: Path) -> dict[str, Any]:
    """Return held status without enumerating historical evidence."""
    return held()


def module_results(base: Path) -> dict[str, Any]:
    """Project mandatory module sections without acquiring evidence."""
    return {name: held() for name in ("sriov", "timesync", "virtual_nvme")}


def lifecycle_results(base: Path, platform: str, versions: dict[str, str]) -> dict[str, Any]:
    """Project mandatory lifecycle sections without acquiring evidence."""
    if platform != "pve9":
        raise ValueError("Unsupported platform")
    return {f"n{nodes}": {profile: held() for profile in LIFECYCLE_PROFILES}
            for nodes in LIFECYCLE_NODES}


def lifecycle_failures(results: dict[str, Any]) -> list[str]:
    """Return stable failure paths for nested lifecycle acceptance results."""
    failures = []
    for shape, profiles in results.items():
        for profile, row in profiles.items():
            if not row["ok"]:
                failures.append(f"lifecycle/{shape}/{profile}")
    return failures


def platform_result(root: Path, platform: str) -> dict[str, Any]:
    """Return a stable PVE9 diagnostic projection, never acceptance."""
    if platform != "pve9":
        raise ValueError("Unsupported platform")
    lifecycle = lifecycle_results(root, platform, {})
    modules = module_results(root)
    return {**held(), "platform": platform, "lifecycle": lifecycle,
            "fault_matrix": held(), "modules": modules,
            "failed_sections": lifecycle_failures(lifecycle) + [
                f"modules/{name}" for name in modules] + ["fault-matrix"]}




def native_storage_result(root: Path) -> dict[str, Any]:
    """Return native SAN held status without reading historical evidence."""
    return held()


def acceptance(root: Path) -> dict[str, Any]:
    """Return complete held section inventory without workspace I/O."""
    return {**held(), "schema": 2, "kind": "pve-toolkit-rc-live-acceptance",
            "failed_sections": ["pve9", "native-storage"],
            "platforms": {"pve9": platform_result(root, "pve9")},
            "native_storage": native_storage_result(root)}


def markdown(report: dict[str, Any]) -> str:
    """Render fixed held sections, never trust caller-provided PASS flags."""
    lines = ["# PVE Toolkit live RC acceptance", "", "Overall: **BLOCKED**", "",
             "## PVE9: BLOCKED"]
    for nodes in LIFECYCLE_NODES:
        for profile in LIFECYCLE_PROFILES:
            lines.append(f"- lifecycle `n{nodes}/{profile}`: HOLD")
    lines.extend(["- storage fault matrix: HOLD", "- module `sriov`: HOLD",
                  "- module `timesync`: HOLD", "- module `virtual_nvme`: HOLD",
                  "", "Native SAN acceptance: HOLD"])
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    """Create the live acceptance command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="RC evidence workspace")
    parser.add_argument("--output", type=Path, help="Legacy output path (held)")
    parser.add_argument("--markdown", type=Path, help="Legacy Markdown path (held)")
    return parser


def main() -> int:
    """Return held diagnostics without opening legacy output paths."""
    args = build_parser().parse_args()
    print(json.dumps(acceptance(args.root), indent=2, sort_keys=True))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
