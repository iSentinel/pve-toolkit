"""Proxmox privilege checks for a user that the native PVE API already
authenticated.

The native API checks the ticket or API token before a request reaches this
service; only the resulting user id arrives here. These helpers read that
user's effective privileges with ``pvesh`` so the service can decide which
actions to offer.
"""

import json
from dataclasses import dataclass

from .system import CommandError, run


@dataclass(frozen=True)
class AuthUser:
    """Authenticated Proxmox user identity."""

    userid: str


def privilege_granted(privileges: dict, key: str) -> bool:
    """PVE permissions map values are propagation flags, including valid zero."""
    if not isinstance(privileges, dict):
        return False
    value = privileges.get(key)
    return type(value) in (bool, int) and value in (0, 1)


def authorize(user: AuthUser, node: str, write: bool) -> bool:
    """Check effective Proxmox node privileges for the authenticated user."""
    if user.userid == "root@pam":
        return True
    privileges = _node_privileges(user.userid, node)
    required = "Sys.Modify" if write else "Sys.Audit"
    return any(privilege_granted(privileges, key) for key in (required, "Sys.Modify"))


def authorize_vm(user: AuthUser, vmid: int, write: bool) -> bool:
    """Check effective VM privileges for the SR-IOV settings tab."""
    if user.userid == "root@pam":
        return True
    privileges = _path_privileges(user.userid, f"/vms/{int(vmid)}")
    required = "VM.Config.HWType" if write else "VM.Audit"
    return any(privilege_granted(privileges, key) for key in (required, "VM.Config.HWType"))


def _path_privileges(userid: str, path: str) -> dict[str, int]:
    """Read effective Proxmox privileges for one ACL path."""
    cmd = [
        "pvesh", "get", "/access/permissions",
        "--userid", userid, "--path", path, "--output-format", "json",
    ]
    try:
        result = run(cmd)
        data = json.loads(result.stdout or "{}")
    except (CommandError, json.JSONDecodeError):
        return {}
    if isinstance(data, dict):
        direct = data.get(path, data)
        return direct if isinstance(direct, dict) else {}
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("path") == path:
                return item.get("privs", item)
    return {}


def _node_privileges(userid: str, node: str) -> dict[str, int]:
    """Read effective privileges through the local Proxmox API CLI."""
    return _path_privileges(userid, f"/nodes/{node}")


def _extract_privileges(data, node: str) -> dict[str, int]:
    """Normalize pvesh permission output across object/list shapes."""
    if isinstance(data, dict):
        direct = data.get(f"/nodes/{node}", data)
        return direct if isinstance(direct, dict) else {}
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("path") == f"/nodes/{node}":
                return item.get("privs", item)
    return {}


