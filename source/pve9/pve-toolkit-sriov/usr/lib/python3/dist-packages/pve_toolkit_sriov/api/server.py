"""Local service behind the native PVE API for SR-IOV.

The native API method (PVE::API2::PVEToolkit::SRIOV) authenticates the
caller, checks privileges, forwards the call to the right node and then
sends it here through a root-only Unix socket. This file only starts that
socket service; all SR-IOV rules live in ``application.py``.

Run ``pve-toolkit-sriovd --help`` for the command-line options.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading

from loguru import logger
from pve_toolkit_bridge import serve

from ..audit import write_event
from ..hardware_cache import hardware_cache
from ..pve_auth import AuthUser
from ..vf_cache import vf_cache
from .application import ApiApplication

DEFAULT_SOCKET = "/run/pve-toolkit-sriovd/api.sock"
APP = ApiApplication()


def dispatch(
    method: str, path: str, body: dict, userid: str
) -> tuple[int, dict]:
    """Pass one authenticated request to the SR-IOV application.

    Unexpected errors are also written to the SR-IOV audit log so that they
    stay visible next to the changes they may have interrupted.
    """
    try:
        return APP.dispatch(method, path, body, AuthUser(userid))
    except Exception as exc:
        if not isinstance(getattr(exc, "status", None), int):
            write_event(
                "ERROR",
                "api.unhandled",
                "Unhandled SR-IOV API error",
                method=method,
                path=path.split("?", 1)[0],
                error=str(exc),
            )
        raise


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
        target=_warm_read_caches,
        args=(node,),
        name="sriov-cache-warmup",
        daemon=True,
    )
    thread.start()


def build_parser() -> argparse.ArgumentParser:
    """Build the daemon command-line parser."""
    parser = argparse.ArgumentParser(
        prog="pve-toolkit-sriovd",
        description="SR-IOV service for the native Proxmox VE API. It listens "
        "on a root-only Unix socket; it never opens a network port.",
    )
    parser.add_argument(
        "--socket",
        default=DEFAULT_SOCKET,
        help="Unix socket path (default: %(default)s)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        help="DEBUG, INFO, WARNING or ERROR (default: %(default)s)",
    )
    return parser


def main() -> None:
    """Run the socket service until systemd stops it."""
    args = build_parser().parse_args()
    if os.geteuid() != 0:
        raise SystemExit("pve-toolkit-sriovd must run as root")
    logger.remove()
    logger.add(
        sys.stderr,
        level=args.log_level.upper(),
        format="{level} {message}",
        colorize=False,
    )
    APP.jobs.reconcile()
    _start_cache_warmup(APP.node)
    serve(args.socket, dispatch)


if __name__ == "__main__":
    main()
