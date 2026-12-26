"""JSON CLI bridge used by the Proxmox Perl API module."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Callable

from . import PROTOCOL, __version__
from .client import MutationOutcomeUnknown, ProxmoxClient, VirtualNvmeError
from .diagnostics import log_event
from .engine import (
    attach_existing,
    candidates,
    detach,
    layout,
    preflight,
    repair,
    remap_slots,
    set_params,
    verify,
)


def parser() -> argparse.ArgumentParser:
    """Build the intentionally small management CLI."""
    root = argparse.ArgumentParser(prog="pve-toolkit-vnvme")
    root.add_argument("--version", action="version", version=__version__)
    root.add_argument("--protocol", action="version", version=str(PROTOCOL),
                      help="show the compatibility number for migration and exit")
    root.add_argument("--dry-run", action="store_true")
    sub = root.add_subparsers(dest="command", required=True)
    for name in ("layout", "candidates", "preflight", "verify"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--vmid", required=True)
    _attach_parser(sub)
    _detach_parser(sub)
    _params_parser(sub)
    fix = sub.add_parser("repair")
    fix.add_argument("--vmid", required=True)
    fix.add_argument("--apply", action="store_true")
    remap = sub.add_parser("remap")
    remap.add_argument("--vmid", required=True)
    remap.add_argument(
        "--map", dest="remap", action="append", required=True,
        help="NVMe index to unused slot mapping, for example 0=unused0",
    )
    return root


def _attach_parser(sub) -> None:
    """Register attach arguments."""
    cmd = sub.add_parser("attach")
    cmd.add_argument("--vmid", required=True)
    cmd.add_argument("--slot", required=True)
    _common_nvme_options(cmd, include_index=True)


def _detach_parser(sub) -> None:
    """Register detach arguments."""
    cmd = sub.add_parser("detach")
    cmd.add_argument("--vmid", required=True)
    cmd.add_argument("--index", required=True, type=int)


def _params_parser(sub) -> None:
    """Register set-params arguments."""
    cmd = sub.add_parser("set-params")
    cmd.add_argument("--vmid", required=True)
    cmd.add_argument("--index", required=True, type=int)
    _common_nvme_options(cmd, include_index=False)


def _common_nvme_options(cmd, include_index: bool) -> None:
    """Register the shared, whitelisted controller/namespace fields."""
    if include_index:
        cmd.add_argument("--nvme-index", dest="requested_index", default="")
    for name in ("serial", "nsid", "eui64", "logical-block-size", "physical-block-size"):
        cmd.add_argument(f"--{name}", default=None)
    for name in ("max-ioqpairs", "msix-qsize", "mdts", "ms", "mset", "pi", "pil", "pif"):
        cmd.add_argument(f"--{name}", default=None)
    for name in ("use-intel-id", "ocp"):
        cmd.add_argument(f"--{name}", choices=("0", "1"), default=None)
    cmd.add_argument("--format", choices=("raw", "qcow2", "vmdk"), default=None)
    cmd.add_argument("--cache", default=None)
    cmd.add_argument("--aio", default=None)


def _options(args: argparse.Namespace) -> dict[str, str]:
    """Convert argparse names to engine option names."""
    mapping = {
        "requested_index": "index",
        "logical_block_size": "logical_block_size",
        "physical_block_size": "physical_block_size",
        "max_ioqpairs": "max_ioqpairs",
        "msix_qsize": "msix_qsize",
        "use_intel_id": "use_intel_id",
    }
    ignored = {"command", "vmid", "dry_run", "index", "apply"}
    result = {}
    for key, value in vars(args).items():
        if key in ignored or value is None:
            continue
        result[mapping.get(key, key)] = str(value)
    return result


def dispatch(args: argparse.Namespace, client: ProxmoxClient):
    """Run the selected action."""
    if _mutation_command(args):
        raise VirtualNvmeError(
            "Virtual NVMe mutation admission HOLD: durable recovery barrier is unqualified"
        )
    read: dict[str, Callable] = {
        "layout": layout,
        "candidates": candidates,
        "preflight": preflight,
        "verify": verify,
    }
    if args.command in read:
        return read[args.command](client, args.vmid)
    if args.command == "attach":
        return attach_existing(client, args.vmid, args.slot, _options(args))
    if args.command == "detach":
        return detach(client, args.vmid, args.index)
    if args.command == "set-params":
        return set_params(client, args.vmid, args.index, _options(args))
    if args.command == "repair":
        return repair(client, args.vmid, args.apply)
    if args.command == "remap":
        return remap_slots(client, args.vmid, _parse_remap(args.remap))
    raise VirtualNvmeError(f"Unsupported action: {args.command}")


def _parse_remap(values: list[str]) -> list[tuple[int, str]]:
    """Parse ``INDEX=unusedN`` remap arguments from a trusted CLI boundary."""
    result: list[tuple[int, str]] = []
    for value in values:
        if "=" not in value:
            raise VirtualNvmeError(f"Invalid remap value: {value}")
        raw_index, slot = value.split("=", 1)
        if not raw_index.isdigit() or not slot.startswith("unused") or not slot[6:].isdigit():
            raise VirtualNvmeError(f"Invalid remap value: {value}")
        result.append((int(raw_index), slot))
    return result


def _mutation_command(args: argparse.Namespace) -> bool:
    """Return whether a CLI call changes VM configuration."""
    if args.command in {"attach", "detach", "set-params", "remap"}:
        return True
    return args.command == "repair" and bool(args.apply)


def main() -> int:
    """Emit exactly one JSON document for the PVE API wrapper."""
    args = parser().parse_args()
    client = ProxmoxClient(dry_run=args.dry_run)
    vmid = str(getattr(args, "vmid", ""))
    mutating = _mutation_command(args)
    if mutating:
        log_event("INFO", "cli.start", requested_action=args.command, vmid=vmid)
    try:
        result = dispatch(args, client)
        if mutating:
            failed = result.get("status") == "error"
            log_event("ERROR" if failed else "INFO",
                      "cli.error" if failed else "cli.ok")
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("status") != "error" else 2
    except (VirtualNvmeError, ValueError) as exc:
        log_event(
            "ERROR", "cli.error", requested_action=args.command, vmid=vmid, error=str(exc),
        )
        error = {
            "status": "error",
            "action": args.command,
            "vmid": vmid,
            "message": str(exc),
            "changes": [],
            "data": {},
            "engine_version": __version__,
            "storage_mutation": False,
        }
        if isinstance(exc, MutationOutcomeUnknown):
            error["operation_outcome"] = "unknown"
            error["replay_allowed"] = False
            error["changes"] = None
            if exc.cleanup_unverified:
                error["cleanup"] = "unverified"
        print(json.dumps(error, sort_keys=True))
        return 2


if __name__ == "__main__":
    sys.exit(main())
