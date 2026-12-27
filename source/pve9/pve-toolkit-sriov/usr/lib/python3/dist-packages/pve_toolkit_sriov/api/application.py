"""Route handling separated from HTTP transport for easy unit testing."""

import socket
from urllib.parse import unquote
from dataclasses import asdict, replace

from ..boot_config import apply_boot_plan, build_boot_plan, inspect_boot_config
from ..backups import (create_snapshot, list_snapshots, restore_snapshot,
                       restore_plan, recovery_manifest_observation)
from ..cluster import cluster_nodes
from ..health import health_report
from ..hardware_cache import hardware_cache
from ..confirmation import ConfirmationStore
from ..executor import apply_plan
from ..writer_lock import ChangeRefused, mutation_lock, execution_scope
from ..firmware_status import (
    firmware_tool_info,
    install_mlxup,
    query_firmware_status,
    update_firmware_online,
)
from ..mellanox import card_diagnostics
from ..jobs import JobManager, JobObservationError
from ..models import AdapterPlan, AdapterRequest
from ..planner import build_plan, revalidate_runtime_plan
from ..preflight_core import (
    apply_preflight_repairs,
    detect_cpu_vendor,
    inspect_preflight,
    install_missing_packages,
)
from ..pve_auth import AuthUser, authorize, authorize_vm
from ..persisted_restore import (RestoreDrift, execute_restore,
                                 restore_plan as persisted_plan)
from ..restore_status import restore_attention
from ..reboot_state import reboot_state, manual_recovery_state
from ..vf_cache import vf_cache
from ..vm_vf import observed_vf_usage
from ..vm_assignment import (
    VmAssignmentError,
    apply_vm_vfs,
    plan_vm_vfs,
    vm_sriov_state,
)
from .. import __version__

# The overview asks for this report every 30 seconds. The native API has just
# checked the same privileges (access level "node-read"), and a second check
# starts pvesh, which costs about two seconds of CPU time on the node.
CHECKED_BY_NATIVE_API = {("GET", "/attention")}


class ApiError(Exception):
    """Expected HTTP-facing error with status code."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def require_current_diagnostics(route: str) -> None:
    """Refuse retired diagnostic routes before any access or forwarding."""
    if route in {"/support-bundle", "/support/bundle", "/support-bundles",
                 "/logs"} or route.startswith(("/support-bundles/", "/logs/")):
        raise ApiError(409, "Legacy SR-IOV diagnostics are retired.")


def require_reviewed_restore(route: str) -> None:
    """Refuse the legacy unreviewed backup-restore entry point."""
    if route == '/backups/restore':
        raise ApiError(409, 'Backup restore requires a fresh plan and confirmation.')


class ApiApplication:
    """SR-IOV REST application used by the loopback daemon."""

    def __init__(
        self,
        jobs: JobManager | None = None,
        confirmations: ConfirmationStore | None = None,
    ) -> None:
        self.jobs = jobs or JobManager()
        self.confirmations = confirmations or ConfirmationStore()
        self.node = socket.gethostname().split(".")[0]

    def dispatch(
        self,
        method: str,
        path: str,
        body: dict,
        user: AuthUser,
    ) -> tuple[int, dict]:
        """Dispatch one authenticated API request."""
        node, route = self._parse_path(path)
        require_current_diagnostics(route)
        require_reviewed_restore(route)
        write = method != "GET"
        if node != self.node:
            raise ApiError(
                409,
                f"Remote node '{node}' must be forwarded by the transport.",
            )
        if (method, route) not in CHECKED_BY_NATIVE_API and not authorize(user, node, write):
            raise ApiError(403, "Insufficient Proxmox node privileges.")
        vmid = _vm_route_vmid(route)
        if vmid is not None and not authorize_vm(user, vmid, write):
            raise ApiError(403, "Insufficient Proxmox VM privileges.")
        if method != "GET" and manual_recovery_state()['required'] and route not in {'/backups/restore/plan', '/backups/restore/apply', '/recovery/ack'}:
            raise ApiError(409, 'Manual recovery required; mutations blocked. Do not reboot.')
        if method == 'POST' and route == '/recovery/ack':
            raise ApiError(409, "Recovery acknowledgement held pending independent verification; markers retained.")
        try:
            return self._route(method, route, body, user)
        except JobObservationError as exc:
            raise ApiError(409, "Job state unavailable or capacity reached") from exc
        except (ChangeRefused, RestoreDrift) as exc:
            # Expected refusals with a clear reason, not errors of the service.
            raise ApiError(409, str(exc)) from exc

    def _recovery_status(self) -> dict:
        """Report aggregate recovery metadata, not permission to release evidence."""
        return {"node": self.node, "read_only": True,
                "job_admission": self.jobs.admission_observation(),
                "manual_recovery": manual_recovery_state(),
                "restore_evidence": recovery_manifest_observation(),
                "release_allowed": False}

    def _action_permitted(self, user: AuthUser, *, backup: bool = False) -> bool:
        """Combine current permissions and conservative admission observation."""
        recovery = manual_recovery_state()
        return bool(authorize(user, self.node, True)
                    and self.jobs.admission_observation()["changes_allowed"] is True
                    and (recovery.get("restore_allowed") is True if backup
                         else not recovery["required"]))

    def _route(self, method: str, route: str, body: dict, user: AuthUser) -> tuple[int, dict]:
        """Map a normalized route to a small read or write dispatcher."""
        if method == "GET" and route.startswith("/backups/") and route.endswith("/readiness") and route.count("/") == 3:
            backup_id = unquote(route.split("/")[2])
            return 200, {"data": {"schema": 1, "node": self.node, "read_only": True,
                "execution_rechecks_permissions": True, "scope": _snapshot_plan(backup_id),
                "actions": {"restore": self._action_permitted(user, backup=True)}}}
        if method == "GET" and route == "/restore/readiness":
            plan = persisted_plan(self.node)
            permitted = bool(self._action_permitted(user)
                and plan["rows"] and not any(row["blocked"] for row in plan["rows"]))
            return 200, {"data": {"schema": 1, "node": self.node, "read_only": True,
                "execution_rechecks_permissions": True, "scope": plan,
                "recovery_required": bool(manual_recovery_state()["required"]), "actions": {"restore": permitted}}}
        if method == "GET" and route == "/backups/readiness":
            return 200, {"data": {"schema": 1, "node": self.node, "read_only": True,
                "execution_rechecks_permissions": True, "rows": list_snapshots(),
                "actions": {"restore": self._action_permitted(user, backup=True)},
                "recovery_required": bool(manual_recovery_state()["required"])}}
        if method == "GET" and route == "/preflight/readiness":
            return self._host_readiness(user)
        if method == "GET" and route.startswith("/adapters/") and route.endswith("/readiness"):
            return self._adapter_readiness(route, user)
        if method == "GET" and _is_vm_sriov_route(route):
            return self._vm_sriov_state(route, user)
        result = self._route_get(route, user) if method == "GET" else None
        if result is not None:
            return result
        result = self._route_post(method, route, body, user)
        if result is not None:
            return result
        raise ApiError(404, "Unknown SR-IOV API endpoint.")

    def _route_get(self, route: str, user: AuthUser) -> tuple[int, dict] | None:
        """Handle read-only API routes."""
        direct = {
            "/health": lambda: {"status": "ok", "node": self.node},
            "/status": self._status,
            "/attention": self._attention,
            "/recovery/status": self._recovery_status,
            "/cluster": cluster_nodes,
            "/backups": list_snapshots,
            "/preflight": lambda: inspect_preflight().to_dict(),
            "/boot": lambda: inspect_boot_config(detect_cpu_vendor()).to_dict(),
            "/adapters": hardware_cache.adapters,
            "/cards": hardware_cache.cards,
            "/vf-usage": lambda: observed_vf_usage(self.node),
            "/firmware/tool": firmware_tool_info,
            "/jobs": lambda: self._list_jobs(user),
        }
        if route in direct:
            return 200, {"data": direct[route]()}
        if route == "/health-check":
            preflight = inspect_preflight(include_firmware=False)
            data = health_report(preflight, hardware_cache.adapters(), self.node, vf_cache.snapshot(self.node))
            return 200, {"data": data}
        return self._route_get_dynamic(route, user)

    def _route_get_dynamic(self, route: str, user: AuthUser) -> tuple[int, dict] | None:
        """Handle read routes that contain a resource identifier."""
        if route.startswith("/cards/") and route.endswith("/diagnostics"):
            return self._card_diagnostics(route)
        if route.startswith("/adapters/"):
            return self._get_adapter(route)
        if route.startswith("/jobs/"):
            return self._job(route, user)
        return None

    def _route_post(self, method: str, route: str, body: dict, user: AuthUser) -> tuple[int, dict] | None:
        """Handle state-changing API routes."""
        if method != "POST":
            return None
        direct = {
            "/backups/restore/plan": lambda: self._backup_plan(body, user),
            "/backups/restore/apply": lambda: self._backup_apply(body, user),
            "/boot/plan": lambda: self._boot_plan(body, user),
            "/boot/apply": lambda: self._boot_apply(body, user),
            "/firmware/install-mlxup": lambda: self._install_mlxup(user),
            "/firmware/update/plan": lambda: self._firmware_update_plan(user),
            "/firmware/update/apply": lambda: self._firmware_update_apply(body, user),
            "/preflight/packages": lambda: self._install_packages(body, user),
            "/preflight/apply": lambda: self._repair_preflight(body, user),
            "/preflight/repair/plan": lambda: self._repair_plan(user),
            "/preflight/repair/apply": lambda: self._repair_apply(body, user),
            "/restore": lambda: self._restore_apply(body, user),
            "/restore/plan": lambda: self._restore_plan(user),
            "/restore/apply": lambda: self._restore_apply(body, user),
        }
        if route in direct:
            return direct[route]()
        if route.endswith("/sriov/plan"):
            return self._vm_sriov_plan(route, body, user)
        if route.endswith("/sriov/apply"):
            return self._vm_sriov_apply(route, body, user)
        if route.startswith("/adapters/") and route.endswith("/plan"):
            return self._plan(route, body, user)
        if route.startswith("/adapters/") and route.endswith("/apply"):
            return self._apply(route, body, user)
        return None

    def _parse_path(self, path: str) -> tuple[str, str]:
        """Parse /api/nodes/<node>/v1/<route>."""
        parts = path.split("?", 1)[0].split("/")
        if len(parts) < 6 or parts[1:3] != ["api", "nodes"] or parts[4] != "v1":
            raise ApiError(404, "Invalid SR-IOV API path.")
        route = "/" + "/".join(parts[5:])
        return parts[3], route.rstrip("/") or "/"

    def _status(self) -> dict:
        """Build dashboard aggregate including persistent reboot state."""
        preflight = inspect_preflight(include_firmware=False)
        adapters = hardware_cache.adapters()
        reasons = _reboot_reasons(preflight, adapters)
        required = bool(reasons)
        restore = restore_attention(adapters)
        admission = self.jobs.admission_observation()
        recovery = manual_recovery_state()
        return {
            "node": self.node,
            "version": __version__,
            "job_admission": admission,
            "ready": preflight.ready,
            "adapter_count": len(adapters),
            "configured_count": sum(
                bool(item.get("persisted")) for item in adapters
            ),
            "ptp_capable_count": sum(
                bool(item.get("ptp_capable")) for item in adapters
            ),
            "manual_recovery_required": recovery["required"],
            "manual_recovery": recovery,
            "reboot_required": required and not recovery["required"]
                and admission["changes_allowed"],
            "reboot_hint": required,
            "reboot_reasons": reasons,
            "restore": restore,
            "attention_required": bool(restore["reasons"]),
            "attention_reasons": restore["reasons"],
            "adapters": adapters,
        }

    def _attention(self) -> dict:
        """Report what needs attention, quickly enough to be asked often.

        The overview asks every 30 seconds. So this reads only the saved
        settings, the markers and the current VFs. It does not query the
        firmware or the guests.
        """
        return {"node": self.node, "restore": restore_attention([]),
                "reboot": reboot_state()}

    def _get_adapter(self, route: str) -> tuple[int, dict]:
        """Return one adapter detail."""
        pci = unquote(route.split("/")[2])
        adapter = hardware_cache.adapter(pci)
        if adapter is None:
            raise ApiError(404, f"Mellanox PF '{pci}' was not found.")
        return 200, {"data": adapter}

    def _adapter_readiness(self, route: str, user: AuthUser) -> tuple[int, dict]:
        """Uncached host PF observation and action authority for one dialog."""
        from ..inventory import list_adapters
        from ..mellanox import normalize_pci
        pci = normalize_pci(unquote(route.split("/")[2]))
        rows = [row for row in list_adapters({})
                if normalize_pci(str(row.get("pci") or "")) == pci]
        if len(rows) != 1:
            raise ApiError(409, "Adapter is absent or ambiguous. Refresh inventory.")
        return 200, {"data": {"schema": 1, "node": self.node,
            "read_only": True, "execution_rechecks_permissions": True,
            "adapter": rows[0], "actions": {"apply": self._action_permitted(user)}}}

    def _mutation_guard(self, user: AuthUser) -> None:
        """Check current actor authority and recovery before queued host writes."""
        if not authorize(user, self.node, True):
            raise ApiError(403, "Node mutation privilege was revoked while queued.")
        if manual_recovery_state()["required"]:
            raise ApiError(409, "Manual recovery required; queued mutation blocked.")

    def _host_readiness(self, user):
        """Fresh node report; action flags are authoritative for this observation."""
        report = inspect_preflight().to_dict()
        permitted = self._action_permitted(user)
        return 200, {"data": {"schema": 1, "node": self.node, "read_only": True,
            "execution_rechecks_permissions": True, "report": report,
            "actions": {"boot": permitted and bool(report["boot"].get("supported")),
                "repair": permitted, "install_mlxup": permitted,
                "firmware": permitted and bool(report["firmware_update_supported"])
                    and not report["firmware_query_error"]}}}

    def _repair_scope(self):
        report = inspect_preflight(include_firmware=False).to_dict()
        return {"node": self.node, "boot": report["boot"],
                "cpu_vendor": report["cpu_vendor"],
                "missing_packages": report["missing_packages"],
                "missing_modules": report["missing_modules"],
                "missing_iommu_params": report["missing_iommu_params"],
                "runtime_restore": False}

    def _repair_plan(self, user):
        data = self._repair_scope()
        token, expires = self.confirmations.issue(user.userid, data)
        return 200, {"data": data, "node": self.node, "schema": 1,
                     "confirm_token": token, "confirm_expires": expires}

    def _repair_apply(self, body, user):
        confirmed = self.confirmations.consume_payload(str(body.get("confirm_token") or ""), user.userid)
        if not confirmed or confirmed != self._repair_scope():
            raise ApiError(409, "Preflight scope changed; review a new plan.")
        job = self.jobs.submit("preflight-repair", user.userid,
            lambda: self._execute_repair({}, user, confirmed))
        return 202, {"data": asdict(job)}

    def _execute_repair(self, options, user, confirmed=None):
        self._mutation_guard(user)
        if confirmed is not None and confirmed != self._repair_scope():
            raise ApiError(409, "Preflight scope changed while queued.")
        return _snapshotted(user.userid, "preflight-repair",
            lambda: self._guarded_write(user, lambda: apply_preflight_repairs(
                **dict(options, runtime_restore=False), execution_guard=lambda: self._mutation_guard(user))))

    def _execute_restore_backup(self, backup_id, user, confirmed=None):
        # Recovery restore must remain available while manual recovery is required.
        if not authorize(user, self.node, True):
            raise ApiError(403, "SR-IOV mutation privileges were revoked.")
        if not confirmed or _snapshot_plan(backup_id) != confirmed:
            raise ApiError(409, "Backup or current targets changed while queued.")
        def guard():
            if not authorize(user, self.node, True):
                raise ApiError(403, "Restore privileges were revoked.")
        if manual_recovery_state().get("restore_allowed") is not True:
            raise ApiError(409, "Backup restore admission unconfirmed.")
        guard()
        return restore_snapshot(backup_id, confirmed=confirmed, execution_guard=guard)

    def _execute_adapter(self, request, confirmed, user):
        with mutation_lock(), execution_scope(lambda: self._mutation_guard(user)):
            self._mutation_guard(user)
            fresh = _revalidate_firmware_plan(request, confirmed)
            self._mutation_guard(user)
            return _snapshotted(user.userid, "adapter-apply",
                                lambda: self._guarded_write(user, lambda: apply_plan(fresh).to_dict()))

    def _guarded_write(self, user, function):
        self._mutation_guard(user)
        with execution_scope(lambda: self._mutation_guard(user)):
            return function()

    def _execute_boot(self, desired, confirmed, user):
        with mutation_lock(), execution_scope(lambda: self._mutation_guard(user)):
            self._mutation_guard(user)
            fresh = build_boot_plan(detect_cpu_vendor(), desired)
            if fresh.to_dict() != confirmed:
                raise ApiError(409, "Boot state changed while queued. Review a new plan.")
            self._mutation_guard(user)
            return _snapshotted(user.userid, "boot-config-apply",
                                lambda: self._guarded_write(user, lambda: apply_boot_plan(fresh)))

    def _execute_firmware(self, confirmed, user):
        with mutation_lock(), execution_scope(lambda: self._mutation_guard(user)):
            self._mutation_guard(user)
            tool = firmware_tool_info()
            fresh = {"tool": tool["tool"],
                     "devices": [asdict(item) for item in query_firmware_status()],
                     "online": True, "reboot_required": True}
            if not tool["online_update"] or fresh != confirmed:
                raise ApiError(409, "Firmware scope changed while queued. Review a new plan.")
            self._mutation_guard(user)
            return _snapshotted(user.userid, "firmware-online-update",
                                lambda: self._guarded_write(user, update_firmware_online))

    def _card_diagnostics(self, route: str) -> tuple[int, dict]:
        """Return read-only MFT diagnostics for one physical card."""
        card_id = unquote(route.split("/")[2])
        try:
            data = card_diagnostics(card_id)
        except ValueError as exc:
            raise ApiError(404, str(exc)) from exc
        return 200, {"data": data}

    def _plan(
        self,
        route: str,
        body: dict,
        user: AuthUser,
    ) -> tuple[int, dict]:
        """Return a reviewed plan plus a short-lived one-time apply token."""
        pci = unquote(route.split("/")[2])
        plan = _adapter_plan(pci, body)
        plan_data = plan.to_dict()
        token, expires = self.confirmations.issue(user.userid, plan_data)
        return 200, {
            "data": plan_data, "node": self.node, "schema": 1,
            "confirm_token": token,
            "confirm_expires": expires,
        }

    def _apply(self, route: str, body: dict, user: AuthUser) -> tuple[int, dict]:
        """Queue a confirmed adapter mutation with scoped revalidation."""
        pci = unquote(route.split("/")[2])
        request = _request_from_body(pci, body)
        token = str(body.get("confirm_token") or "")
        confirmed = self.confirmations.consume_payload(token, user.userid)
        plan = _confirmed_adapter_plan(request, confirmed)
        request = replace(request, mac_prefix=plan.mac_prefix,
                          firmware_enabled=plan.desired_firmware_enabled,
                          firmware_num_vfs=plan.desired_firmware_num_vfs)
        if _firmware_mutation(plan):
            plan = _revalidate_firmware_plan(request, confirmed)
        else:
            plan = _revalidate_runtime_only(plan)
        job = self.jobs.submit(
            "adapter-apply",
            user.userid,
            lambda: self._execute_adapter(request, confirmed, user),
            context=_plan_context(plan),
        )
        return 202, {"data": asdict(job), "plan": plan.to_dict()}

    def _boot_plan(self, body: dict, user: AuthUser) -> tuple[int, dict]:
        """Return a reviewed boot command-line plan and one-time token."""
        desired = str(body.get("cmdline") or "")
        try:
            plan = build_boot_plan(detect_cpu_vendor(), desired)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        data = plan.to_dict()
        token, expires = self.confirmations.issue(user.userid, data)
        return 200, {
            "data": data, "node": self.node, "schema": 1,
            "confirm_token": token,
            "confirm_expires": expires,
        }

    def _boot_apply(self, body: dict, user: AuthUser) -> tuple[int, dict]:
        """Queue a confirmed boot command-line update."""
        desired = str(body.get("cmdline") or "")
        try:
            plan = build_boot_plan(detect_cpu_vendor(), desired)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        token = str(body.get("confirm_token") or "")
        if not self.confirmations.consume(token, user.userid, plan.to_dict()):
            raise ApiError(409, "Boot plan confirmation is missing, expired, or stale.")
        job = self.jobs.submit(
            "boot-config-apply",
            user.userid,
            lambda: self._execute_boot(desired, plan.to_dict(), user),
        )
        return 202, {"data": asdict(job), "plan": plan.to_dict()}

    def _vm_sriov_state(self, route: str, user: AuthUser) -> tuple[int, dict]:
        """Return one VM's selectable SR-IOV VF inventory."""
        vmid = _require_vm_route_vmid(route)
        try:
            data = vm_sriov_state(
                self.node, vmid, vf_cache.snapshot(self.node, force=True)
            )
        except VmAssignmentError as exc:
            raise ApiError(400, str(exc)) from exc
        data.update(schema=1, read_only=True, execution_rechecks_permissions=True,
                    actions={"apply": bool(self._action_permitted(user)
                        and authorize_vm(user, vmid, True))})
        return 200, {"data": data}

    def _vm_sriov_plan(
        self, route: str, body: dict, user: AuthUser
    ) -> tuple[int, dict]:
        """Return a reviewed VM VF assignment plan and confirmation token."""
        vmid = _require_vm_route_vmid(route)
        pf_pci, desired = _vm_assignment_request(body)
        try:
            plan = plan_vm_vfs(
                self.node, vmid, pf_pci, desired,
                vf_cache.snapshot(self.node, force=True),
            )
        except VmAssignmentError as exc:
            raise ApiError(400, str(exc)) from exc
        if plan["vm_status"] != "stopped":
            raise ApiError(
                409, f"VM {vmid} must be stopped before changing SR-IOV VFs."
            )
        token, expires = self.confirmations.issue(user.userid, plan)
        return 200, {
            "data": plan, "confirm_token": token,
            "confirm_expires": expires,
        }

    def _vm_sriov_apply(
        self, route: str, body: dict, user: AuthUser
    ) -> tuple[int, dict]:
        """Queue a confirmed VM VF assignment change."""
        vmid = _require_vm_route_vmid(route)
        pf_pci, desired = _vm_assignment_request(body)
        token = str(body.get("confirm_token") or "")
        confirmed = self.confirmations.consume_payload(token, user.userid)
        if (not _vm_plan_matches(confirmed, vmid, pf_pci, desired)
                or confirmed.get("node") != self.node):
            raise ApiError(
                409, "VM SR-IOV confirmation is missing, expired, or stale."
            )
        try:
            fresh = plan_vm_vfs(self.node, vmid, pf_pci, desired)
        except VmAssignmentError as exc:
            raise ApiError(409, str(exc)) from exc
        if not _vm_change_set_matches(confirmed, fresh):
            raise ApiError(
                409, "VM SR-IOV assignments changed; review the selection again."
            )
        job = self.jobs.submit(
            "vm-vf-apply", user.userid,
            lambda: self._execute_vm_vfs(user, vmid, pf_pci, desired, confirmed),
            context={
                "vmid": vmid, "pf_pci": pf_pci, "desired_vfs": desired
            },
        )
        return 202, {"data": asdict(job), "plan": fresh}

    def _execute_vm_vfs(self, user: AuthUser, vmid: int, pf_pci: str,
                        desired: list[str], confirmed: dict) -> dict:
        """Recheck authority after queueing and again inside the assignment lock."""
        def guard():
            if not authorize(user, self.node, True) or not authorize_vm(user, vmid, True):
                raise ApiError(403, "SR-IOV assignment privileges were revoked.")
            if manual_recovery_state()["required"]:
                raise ApiError(409, "Manual recovery required; mutations blocked.")
        guard()
        return apply_vm_vfs(self.node, vmid, pf_pci, desired, user.userid,
                            confirmed=confirmed, execution_guard=guard)

    def _install_mlxup(self, user: AuthUser) -> tuple[int, dict]:
        """Queue installation of the NVIDIA mlxup fallback utility."""
        job = self.jobs.submit(
            "firmware-tool-install", user.userid, lambda: self._guarded_write(user, install_mlxup)
        )
        return 202, {"data": asdict(job)}

    def _firmware_update_plan(self, user: AuthUser) -> tuple[int, dict]:
        """Return firmware update scope and a one-time confirmation token."""
        tool = firmware_tool_info()
        if not tool["online_update"]:
            raise ApiError(409, "No online NVIDIA firmware update tool is installed.")
        data = {
            "tool": tool["tool"],
            "devices": [asdict(item) for item in query_firmware_status()],
            "online": True,
            "reboot_required": True,
        }
        token, expires = self.confirmations.issue(user.userid, data)
        return 200, {"data": data, "node": self.node, "schema": 1, "confirm_token": token,
                     "confirm_expires": expires}

    def _firmware_update_apply(self, body: dict, user: AuthUser) -> tuple[int, dict]:
        """Queue a confirmed online NVIDIA firmware update."""
        tool = firmware_tool_info()
        data = {
            "tool": tool["tool"],
            "devices": [asdict(item) for item in query_firmware_status()],
            "online": True,
            "reboot_required": True,
        }
        token = str(body.get("confirm_token") or "")
        if not self.confirmations.consume(token, user.userid, data):
            raise ApiError(409, "Firmware update confirmation is missing or stale.")
        job = self.jobs.submit(
            "firmware-online-update", user.userid,
            lambda: self._execute_firmware(data, user),
        )
        return 202, {"data": asdict(job), "plan": data}

    def _install_packages(self, body: dict, user: AuthUser) -> tuple[int, dict]:
        """Queue installation of explicitly reported missing packages."""
        packages = body.get("packages") or []
        if not isinstance(packages, list) or not all(
            isinstance(item, str) for item in packages
        ):
            raise ApiError(400, "packages must be an array of package names.")
        job = self.jobs.submit(
            "preflight-packages",
            user.userid,
            lambda: self._guarded_write(user, lambda: _install_result(packages)),
        )
        return 202, {"data": asdict(job)}

    def _repair_preflight(self, body: dict, user: AuthUser) -> tuple[int, dict]:
        """Queue safe package/IOMMU/module repairs requested by the operator."""
        for key in ("packages", "iommu", "modules", "boot_cleanup", "runtime_restore"):
            if key in body and type(body[key]) is not bool:
                raise ApiError(400, f"{key} must be a boolean.")
        if body.get("runtime_restore") is True:
            raise ApiError(409, "Use reviewed /restore/plan and /restore/apply for persisted VF restoration.")
        options = {
            "packages": bool(body.get("packages", True)),
            "iommu": bool(body.get("iommu", True)),
            "modules": bool(body.get("modules", True)),
            "boot_cleanup": bool(body.get("boot_cleanup", True)),
            "runtime_restore": False,
        }
        job = self.jobs.submit(
            "preflight-repair",
            user.userid,
            lambda: self._execute_repair(options, user),
        )
        return 202, {"data": asdict(job)}


    def _backup_plan(self, body, user):
        data = _snapshot_plan(str(body.get("backup_id") or ""))
        token, expires = self.confirmations.issue(user.userid, data)
        return 200, {"data": data, "node": self.node, "schema": 1,
                     "confirm_token": token, "confirm_expires": expires}

    def _backup_apply(self, body, user):
        backup_id = str(body.get("backup_id") or "")
        confirmed = self.confirmations.consume_payload(str(body.get("confirm_token") or ""), user.userid)
        if not confirmed or confirmed.get("backup_id") != backup_id or _snapshot_plan(backup_id) != confirmed:
            raise ApiError(409, "Restore confirmation is missing or stale. Review again.")
        job = self.jobs.submit("backup-restore", user.userid,
            lambda: self._execute_restore_backup(backup_id, user, confirmed), context={"backup_id": backup_id})
        return 202, {"data": asdict(job)}

    def _restore_plan(self, user):
        self._mutation_guard(user)
        data = persisted_plan(self.node)
        if not data["rows"] or any(row["blocked"] for row in data["rows"]):
            raise ApiError(409, "No eligible persisted VF restore scope; review readiness.")
        token, expires = self.confirmations.issue(user.userid, data)
        return 200, {"schema": 1, "node": self.node, "data": data,
            "confirm_token": token, "confirm_expires": expires}

    def _restore_apply(self, body, user):
        self._mutation_guard(user)
        confirmed = self.confirmations.consume_payload(str(body.get("confirm_token") or ""), user.userid)
        if not confirmed or confirmed.get("operation") != "persisted-vf-restore" or confirmed != persisted_plan(self.node):
            raise ApiError(409, "Restore all confirmation is missing or stale. Review a new plan.")
        job = self.jobs.submit("restore-all", user.userid,
            lambda: self._execute_restore(confirmed, user), context={"node": self.node,
                "adapters": [r["pci"] for r in confirmed["rows"]]})
        return 202, {"data": asdict(job)}

    def _execute_restore(self, confirmed, user):
        self._mutation_guard(user)
        return execute_restore(self.node, confirmed, lambda: self._mutation_guard(user))

    def _job_visible(self, job, user: AuthUser) -> bool:
        """Require exact ownership and current VM authority for VM jobs."""
        if job.actor != user.userid or job.kind == "support-bundle":
            return False
        context = job.context or {}
        if job.kind == "vm-vf-apply" or "vmid" in context:
            vmid = context.get("vmid")
            return (type(vmid) is int and 100 <= vmid <= 999999999
                    and authorize_vm(user, vmid, True))
        return True

    def _list_jobs(self, user: AuthUser) -> list[dict]:
        """Expose only owner-scoped metadata, not retained result payloads."""
        try:
            rows = self.jobs.list_recent(user.userid)
        except JobObservationError as exc:
            raise ApiError(409, "Job inventory unavailable") from exc
        return [{key: getattr(job, key) for key in
                 ("id", "kind", "actor", "state", "created_at", "updated_at")}
                for job in rows if self._job_visible(job, user)]

    def _job(self, route: str, user: AuthUser) -> tuple[int, dict]:
        """Return one retained job to its currently authorized owner."""
        if route.count("/") != 2:
            raise ApiError(404, "Job not found.")
        try:
            job = self.jobs.get(route.split("/")[2])
        except JobObservationError as exc:
            raise ApiError(409, "Job observation unavailable") from exc
        if not job or not self._job_visible(job, user):
            raise ApiError(404, "Job not found.")
        if not authorize(user, self.node, True):
            raise ApiError(403, "Current node mutation privilege required.")
        return 200, {"data": asdict(job)}



def _confirmed_adapter_plan(
    request: AdapterRequest, confirmed: dict | None
) -> AdapterPlan:
    """Validate request compatibility and rebuild the reviewed adapter plan."""
    if not confirmed:
        raise ApiError(409, "Plan confirmation is missing, expired, or stale.")
    try:
        plan = AdapterPlan.from_dict(confirmed)
    except (TypeError, KeyError, ValueError) as exc:
        raise ApiError(409, "Confirmed adapter plan is invalid or stale.") from exc
    if not _request_matches_plan(request, plan):
        raise ApiError(409, "Apply request does not match the confirmed plan.")
    return plan


def _request_matches_plan(request: AdapterRequest, plan: AdapterPlan) -> bool:
    """Reject apply bodies that contradict the reviewed plan."""
    if request.pci != plan.pci or request.vf_count != plan.vf_count:
        return False
    if request.reset_vfs != plan.reset_vfs:
        return False
    if request.mac_prefix and request.mac_prefix.lower() != plan.mac_prefix.lower():
        return False
    if (
        request.firmware_enabled is not None
        and request.firmware_enabled != plan.desired_firmware_enabled
    ):
        return False
    return (
        request.firmware_num_vfs is None
        or request.firmware_num_vfs == plan.desired_firmware_num_vfs
    )


def _firmware_mutation(plan: AdapterPlan) -> bool:
    """Return whether a reviewed plan changes persistent card firmware."""
    return any(action.kind.startswith("firmware-") for action in plan.actions)


def _revalidate_firmware_plan(
    request: AdapterRequest, confirmed: dict
) -> AdapterPlan:
    """Re-query MFT for firmware-changing plans immediately before apply."""
    try:
        current = build_plan(request)
    except ValueError as exc:
        raise ApiError(409, str(exc)) from exc
    if current.to_dict() != confirmed:
        raise ApiError(409, "Firmware state changed; review a new plan before apply.")
    return current


def _revalidate_runtime_only(plan: AdapterPlan) -> AdapterPlan:
    """Refresh cheap sysfs state without a second expensive MFT query."""
    try:
        return revalidate_runtime_plan(plan)
    except ValueError as exc:
        raise ApiError(409, str(exc)) from exc

def _plan_context(plan) -> dict:
    """Return stable adapter identifiers for job/audit context."""
    data = plan.to_dict()
    return {
        key: data.get(key)
        for key in ("pci", "iface", "firmware_pci")
        if data.get(key) is not None
    }

def _snapshot_plan(backup_id: str) -> dict:
    """Return the restore plan of one snapshot; answer 404 when it is absent."""
    try:
        return restore_plan(backup_id)
    except FileNotFoundError as exc:
        raise ApiError(404, "SR-IOV snapshot was not found.") from exc


def _reboot_reasons(preflight, adapters: list[dict]) -> list[str]:
    """Combine current-boot markers and observable host mismatches.

    Missing IOMMU parameters or kernel modules are not a reason by
    themselves: a reboot does not add them. The preflight repair sets
    the reboot marker after it has changed the boot files.
    """
    reasons = []
    marker = reboot_state()
    for item in marker.get("reasons", []):
        reason = item.get("reason") if isinstance(item, dict) else str(item)
        _append_unique(reasons, reason)
    if preflight.boot.get("reboot_required"):
        _append_unique(reasons, "Configured boot parameters are not active yet.")
    for item in adapters:
        if item.get("firmware_reboot_required"):
            prefix = item.get("card_id") or item.get("pci") or "adapter"
            reason = (
                item.get("firmware_reboot_reason")
                or "firmware differs from runtime"
            )
            _append_unique(reasons, f"{prefix}: {reason}")
    return reasons


def _append_unique(items: list[str], value: str | None) -> None:
    """Append one non-empty message without duplicates."""
    text = str(value or "").strip()
    if text and text not in items:
        items.append(text)

def _vm_route_vmid(route: str) -> int | None:
    """Return VMID for /vms/<vmid>/sriov routes."""
    parts = route.strip("/").split("/")
    if len(parts) < 3 or parts[0] != "vms" or parts[2] != "sriov":
        return None
    try:
        return int(parts[1])
    except ValueError:
        return None


def _require_vm_route_vmid(route: str) -> int:
    """Return a validated VM route identifier or raise a 404."""
    vmid = _vm_route_vmid(route)
    if vmid is None:
        raise ApiError(404, "Invalid VM SR-IOV API path.")
    return vmid


def _is_vm_sriov_route(route: str) -> bool:
    """Match the exact read-only VM SR-IOV route."""
    return (
        _vm_route_vmid(route) is not None
        and route.rstrip("/").endswith("/sriov")
    )


def _vm_assignment_request(body: dict) -> tuple[str, list[str]]:
    """Normalize one VM SR-IOV selection request."""
    pf_pci = str(body.get("pf_pci") or "")
    desired = body.get("vf_pcis") or []
    if not isinstance(desired, list):
        raise ApiError(400, "vf_pcis must be an array.")
    return pf_pci, [str(item) for item in desired]


def _vm_plan_matches(confirmed, vmid, pf_pci, desired) -> bool:
    """Bind apply to the exact VM/PF/desired selection the user reviewed."""
    if not isinstance(confirmed, dict):
        return False
    expected = sorted(
        str(item).lower().removeprefix("0000:") for item in desired
    )
    confirmed_pf = str(confirmed.get("pf_pci") or "").lower()
    requested_pf = str(pf_pci).lower()
    return (
        int(confirmed.get("vmid") or -1) == int(vmid)
        and confirmed_pf.removeprefix("0000:")
        == requested_pf.removeprefix("0000:")
        and sorted(confirmed.get("desired_vfs") or []) == expected
    )


def _vm_change_set_matches(confirmed: dict, fresh: dict) -> bool:
    """Reject confirmation when another actor changed current assignments."""
    keys = ("current_vfs", "added", "removed")
    return all(
        sorted(confirmed.get(key) or []) == sorted(fresh.get(key) or [])
        for key in keys
    )


def _adapter_plan(pci: str, body: dict):
    """Build one adapter plan and expose validation failures as HTTP 400."""
    try:
        return build_plan(_request_from_body(pci, body))
    except ValueError as exc:
        raise ApiError(400, str(exc)) from exc


def _request_from_body(pci: str, body: dict) -> AdapterRequest:
    """Validate JSON types and build an AdapterRequest."""
    try:
        vf_count = int(body["vf_count"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ApiError(400, "vf_count is required and must be an integer.") from exc
    firmware_enabled = _optional_bool(body, "firmware_enabled")
    firmware_num_vfs = _optional_int(body, "firmware_num_vfs")
    return AdapterRequest(
        pci=pci, vf_count=vf_count, mac_prefix=str(body.get("mac_prefix") or ""),
        reset_vfs=bool(body.get("reset_vfs", True)),
        firmware_enabled=firmware_enabled, firmware_num_vfs=firmware_num_vfs,
    )


def _optional_bool(body: dict, key: str) -> bool | None:
    """Return an optional JSON boolean without accepting ambiguous strings."""
    if key not in body or body[key] is None:
        return None
    if isinstance(body[key], bool):
        return body[key]
    raise ApiError(400, f"{key} must be a boolean.")


def _optional_int(body: dict, key: str) -> int | None:
    """Return an optional integer field."""
    if key not in body or body[key] in (None, ""):
        return None
    try:
        return int(body[key])
    except (TypeError, ValueError) as exc:
        raise ApiError(400, f"{key} must be an integer.") from exc


def _install_result(packages: list[str]) -> dict:
    """Install packages and return a compact result."""
    install_missing_packages(packages)
    return {"installed": packages}


def _snapshotted(actor: str, reason: str, function):
    """Snapshot configuration, execute a mutation, and report the backup id."""
    snapshot = create_snapshot(reason, actor)
    result = function() or {}
    if not isinstance(result, dict):
        result = {"result": result}
    result["backup_id"] = snapshot["id"]
    return result
