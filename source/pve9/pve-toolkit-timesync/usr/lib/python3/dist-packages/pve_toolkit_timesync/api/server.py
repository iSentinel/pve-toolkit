"""Loopback HTTP server used behind pveproxy."""

from __future__ import annotations

import argparse
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from loguru import logger

from .. import __version__
from ..peer_proxy import PeerResponse, forward_to_peer, validate_peer
from ..pve_auth import AuthUser, authenticate_ticket, authorize, validate_csrf
from .application import ApiApplication, ApiError



class RequestHandler(BaseHTTPRequestHandler):
    """HTTP transport. TLS and browser-facing authentication remain owned by pveproxy."""

    app = ApiApplication()

    def do_GET(self) -> None:  # noqa: N802
        """Handle a GET request received from the local Proxmox proxy."""
        self._handle("GET")

    def do_POST(self) -> None:  # noqa: N802
        """Handle a POST request received from the local Proxmox proxy."""
        self._handle("POST")

    def log_message(self, fmt: str, *args) -> None:
        """Disable the base HTTP server logger because Loguru records requests."""
        return

    def _handle(self, method: str) -> None:
        user = "unauthenticated"
        try:
            if method == "GET" and self.path.split("?", 1)[0] == "/health":
                self._send_json(200, {"status": "ok", "version": __version__})
                return
            auth_user = self._authenticate()
            user = auth_user.userid
            raw = self._read_body() if method == "POST" else b""
            body = self._decode_json(raw)
            _, route, query = self.app._parse_route(self.path)
            self.app.require_observation(method, route, query)
            target = self._target_node()
            if target and target != self.app.node:
                try:
                    validate_peer(target, self.app.node, self.headers)
                except ValueError as exc:
                    raise ApiError(400, str(exc)) from exc
                if not authorize(auth_user, target, self.app._write_required(method, route)):
                    raise ApiError(403, "Insufficient Proxmox target node privileges.")
                peer = forward_to_peer(target, method, self.path, raw, self.headers)
                logger.info("proxy request method={} node={} status={}", method, target, peer.status)
                self._send_peer(peer)
                return
            status, payload = self.app.dispatch(method, self.path, body, auth_user)
            logger.info("api request method={} path={} user={} status={}", method, self._safe_path(), user, status)
            self._send_json(status, payload)
        except ApiError as exc:
            logger.warning(
                "api error method={} path={} user={} status={} error={}",
                method, self._safe_path(), user, exc.status, exc,
            )
            self._send_json(exc.status, {"error": {"message": str(exc)}})
        except Exception as exc:  # noqa: BLE001
            logger.exception("api failure method={} path={} user={}", method, self._safe_path(), user)
            self._send_json(500, {"error": {"message": str(exc)}})

    def _authenticate(self) -> AuthUser:
        user = authenticate_ticket(self.headers.get("Cookie"))
        if not user:
            raise ApiError(401, "Valid Proxmox session required.")
        if self.command != "GET" and not validate_csrf(user, self.headers.get("CSRFPreventionToken")):
            raise ApiError(403, "Valid CSRFPreventionToken required.")
        return user

    def _target_node(self) -> str | None:
        parts = self.path.split("?", 1)[0].split("/")
        if len(parts) >= 5 and parts[1:3] == ["api", "nodes"]:
            return parts[3]
        return None

    def _read_body(self) -> bytes:
        if self.headers.get("Transfer-Encoding"):
            raise ApiError(400, "Transfer-Encoding is not supported.")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) > 1:
            raise ApiError(400, "Duplicate Content-Length.")
        raw_length = self.headers.get("Content-Length", "0")
        if not raw_length.isascii() or not raw_length.isdecimal():
            raise ApiError(400, "Invalid Content-Length.")
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise ApiError(400, "Invalid Content-Length.") from exc
        if length > 1024 * 1024:
            raise ApiError(413, "Request body is too large.")
        return self.rfile.read(length) if length else b""

    @staticmethod
    def _decode_json(raw: bytes) -> dict:
        if not raw:
            return {}
        try:
            value = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ApiError(400, "Invalid JSON body.") from exc
        if not isinstance(value, dict):
            raise ApiError(400, "JSON body must be an object.")
        return value

    def _send_peer(self, peer: PeerResponse) -> None:
        """Send only the validated JSON peer observation."""
        self.send_response(peer.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(peer.body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(peer.body)

    def _send_json(self, status: int, payload: dict) -> None:
        encoded = json.dumps(payload, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _safe_path(self) -> str:
        return self.path.split("?", 1)[0]


def build_parser() -> argparse.ArgumentParser:
    """Build and return the command-line argument parser."""
    parser = argparse.ArgumentParser(prog="pve-toolkit-timesyncd", description="Proxmox KVM PTP integration daemon")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9877)
    return parser


def main() -> None:
    """Run the command-line entry point."""
    args = build_parser().parse_args()
    if os.geteuid() != 0:
        raise SystemExit("pve-toolkit-timesyncd must run as root")
    logger.remove()
    logger.add(
        sys.stderr,
        level=os.environ.get("PVETK_TIMESYNC_LOG_LEVEL", "INFO").upper(),
        format="{time:YYYY-MM-DDTHH:mm:ss} {level} {message}",
        colorize=False,
    )
    logger.info("starting pve-toolkit-timesyncd version={} listen={}:{}", __version__, args.host, args.port)
    server = ThreadingHTTPServer((args.host, args.port), RequestHandler)
    server.serve_forever()


if __name__ == "__main__":
    main()
