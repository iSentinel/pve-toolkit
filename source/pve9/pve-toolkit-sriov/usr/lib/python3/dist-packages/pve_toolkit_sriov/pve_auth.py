"""Proxmox ticket authentication and node-level authorization."""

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
_TICKET_LIFETIME = 7200
_CLOCK_SKEW = 300
_AUTH_KEYS = (Path("/etc/pve/authkey.pub"), Path("/etc/pve/authkey.pub.old"))


@dataclass(frozen=True)
class AuthUser:
    """Authenticated Proxmox user identity."""

    userid: str


def authenticate_ticket(cookie_header: str | None) -> AuthUser | None:
    """Validate PVEAuthCookie locally with Proxmox RSA public keys."""
    ticket = _cookie_value(cookie_header, "PVEAuthCookie")
    if not ticket:
        return None
    parsed = _parse_ticket(unquote(ticket))
    if not parsed or not _timestamp_valid(parsed[2]):
        return None
    if not _verify_signature(parsed[0], parsed[3]):
        return None
    return AuthUser(userid=parsed[1])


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


def _cookie_value(header: str | None, name: str) -> str | None:
    """Extract one cookie value without trusting unrelated cookie fields."""
    if not header:
        return None
    for part in header.split(";"):
        key, sep, value = part.strip().partition("=")
        if sep and key == name:
            return value
    return None


def _parse_ticket(ticket: str) -> tuple[str, str, int, str] | None:
    """Parse a Proxmox ticket into signed text, user, timestamp, signature."""
    match = _TICKET_RE.match(ticket)
    if not match:
        return None
    return match.group(1), match.group(2), int(match.group(3), 16), match.group(4)


def _timestamp_valid(timestamp: int) -> bool:
    """Apply Proxmox-compatible ticket age and clock-skew limits."""
    age = int(time.time()) - timestamp
    return -_CLOCK_SKEW <= age <= _TICKET_LIFETIME


def _verify_signature(plaintext: str, signature: str) -> bool:
    """Verify RSA-SHA1 signature against current or previous cluster key."""
    try:
        decoded = base64.b64decode(signature, validate=True)
    except ValueError:
        return False
    return any(_verify_with_key(path, plaintext, decoded) for path in _AUTH_KEYS)


def _verify_with_key(path: Path, plaintext: str, signature: bytes) -> bool:
    """Verify one ticket against one PEM public key."""
    try:
        key = serialization.load_pem_public_key(path.read_bytes())
        key.verify(signature, plaintext.encode(), padding.PKCS1v15(), hashes.SHA1())
        return True
    except (OSError, ValueError, TypeError, InvalidSignature):
        return False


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
