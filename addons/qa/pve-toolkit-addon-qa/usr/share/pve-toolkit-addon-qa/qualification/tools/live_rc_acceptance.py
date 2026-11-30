#!/usr/bin/python3
"""Aggregate PVE 9 live evidence into one fail-closed RC acceptance report."""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PLATFORMS = ("pve9",)
LIFECYCLE_PROFILES = ("install-remove", "upgrade")
LIFECYCLE_NODES = (2, 3)


def load_sibling(filename: str, name: str):
    """Import one sibling release tool without relying on process sys.path."""
    path = Path(__file__).with_name(filename)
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


def package_identity(filename: str) -> tuple[str, str]:
    """Return package name and version encoded in one Debian package filename."""
    name = Path(filename).name
    parts = name.split("_")
    if len(parts) < 3 or not name.endswith(".deb"):
        raise ValueError(f"invalid Debian package filename: {filename}")
    return parts[0], parts[1]


def manifest_versions(path: Path) -> tuple[str, dict[str, str]]:
    """Return Suite version and exact package versions from one flavor manifest."""
    data = json.loads(path.read_text())
    filenames = [str(data.get("core_package") or "")]
    filenames.extend(str(row.get("file") or "") for row in (data.get("modules") or {}).values())
    versions = dict(package_identity(filename) for filename in filenames if filename)
    if (data.get("platform", {}).get("flavor") != "pve9"
            or len(filenames) != 5 or set(versions) != set(PREFLIGHT.SUITE_PACKAGES)):
        raise ValueError(f"expected five standard PVE 9 packages: {path}")
    return str(data.get("suite_version") or ""), versions


def latest_records(directory: Path) -> list[dict[str, Any]]:
    """Load the latest lifecycle evidence record for every captured step."""
    state = LIFECYCLE.load_state(directory)
    records = []
    for row in LIFECYCLE.latest_attempts(state).values():
        records.append(json.loads((directory / row["file"]).read_text()))
    return records


def version_issues(directory: Path, expected: dict[str, str]) -> list[str]:
    """Return exact package-version mismatches from installed lifecycle phases."""
    issues = []
    for record in latest_records(directory):
        if record.get("expected_suite") != "present":
            continue
        packages = ((record.get("preflight") or {}).get("packages") or {})
        for package, version in expected.items():
            observed = str((packages.get(package) or {}).get("version") or "")
            if observed != version:
                issues.append(f"{record.get('phase')}: {package} expected {version}, observed {observed or 'missing'}")
    return issues


def lifecycle_result(
    directory: Path, expected: dict[str, str], expected_major: int, expected_nodes: int
) -> dict[str, Any]:
    """Verify one lifecycle session, topology contract, and exact package identities."""
    try:
        report = LIFECYCLE.verify(directory)
        state = LIFECYCLE.load_state(directory)
        issues = version_issues(directory, expected)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return {"ok": False, "errors": [str(exc)], "directory": str(directory)}
    errors = list(report.get("integrity_errors") or []) + issues
    if int(state.get("expected_pve_major", 0)) != expected_major:
        errors.append(f"lifecycle expected PVE major is not {expected_major}")
    if int(state.get("expected_nodes", 0)) != expected_nodes:
        errors.append(f"lifecycle expected node count is not {expected_nodes}")
    if report.get("verdict") != "pass":
        errors.append(f"lifecycle verdict is {report.get('verdict')}")
    return {"ok": not errors, "directory": str(directory), "verdict": report.get("verdict"), "errors": errors}


def matrix_result(path: Path, suite_version: str) -> dict[str, Any]:
    """Verify one completed 72-case storage-fault qualification report."""
    try:
        report = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "errors": [str(exc)], "path": str(path)}
    expected = {"cases": 72, "completed": 72, "passed": 72, "failed": 0,
                "in_progress": 0, "invalid": 0, "not_started": 0}
    errors = [f"{key}: expected {value}, observed {report.get(key)}"
              for key, value in expected.items() if report.get(key) != value]
    if str(report.get("suite_version") or "") != suite_version:
        errors.append(f"suite_version expected {suite_version}, observed {report.get('suite_version')}")
    return {"ok": not errors, "path": str(path), "errors": errors}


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
    """Verify one sealed baseline/after-reboot module evidence pair."""
    errors = []
    try:
        baseline = json.loads(baseline_path.read_text())
        after = json.loads(after_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "errors": [str(exc)]}
    if baseline.get("evidence_sha256") != module.record_digest(baseline):
        errors.append(f"{label} baseline digest mismatch")
    if after.get("evidence_sha256") != module.record_digest(after):
        errors.append(f"{label} after-reboot digest mismatch")
    if baseline.get("phase") != "baseline" or after.get("phase") != "after-reboot":
        errors.append(f"{label} phases must be baseline and after-reboot")
    if after.get("baseline_sha256") != baseline.get("evidence_sha256"):
        errors.append(f"{label} baseline chain mismatch")
    if not baseline.get("ok") or not after.get("ok"):
        errors.append(f"{label} evidence contains a failed qualification")
    if baseline.get(stable_key) != after.get(stable_key):
        errors.append(f"{label} stable state differs after reboot")
    return {"ok": not errors, "errors": errors}


def virtual_nvme_result(modules: Path) -> dict[str, Any]:
    """Verify exactly one representative Virtual NVMe VM lifecycle directory."""
    directories = sorted(path for path in modules.glob("virtual-nvme-vm*") if path.is_dir())
    if len(directories) != 1:
        return {"ok": False, "errors": [f"expected one virtual-nvme-vm* directory, observed {len(directories)}"]}
    records, _ = VNVME.read_records(directories[0])
    baseline = records.get("baseline") or {}
    vmid = str(baseline.get("vmid") or "")
    if not vmid:
        return {"ok": False, "errors": ["Virtual NVMe baseline VMID is missing"]}
    return VNVME.verify(directories[0], vmid)


def module_results(base: Path) -> dict[str, Any]:
    """Verify mandatory SR-IOV, Time Sync, and Virtual NVMe evidence."""
    modules = base / "modules"
    return {
        "sriov": sealed_pair_result(
            modules / "sriov-baseline.json", modules / "sriov-after-reboot.json",
            SRIOV, "adapter_state", "SR-IOV",
        ),
        "timesync": sealed_pair_result(
            modules / "timesync-baseline.json", modules / "timesync-after-reboot.json",
            TIMESYNC, "stable_state", "Time Sync",
        ),
        "virtual_nvme": virtual_nvme_result(modules),
    }


def lifecycle_results(base: Path, platform: str, versions: dict[str, str]) -> dict[str, Any]:
    """Verify install/remove and upgrade on both two- and three-node clusters."""
    if platform != "pve9":
        raise ValueError("Unsupported platform")
    major = 9
    results = {}
    for nodes in LIFECYCLE_NODES:
        shape = f"n{nodes}"
        results[shape] = {}
        for profile in LIFECYCLE_PROFILES:
            directory = base / "lifecycle" / shape / profile
            results[shape][profile] = lifecycle_result(directory, versions, major, nodes)
    return results


def lifecycle_failures(results: dict[str, Any]) -> list[str]:
    """Return stable failure paths for nested lifecycle acceptance results."""
    failures = []
    for shape, profiles in results.items():
        for profile, row in profiles.items():
            if not row["ok"]:
                failures.append(f"lifecycle/{shape}/{profile}")
    return failures


def platform_result(root: Path, platform: str) -> dict[str, Any]:
    """Aggregate lifecycle and storage-fault evidence for one PVE platform."""
    paths = platform_paths(root, platform)
    try:
        suite_version, versions = manifest_versions(paths["manifest"])
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return {"ok": False, "platform": platform, "errors": [str(exc)]}
    lifecycle = lifecycle_results(root / platform, platform, versions)
    matrix = matrix_result(paths["fault-matrix"], suite_version)
    modules = module_results(root / platform)
    errors = lifecycle_failures(lifecycle)
    errors.extend(f"modules/{name}" for name, row in modules.items() if not row["ok"])
    if not matrix["ok"]:
        errors.append("fault-matrix")
    return {"ok": not errors, "platform": platform, "suite_version": suite_version,
            "expected_packages": versions, "lifecycle": lifecycle, "fault_matrix": matrix,
            "modules": modules, "failed_sections": errors}




def native_storage_result(root: Path) -> dict[str, Any]:
    """Reject historical storage acceptance until native SAN is qualified."""
    path = root / "native-storage" / "native-storage-cluster-acceptance.json"
    return {"ok": False, "path": str(path),
            "errors": ["Native SAN acceptance contract not qualified"]}


def acceptance(root: Path) -> dict[str, Any]:
    """Return the complete PVE 9 release-candidate acceptance verdict."""
    root = root.resolve()
    platforms = {name: platform_result(root, name) for name in PLATFORMS}
    native_storage = native_storage_result(root)
    failed = [name for name, row in platforms.items() if not row["ok"]]
    versions = {row.get("suite_version") for row in platforms.values() if row.get("suite_version")}
    if len(versions) > 1:
        failed.append("suite-version-parity")
    if not native_storage["ok"]:
        failed.append("native-storage")
    return {
        "schema": 2,
        "kind": "pve-toolkit-rc-live-acceptance",
        "ok": not failed,
        "root": str(root),
        "failed_sections": failed,
        "platforms": platforms,
        "native_storage": native_storage,
    }


def markdown(report: dict[str, Any]) -> str:
    """Render one concise operator-facing acceptance summary."""
    lines = ["# PVE Toolkit live RC acceptance", "", f"Overall: **{'PASS' if report['ok'] else 'BLOCKED'}**", ""]
    for name in PLATFORMS:
        row = report["platforms"][name]
        lines.append(f"## {name.upper()}: {'PASS' if row['ok'] else 'BLOCKED'}")
        if row.get("suite_version"):
            lines.append(f"Suite version: `{row['suite_version']}`")
        for shape, profiles in (row.get("lifecycle") or {}).items():
            for profile, result in profiles.items():
                lines.append(f"- lifecycle `{shape}/{profile}`: {'PASS' if result['ok'] else 'FAIL'}")
        matrix = row.get("fault_matrix") or {}
        lines.append(f"- storage fault matrix: {'PASS' if matrix.get('ok') else 'FAIL'}")
        for module, result in (row.get("modules") or {}).items():
            lines.append(f"- module `{module}`: {'PASS' if result.get('ok') else 'FAIL'}")
        lines.append("")
    native = report.get("native_storage") or {}
    lines.append(f"Native SAN acceptance: {'PASS' if native.get('ok') else 'FAIL'}")
    return "\n".join(lines).rstrip() + "\n"


def build_parser() -> argparse.ArgumentParser:
    """Create the live acceptance command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="RC evidence workspace")
    parser.add_argument("--output", type=Path, help="Atomically write JSON acceptance report")
    parser.add_argument("--markdown", type=Path, help="Atomically write Markdown summary")
    return parser


def main() -> int:
    """Aggregate live evidence and return non-zero until every required section passes."""
    args = build_parser().parse_args()
    report = acceptance(args.root)
    payload = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        PREFLIGHT.atomic_write(args.output, payload)
    if args.markdown:
        PREFLIGHT.atomic_write(args.markdown, markdown(report))
    print(payload, end="")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
