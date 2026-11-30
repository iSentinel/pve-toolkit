"""Proxmox ticket validation and node permission checks."""

from __future__ import annotations

import base64
import json
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from .system import CommandError, run

_TICKET_RE = re.compile(r"^(PVE:([^:]+):([0-9A-Fa-f]{8}))::(.+)$")
_AUTH_KEYS = (Path("/etc/pve/authkey.pub"), Path("/etc/pve/authkey.pub.old"))
_TICKET_LIFETIME = 7200
_CLOCK_SKEW = 300


@dataclass(frozen=True)
class AuthUser:
    """Authenticated Proxmox identity."""

    userid: str


def authenticate_ticket(cookie_header: str | None) -> AuthUser | None:
    """Validate PVEAuthCookie against the local cluster public keys."""
    ticket = _cookie_value(cookie_header, "PVEAuthCookie")
    if not ticket:
        return None
    parsed = _parse_ticket(unquote(ticket))
    if not parsed or not _timestamp_valid(parsed[2]):
        return None
    if not _verify_signature(parsed[0], parsed[3]):
        return None
    return AuthUser(parsed[1])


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


def _cookie_value(header: str | None, name: str) -> str | None:
    if not header:
        return None
    for part in header.split(";"):
        key, sep, value = part.strip().partition("=")
        if sep and key == name:
            return value
    return None


def _parse_ticket(ticket: str) -> tuple[str, str, int, str] | None:
    match = _TICKET_RE.match(ticket)
    if not match:
        return None
    return match.group(1), match.group(2), int(match.group(3), 16), match.group(4)


def _timestamp_valid(timestamp: int) -> bool:
    age = int(time.time()) - timestamp
    return -_CLOCK_SKEW <= age <= _TICKET_LIFETIME


def _verify_signature(plaintext: str, signature: str) -> bool:
    try:
        decoded = base64.b64decode(signature, validate=True)
    except ValueError:
        return False
    return any(_verify_with_key(path, plaintext, decoded) for path in _AUTH_KEYS)


def _verify_with_key(path: Path, plaintext: str, signature: bytes) -> bool:
    try:
        key = serialization.load_pem_public_key(path.read_bytes())
        key.verify(signature, plaintext.encode(), padding.PKCS1v15(), hashes.SHA1())
        return True
    except (OSError, ValueError, TypeError, InvalidSignature):
        return False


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


def validate_csrf(user: AuthUser, token: str | None) -> bool:
    """Delegate token signature/age checks to the installed Proxmox library."""
    if not token or len(token) > 4096:
        return False
    program = (
        "use PVE::AccessControl; use JSON::PP qw(decode_json); "
        "local $/; my $p = decode_json(<STDIN>); "
        "exit(PVE::AccessControl::verify_csrf_prevention_token("
        "$p->{userid}, $p->{token}, 1) ? 0 : 1);"
    )
    try:
        result = subprocess.run(
            ["perl", "-e", program],
            input=json.dumps({"userid": user.userid, "token": token}),
            text=True, capture_output=True, timeout=5, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0
