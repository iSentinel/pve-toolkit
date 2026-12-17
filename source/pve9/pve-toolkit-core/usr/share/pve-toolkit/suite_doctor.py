#!/usr/bin/python3
"""Diagnose PVE Toolkit package, service, API and version health."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from typing import Any

CORE_DIR = Path(__file__).resolve().parent
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))
from doctor_health import (
    checked_node_report, node_warning_count, service_failures, service_row,
    service_severity,
)
from platform_compat import host_report, validate_build_host

SUITE_VERSION = "0.1.0"
CORE_VERSION = "0.1.0"
PACKAGES = {
    "core": "pve-toolkit-core",
    "initiator": "pve-toolkit-storage",
    "sriov": "pve-toolkit-sriov",
    "timesync": "pve-toolkit-timesync",
    "virtual-nvme": "pve-toolkit-vnvme",
}
SERVICE_OWNERS = {
    "pveproxy.service": None,
    "pvedaemon.service": None,
    "iscsid.service": "initiator",
    "open-iscsi.service": "initiator",
    "multipathd.service": "initiator",
    "pve-toolkit-sriovd.service": "sriov",
    "pve-toolkit-sriov-restore.service": "sriov",
    "pve-toolkit-timesyncd.service": "timesync",
    "pve-toolkit-vnvme-activate.service": "virtual-nvme",
}


def utc_now() -> str:
    """Return an ISO UTC timestamp."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run(command: list[str], timeout: int = 8) -> tuple[int, str, str]:
    """Run a bounded command and return rc/stdout/stderr."""
    try:
        result = subprocess.run(
            command, text=True, capture_output=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "", str(exc)
    return result.returncode, result.stdout.strip(), result.stderr.strip()


USABLE_PACKAGE_STATES = {
    "install ok installed", "install ok triggers-pending", "install ok triggers-awaited",
    "hold ok installed", "hold ok triggers-pending", "hold ok triggers-awaited",
}


def package_state(package: str) -> tuple[str, str]:
    """Return the raw dpkg status and version for one package."""
    rc, stdout, _ = run(["dpkg-query", "-W", "-f=${Status}\t${Version}", package], 4)
    if rc != 0:
        return "not installed", ""
    status, sep, version = stdout.partition("\t")
    return (status, version) if sep else ("unknown", "")


def package_version(package: str) -> str | None:
    """Return a configured package version, including trigger states."""
    status, version = package_state(package)
    return version if status in USABLE_PACKAGE_STATES else None


QA_VERSION = "0.1.0"
QA_MANIFESTS = Path('/usr/share/pve-toolkit-addon-qa/qualification/manifests')
QA_WORKSPACE = Path('/var/lib/pve-toolkit-addon-qa/workspace/workspace.json')


def _bounded_json(path: Path) -> dict:
    """Read bounded diagnostic metadata; never execute the optional runner."""
    with path.open('rb') as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError('QA metadata exceeds the diagnostic size limit')
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError('QA metadata must be an object')
    return data


def qa_support_report() -> dict[str, Any]:
    """Expose optional QA update/campaign requirements without starting or resetting QA."""
    state, version = package_state('pve-toolkit-addon-qa')
    installed = state != 'not installed' and bool(version)
    result = {'installed': installed, 'version': version, 'expected_version': QA_VERSION,
              'expected_suite_version': SUITE_VERSION, 'read_only': True,
              'state': 'Not installed', 'warnings': []}
    if not installed:
        return result
    messages = result['warnings']
    expected = QA_VERSION + '-1+pve9'
    if state not in USABLE_PACKAGE_STATES or version != expected:
        messages.append('QA update required: install the matching optional QA archive on every node.')
    try:
        manifest = _bounded_json(QA_MANIFESTS / 'pve9.json')
        result['embedded_suite_version'] = str(manifest.get('suite_version') or '')
        if result['embedded_suite_version'] != SUITE_VERSION:
            messages.append('QA embedded Suite manifest does not match the running Suite.')
    except (OSError, ValueError, TypeError) as exc:
        messages.append(f'QA manifest is unavailable or invalid: {exc}')
    try:
        retained = _bounded_json(QA_WORKSPACE)
        result['retained_suite_version'] = str(retained.get('suite_version') or '')
        if result['retained_suite_version'] != SUITE_VERSION:
            messages.append('Retained QA campaign belongs to another Suite; archive it explicitly using New campaign before a new run. Evidence is retained.')
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError) as exc:
        messages.append(f'Retained QA campaign metadata is unavailable: {exc}')
    result['state'] = 'Action required' if messages else 'Compatible'
    result['help'] = 'Update the optional QA package on all nodes; archive the inactive old campaign using New campaign, then start qualification explicitly.' if messages else ''
    return result


def package_needs_configuration(status: str) -> bool:
    """Return whether dpkg wants the package installed but configuration is incomplete."""
    wanted = status.split(" ", 1)[0] in {"install", "hold"}
    return wanted and status not in USABLE_PACKAGE_STATES


def _base_flavor_version(version: str) -> str:
    """Ignore only an expected PVE build-flavor suffix when comparing nodes."""
    return re.sub(r"(?:\+|~)pve9(?=$|[.~+-])", "", version or "")


def pvesh_get(path: str, timeout: int = 15, attempts: int = 3) -> tuple[int, str, str]:
    """Retry a bounded read-only pvesh GET while PVE daemons settle after restart."""
    result = (127, "", "pvesh was not attempted")
    for attempt in range(attempts):
        result = run(["pvesh", "get", path, "--output-format", "json"], timeout)
        if result[0] in (0, 127) or attempt + 1 == attempts:
            return result
        time.sleep(1 + attempt * 2)
    return result


def _embedded_api() -> bool:
    """Return true when doctor is already running inside a Proxmox API worker."""
    return os.environ.get("PVE_TOOLKIT_DOCTOR_EMBEDDED_API") == "1"


def _virtual_nvme_source_version() -> str:
    """Read the installed Virtual NVMe API version without re-entering pvesh."""
    path = Path("/usr/share/perl5/PVE/API2/VirtualNVMe.pm")
    try:
        match = re.search(r"my \$VERSION = ['\"]([^'\"]+)", path.read_text())
    except OSError:
        return ""
    return match.group(1) if match else ""


def virtual_nvme_route(node: str) -> dict[str, Any]:
    """Probe Virtual NVMe without recursively entering pvesh from API workers."""
    path = f"/nodes/{node}/toolkit/virtual-nvme"
    if _embedded_api():
        version = _virtual_nvme_source_version()
        return {"ok": bool(version), "path": path, "version": version,
                "probe": "installed-api-source",
                "error": "" if version else "Virtual NVMe API source unavailable"}
    rc, stdout, stderr = pvesh_get(path, 15, 3)
    payload: Any = {}
    if rc == 0 and stdout:
        try:
            payload = json.loads(stdout)
        except json.JSONDecodeError:
            payload = {}
    version = str(payload.get("api_version") or payload.get("version") or "") \
        if isinstance(payload, dict) else ""
    return {"ok": rc == 0 and bool(version), "path": path, "version": version,
            "probe": "pvesh", "error": "" if rc == 0 and version else
            (stderr or "Virtual NVMe REST route unavailable")}


def virtual_nvme_versions(package: str, node: str) -> dict[str, Any]:
    """Compare Debian, source, engine and live REST versions for Virtual NVMe."""
    expected = package.split("-", 1)[0] if package else ""
    rc, engine, error = run(["pve-toolkit-vnvme", "--version"], 5)
    api = ""
    try:
        path = Path("/usr/share/perl5/PVE/API2/VirtualNVMe.pm")
        match = re.search(r"my \$VERSION = ['\"]([^'\"]+)", path.read_text())
        api = match.group(1) if match else ""
    except OSError:
        pass
    route = virtual_nvme_route(node)
    ok = bool(expected and rc == 0 and engine == expected and api == expected
              and route["ok"] and route["version"] == expected)
    detail = error or route.get("error") or "Virtual NVMe component version mismatch or API route unavailable"
    return {"ok": ok, "package": package, "expected": expected, "api": api,
            "engine": engine if rc == 0 else "", "route": route,
            "error": "" if ok else detail}


def timesync_task_api_report() -> dict[str, Any]:
    """Look up the native POST route in a fresh taint-mode Perl without invoking it."""
    rc, stdout, stderr = run(['perl', '-T', '/usr/share/pve-toolkit/timesync-api-check.pl'], 12)
    try:
        payload = json.loads(stdout)
    except (TypeError, ValueError):
        payload = {}
    ok = (rc == 0 and isinstance(payload, dict) and payload.get('ok') is True
          and payload.get('taint_mode') is True and payload.get('handler_executed') is False
          and payload.get('method') == 'POST' and payload.get('path') == 'timesync/task')
    return {'ok': ok, 'probe': 'fresh-perl-registration', 'taint_mode': True,
            'handler_executed': False, 'live_daemon_verified': False,
            'method': 'POST', 'path': 'timesync/task',
            'error': '' if ok else (stderr or (payload.get('error') if isinstance(payload, dict) else '')
                                   or 'Invalid Time Sync API registration probe response')}




def _package_states(packages: list[str]) -> dict[str, tuple[str, str]]:
    """Read many Debian package states with one dpkg-query process."""
    unique = list(dict.fromkeys(packages))
    states = {name: ("not installed", "") for name in unique}
    fmt = r"${binary:Package}\t${Status}\t${Version}\n"
    _, stdout, _ = run(["dpkg-query", "-W", f"-f={fmt}", *unique], 5)
    for line in stdout.splitlines():
        name, sep, remainder = line.partition("\t")
        if not sep:
            continue
        status, sep, version = remainder.partition("\t")
        base = name.split(":", 1)[0]
        if sep and base in states:
            states[base] = (status, version)
    return states


def package_report() -> list[dict[str, Any]]:
    """Return Suite package state from one batched dpkg query."""
    packages = dict(PACKAGES)
    states = _package_states(list(packages.values()))
    rows = []
    for module_id, package in packages.items():
        status, raw_version = states.get(package, ("not installed", ""))
        configured = status in USABLE_PACKAGE_STATES
        rows.append({
            "id": module_id, "package": package, "configured": configured,
            "version": raw_version if configured else "", "dpkg_status": status,
            "pending_version": raw_version if package_needs_configuration(status) else "",
        })
    return rows


def _systemd_values(stdout: str) -> dict[str, dict[str, str]]:
    """Parse batched systemctl-show output keyed by unit id."""
    blocks: dict[str, dict[str, str]] = {}
    current: dict[str, str] = {}
    for line in stdout.splitlines() + [""]:
        if not line:
            unit = current.get("Id")
            if unit:
                blocks[unit] = current
            current = {}
            continue
        key, sep, value = line.partition("=")
        if sep:
            current[key] = value
    return blocks


def service_report(installed: set[str]) -> list[dict[str, Any]]:
    """Прочитать службы одной командой, сохранив частичные результаты."""
    units = [
        unit
        for unit, owner in SERVICE_OWNERS.items()
        if owner is None or owner in installed
    ]
    props = "Id,LoadState,ActiveState,SubState,Result"
    rc, stdout, stderr = run(
        ["systemctl", "show", *units, f"--property={props}"], 7
    )
    values = _systemd_values(stdout)
    query_error = stderr or ("systemctl show failed" if rc else "")
    return [
        service_row(
            unit,
            SERVICE_OWNERS[unit] or "pve",
            values.get(unit, {}),
            query_error,
        )
        for unit in units
    ]


NODES_INTEGRATION_PATH = Path("/usr/share/perl5/PVE/API2/Nodes.pm")


def api_integration_report() -> dict[str, Any]:
    """Check that Nodes.pm registers the toolkit node API exactly once.

    The toolkit API lives at /nodes/{node}/toolkit. It is added to the
    PVE node API by one marked block inside Nodes.pm.
    """
    import integration
    try:
        text = NODES_INTEGRATION_PATH.read_text()
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    count = text.count(integration.NODES_BEGIN)
    ok = count == 1 and "path => 'toolkit'" in text
    return {
        "ok": ok, "marker_count": count,
        "error": "" if ok else "toolkit node API is not registered in Nodes.pm",
    }


QEMU_INTEGRATION_PATH = Path("/usr/share/perl5/PVE/API2/Qemu.pm")


def _backup_guard_valid(integration) -> bool:
    """Return True when vzdump refuses backups of Virtual NVMe VMs.

    The guard is one marked block in PVE/VZDump/QemuServer.pm.
    """
    try:
        text = integration.VZDUMP.read_text()
    except OSError:
        return False
    return integration.vzdump_guard_valid(text)


def qemu_integration_report() -> dict[str, Any]:
    """Check every pre-start/native marker and its native method placement."""
    import integration
    try:
        text = QEMU_INTEGRATION_PATH.read_text()
    except OSError as exc:
        return {"ok": False, "error": str(exc), "guards": {}}
    guards = {action: integration.native_guard_valid(text, action) for action in integration.NATIVE_GUARDS}
    pre_start = integration.pre_start_valid(text)
    backup = _backup_guard_valid(integration)
    ok = pre_start and backup and all(guards.values())
    return {"ok": ok, "pre_start": bool(pre_start), "backup_guard": backup,
            "guards": guards,
            "error": "" if ok else "VM pre-start/native operation integration markers are missing or misplaced"}


def pve_api_report() -> dict[str, Any]:
    """Check Proxmox availability without recursive pvesh inside API workers."""
    if _embedded_api():
        version = package_version("pve-manager") or ""
        return {"available": bool(version), "version": version,
                "probe": "dpkg", "error": "" if version else "pve-manager unavailable"}
    rc, stdout, stderr = pvesh_get("/version", 15, 3)
    version = ""
    if rc == 0 and stdout:
        try:
            payload = json.loads(stdout)
            if isinstance(payload, dict):
                version = str(payload.get("version") or payload.get("release") or "")
        except json.JSONDecodeError:
            pass
    return {"available": rc == 0, "version": version, "probe": "pvesh",
            "error": "" if rc == 0 else (stderr or "pvesh /version failed")}








def storage_provisioning_report() -> dict[str, Any]:
    """Read-only native LVM devices-file policy; no provisioning operations."""
    rc, stdout, stderr = run(['lvmconfig', '--type', 'full', 'devices/use_devicesfile'], 6)
    match = re.search(r'\buse_devicesfile\s*=\s*([01])\b', stdout)
    enabled = match.group(1) == '1' if rc == 0 and match else None
    return {'devicesfile_enabled': enabled,
            'devicesfile_present': Path('/etc/lvm/devices/system.devices').is_file(),
            'lvmdevices_available': bool(shutil.which('lvmdevices')),
            'lvmconfig_error': '' if rc == 0 and match else (stderr or 'LVM devices-file policy unavailable')}


def _service_counts(report: dict[str, Any]) -> tuple[int, int]:
    """Учесть недоступные обязательные службы и предупреждения транспорта."""
    levels = [service_severity(row) for row in report["services"]]
    return levels.count("error"), levels.count("warning")


def _storage_warning_count(report: dict[str, Any], configured: set[str]) -> int:
    """Count observed LVM policy issues, not absent inventory as healthy."""
    if 'initiator' not in configured:
        return 0
    provisioning = report.get('storage_provisioning') or {}
    warnings = int(not provisioning or bool(provisioning.get('lvmconfig_error')))
    if provisioning.get('devicesfile_enabled') and not provisioning.get('lvmdevices_available'):
        warnings += 1
    return warnings


HELP_ROOT = "/usr/share/doc/pve-toolkit-core/operations/troubleshooting.md"


def failure_help(failure_id: str) -> str:
    """Return a stable troubleshooting documentation pointer for one failure."""
    if failure_id.startswith("package:"):
        return f"{HELP_ROOT}#package-and-dpkg-state"
    if failure_id.startswith("service:"):
        return f"{HELP_ROOT}#failed-services"
    sections = {
        "pve-api": "pve-api", "pve-api-integration": "pve-integration",
        "pve-qemu-integration": "pve-integration", "platform": "platform-compatibility",
        "virtual-nvme-version": "virtual-nvme", "timesync-task-api": "time-sync-task-api",
    }
    return f"{HELP_ROOT}#{sections.get(failure_id, 'suite-doctor')}"

def _package_failures(report: dict[str, Any], configured: set[str]) -> list:
    """Объяснить незавершённую установку обязательных пакетов."""
    failures = []
    if "core" not in configured:
        failures.append(
            {
                "id": "package:core",
                "message": "pve-toolkit-core is not configured",
            }
        )
    for row in report["packages"]:
        if row.get("pending_version"):
            state = row.get("dpkg_status") or "unknown"
            failures.append(
                {
                    "id": f"package:{row['id']}",
                    "message": f"{row['package']} has unfinished dpkg state: {state}",
                }
            )
    return failures


def _integration_failures(report: dict[str, Any]) -> list:
    """Проверить доступность PVE и целостность интеграции Suite."""
    checks = (
        ("api", "available", "pve-api", "pvesh /version failed", True),
        (
            "api_integration",
            "ok",
            "pve-api-integration",
            "Suite node API registration is invalid",
            True,
        ),
        (
            "qemu_integration",
            "ok",
            "pve-qemu-integration",
            "VM native guards are invalid",
            False,
        ),
    )
    failures = []
    for field, flag, name, message, required in checks:
        value = report.get(field)
        if not required and value is None:
            continue
        value = value or {}
        if not value.get(flag):
            failures.append(
                {"id": name, "message": str(value.get("error") or message)}
            )
    failures.extend(
        {"id": "platform", "message": str(message)}
        for message in (report.get("platform") or {}).get("errors") or []
    )
    return failures


def _component_failures(report: dict[str, Any], configured: set[str]) -> list:
    """Сопоставить версии компонентов и проверить регистрацию Time Sync."""
    versions = report.get("component_versions") or {}
    checks = (
        (
            "virtual-nvme",
            "virtual-nvme-version",
            "Virtual NVMe version mismatch",
        ),
    )
    failures = []
    for key, name, message in checks:
        value = versions.get(key)
        if value and not value.get("ok"):
            failures.append(
                {"id": name, "message": str(value.get("error") or message)}
            )
    timesync = report.get("timesync_task_api")
    if (
        "timesync" in configured
        and timesync is not None
        and not timesync.get("ok")
    ):
        failures.append(
            {
                "id": "timesync-task-api",
                "message": str(
                    timesync.get("error") or "Time Sync task API unavailable"
                ),
            }
        )
    return failures


def failure_details(report: dict[str, Any]) -> list[dict[str, str]]:
    """Собрать причины отказа одинаково для установщика и команды doctor."""
    configured = {row["id"] for row in report["packages"] if row["configured"]}
    failures = _package_failures(report, configured)
    failures.extend(_integration_failures(report))
    failures.extend(_component_failures(report, configured))
    failures.extend(service_failures(report.get("services") or []))
    for failure in failures:
        failure["help"] = failure_help(failure["id"])
    return failures


def summarize(report: dict[str, Any]) -> dict[str, int | bool]:
    """Calculate error and warning totals without hiding individual failures."""
    configured = {row["id"] for row in report["packages"] if row["configured"]}
    failures = failure_details(report)
    _, warnings = _service_counts(report)
    warnings += _storage_warning_count(report, configured)
    warnings += len((report.get("qa_support") or {}).get("warnings") or [])
    return {
        "ok": not failures, "errors": len(failures), "warnings": warnings,
        "configured_packages": len(configured),
    }


def _measure(callable_) -> tuple[Any, float]:
    """Run one diagnostic callable and return its elapsed milliseconds."""
    started = time.monotonic()
    value = callable_()
    return value, round((time.monotonic() - started) * 1000, 1)


def _diagnostic_tasks(
    packages: list[dict[str, Any]], installed: set[str], node: str
) -> dict[str, Any]:
    """Build independent extended doctor probes for the configured modules."""
    tasks: dict[str, Any] = {"qa_support": qa_support_report}
    vnv = next((row["version"] for row in packages
                if row["id"] == "virtual-nvme" and row["configured"]), "")
    if vnv:
        tasks["virtual-nvme"] = lambda: virtual_nvme_versions(vnv, node)
    if "timesync" in installed:
        tasks["timesync_task_api"] = timesync_task_api_report
    if 'initiator' in installed:
        tasks['storage_provisioning'] = storage_provisioning_report
    return tasks


def _run_diagnostic_tasks(tasks: dict[str, Any]) -> tuple[dict[str, Any], dict[str, float]]:
    """Run independent embedded probes concurrently, standalone probes serially."""
    if not tasks:
        return {}, {}
    if not _embedded_api():
        measured = {name: _measure(callable_) for name, callable_ in tasks.items()}
    else:
        workers = min(5, len(tasks))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_measure, callable_): name for name, callable_ in tasks.items()}
            measured = {futures[future]: future.result() for future in as_completed(futures)}
    values = {name: item[0] for name, item in measured.items()}
    timings = {name: item[1] for name, item in measured.items()}
    return values, timings


def _merge_extended(report: dict[str, Any], values: dict[str, Any]) -> None:
    """Merge extended probe values into their stable doctor response sections."""
    components = report["component_versions"]
    for name in ("virtual-nvme",):
        if name in values:
            components[name] = values[name]
    for name in ("storage_provisioning", "timesync_task_api", "qa_support"):
        if name in values:
            report[name] = values[name]


def local_report() -> dict[str, Any]:
    """Build the local node report with bounded, self-profiled read-only probes."""
    total_started = time.monotonic()
    packages, package_ms = _measure(package_report)
    installed = {row["id"] for row in packages if row["configured"]}
    services, service_ms = _measure(lambda: service_report(installed))
    api, api_ms = _measure(pve_api_report)
    # Keep the two results apart: "api" holds the pvesh /version probe and
    # "api_integration" the Nodes.pm registration check. Both are checked.
    integration, integration_ms = _measure(api_integration_report)
    qemu, qemu_ms = _measure(qemu_integration_report)
    platform, platform_ms = _measure(lambda: {**host_report(), "errors": validate_build_host()})
    node = socket.gethostname().split(".")[0]
    report: dict[str, Any] = {
        "ok": True, "scope": "local", "node": node, "generated_utc": utc_now(),
        "suite_version": SUITE_VERSION, "core_version": CORE_VERSION,
        "packages": packages, "services": services, "api": api,
        "api_integration": integration, "qemu_integration": qemu, "platform": platform, "component_versions": {},
    }
    tasks = _diagnostic_tasks(packages, installed, node)
    values, timings = _run_diagnostic_tasks(tasks)
    _merge_extended(report, values)
    timings.update({"packages": package_ms, "services": service_ms, "api": api_ms,
                    "api_integration": integration_ms, "qemu_integration": qemu_ms, "platform": platform_ms})
    report["failures"] = failure_details(report)
    report["summary"] = summarize(report)
    report["ok"] = bool(report["summary"]["ok"])
    timings["total"] = round((time.monotonic() - total_started) * 1000, 1)
    report["timings_ms"] = timings
    return report


def parse_json(stdout: str) -> Any:
    """Decode pvesh JSON, accepting a wrapped data property."""
    payload = json.loads(stdout)
    if isinstance(payload, dict) and "data" in payload:
        return payload["data"]
    return payload


def cluster_nodes() -> list[str]:
    """Return all Proxmox node names visible to pvesh."""
    rc, stdout, stderr = pvesh_get("/nodes", 15, 3)
    if rc != 0:
        raise RuntimeError(stderr or "unable to list Proxmox nodes")
    rows = parse_json(stdout)
    if not isinstance(rows, list):
        raise RuntimeError("unexpected /nodes response")
    return sorted(str(row.get("node")) for row in rows if row.get("node"))


def remote_doctor(node: str) -> dict[str, Any]:
    """Call the node-proxied doctor endpoint and preserve errors per node."""
    path = f"/nodes/{node}/toolkit/doctor"
    rc, stdout, stderr = pvesh_get(path, 20, 3)
    if rc != 0:
        return {
            "ok": False,
            "scope": "local",
            "node": node,
            "api": {
                "available": False,
                "error": stderr or "suite doctor API unavailable",
            },
            "packages": [],
            "services": [],
            "summary": {
                "ok": False,
                "errors": 1,
                "warnings": 0,
                "configured_packages": 0,
            },
        }
    try:
        result = parse_json(stdout)
    except (json.JSONDecodeError, TypeError) as exc:
        return {
            "ok": False,
            "node": node,
            "error": f"invalid doctor response: {exc}",
        }
    return checked_node_report(result, node)


def _cluster_version_summary(nodes: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize real version skew separately from expected PVE flavor suffixes."""
    core_versions = sorted({str(node.get("core_version", "")) for node in nodes if node.get("core_version")})
    package_versions: dict[str, set[str]] = {}
    for node in nodes:
        for package in node.get("packages", []):
            if package.get("configured") and package.get("package"):
                package_versions.setdefault(str(package["package"]), set()).add(str(package.get("version") or ""))
    serialized = {name: sorted(v for v in versions if v) for name, versions in sorted(package_versions.items())}
    mixed, flavor_only = [], []
    for name, versions in serialized.items():
        if len(versions) > 1:
            target = flavor_only if len({_base_flavor_version(v) for v in versions}) == 1 else mixed
            target.append(name)
    flavors = sorted({str((node.get("platform") or {}).get("flavor", ""))
                      for node in nodes if (node.get("platform") or {}).get("flavor")})
    return {
        "mixed_core_versions": len(core_versions) > 1, "core_versions": core_versions,
        "mixed_package_versions": bool(mixed), "mixed_packages": mixed,
        "flavor_only_packages": flavor_only, "mixed_pve_flavors": len(flavors) > 1,
        "pve_flavors": flavors, "package_versions": serialized,
    }


def cluster_report() -> dict[str, Any]:
    """Collect node reports without converting one node failure into a global omission."""
    nodes = [remote_doctor(name) for name in cluster_nodes()]
    if not nodes:
        raise RuntimeError(
            "Cluster node inventory is empty; health is unknown"
        )
    errors = sum(int(not node.get("ok", False)) for node in nodes)
    versions = _cluster_version_summary(nodes)
    summary = {
        "ok": errors == 0,
        "nodes": len(nodes),
        "failed_nodes": errors,
        "warnings": (
            len(versions["mixed_packages"])
            + sum(node_warning_count(node) for node in nodes)
        ),
        **versions,
    }
    return {
        "ok": errors == 0,
        "scope": "cluster",
        "generated_utc": utc_now(),
        "suite_version": SUITE_VERSION,
        "nodes": nodes,
        "summary": summary,
    }







def _prometheus_escape(value: Any) -> str:
    """Escape one Prometheus label value."""
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def prometheus_text(report: dict[str, Any]) -> str:
    """Render stable Prometheus textfile metrics for a doctor report."""
    summary = report.get("summary") or {}
    errors = int(summary.get("errors", summary.get("failed_nodes", 0)) or 0)
    warnings = int(summary.get("warnings", 0) or 0)
    lines = [
        f"pve_toolkit_pve_suite_doctor_ok {1 if report.get('ok') else 0}",
        f"pve_toolkit_pve_suite_doctor_errors {errors}",
        f"pve_toolkit_pve_suite_doctor_warnings {warnings}",
    ]
    for row in report.get("packages") or []:
        module = _prometheus_escape(row.get("id", "unknown"))
        value = 1 if row.get("configured") else 0
        lines.append(f'pve_toolkit_pve_suite_package_configured{{module="{module}"}} {value}')
    for row in report.get("services") or []:
        unit = _prometheus_escape(row.get("unit", "unknown"))
        up = row.get("active_state") == "active" and row.get("result") != "failed"
        lines.append(f'pve_toolkit_pve_suite_service_up{{unit="{unit}"}} {1 if up else 0}')
    return "\n".join(lines) + "\n"


def write_prometheus(path: str | Path, report: dict[str, Any]) -> Path:
    """Atomically write a Prometheus textfile on the target filesystem."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(prometheus_text(report))
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return target

def build_parser() -> argparse.ArgumentParser:
    """Create CLI parser."""
    parser = argparse.ArgumentParser(prog="pve-toolkit-doctor", description=__doc__)
    parser.add_argument("scope", nargs="?", choices=("local", "cluster"), default="local")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    parser.add_argument("--prometheus", metavar="PATH", help="Atomically write Prometheus textfile metrics")
    parser.add_argument("--always-zero", action="store_true", help=argparse.SUPPRESS)
    return parser


def print_human(report: dict[str, Any]) -> None:
    """Print a compact operator-oriented summary."""
    if report.get("scope") == "cluster":
        summary = report.get("summary", {})
        print(f"PVE Toolkit {report.get('suite_version')} cluster doctor")
        print(f"nodes={summary.get('nodes', 0)} failed={summary.get('failed_nodes', 0)} mixed_core_versions={summary.get('mixed_core_versions', False)} mixed_package_versions={summary.get('mixed_package_versions', False)}")
        if summary.get("mixed_packages"):
            print("version skew: " + ", ".join(summary["mixed_packages"]))
        for node in report.get("nodes", []):
            state = "OK" if node.get("ok") else "ERROR"
            print(f"{node.get('node', '?')}: {state} core={node.get('core_version', 'unavailable')}")
        return
    summary = report.get("summary", {})
    print(f"PVE Toolkit {report.get('suite_version')} doctor: {report.get('node')}")
    print(f"status={'OK' if report.get('ok') else 'ERROR'} errors={summary.get('errors', 0)} warnings={summary.get('warnings', 0)} api={report.get('api', {}).get('available', False)}")
    for row in report.get("packages", []):
        if row.get("configured"):
            print(f"package {row['package']}: {row['version']}")
    for failure in report.get("failures", []):
        print(f"ERROR {failure.get('id', 'unknown')}: {failure.get('message', 'failed')}")


def main() -> int:
    """Run local or cluster diagnostics."""
    args = build_parser().parse_args()
    try:
        report = cluster_report() if args.scope == "cluster" else local_report()
    except Exception as exc:  # CLI must return a structured diagnostic on discovery failure.
        report = {"ok": False, "scope": args.scope, "generated_utc": utc_now(), "error": str(exc)}
    prometheus_error = ""
    if args.prometheus:
        try:
            write_prometheus(args.prometheus, report)
        except OSError as exc:
            prometheus_error = str(exc)
            print(f"Prometheus export failed: {exc}", file=sys.stderr)
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        print_human(report)
    successful = bool(report.get("ok")) and not prometheus_error
    return 0 if args.always_zero or successful else 1


if __name__ == "__main__":
    raise SystemExit(main())
