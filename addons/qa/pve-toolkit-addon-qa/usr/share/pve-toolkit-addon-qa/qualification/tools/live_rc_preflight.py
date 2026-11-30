#!/usr/bin/python3
"""Collect read-only PVE Toolkit PVE release-candidate preflight evidence."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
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
    """Run one read-only command and return its completed process."""
    try:
        return subprocess.run(command, text=True, capture_output=True, check=False, timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Read-only qualification probe timed out after 30s") from exc


def command_text(command: list[str]) -> str:
    """Return stdout from one successful read-only command."""
    result = run(command)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
        raise RuntimeError(f"{' '.join(command)} failed: {detail}")
    return result.stdout


def pve_major() -> int:
    """Return the installed pve-manager major from supported version formats."""
    text = command_text(["pveversion"])
    match = re.search(r"pve-manager/([0-9]+)(?:[./]|$)", text)
    if match:
        return int(match.group(1))
    verbose = command_text(["pveversion", "-v"])
    match = re.search(r"pve-manager(?:/|:\s*)([0-9]+)(?:\.|/|\s)", verbose)
    if not match:
        raise RuntimeError("cannot determine pve-manager major version")
    return int(match.group(1))


def cluster_nodes() -> list[dict[str, Any]]:
    """Return node rows from the local Proxmox API."""
    text = command_text([
        "pvesh", "get", "/cluster/resources", "--type", "node", "--output-format", "json",
    ])
    data = json.loads(text)
    if not isinstance(data, list):
        raise RuntimeError("PVE cluster resources did not return a JSON list")
    return [row for row in data if isinstance(row, dict)]


def package_states() -> dict[str, dict[str, str]]:
    """Return dpkg status/version for all Suite-owned packages in one process."""
    fmt = "${binary:Package}\t${db:Status-Abbrev}\t${Version}\\n"
    result = run(["dpkg-query", "-W", "-f=" + fmt, *SUITE_PACKAGES])
    rows: dict[str, dict[str, str]] = {}
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            rows[parts[0]] = {"status": parts[1], "version": parts[2]}
    for package in SUITE_PACKAGES:
        rows.setdefault(package, {"status": "missing", "version": ""})
    return rows


def service_states() -> dict[str, dict[str, str]]:
    """Return systemd load/active/sub states for Suite services."""
    result = run([
        "systemctl", "show", *SUITE_SERVICES,
        "--property=Id,LoadState,ActiveState,SubState", "--no-pager",
    ])
    states: dict[str, dict[str, str]] = {}
    current: dict[str, str] = {}
    for line in result.stdout.splitlines() + [""]:
        if line and "=" in line:
            key, value = line.split("=", 1)
            current[key] = value
            continue
        if current.get("Id"):
            states[current["Id"]] = dict(current)
        current = {}
    return states


def doctor_result() -> dict[str, Any] | None:
    """Return Suite Doctor JSON when the installed command is available."""
    result = run(["pve-toolkit-doctor", "local", "--json"])
    if result.returncode == 127:
        return None
    if result.returncode not in (0, 1):
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"pve-toolkit-doctor failed: {detail}")
    data = json.loads(result.stdout)
    return data if isinstance(data, dict) else {"raw": data}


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
    """Collect and evaluate one release-candidate preflight snapshot."""
    major = pve_major()
    if major != 9:
        return {"ok": False, "pve_major": major,
                "errors": ["Unsupported Proxmox VE major"]}
    nodes = cluster_nodes()
    packages = package_states()
    services = service_states()
    errors = []
    online = [row for row in nodes if str(row.get("status", "")).lower() == "online"]
    if major != args.expected_pve_major:
        errors.append(f"expected PVE {args.expected_pve_major}, observed PVE {major}")
    if len(nodes) != args.expected_nodes or len(online) != args.expected_nodes:
        errors.append(f"expected {args.expected_nodes} online nodes, observed {len(online)}/{len(nodes)}")
    errors.extend(package_expectation(packages, args.expect_suite))
    errors.extend(revision_expectation(packages, major))
    doctor = doctor_result() if args.expect_suite != "absent" else None
    if args.expect_suite == "present" and doctor is None:
        errors.append("pve-toolkit-doctor is unavailable")
    return {
        "ok": not errors, "pve_major": major, "nodes": nodes, "online_nodes": len(online),
        "packages": packages, "services": services, "doctor": doctor, "errors": errors,
    }


def atomic_write(path: Path, payload: str) -> None:
    """Atomically write one UTF-8 evidence file on the destination filesystem."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        Path(temporary).unlink(missing_ok=True)
        raise


def build_parser() -> argparse.ArgumentParser:
    """Create the command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-pve-major", type=int, choices=(9,), required=True)
    parser.add_argument("--expected-nodes", type=int, choices=(1, 2, 3), required=True)
    parser.add_argument("--expect-suite", choices=("present", "absent", "any"), default="present")
    parser.add_argument("--output", type=Path, help="Atomically write JSON evidence to this path")
    return parser


def main() -> int:
    """Collect preflight evidence and return non-zero when expectations fail."""
    args = build_parser().parse_args()
    try:
        report = evaluate(args)
    except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
        report = {"ok": False, "errors": [str(exc)]}
    payload = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        atomic_write(args.output, payload)
    print(payload, end="")
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
