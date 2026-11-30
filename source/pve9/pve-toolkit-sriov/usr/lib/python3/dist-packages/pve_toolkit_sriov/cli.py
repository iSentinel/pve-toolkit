"""Retired command-line entry point; use the independent headless CLI."""

import argparse
import os
import sys

from loguru import logger

from .constants import DEFAULT_VF_COUNT, MAX_VF_COUNT
from .mac import is_valid_prefix
from .validation import ValidationError, validate_interface_name
from .system import CommandError


_EXAMPLES = "Legacy mutation CLI is retired. Use pve-toolkit-sriovctl --help."


def build_parser() -> argparse.ArgumentParser:
    """
    Build and return the argument parser.

    Returns:
        Configured ArgumentParser instance.
    """
    parser = argparse.ArgumentParser(
        prog="pve-toolkit-sriov",
        description=(
            "Retired SR-IOV mutation CLI. Use pve-toolkit-sriovctl."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_EXAMPLES,
    )
    _add_mode_args(parser)
    _add_iface_arg(parser)
    _add_numvfs_arg(parser)
    _add_mac_arg(parser)
    _add_misc_args(parser)
    return parser


def _add_mode_args(parser: argparse.ArgumentParser) -> None:
    """Add the --interactive and --no-reset flags."""
    parser.add_argument(
        "--interactive",
        action="store_true",
        help=(
            "Retired guided mode; no changes are permitted."
        ),
    )
    parser.add_argument(
        "--no-reset",
        action="store_true",
        help=(
            "Do not reset existing VFs to 0 before applying. "
            "Incompatible with --numvfs 0."
        ),
    )


def _add_iface_arg(parser: argparse.ArgumentParser) -> None:
    """Add the -i / --iface argument."""
    parser.add_argument(
        "-i", "--iface",
        dest="ifaces",
        action="append",
        metavar="IFACE",
        help=(
            "Physical Function interface name, e.g. ens1f0np0. "
            "Repeat for multiple adapters."
        ),
    )


def _add_numvfs_arg(parser: argparse.ArgumentParser) -> None:
    """Add the -n / --numvfs argument."""
    parser.add_argument(
        "-n", "--numvfs",
        dest="vf_counts",
        action="append",
        metavar="COUNT",
        type=int,
        help=(
            f"VF count for the preceding -i. "
            f"Default: {DEFAULT_VF_COUNT}. Max: {MAX_VF_COUNT}. "
            "Use 0 to disable SR-IOV."
        ),
    )


def _add_mac_arg(parser: argparse.ArgumentParser) -> None:
    """Add the -m / --mac-prefix argument."""
    parser.add_argument(
        "-m", "--mac-prefix",
        dest="mac_prefixes",
        action="append",
        metavar="PREFIX",
        help=(
            "5-octet MAC prefix for the preceding -i, "
            "e.g. 04:3f:72:d4:c2. "
            "Default: reuse existing or generate randomly."
        ),
    )


def _add_misc_args(parser: argparse.ArgumentParser) -> None:
    """Add the --log-level argument."""
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Log verbosity level. Default: INFO.",
    )


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_args(
    parser: argparse.ArgumentParser,
    args: argparse.Namespace,
) -> None:
    """
    Validate argument combinations and fill in defaults.

    Pads vf_counts and mac_prefixes lists to the same length as ifaces.
    Exits with an error on any invalid combination.

    Args:
        parser: Used to call parser.error() on invalid input.
        args:   Parsed arguments namespace, modified in place.
    """
    if args.interactive:
        return

    if not args.ifaces:
        parser.error(
            "Specify at least one -i, or use --interactive."
        )

    counts = list(args.vf_counts or [])
    prefixes = list(args.mac_prefixes or [])
    if len(counts) > len(args.ifaces):
        parser.error("More -n values were given than -i interfaces.")
    if len(prefixes) > len(args.ifaces):
        parser.error("More -m values were given than -i interfaces.")
    while len(counts) < len(args.ifaces):
        counts.append(DEFAULT_VF_COUNT)
    while len(prefixes) < len(args.ifaces):
        prefixes.append("")
    args.vf_counts = counts
    args.mac_prefixes = prefixes

    for iface, count, prefix in zip(
        args.ifaces, counts, prefixes
    , strict=False):
        _validate_single_adapter(parser, iface, count, prefix, args.no_reset)


def _validate_single_adapter(
    parser: argparse.ArgumentParser,
    iface: str,
    count: int,
    prefix: str,
    no_reset: bool,
) -> None:
    """
    Validate the parameters for one adapter.

    Args:
        parser:   Used to call parser.error() on invalid input.
        iface:    Interface name.
        count:    Requested VF count.
        prefix:   MAC prefix string, or empty string.
        no_reset: Whether --no-reset flag was given.
    """
    if count < 0:
        parser.error(f"-n must be >= 0 (got {count} for {iface}).")
    if count > MAX_VF_COUNT:
        parser.error(
            f"-n must be <= {MAX_VF_COUNT} (got {count} for {iface})."
        )
    if count == 0 and no_reset:
        parser.error("--no-reset is incompatible with -n 0.")
    if prefix and not is_valid_prefix(prefix):
        parser.error(
            f"Invalid MAC prefix '{prefix}' for {iface}. "
            "Expected 5 octets, e.g. 04:3f:72:d4:c2."
        )
    try:
        validate_interface_name(iface)
    except ValidationError as exc:
        parser.error(str(exc))


# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

def _configure_logging(level: str) -> None:
    """
    Set up loguru with a clean single-line format.

    Removes the default handler first to avoid duplicate output.

    Args:
        level: Log level string, e.g. "INFO".
    """
    logger.remove()
    logger.add(
        sys.stderr,
        level=level,
        format="<level>{level: <8}</level> {message}",
        colorize=True,
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    """
    Parse arguments, set up logging, and run the appropriate workflow.

    This is the single entry point for the tool.
    """
    parser = build_parser()
    args = parser.parse_args()
    _validate_args(parser, args)
    _configure_logging(args.log_level)

    if os.geteuid() != 0:
        logger.error("This script must be run as root (sudo).")
        sys.exit(1)

    try:
        _run_selected_mode(args)
    except (CommandError, OSError, ValidationError, ValueError, RuntimeError) as exc:
        logger.error("{}", exc)
        sys.exit(1)


def _run_selected_mode(args: argparse.Namespace) -> None:
    """Refuse the inherited mutation workflow without invoking its helpers."""
    raise RuntimeError("Legacy SR-IOV CLI retired; use pve-toolkit-sriovctl")
