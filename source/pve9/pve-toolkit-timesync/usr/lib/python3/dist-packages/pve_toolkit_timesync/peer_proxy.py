"""Forward node-scoped plugin calls to the selected Proxmox node."""

from __future__ import annotations

import http.client
import hmac
import re
import ipaddress
import socket
import json
import math
import threading
import time
from contextlib import contextmanager
import ssl
from pathlib import Path
from dataclasses import dataclass

PVE_CA = "/etc/pve/pve-root-ca.pem"
NODES_ROOT = Path("/etc/pve/nodes")


MEMBERS_FILE = Path("/etc/pve/.members")
HOP_HEADER = "X-PVE-Toolkit-Forwarded"
MAX_PEER_BYTES = 8 * 1024 * 1024
MAX_MEMBERS_BYTES = 1024 * 1024
PEER_TIMEOUT = 45.0
MAX_JSON_DEPTH = 64
NODE_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def _unique_object(pairs: list[tuple]) -> dict:
    """Reject duplicate keys at every nesting level."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def _finite_number(value: str) -> float:
    """Reject nonfinite numeric values, including exponent overflow."""
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Nonfinite JSON number")
    return number


def _check_depth(value: dict) -> None:
    """Bound nesting independently of the interpreter recursion limit."""
    stack = [iter(value.values())]
    while stack:
        try:
            item = next(stack[-1])
        except StopIteration:
            stack.pop()
            continue
        if isinstance(item, (dict, list)):
            if len(stack) >= MAX_JSON_DEPTH:
                raise ValueError("Peer JSON nesting exceeds limit")
            stack.append(iter(item.values() if isinstance(item, dict) else item))


def _strict_json(content: bytes) -> dict:
    """Decode UTF-8 JSON objects without ambiguous fields or numbers."""
    try:
        value = json.loads(content.decode("utf-8"),
                           object_pairs_hook=_unique_object,
                           parse_constant=_finite_number,
                           parse_float=_finite_number)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ValueError("Invalid peer JSON") from exc
    if not isinstance(value, dict):
        raise ValueError("Peer JSON must be an object")
    _check_depth(value)
    return value


def _peer_address(node: str) -> str:
    """Only a validated cluster membership IP is an outbound destination."""
    try:
        if not NODE_PATTERN.fullmatch(node):
            raise ValueError("Invalid peer node")
        with MEMBERS_FILE.open("rb") as stream:
            content = stream.read(MAX_MEMBERS_BYTES + 1)
        if len(content) > MAX_MEMBERS_BYTES:
            raise ValueError("Membership exceeds size limit")
        members = _strict_json(content)["nodelist"]
        item = members[node]
        if not isinstance(item, dict) or node == socket.gethostname().split(".")[0]:
            raise ValueError("Cannot forward to this node")
        if not isinstance(item["ip"], str):
            raise ValueError("Invalid peer IP type")
        address = ipaddress.ip_address(item["ip"])
        effective = getattr(address, "ipv4_mapped", None) or address
        if effective.is_loopback or effective.is_unspecified or effective.is_multicast:
            raise ValueError("Invalid peer IP")
        if getattr(address, "scope_id", None) is not None:
            raise ValueError("Scoped peer IP is not qualified")
        return str(address)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError("Target must be another known cluster node with a valid IP") from exc


def validate_peer(node: str, local: str, headers) -> str:
    """Reject a second hop and return the observed destination IP."""
    if node == local or headers.get(HOP_HEADER):
        raise ValueError("A second proxy hop is not allowed")
    return _peer_address(node)


@dataclass(frozen=True)
class PeerResponse:
    """Raw response returned by a peer pveproxy endpoint."""

    status: int
    body: bytes


def _expected_certificate(node: str) -> bytes:
    """Read the selected node's standard public certificate from pmxcfs."""
    if not NODE_PATTERN.fullmatch(node):
        raise ValueError("Invalid peer node")
    directory = NODES_ROOT / node
    custom = directory / "pveproxy-ssl.pem"
    if custom.exists() or custom.is_symlink():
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


def _remaining(deadline: float) -> float:
    """Return remaining monotonic budget or refuse an expired request."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Peer request deadline exceeded")
    return remaining


@contextmanager
def _network_deadline(sock: socket.socket, deadline: float):
    """Interrupt established HTTP I/O even if a peer slowly drips bytes."""
    def interrupt():
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    timer = threading.Timer(_remaining(deadline), interrupt)
    timer.daemon = True
    timer.start()
    try:
        yield
        _remaining(deadline)
    except Exception:
        _remaining(deadline)
        raise
    finally:
        timer.cancel()
        timer.join()


def _check_peer_snapshot(node: str, address: str, expected: bytes) -> None:
    """Refuse observed membership or certificate changes, not grant freshness."""
    if _peer_address(node) != address or not hmac.compare_digest(
        _expected_certificate(node), expected
    ):
        raise ValueError("Peer identity changed during request")


def forward_to_peer(node: str, method: str, path: str, body: bytes, headers) -> PeerResponse:
    """Forward through a pinned peer, without retry or implicit reconnection."""
    deadline = time.monotonic() + PEER_TIMEOUT
    address = validate_peer(node, socket.gethostname().split(".")[0], headers)
    expected = _expected_certificate(node)
    context = ssl.create_default_context(cafile=PVE_CA)
    context.check_hostname = False  # Exact node certificate checked below.
    # Numeric address: reserve half the budget each for TCP and TLS setup.
    conn = http.client.HTTPSConnection(address, 8006, context=context,
                                       timeout=_remaining(deadline) / 2)
    try:
        _connect_verified(conn, expected)
        with _network_deadline(conn.sock, deadline):
            _check_peer_snapshot(node, address, expected)
            _remaining(deadline)
            conn.request(method, "/pve-toolkit-timesync" + path,
                         body=body or None, headers=_forward_headers(headers))
            with conn.getresponse() as response:
                result = _json_response(node, response)
            _check_peer_snapshot(node, address, expected)
        return result
    finally:
        conn.close()


def _check_framing(response: http.client.HTTPResponse) -> None:
    """Reject ambiguous framing and duplicate security-relevant headers."""
    for name in ("Content-Type", "Content-Length", "Transfer-Encoding",
                 "Content-Encoding", "Content-Disposition",
                 "X-PVE-Toolkit-TimeSync-Stream"):
        if len(response.headers.get_all(name, [])) > 1:
            raise ValueError("Duplicate peer response header")
    length = response.getheader("Content-Length")
    transfer = response.getheader("Transfer-Encoding")
    if transfer is not None and (length is not None or transfer.lower() != "chunked"):
        raise ValueError("Ambiguous or unsupported peer response framing")
    if length is not None:
        if not length.isascii() or not length.isdecimal():
            raise ValueError("Invalid peer response length")
        if int(length) > MAX_PEER_BYTES:
            raise ValueError("Peer response exceeds size limit")


def _json_response(node: str, response: http.client.HTTPResponse) -> PeerResponse:
    """Accept only bounded JSON objects; never relay an archive or raw HTML."""
    _check_framing(response)
    content_type = response.getheader("Content-Type") or ""
    if response.getheader("Content-Disposition") or response.getheader("X-PVE-Toolkit-TimeSync-Stream"):
        raise ValueError("Peer archive transport is retired")
    if not _is_json(content_type):
        if response.status in {404, 501}:
            return PeerResponse(response.status, _unavailable_payload(node, response.status))
        raise ValueError("Peer response is not JSON")
    if (response.getheader("Content-Encoding") or "identity").lower() != "identity":
        raise ValueError("Encoded peer responses are not supported")
    content = response.read(MAX_PEER_BYTES + 1)
    if len(content) > MAX_PEER_BYTES:
        raise ValueError("Peer response exceeds size limit")
    if getattr(response, "length", None) not in (None, 0):
        raise ValueError("Truncated or oversized peer response")
    _strict_json(content)
    return PeerResponse(response.status, content)


def _forward_headers(headers) -> dict[str, str]:
    result = {"Accept": "application/json"}
    for name in ("Cookie", "CSRFPreventionToken", "Content-Type"):
        value = headers.get(name)
        if value:
            result[name] = value
    result[HOP_HEADER] = "1"
    return result


def _is_json(content_type: str) -> bool:
    return content_type.split(";", 1)[0].strip().lower() == "application/json"


def _unavailable_payload(node: str, status: int) -> bytes:
    """Describe a missing peer without forwarding its response body."""
    message = f"Time Sync plugin is not installed or not implemented on node {node}."
    payload = {
        "error": {
            "message": message,
            "code": "plugin_unavailable",
            "node": node,
            "status": status,
        }
    }
    return json.dumps(payload, separators=(",", ":")).encode()
