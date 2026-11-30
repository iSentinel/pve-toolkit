"""Forward node-scoped API calls to a peer through its PVE :8006 origin."""

from __future__ import annotations

import http.client
import hmac
import re
import ssl
from dataclasses import dataclass

import ipaddress
import json
import socket
from pathlib import Path

PVE_CA = "/etc/pve/pve-root-ca.pem"
NODES_ROOT = Path("/etc/pve/nodes")


MEMBERS_FILE = Path("/etc/pve/.members")
HOP_HEADER = "X-PVE-Toolkit-Forwarded"
MAX_PEER_BYTES = 8 * 1024 * 1024


def _peer_address(node: str) -> str:
    """Only a validated cluster membership IP is an outbound destination."""
    try:
        members = json.loads(MEMBERS_FILE.read_text())["nodelist"]
        item = members[node]
        address = str(ipaddress.ip_address(item["ip"]))
        if not isinstance(item, dict) or node == socket.gethostname().split(".")[0]:
            raise ValueError("Cannot forward to this node")
        if ipaddress.ip_address(address).is_loopback or ipaddress.ip_address(address).is_unspecified:
            raise ValueError("Invalid peer IP")
        return address
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError("Target must be another known cluster node with a valid IP") from exc


def validate_peer(node: str, local: str, headers) -> None:
    if node == local or headers.get(HOP_HEADER):
        raise ValueError("A second proxy hop is not allowed")
    _peer_address(node)


@dataclass(frozen=True)
class PeerResponse:
    """Validated peer JSON response."""

    status: int
    body: bytes


def _expected_certificate(node: str) -> bytes:
    """Read the selected node's standard public certificate from pmxcfs."""
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?", node):
        raise ValueError("Invalid peer node")
    directory = NODES_ROOT / node
    if (directory / "pveproxy-ssl.pem").exists():
        raise ValueError("Custom peer certificates are not qualified")
    with (directory / "pve-ssl.pem").open("rb") as stream:
        pem = stream.read(65537)
    if len(pem) > 65536:
        raise ValueError("Peer certificate exceeds size limit")
    return ssl.PEM_cert_to_DER_cert(pem.decode("ascii"))


def _connect_verified(connection: http.client.HTTPSConnection, expected: bytes) -> None:
    """Authenticate the selected leaf before any HTTP credentials are sent."""
    connection.connect()  # CA and certificate lifetime checks remain active.
    actual = connection.sock.getpeercert(binary_form=True) if connection.sock else None
    if not actual or not hmac.compare_digest(actual, expected):
        raise ValueError("Peer certificate does not match the selected node")
    connection.auto_open = 0  # Never reconnect implicitly after verification.


def forward_to_peer(
    node: str,
    method: str,
    path: str,
    body: bytes,
    headers,
) -> PeerResponse:
    """Forward a request to the same SR-IOV endpoint on another PVE node."""
    validate_peer(node, socket.gethostname().split(".")[0], headers)
    expected = _expected_certificate(node)
    context = ssl.create_default_context(cafile=PVE_CA)
    # Membership IP may differ from the certificate SAN; verify the exact leaf.
    context.check_hostname = False  # Exact node certificate checked below.
    connection = http.client.HTTPSConnection(
        _peer_address(node), 8006, context=context, timeout=30
    )
    target = "/pve-toolkit-sriov" + path
    request_headers = _forward_headers(headers)
    try:
        _connect_verified(connection, expected)
        connection.request(
            method, target, body=body or None, headers=request_headers
        )
        response = connection.getresponse()
        return _json_response(response)
    finally:
        connection.close()


def _json_response(response: http.client.HTTPResponse) -> PeerResponse:
    """Read at most the configured limit plus a sentinel, only JSON objects."""
    if response.getheader("Content-Disposition"):
        raise ValueError("Peer archive transport is retired")
    content_type = response.getheader("Content-Type") or ""
    if content_type.split(";", 1)[0].strip().lower() != "application/json":
        raise ValueError("Peer response is not JSON")
    content = response.read(MAX_PEER_BYTES + 1)
    if len(content) > MAX_PEER_BYTES:
        raise ValueError("Peer response exceeds size limit")
    try:
        value = json.loads(content)
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Invalid peer JSON") from exc
    if not isinstance(value, dict):
        raise ValueError("Peer JSON must be an object")
    return PeerResponse(response.status, content)


def _forward_headers(headers) -> dict[str, str]:
    """Forward only headers required for PVE auth and request semantics."""
    result = {"Accept": "application/json"}
    for name in ("Cookie", "CSRFPreventionToken", "Content-Type"):
        value = headers.get(name)
        if value:
            result[name] = value
    result[HOP_HEADER] = "1"
    return result
