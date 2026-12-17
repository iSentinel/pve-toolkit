"""Local service behind the native PVE API for Time Sync.

The native API method (PVE::API2::PVEToolkit::TimeSync) authenticates the
caller, checks privileges, forwards the call to the right node and then
sends read requests here through a root-only Unix socket. Changes never
come through this service: they run as native PVE tasks (``task_runner``).

Run ``pve-toolkit-timesyncd --help`` for the command-line options.
"""

from __future__ import annotations

import argparse
import os
import sys

from loguru import logger
from pve_toolkit_bridge import serve

from .. import __version__
from ..pve_auth import AuthUser
from .application import ApiApplication

DEFAULT_SOCKET = "/run/pve-toolkit-timesyncd/api.sock"
APP = ApiApplication()


def dispatch(
    method: str, path: str, body: dict, userid: str
) -> tuple[int, dict]:
    """Pass one authenticated read request to the Time Sync application."""
    return APP.dispatch(method, path, body, AuthUser(userid))


def build_parser() -> argparse.ArgumentParser:
    """Build and return the command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="pve-toolkit-timesyncd",
        description="Time Sync service for the native Proxmox VE API. It "
        "listens on a root-only Unix socket; it never opens a "
        "network port.",
    )
    parser.add_argument(
        "--socket",
        default=DEFAULT_SOCKET,
        help="Unix socket path (default: %(default)s)",
    )
    return parser


def main() -> None:
    """Run the socket service until systemd stops it."""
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
    logger.info(
        "starting pve-toolkit-timesyncd version={} socket={}",
        __version__,
        args.socket,
    )
    serve(args.socket, dispatch)


if __name__ == "__main__":
    main()
