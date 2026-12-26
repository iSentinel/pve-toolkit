"""Headless administrator CLI used by systemd and troubleshooting."""

import argparse
import json
import os
import time
from logging.handlers import SysLogHandler

from loguru import logger

from .audit import write_event
from .executor import apply_plan
from .inventory import adapter_to_dict, list_adapters
from .models import AdapterRequest, ApplyResult
from .planner import build_plan
from .preflight_core import inspect_preflight
from .runtime import restore_all
from . import intent_review, state_init
from .discovery import get_netdevs
from .state import load_config, remove_config
from .jobs import execute_root_local_intent, require_root_local_admission
from .writer_lock import mutation_lock


def build_parser() -> argparse.ArgumentParser:
    """Build pve-toolkit-sriovctl command parser."""
    parser = argparse.ArgumentParser(prog="pve-toolkit-sriovctl")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="Show host and adapter status as JSON")
    sub.add_parser("preflight", help="Inspect host readiness without changes")
    sub.add_parser("restore", help="Apply all persisted adapter configurations")
    _add_state_parser(sub)
    _add_review_parsers(sub)
    show = sub.add_parser("show", help="Show one PCI adapter")
    show.add_argument("pci")
    plan = sub.add_parser("plan", help="Plan an adapter change")
    _add_request_args(plan)
    apply = sub.add_parser("apply", help="Apply an adapter change without prompts")
    _add_request_args(apply)
    return parser


def _add_state_parser(sub) -> None:
    """Add the 'state' command that reports or records the state folder."""
    state = sub.add_parser(
        "state", help="Check whether the SR-IOV state folder is trusted")
    action = state.add_mutually_exclusive_group()
    action.add_argument(
        "--initialize", action="store_true",
        help="Set up the folder on a clean first install (package use)")
    action.add_argument(
        "--adopt", action="store_true",
        help="Trust the current state after a read-only review (root)")
    state.add_argument(
        "--confirm", action="store_true",
        help="Required with --adopt to show the review was done")


def _add_review_parsers(sub) -> None:
    """Add the commands that resolve a failed or outdated configuration."""
    recovery = sub.add_parser(
        "recovery", help="Show or release a change that did not finish")
    recovery.add_argument(
        "--release", action="store_true",
        help="Allow changes again after you reviewed the node (root)")
    forget = sub.add_parser(
        "forget", help="Remove the saved settings of an adapter that is gone")
    forget.add_argument("pci")
    for command in (recovery, forget):
        command.add_argument(
            "--confirm", action="store_true",
            help="Required to show the review was done")


def _add_request_args(parser: argparse.ArgumentParser) -> None:
    """Add shared plan/apply arguments."""
    parser.add_argument("pci")
    parser.add_argument("--vfs", type=int, required=True)
    parser.add_argument("--mac-prefix", default="")
    parser.add_argument("--no-reset", action="store_true")


def _log_to_journal(address: str = "/dev/log") -> int | None:
    """Send the audit events of a command started by hand to the journal.

    The output of a systemd unit already goes there. Return the number of
    the loguru sink, or None when nothing was added.
    """
    if "JOURNAL_STREAM" in os.environ or not os.path.exists(address):
        return None
    handler = SysLogHandler(address=address)
    handler.ident = "pve-toolkit-sriovctl: "
    return logger.add(handler, format="{message}", level="INFO",
                      filter="pve_toolkit_sriov.audit")


def main() -> None:
    """Run requested headless administration command."""
    args = build_parser().parse_args()
    if _needs_root(args) and os.geteuid() != 0:
        raise SystemExit("This command must run as root.")
    _log_to_journal()
    try:
        output = _dispatch(args)
    except (RuntimeError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        raise SystemExit(1) from None
    print(json.dumps(output, indent=2, sort_keys=True))
    if args.command in {"restore", "apply"} and output.get("ok") is False:
        raise SystemExit(1)


def _dispatch(args: argparse.Namespace):
    """Execute one CLI command and return JSON-ready data."""
    if args.command == "status":
        return {"preflight": inspect_preflight().to_dict(), "adapters": list_adapters()}
    if args.command == "preflight":
        return inspect_preflight().to_dict()
    if args.command == "restore":
        return _restore_cli()
    if args.command == "state":
        return _state_cli(args)
    if args.command == "recovery":
        return _recovery_cli(args)
    if args.command == "forget":
        return _forget_cli(args)
    if args.command == "show":
        return adapter_to_dict(args.pci)
    request = AdapterRequest(
        pci=args.pci,
        vf_count=args.vfs,
        mac_prefix=args.mac_prefix,
        reset_vfs=not args.no_reset,
    )
    if args.command == "apply":
        return _apply_cli(request)
    return build_plan(request).to_dict()


def _needs_root(args: argparse.Namespace) -> bool:
    """Return True for commands that change the node."""
    if args.command == "state":
        return args.initialize or args.adopt
    if args.command == "recovery":
        return args.release
    return args.command in {"restore", "apply", "forget"}


def _recovery_cli(args: argparse.Namespace) -> dict:
    """Show the note of an unfinished change, or release it after a review."""
    if not args.release:
        return intent_review.observe()
    if not args.confirm:
        raise ValueError("--release needs --confirm after a review of the node")
    return intent_review.release()


def _forget_cli(args: argparse.Namespace) -> dict:
    """Remove saved settings only when the node has no such adapter."""
    if not args.confirm:
        raise ValueError("forget needs --confirm")
    pci = args.pci.lower().removeprefix("0000:")
    with mutation_lock():
        require_root_local_admission()
        if load_config(pci) is None:
            raise ValueError(f"No saved settings for adapter {pci}")
        if get_netdevs(pci):
            raise ValueError(f"Adapter {pci} is present; use 'apply {pci} --vfs 0'")
        write_event("WARNING", "state.forget", "Saved adapter settings removed",
                    pci=pci, source="cli")
        remove_config(pci)
    return {"ok": True, "pci": pci, "removed": True}


def _state_cli(args: argparse.Namespace) -> dict:
    """Report the state folder, or set it up / adopt it under the lock."""
    if args.adopt and not args.confirm:
        raise ValueError("--adopt needs --confirm after a read-only review")
    if not (args.initialize or args.adopt):
        return state_init.observe()
    with mutation_lock():
        if args.adopt:
            return state_init.adopt()
        return state_init.initialize()


def _restore_cli() -> dict:
    """Restore persistent state with the same audit semantics as API jobs."""
    with mutation_lock():
        require_root_local_admission()
        return execute_root_local_intent(
            "restore-all", lambda: _audited_cli("restore-all", restore_all))


def _apply_cli(request: AdapterRequest) -> dict:
    """Build and execute the plan inside the same cooperating lock."""
    with mutation_lock():
        require_root_local_admission()
        plan = build_plan(request)
        return execute_root_local_intent(
            "adapter-apply", lambda: _audited_cli(
                "adapter-apply", lambda: _apply_result(plan)))


def _apply_result(plan) -> dict:
    """Require a typed successful executor result before clearing intent."""
    result = apply_plan(plan)
    if not isinstance(result, ApplyResult):
        raise RuntimeError("Adapter apply outcome unconfirmed")
    return {**result.to_dict(), "ok": True}


def _audited_cli(action: str, function):
    """Audit a privileged CLI mutation and preserve the original exception."""
    actor = os.environ.get("SUDO_USER") or os.environ.get("USER") or "root"
    started = time.monotonic()
    write_event("INFO", "mutation.start", "CLI mutation started",
                operation=action, actor=actor, source="cli")
    try:
        result = function()
    except Exception as exc:
        _log_cli_failure(action, actor, started, exc)
        raise
    if isinstance(result, dict) and result.get("ok") is False:
        _log_cli_result_failure(action, actor, started, result)
    else:
        _log_cli_success(action, actor, started, result)
    return result


def _log_cli_success(action: str, actor: str, started: float, result) -> None:
    """Write one successful CLI mutation event."""
    write_event(
        "INFO", "mutation.complete", "CLI mutation completed",
        operation=action, actor=actor, source="cli", status="success",
        duration_ms=int((time.monotonic() - started) * 1000), result=result,
    )


def _log_cli_failure(
    action: str, actor: str, started: float, exc: Exception
) -> None:
    """Write one failed CLI mutation event."""
    write_event(
        "ERROR", "mutation.failed", "CLI mutation failed",
        operation=action, actor=actor, source="cli", status="failed",
        duration_ms=int((time.monotonic() - started) * 1000),
        error=str(exc), error_class=type(exc).__name__,
    )


def _log_cli_result_failure(
    action: str, actor: str, started: float, result: dict
) -> None:
    """Audit an aggregate restore that completed with per-PF failures."""
    write_event(
        "ERROR", "mutation.failed", "CLI mutation completed with failures",
        operation=action, actor=actor, source="cli", status="failed",
        duration_ms=int((time.monotonic() - started) * 1000), result=result,
    )


if __name__ == "__main__":
    main()
