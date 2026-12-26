"""Local request channel between the native PVE API and Toolkit services.

The Proxmox API (``pvedaemon``) authenticates every browser and API-token
request, checks the documented privileges and forwards the request to the
node that owns it. It then hands the already-authenticated request to a
Toolkit service through a Unix socket that only ``root`` can open.

This module is the service side of that channel. It never reads cookies,
tickets or CSRF tokens: identity is the ``userid`` that the native API
passes along, and the socket permissions decide who may talk to it.

Wire format (one request per connection)::

    request:  {"method": "GET", "path": "/api/nodes/n1/v1/status",
               "body": {}, "userid": "root@pam"}\\n
    response: {"status": 200, "payload": {...}}\\n
"""

from __future__ import annotations

import json
import os
import socket
import socketserver
import stat
import struct
from pathlib import Path
from typing import Any, Callable

from loguru import logger

# Largest accepted request line. Bodies are small JSON forms.
MAX_REQUEST_BYTES = 1024 * 1024
# How long one client may take to send its request line.
READ_TIMEOUT_SECONDS = 30
ALLOWED_METHODS = frozenset({"GET", "POST"})

# A dispatcher receives (method, path, body, userid) and returns
# (HTTP status, JSON payload).
Dispatcher = Callable[[str, str, dict, str], tuple[int, dict]]


class BridgeError(Exception):
    """A request that is malformed before it reaches the service."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def peer_uid(connection: socket.socket) -> int:
    """Return the Unix user id of the process on the other socket end."""
    raw = connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
    )
    _pid, uid, _gid = struct.unpack("3i", raw)
    return uid


def parse_request(line: bytes) -> tuple[str, str, dict, str]:
    """Validate one request line and return its four fields.

    Every field is checked for type and basic shape so that the service
    code behind the dispatcher only sees well-formed input.
    """
    try:
        data = json.loads(line)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise BridgeError(400, "Request is not valid JSON.") from exc
    if not isinstance(data, dict):
        raise BridgeError(400, "Request must be a JSON object.")
    method, path = data.get("method"), data.get("path")
    body, userid = data.get("body", {}), data.get("userid")
    if method not in ALLOWED_METHODS:
        raise BridgeError(405, "Unsupported request method.")
    if not isinstance(path, str) or not path.startswith("/api/nodes/"):
        raise BridgeError(400, "Request path is invalid.")
    if not isinstance(body, dict):
        raise BridgeError(400, "Request body must be a JSON object.")
    if not isinstance(userid, str) or not userid or "\n" in userid:
        raise BridgeError(400, "Authenticated user is missing.")
    return method, path, body, userid


def run_dispatcher(dispatch: Dispatcher, line: bytes) -> tuple[int, dict]:
    """Run the service dispatcher and turn every failure into a status.

    Service errors carry their HTTP status in a ``status`` attribute.
    Unexpected errors become status 500 and are written to the log.
    """
    try:
        method, path, body, userid = parse_request(line)
    except BridgeError as exc:
        return exc.status, {"error": {"message": str(exc)}}
    route = path.split("?", 1)[0]
    try:
        status, payload = dispatch(method, path, body, userid)
    except Exception as exc:  # noqa: BLE001 - the channel boundary
        status = getattr(exc, "status", None)
        if not isinstance(status, int) or not 400 <= status <= 599:
            logger.exception("request failed method={} path={}", method, route)
            status = 500
        payload = {"error": {"message": str(exc)}}
    logger.info(
        "request method={} path={} user={} status={}",
        method,
        route,
        userid,
        status,
    )
    return status, payload


class _Handler(socketserver.StreamRequestHandler):
    """Serve exactly one request on one accepted connection."""

    dispatch: Dispatcher
    # Unix user id allowed to connect. Always root (0) in production;
    # tests pass their own user id.
    allowed_uid: int = 0

    def handle(self) -> None:
        """Read one line, check the caller, answer with one line."""
        self.connection.settimeout(READ_TIMEOUT_SECONDS)
        # Read before a refusal too: a caller that is still sending when the
        # connection closes gets "Broken pipe" instead of the answer.
        line = self.rfile.readline(MAX_REQUEST_BYTES + 1)
        if peer_uid(self.connection) != self.allowed_uid:
            # Only root (pvedaemon) may use the channel.
            self._reply(403, {"error": {"message": "Caller is not root."}})
            return
        if len(line) > MAX_REQUEST_BYTES or not line.endswith(b"\n"):
            self._reply(413, {"error": {"message": "Request is too large."}})
            return
        status, payload = run_dispatcher(type(self).dispatch, line)
        self._reply(status, payload)

    def _reply(self, status: int, payload: dict[str, Any]) -> None:
        """Write one response line."""
        message = {"status": status, "payload": payload}
        self.wfile.write(
            json.dumps(message, separators=(",", ":")).encode() + b"\n"
        )


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    """Threaded Unix socket server; worker threads never block shutdown."""

    daemon_threads = True


def _prepare_socket_path(path: Path) -> None:
    """Remove a stale socket left by an earlier run, never other files."""
    if path.is_symlink():
        raise RuntimeError(f"refusing symbolic link at {path}")
    if path.exists():
        if not stat.S_ISSOCK(path.lstat().st_mode):
            raise RuntimeError(f"refusing to replace non-socket {path}")
        path.unlink()


def request(
    socket_path: str,
    path: str,
    userid: str = "root@pam",
    timeout: float = 10.0,
) -> tuple[int, dict]:
    """Send one GET request to a local service and return its answer.

    Used by package health checks and tests. The native API uses the Perl
    client in PVE::PVEToolkit::Bridge instead.
    """
    message = {"method": "GET", "path": path, "body": {}, "userid": userid}
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(socket_path)
        client.sendall(json.dumps(message).encode() + b"\n")
        with client.makefile("rb") as stream:
            answer = json.loads(stream.readline(MAX_REQUEST_BYTES * 8))
    return int(answer["status"]), answer["payload"]


def make_server(
    socket_path: str, dispatch: Dispatcher, allowed_uid: int = 0
) -> _Server:
    """Create the listening socket (mode 0600) without serving yet.

    The parent directory is normally created by systemd
    (``RuntimeDirectory=``) with mode 0700 and owner root.
    """
    path = Path(socket_path)
    _prepare_socket_path(path)
    handler = type(
        "BoundHandler",
        (_Handler,),
        {"dispatch": staticmethod(dispatch), "allowed_uid": allowed_uid},
    )
    previous = os.umask(0o177)
    try:
        server = _Server(str(path), handler)
    finally:
        os.umask(previous)
    logger.info("listening on {}", path)
    return server


def serve(socket_path: str, dispatch: Dispatcher) -> None:
    """Listen on ``socket_path`` and serve root requests until stopped."""
    with make_server(socket_path, dispatch) as server:
        server.serve_forever()
