"""Proxmox privilege checks for a user that the native PVE API already
authenticated.

The native API checks the ticket or API token before a request reaches this
service; only the resulting user id arrives here. These helpers read that
user's effective privileges with ``pvesh`` so the service can decide which
actions to offer.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .system import CommandError, run


@dataclass(frozen=True)
class AuthUser:
    """Authenticated Proxmox identity."""

    userid: str


def privilege_granted(privileges: dict, key: str) -> bool:
    """PVE permissions map values are propagation flags, including valid zero."""
    if not isinstance(privileges, dict):
        return False
    value = privileges.get(key)
    return type(value) in (bool, int) and value in (0, 1)


def authorize(user: AuthUser, node: str, write: bool) -> bool:
    """Require Sys.Audit for reads and Sys.Modify for mutations."""
    if user.userid == "root@pam":
        return True
    privileges = _node_privileges(user.userid, node)
    required = "Sys.Modify" if write else "Sys.Audit"
    return any(privilege_granted(privileges, key) for key in (required, "Sys.Modify"))


PVE_PLATFORM = Path("/usr/share/pve-toolkit/platform.json")


def vm_guest_privilege() -> str | None:
    """Use the Core platform contract; unknown platforms fail closed."""
    try:
        flavor = json.loads(PVE_PLATFORM.read_text())["flavor"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return "VM.GuestAgent.Unrestricted" if flavor == "pve9" else None


def authorize_vm(user: AuthUser, vmid: int, write: bool, *, guest: bool = True, cache: dict | None = None) -> bool:
    """Require platform-specific QGA exec privileges, including guest inspection."""
    if user.userid == "root@pam":
        return True
    privilege = vm_guest_privilege() if guest else None
    if guest and privilege is None:
        return False
    path = f"/vms/{int(vmid)}"
    cache_key = (user.userid, path)
    if cache is not None and cache_key in cache:
        privileges = cache[cache_key]
    else:
        privileges = _vm_privileges(user.userid, path)
        if cache is not None:
            cache[cache_key] = privileges
    needed = ["VM.Config.Options"] if write else ["VM.Audit"]
    if guest:
        needed.append(privilege)
    return isinstance(privileges, dict) and all(privilege_granted(privileges, item) for item in needed)


def _vm_privileges(userid: str, path: str) -> dict:
    try:
        data = json.loads(run(["pvesh", "get", "/access/permissions", "--userid", userid,
                               "--path", path, "--output-format", "json"]).stdout or "{}")
    except (CommandError, ValueError):
        return {}
    if isinstance(data, dict):
        privileges = data.get(path, data)
    else:
        privileges = next((row.get("privs", row) for row in data if isinstance(row, dict) and row.get("path") == path), {}) if isinstance(data, list) else {}
    return privileges if isinstance(privileges, dict) else {}


def _node_privileges(userid: str, node: str) -> dict[str, int]:
    argv = [
        "pvesh", "get", "/access/permissions", "--userid", userid,
        "--path", f"/nodes/{node}", "--output-format", "json",
    ]
    try:
        data = json.loads(run(argv).stdout or "{}")
    except (CommandError, json.JSONDecodeError):
        return {}
    return _extract_privileges(data, node)


def _extract_privileges(data, node: str) -> dict[str, int]:
    if isinstance(data, dict):
        direct = data.get(f"/nodes/{node}", data)
        return direct if isinstance(direct, dict) else {}
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("path") == f"/nodes/{node}":
                value = item.get("privs", item)
                return value if isinstance(value, dict) else {}
    return {}


