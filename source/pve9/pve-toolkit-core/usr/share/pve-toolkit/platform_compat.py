#!/usr/bin/python3
"""Platform and capability adapters for one PVE Toolkit code base."""
from __future__ import annotations

import json
from pathlib import Path
import platform as _platform
import re
import shutil
import subprocess
import time
from typing import Any

PLATFORM_FILE = Path("/usr/share/pve-toolkit/platform.json")
DEFAULT = {
    "flavor": "pve9",
    "pve_min": "9.3",
    "pve_max_exclusive": "10.0",
    "qemu_majors": [10, 11],
}


def run(argv: list[str], timeout: int = 8) -> tuple[int, str, str]:
    """Run a bounded command and return rc/stdout/stderr."""
    try:
        result = subprocess.run(argv, text=True, capture_output=True,
                                timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "", str(exc)
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def load_platform(path: Path = PLATFORM_FILE) -> dict[str, Any]:
    """Return build-flavor metadata, falling back to the packaged PVE9 contract."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else dict(DEFAULT)
    except (OSError, json.JSONDecodeError):
        return dict(DEFAULT)


_PACKAGE_CACHE = {}
_PACKAGE_CACHE_KEY = None
_PACKAGE_STATES = {}
_PACKAGE_QUERY_OK = False
_PACKAGE_QUERY_ERROR = ''
CONFIGURED_STATES = {f"{selection} ok {state}" for selection in ("install", "hold")
                     for state in ("installed", "triggers-pending", "triggers-awaited")}


def _refresh_packages() -> None:
    """Keep both configured versions and observed dpkg states in one bounded query."""
    global _PACKAGE_CACHE, _PACKAGE_CACHE_KEY, _PACKAGE_STATES
    global _PACKAGE_QUERY_OK, _PACKAGE_QUERY_ERROR
    status_file = Path("/var/lib/dpkg/status")
    try:
        stat = status_file.stat()
        key = (stat.st_mtime_ns, stat.st_size, int(time.monotonic()))
    except OSError:
        key = (None, int(time.monotonic()))
    if key == _PACKAGE_CACHE_KEY:
        return
    rc, out, err = run(["dpkg-query", "-W", "-f=${binary:Package}\t${Status}\t${Version}\n"], 4)
    versions, states = {}, {}
    malformed = False
    for line in out.splitlines() if rc == 0 else []:
        fields = line.split("\t")
        if len(fields) != 3 or not fields[0] or len(fields[1].split()) != 3:
            malformed = True
            continue
        name, status, version = fields
        record = {"status": status, "version": version}
        states[name] = record
        states.setdefault(name.split(":")[0], record)
        if status in CONFIGURED_STATES:
            versions[name] = version
            versions.setdefault(name.split(":")[0], version)
    # A broken inventory never proves absence or configuration readiness.
    _PACKAGE_QUERY_OK = rc == 0 and not malformed and bool(states)
    _PACKAGE_QUERY_ERROR = '' if _PACKAGE_QUERY_OK else (err or 'Package inventory unavailable or malformed')[:500]
    _PACKAGE_CACHE = versions if _PACKAGE_QUERY_OK else {}
    _PACKAGE_STATES = states if _PACKAGE_QUERY_OK else {}
    _PACKAGE_CACHE_KEY = key


def package_version(package: str) -> str | None:
    """Only configured versions authorize use; unpacked/unknown never qualify."""
    _refresh_packages()
    return _PACKAGE_CACHE.get(package)


def package_inventory() -> dict[str, Any]:
    """One observation for a whole module report, even if a query spans time buckets."""
    _refresh_packages()
    return {"states": dict(_PACKAGE_STATES), "query_ok": _PACKAGE_QUERY_OK,
            "error": _PACKAGE_QUERY_ERROR}


def package_status(package: str, snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
    """Distinguish absent, unconfigured and unavailable using one observation."""
    report = package_inventory() if snapshot is None else snapshot
    if not report['query_ok']:
        return {"status": "unavailable", "version": "", "query_ok": False,
                "error": report['error']}
    return {**report['states'].get(package, {"status": "not installed", "version": ""}),
            "query_ok": True}


def version_satisfies(version: str, op: str, wanted: str) -> bool:
    """Compare Debian versions with dpkg."""
    rc, _, _ = run(["dpkg", "--compare-versions", version, op, wanted], 4)
    return rc == 0


def qemu_version() -> str:
    """Return the installed QEMU version string when available."""
    binary = shutil.which("qemu-system-x86_64") or shutil.which("kvm")
    if not binary:
        return ""
    rc, out, _ = run([binary, "--version"], 5)
    if rc:
        return ""
    match = re.search(r"version\s+([0-9]+(?:\.[0-9]+){1,2})", out, re.I)
    return match.group(1) if match else out.splitlines()[0][:120]


def command_version(command: str, args: list[str]) -> str:
    """Return a compact first-line version for an optional capability command."""
    binary = shutil.which(command)
    if not binary:
        return ""
    rc, out, err = run([binary, *args], 5)
    text = out or err
    return text.splitlines()[0][:160] if text and rc in {0, 1, 2} else ""


def storage_api() -> dict[str, int | str]:
    """Read the active Proxmox storage APIVER/APIAGE without importing Perl from Python."""
    code = 'use PVE::Storage; print PVE::Storage::APIVER." ".PVE::Storage::APIAGE;'
    rc, out, err = run(["/usr/bin/perl", "-e", code], 6)
    if rc or not re.fullmatch(r"\d+\s+\d+", out):
        return {"apiver": 0, "apiage": 0, "error": err or "unavailable"}
    apiver, apiage = map(int, out.split())
    return {"apiver": apiver, "apiage": apiage, "min_api": apiver - apiage}


def host_report() -> dict[str, Any]:
    """Return version and capability information used by all high-level modules."""
    cfg = load_platform()
    pve = package_version("pve-manager") or ""
    qemu = qemu_version()
    return {
        "flavor": cfg.get("flavor", "unknown"),
        "pve_manager": pve,
        "kernel": _platform.release(),
        "qemu": qemu,
        "storage_api": storage_api(),
        "nvme": command_version("nvme", ["version"]),
        "iscsiadm": command_version("iscsiadm", ["--version"]),
        "iperf3": command_version("iperf3", ["--version"]),
        "ib_write_bw": command_version("ib_write_bw", ["--help"]),
    }


def validate_build_host() -> list[str]:
    """Return fatal platform mismatches for this build flavor."""
    cfg = load_platform()
    pve = package_version("pve-manager")
    if not pve:
        return ["pve-manager is not installed/configured"]
    errors: list[str] = []
    lower = str(cfg.get("pve_min", ""))
    upper = str(cfg.get("pve_max_exclusive", ""))
    if lower and not version_satisfies(pve, "ge", lower):
        errors.append(f"pve-manager {pve} is older than supported {lower}")
    if upper and not version_satisfies(pve, "lt", upper):
        errors.append(f"pve-manager {pve} is outside this {cfg.get('flavor')} build (< {upper})")
    qemu = qemu_version()
    configured = cfg.get("qemu_majors")
    if not isinstance(configured, list):
        legacy = int(cfg.get("qemu_major", 0) or 0)
        configured = [legacy] if legacy else []
    supported = {int(value) for value in configured if str(value).isdigit()}
    match = re.match(r"(\d+)", qemu)
    if supported and match and int(match.group(1)) not in supported:
        majors = ", ".join(str(value) for value in sorted(supported))
        errors.append(f"QEMU {qemu} is outside supported major(s) {majors}")
    return errors






