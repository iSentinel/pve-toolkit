"""Loopback-only HTTP transport for the Proxmox SR-IOV API."""

from __future__ import annotations

import argparse
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from loguru import logger

from ..audit import write_event
from ..hardware_cache import hardware_cache
from ..peer_proxy import PeerResponse, forward_to_peer, validate_peer
from ..pve_auth import AuthUser, authenticate_ticket, authorize, validate_csrf
from ..vf_cache import vf_cache
from .application import (ApiApplication, ApiError, require_current_diagnostics,
                          require_reviewed_restore)


class SriovRequestHandler(BaseHTTPRequestHandler):
    """Authenticated HTTP handler. TLS is terminated by pveproxy."""

    app = ApiApplication()

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        """Handle authenticated read requests."""
        self._handle("GET")

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        """Handle authenticated mutation requests."""
        self._handle("POST")

    def log_message(self, fmt: str, *args) -> None:
        """Route HTTP access messages through Loguru."""
        logger.debug("HTTP " + fmt, *args)

    def _handle(self, method: str) -> None:
        """Route local requests or forward remote-node requests."""
        try:
            user = self._authenticate()
            raw = self._read_body() if method == "POST" else b""
            body = self._decode_json(raw)
            _, route = self.app._parse_path(self.path)
            require_current_diagnostics(route)
            require_reviewed_restore(route)
            remote = self._target_node()
            if remote and remote != self.app.node:
                try:
                    validate_peer(remote, self.app.node, self.headers)
                except ValueError as exc:
                    raise ApiError(400, str(exc)) from exc
                if not authorize(user, remote, method != "GET"):
                    raise ApiError(403, "Insufficient Proxmox target node privileges.")
                self._send_peer(forward_to_peer(
                    remote, method, self.path, raw, self.headers
                ))
                return
            status, payload = self.app.dispatch(method, self.path, body, user)
            self._send_json(status, payload)
        except ApiError as exc:
            self._send_json(exc.status, {"error": {"message": str(exc)}})
        except Exception as exc:  # noqa: BLE001 - HTTP boundary
            logger.exception("Unhandled API error")
            write_event(
                "ERROR", "api.unhandled", "Unhandled SR-IOV API error",
                method=method, path=self.path, error=str(exc),
            )
            self._send_json(500, {"error": {"message": str(exc)}})

    def _authenticate(self) -> AuthUser:
        """Authenticate a PVE session and require CSRF for non-GET requests."""
        user = authenticate_ticket(self.headers.get("Cookie"))
        if not user:
            raise ApiError(401, "Valid Proxmox session required.")
        if self.command != "GET" and not validate_csrf(user, self.headers.get("CSRFPreventionToken")):
            raise ApiError(403, "Valid CSRFPreventionToken required.")
        return user

    def _target_node(self) -> str | None:
        """Extract node from /api/nodes/<node>/v1/... without trusting body."""
        parts = self.path.split("?", 1)[0].split("/")
        if len(parts) >= 5 and parts[1:3] == ["api", "nodes"]:
            return parts[3]
        return None

    def _read_body(self) -> bytes:
        """Read a bounded request body once so it can be forwarded unchanged."""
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

    def _decode_json(self, raw: bytes) -> dict:
        """Decode local request JSON after forwarding decisions are complete."""
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ApiError(400, "Invalid JSON body.") from exc
        if not isinstance(data, dict):
            raise ApiError(400, "JSON body must be an object.")
        return data

    def _send_peer(self, response: PeerResponse) -> None:
        """Relay only validated peer JSON."""
        self._send_bytes(
            response.status,
            response.body,
            "application/json",
        )

    def _send_json(self, status: int, payload: dict) -> None:
        """Send one JSON response with a no-store cache policy."""
        encoded = json.dumps(payload, separators=(",", ":")).encode()
        self._send_bytes(status, encoded, "application/json")

    def _send_bytes(
        self,
        status: int,
        content: bytes,
        content_type: str,
    ) -> None:
        """Send bounded-format JSON content."""
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)



def _warm_read_caches(node: str) -> None:
    """Warm expensive read-only caches without delaying daemon readiness."""
    try:
        hardware_cache.adapters()
        hardware_cache.cards()
        vf_cache.snapshot(node)
        logger.info("SR-IOV read caches warmed for {}", node)
    except Exception as exc:  # noqa: BLE001 - warm-up must stay fail-open
        logger.warning("SR-IOV cache warm-up failed: {}", exc)


def _start_cache_warmup(node: str) -> None:
    """Start one fail-open background cache warm-up worker."""
    raw = os.environ.get("PVETK_SRIOV_CACHE_WARMUP", "1").strip().lower()
    if raw in {"0", "false", "no", "off"}:
        return
    thread = threading.Thread(
        target=_warm_read_caches, args=(node,),
        name="sriov-cache-warmup", daemon=True,
    )
    thread.start()

def build_parser() -> argparse.ArgumentParser:
    """Build daemon command-line parser."""
    parser = argparse.ArgumentParser(prog="pve-toolkit-sriovd", 
        description="SR-IOV Proxmox integration daemon"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9876)
    parser.add_argument("--log-level", default="INFO")
    return parser


def main() -> None:
    """Run the loopback API server."""
    args = build_parser().parse_args()
    if os.geteuid() != 0:
        raise SystemExit("pve-toolkit-sriovd must run as root")
    logger.remove()
    logger.add(lambda msg: print(msg, end=""), level=args.log_level)
    server = ThreadingHTTPServer((args.host, args.port), SriovRequestHandler)
    logger.info("pve-toolkit-sriovd listening on {}:{}", args.host, args.port)
    SriovRequestHandler.app.jobs.reconcile()
    _start_cache_warmup(SriovRequestHandler.app.node)
    server.serve_forever()


if __name__ == "__main__":
    main()
