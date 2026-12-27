"""REST route handling for the standalone Proxmox Time Sync plugin."""

from __future__ import annotations

import socket
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from loguru import logger

from .. import __api_version__, __engine_version__, __version__
from ..audit_log import event as audit_event, operation as audit_operation
from ..capabilities import inspect_capabilities
from ..guest_time import vm_execution_scope, qga_readiness, configure_vm, disable_vm, inspect_vm, list_vms
from ..host_time import configure_sources, inspect_host
from ..pve_auth import AuthUser, authorize, authorize_vm
from ..system import CommandError, run

# The overview asks for this report every 30 seconds. The native API has just
# checked the same privileges (access level "node-read"), and a second check
# starts pvesh, which costs about two seconds of CPU time on the node.
CHECKED_BY_NATIVE_API = {("GET", "/host")}


class ApiError(Exception):
    """Expected API error with HTTP status."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class ApiApplication:
    """Node-scoped API for host and guest time synchronization."""

    def __init__(self) -> None:
        self.node = socket.gethostname().split(".")[0]

    def dispatch(self, method: str, path: str, body: dict, user: AuthUser):
        """Admit external observations only; active work uses a native task."""
        route_node, route, query = self._parse_route(path)
        self.require_observation(method, route, query)
        return self._dispatch_authorized(method, route_node, route, body, query, user)

    @staticmethod
    def require_observation(method: str, route: str, query: dict) -> None:
        """Reject external mutation and bulk guest execution before proxying."""
        if route == '/support/bundle' or route.startswith('/support/bundle/'):
            raise ApiError(409, 'Support archive admission is held.')
        if route == '/logs' or route.startswith('/logs/'):
            raise ApiError(409, 'Use native PVE journal or task logs.')
        if method != 'GET' or (route == '/vms' and 'inspect' in query
                               and query['inspect'] != ['0']):
            raise ApiError(409, 'Native Time Sync task required.')

    def dispatch_task(self, action: str, vmid: str, body: dict, user: AuthUser):
        """Execute only a fixed action from the trusted local worker entry point."""
        from ..task_runner import ACTIONS
        if action not in ACTIONS:
            raise ApiError(400, 'Unsupported native task action.')
        method, path = ACTIONS[action]
        route_node, route, query = self._parse_route(
            '/api/nodes/' + self.node + '/v1' + path.format(vmid=vmid))
        return self._dispatch_authorized(method, route_node, route, body, query, user)

    def _dispatch_authorized(self, method, route_node, route, body, query, user):
        """Share current authorization checks without sharing external admission."""
        if route_node != self.node:
            raise ApiError(409, f"Request belongs to node {route_node}.")
        if ((method, route) not in CHECKED_BY_NATIVE_API
                and not authorize(user, route_node, self._write_required(method, route))):
            raise ApiError(403, "Insufficient Proxmox node privileges.")
        try:
            return self._dispatch_local(method, route, body, query, user)
        except FileNotFoundError as exc:
            raise ApiError(404, str(exc)) from exc
        except (ValueError, RuntimeError) as exc:
            raise ApiError(400, str(exc)) from exc

    def _dispatch_local(self, method: str, route: str, body: dict, query: dict, user: AuthUser):
        if method == 'GET' and route.startswith('/tasks/'):
            from ..task_runner import get_result
            if (not re.fullmatch(r'/tasks/[a-f0-9]{64}', route)
                    or set(query) != {'upid'} or len(query['upid']) != 1):
                raise ApiError(400, 'Exact native task identity required')
            return 200, get_result(self, route.split('/')[-1], user, query['upid'][0])

        if method == "GET" and route == "/status":
            return 200, {"data": self._status()}
        if method == "GET" and route == "/capabilities":
            return 200, {"data": inspect_capabilities()}
        if method == "GET" and route == "/host":
            return 200, {"data": {**inspect_host(), "node": self.node}}
        if method == "POST" and route == "/host/configure":
            return 200, {"data": self._configure_host(body, user)}
        if method == "GET" and route == "/vms":
            return 200, {"data": self._list_vms(query, user)}
        return self._vm_action(method, route, body, user)

    def _configure_host(self, body: dict, user: AuthUser) -> dict:
        clean = self._schema_body(body, {"sources", "prefer_first"})
        sources = clean.get("sources") or []
        with audit_operation(
            "host.configure", user=user.userid, node=self.node, source_count=len(sources)
        ):
            result = configure_sources(sources, bool(clean.get("prefer_first", True)))
        logger.info("host chrony configuration updated node={} sources={}", self.node, len(sources))
        return result

    def _list_vms(self, query: dict, user: AuthUser) -> list[dict]:
        cache = {}
        inspect = self._query_bool(query, "inspect", False)
        def inventory():
            return list_vms(self.node, inspect_guests=inspect,
                            vm_authorizer=lambda vmid: authorize_vm(user, vmid, False, guest=False, cache=cache),
                            guest_authorizer=lambda vmid: authorize_vm(user, vmid, False, cache=cache))
        if not inspect:
            return inventory()
        with audit_operation("vms.inspect-all", user=user.userid, node=self.node) as context:
            data = inventory()
            self._inspection_counts(context, data)
        return data

    @staticmethod
    def _inspection_counts(context: dict, data: list[dict]) -> None:
        context["vm_count"] = len(data)
        context["unavailable"] = sum(1 for item in data if item.get("inspection_error"))
        context["configured"] = sum(1 for item in data if item.get("configured"))
        context["healthy"] = sum(1 for item in data if item.get("sync_healthy"))
        context["skipped"] = sum(
            1 for item in data
            if item.get("time_state") in {"Unsupported OS", "Stopped (host only)", "QGA not configured"}
        )

    def _vm_action(self, method: str, route: str, body: dict, user: AuthUser):
        vmid, requested_action = self._vm_route(route)
        if method == "GET" and requested_action == "readiness":
            if not authorize_vm(user, vmid, False, guest=False):
                raise ApiError(403, "Insufficient Proxmox VM inventory privileges.")
            row = self._local_vm(vmid)
            qga = qga_readiness(row, permitted=authorize_vm(user, vmid, False))
            self._require_same_vm(vmid, row)
            return 200, {"data": {"schema": 1, "node": self.node, "vmid": vmid,
                "read_only": True, "execution_rechecks_permissions": True, "vm": row, "qga": qga,
                "actions": {"inspect": authorize_vm(user, vmid, False),
                    "configure": False,
                    "host_config": False,
                    "disable": False}}}
        if not authorize_vm(user, vmid, requested_action != "inspect"):
            raise ApiError(403, "Insufficient Proxmox VM privileges.")
        if method == "POST" and requested_action in {"configure", "disable"}:
            raise ApiError(409, "Guest time configuration ownership is not qualified.")
        if method == "POST" and requested_action == "inspect":
            row = self._local_vm(vmid)
            if row.get("status") not in {"running", "stopped"}:
                raise ApiError(409, "VM state is unknown or paused. Refresh before changing configuration.")
            qga = qga_readiness(row, permitted=True)
            # Ping can take time: recheck authority/ownership before any host or guest change.
            if not authorize(user, self.node, False) or not authorize_vm(user, vmid, requested_action != "inspect"):
                raise ApiError(403, "VM action privilege changed during readiness check.")
            self._require_same_vm(vmid, row)
            if row.get("status") == "running" and qga["ready"] is not True:
                raise ApiError(409, "QEMU Guest Agent is not ready: " + qga["reason"])
        if method == "POST" and requested_action == "inspect":
            self._schema_body(body, set())
            with vm_execution_scope(lambda target, host: self._guard_vm_execution(
                    vmid, target, user, requested_action != "inspect", host, row.get("status"))):
                return 200, {"data": self._inspect_vm(vmid, user)}
        if method == "POST" and requested_action == "configure":
            with vm_execution_scope(lambda target, host: self._guard_vm_execution(
                    vmid, target, user, requested_action != "inspect", host, row.get("status"))):
                return 200, {"data": self._configure_vm(vmid, body, user)}
        if method == "POST" and requested_action == "disable":
            self._schema_body(body, set())
            with vm_execution_scope(lambda target, host: self._guard_vm_execution(
                    vmid, target, user, requested_action != "inspect", host, row.get("status"))):
                return 200, {"data": self._disable_vm(vmid, user)}
        raise ApiError(404, "Time Sync API route not found.")

    def _local_vm(self, vmid: int) -> dict:
        """Recheck current node ownership, including in queued native workers."""
        rows = list_vms(self.node, inspect_guests=False, allowed_vmids={vmid})
        if len(rows) != 1 or rows[0].get("vmid") != vmid:
            raise ApiError(409, "VM is no longer present on the selected node. Refresh inventory.")
        return rows[0]

    def _guard_vm_execution(self, expected, target, user, write, host_config, status):
        if target != expected or not authorize(user, self.node, False) or not authorize_vm(user, expected, write):
            raise ApiError(403, "VM time synchronization privileges were revoked.")
        if host_config and not authorize(user, self.node, True):
            raise ApiError(403, "Changing VMClock QEMU arguments requires node Sys.Modify.")
        if self._local_vm(expected).get("status") != status:
            raise ApiError(409, "VM moved or changed state before command execution.")

    def _require_same_vm(self, vmid: int, observed: dict) -> None:
        fresh = self._local_vm(vmid)
        keys = ("status", "linux", "agent_configured", "vmclock_configured", "vmclock_host_supported")
        if any(fresh.get(key) != observed.get(key) for key in keys):
            raise ApiError(409, "VM state changed during QGA check. Refresh and retry.")

    def _inspect_vm(self, vmid: int, user: AuthUser) -> dict:
        data = inspect_vm(vmid)
        audit_event(
            "INFO", "vm.inspect", user=user.userid, vmid=vmid,
            status="success", selected_mode=data.get("selected_mode", ""),
            time_state=data.get("time_state", ""), sync_healthy=data.get("sync_healthy", False),
        )
        return data

    def _configure_vm(self, vmid: int, body: dict, user: AuthUser) -> dict:
        clean = self._schema_body(body, {"mode", "phc_device", "install_chrony"})
        mode = str(clean.get("mode") or "auto")
        phc_device = str(clean.get("phc_device") or "")
        logger.info("vm time configuration requested vmid={} mode={}", vmid, mode)
        with audit_operation(
            "vm.configure", user=user.userid, vmid=vmid, mode=mode, phc_device=phc_device
        ) as context:
            data = configure_vm(vmid, bool(clean.get("install_chrony", True)), mode, phc_device)
            self._configure_context(context, data)
        return data

    @staticmethod
    def _configure_context(context: dict, data: dict) -> None:
        for key in (
            "selected_mode", "time_state", "sync_healthy", "settle_attempts",
            "chrony_service_result",
        ):
            context[key] = data.get(key, "" if key != "sync_healthy" else False)

    def _disable_vm(self, vmid: int, user: AuthUser) -> dict:
        logger.info("vm time configuration disabled vmid={}", vmid)
        with audit_operation("vm.disable", user=user.userid, vmid=vmid):
            return disable_vm(vmid)

    def _status(self) -> dict:
        host = inspect_host()
        caps = inspect_capabilities()
        return {
            "node": self.node, "version": __version__, "package_version": self._package_version(),
            "api_version": __api_version__, "engine_version": __engine_version__,
            "module_path": str(Path(__file__).resolve().parents[1]),
            "chrony_active": host["chrony_active"], "ntp_synchronized": host["ntp_synchronized"],
            "observation_errors": host["observation_errors"],
            "reference_id": host["tracking_fields"].get("reference_id", ""),
            "stratum": host["tracking_fields"].get("stratum", ""),
            "last_offset": host["tracking_fields"].get("last_offset", ""),
            "leap_status": host["tracking_fields"].get("leap_status", ""),
            "vmclock_supported": caps["vmclock_supported"],
            "hardware_phc_count": len(caps["hardware_phcs"]), "hardware_phcs": caps["hardware_phcs"],
        }


    @staticmethod
    def _write_required(method: str, route: str) -> bool:
        """Treat diagnostics POSTs as read-only for Proxmox ACL purposes."""
        if method == "GET":
            return False
        if route.endswith("/inspect") or re.fullmatch(r"/vms/[1-9][0-9]*/(?:configure|disable)", route):
            return False
        return True

    @staticmethod
    def _schema_body(body: dict, allowed: set[str]) -> dict:
        if not isinstance(body, dict):
            raise ValueError("JSON body must be an object.")
        unknown = sorted(set(body) - allowed)
        if unknown:
            raise ValueError(f"Unsupported request fields: {', '.join(unknown)}")
        return {key: body[key] for key in allowed if key in body}

    @staticmethod
    def _parse_route(path: str) -> tuple[str, str, dict]:
        parsed = urlsplit(path)
        parts = parsed.path.strip("/").split("/")
        if len(parts) < 5 or parts[:2] != ["api", "nodes"] or parts[3] != "v1":
            raise ApiError(404, "Invalid node API route.")
        return parts[2], "/" + "/".join(parts[4:]), parse_qs(parsed.query)

    @staticmethod
    def _vm_route(route: str) -> tuple[int, str]:
        parts = route.strip("/").split("/")
        if len(parts) != 3 or parts[0] != "vms":
            raise ApiError(404, "Time Sync API route not found.")
        try:
            return int(parts[1]), parts[2]
        except ValueError as exc:
            raise ApiError(400, "Invalid VMID.") from exc

    @staticmethod
    def _query(query: dict, name: str, default: str) -> str:
        values = query.get(name)
        return str(values[0]) if values else default

    @staticmethod
    def _package_version() -> str:
        try:
            result = run(["dpkg-query", "-W", "-f", "${Version}", "pve-toolkit-timesync"], timeout=5)
            return result.stdout.strip() or __version__
        except CommandError:
            return __version__

    @classmethod
    def _query_bool(cls, query: dict, name: str, default: bool) -> bool:
        value = cls._query(query, name, "1" if default else "0").lower()
        return value not in {"0", "false", "no", "off"}
