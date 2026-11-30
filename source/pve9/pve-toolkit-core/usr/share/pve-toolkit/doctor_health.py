"""Оценка служб и ответов узлов без изменения настроек системы."""

from __future__ import annotations

from typing import Any

from loguru import logger

ONESHOT_UNITS = {
    "pve-toolkit-sriov-restore.service",
    "pve-toolkit-vnvme-activate.service",
}
TRANSPORT_UNITS = {
    "iscsid.service",
    "open-iscsi.service",
    "multipathd.service",
}


def _state_reason(unit: str, state: dict[str, str]) -> str:
    """Объяснить, почему служба не считается исправной."""
    if not state or state.get("LoadState") in {None, "unknown"}:
        return "Service state is unavailable; repeat the read-only check."
    if state.get("LoadState") != "loaded":
        return "Service is not loaded: " + state.get("LoadState", "unknown")
    active = state.get("ActiveState", "unknown")
    result = state.get("Result", "unknown")
    if active == "failed" or result not in {"success", ""}:
        return f"Service reported {active}/{result}; inspect its journal."
    allowed = {"active", "inactive"} if unit in ONESHOT_UNITS else {"active"}
    if unit in TRANSPORT_UNITS:
        allowed = {"active", "inactive"}
    if active not in allowed:
        return f"Required service is not active: {active}."
    if unit not in ONESHOT_UNITS | TRANSPORT_UNITS:
        if state.get("SubState") != "running":
            return "Required daemon is not running: " + state.get(
                "SubState", "unknown"
            )
    return ""


def service_row(
    unit: str, owner: str, state: dict[str, str], query_error: str = ""
) -> dict[str, Any]:
    """Сохранить наблюдаемое состояние и отдельную оценку важности."""
    advisory = unit in TRANSPORT_UNITS
    reason = _state_reason(unit, state)
    optional_missing = advisory and state.get("LoadState") == "not-found"
    if optional_missing:
        reason = "Optional transport service is not installed."
    severity = "info" if not reason or optional_missing else "error"
    if advisory and reason and not optional_missing:
        severity = "warning"
    if query_error and not state:
        reason = "Service state is unavailable: " + query_error
    return {
        "unit": unit,
        "owner": owner,
        "load_state": state.get("LoadState", "unknown"),
        "active_state": state.get("ActiveState", "unknown"),
        "sub_state": state.get("SubState", "unknown"),
        "result": state.get("Result", "unknown"),
        "ok": severity == "info",
        "severity": severity,
        "error": reason,
        "advisory": advisory,
        "connectivity_verified": False,
    }


def service_severity(row: dict[str, Any]) -> str:
    """Поддержать новые строки и прежние ответы диагностических служб."""
    severity = row.get("severity")
    if severity in {"info", "warning", "error"}:
        return severity
    state = {
        "LoadState": row.get("load_state", "unknown"),
        "ActiveState": row.get("active_state", "unknown"),
        "SubState": row.get("sub_state", "unknown"),
        "Result": row.get("result", "unknown"),
    }
    return service_row(row.get("unit", ""), "", state)["severity"]


def service_failures(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Вернуть обязательные службы, мешающие нормальной работе Suite."""
    failures = []
    for row in rows:
        if service_severity(row) != "error":
            continue
        state = f"{row.get('active_state', 'unknown')}/{row.get('result', 'unknown')}"
        failures.append(
            {
                "id": "service:" + row.get("unit", "?"),
                "message": row.get("error") or f"systemd state is {state}",
            }
        )
    return failures


def _valid_summary(summary: Any, ok: bool) -> bool:
    """Не принимать строки и отрицательные числа вместо счётчиков."""
    if not isinstance(summary, dict):
        return False
    if "ok" in summary and (
        type(summary["ok"]) is not bool or summary["ok"] != ok
    ):
        return False
    counts_valid = all(
        type(summary.get(key, 0)) is int and summary.get(key, 0) >= 0
        for key in ("errors", "warnings")
    )
    return counts_valid and (not ok or summary.get("errors", 0) == 0)


def valid_node_report(value: Any, node: str) -> bool:
    """Проверить имя узла и поля, используемые в общей сводке."""
    if not isinstance(value, dict) or value.get("node") != node:
        return False
    if type(value.get("ok")) is not bool:
        return False
    if not _valid_summary(value.get("summary", {}), value["ok"]):
        return False
    if not isinstance(value.get("platform", {}), dict):
        return False
    if not isinstance(value.get("core_version", ""), str):
        return False
    for field in ("packages", "services"):
        rows = value.get(field, [])
        if not isinstance(rows, list) or any(
            not isinstance(row, dict) for row in rows
        ):
            return False
    return True


def checked_node_report(value: Any, node: str) -> dict[str, Any]:
    """Оставить ошибку у нужного узла вместо принятия чужого ответа."""
    if valid_node_report(value, node):
        return value
    # Содержимое ответа не пишем в журнал: оно может содержать учётные данные.
    logger.warning("Непроверенный ответ диагностики узла {}", node)
    return {
        "ok": False,
        "node": node,
        "scope": "local",
        "state": "unknown",
        "error": "Doctor response has an invalid node identity or schema.",
        "packages": [],
        "services": [],
        "summary": {"ok": False, "errors": 1, "warnings": 0},
    }


def node_warning_count(node: dict[str, Any]) -> int:
    """Не терять предупреждения отдельного узла в кластерной сводке."""
    value = (node.get("summary") or {}).get("warnings", 0)
    return value if type(value) is int and value >= 0 else 0
