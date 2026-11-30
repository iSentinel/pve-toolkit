"""
User interface helpers.

All terminal output and user input goes through this module.
Uses Rich for formatted output. Questionary is optional; plain input is the fallback.
"""

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .constants import (
    ADAPTER_TABLE_LABEL_WIDTH,
    DEFAULT_VF_COUNT,
    MAX_VF_COUNT,
)
from .discovery import AdapterInfo

console = Console()


# ---------------------------------------------------------------------------
# Basic output helpers
# ---------------------------------------------------------------------------

def print_header(text: str) -> None:
    """Print a section header inside a bordered panel."""
    console.print(Panel(f"[bold]{text}[/bold]", expand=False))


def print_success(text: str) -> None:
    """Print a success message in green."""
    console.print(f"[green]✓[/green] {text}")


def print_warning(text: str) -> None:
    """Print a warning message in yellow."""
    console.print(f"[yellow]⚠[/yellow]  {text}")


def print_error(text: str) -> None:
    """Print an error message in red."""
    console.print(f"[red]✗[/red] {text}")


def print_info(text: str) -> None:
    """Print an informational message."""
    console.print(f"  {text}")


# ---------------------------------------------------------------------------
# Interactive prompts
# ---------------------------------------------------------------------------

def confirm(question: str, default: bool = False) -> bool:
    """
    Ask a yes/no question and return the user's answer.

    Pressing Enter without typing returns the default value (False = No).

    Args:
        question: Question text shown to the user.
        default:  Value returned when the user presses Enter.

    Returns:
        True for yes, False for no or cancelled.
    """
    try:
        import questionary
        return questionary.confirm(question, default=default).ask() or False
    except ImportError:
        suffix = " [Y/n] " if default else " [y/N] "
        answer = input(question + suffix).strip().lower()
        if not answer:
            return default
        return answer in {"y", "yes"}


def ask_text(prompt: str, default: str = "") -> str:
    """
    Ask the user to enter a text value.

    Args:
        prompt:  Prompt text shown to the user.
        default: Value returned when the user presses Enter.

    Returns:
        Text the user entered, or the default if Enter was pressed.
    """
    try:
        import questionary
        result = questionary.text(prompt, default=default).ask()
        return result if result is not None else default
    except ImportError:
        suffix = f" [{default}]" if default else ""
        result = input(prompt + suffix + ": ").strip()
        return result or default


def select_from_list(prompt: str, choices: list[str]) -> str | None:
    """
    Ask the user to pick one item from a list.

    Args:
        prompt:  Prompt text shown to the user.
        choices: List of options to display.

    Returns:
        The selected string, or None if the user cancelled.
    """
    try:
        import questionary
        return questionary.select(prompt, choices=choices).ask()
    except ImportError:
        console.print(prompt)
        for index, choice in enumerate(choices, start=1):
            console.print(f"  {index}) {choice}")
        raw = input("Selection: ").strip()
        if not raw.isdigit():
            return None
        index = int(raw) - 1
        return choices[index] if 0 <= index < len(choices) else None


# ---------------------------------------------------------------------------
# Adapter display
# ---------------------------------------------------------------------------

def show_adapter_info(adapter: AdapterInfo) -> None:
    """
    Display a formatted table with all discovered adapter information.

    Args:
        adapter: Adapter information to display.
    """
    table = _build_adapter_table(adapter)
    console.print(
        Panel(
            table,
            title=f"[bold]Adapter {adapter.pci}[/bold]",
            expand=False,
        )
    )


def _build_adapter_table(adapter: AdapterInfo) -> Table:
    """
    Build a Rich table with all adapter fields.

    Args:
        adapter: Adapter information to display.

    Returns:
        Populated Rich Table object.
    """
    table = Table(box=box.SIMPLE, show_header=False, padding=(0, 1))
    table.add_column(
        "Field", style="bold cyan", width=ADAPTER_TABLE_LABEL_WIDTH
    )
    table.add_column("Value")

    rows: list[tuple[str, str]] = [
        ("PCI address",          adapter.pci),
        ("Description",          adapter.description or "—"),
        ("Interfaces",           ", ".join(adapter.netdevs) or "none"),
        ("Firmware SRIOV_EN",    adapter.sriov_en or "unknown"),
        ("Firmware NUM_OF_VFS",  adapter.num_of_vfs or "unknown"),
        ("Hardware max VFs",
         str(adapter.max_vfs) if adapter.max_vfs is not None else "—"),
        ("Current active VFs",
         str(adapter.current_vfs)
         if adapter.current_vfs is not None else "—"),
    ]
    for label, value in rows:
        table.add_row(label, value)

    if adapter.existing_service_vfs is not None:
        table.add_row(
            "Existing service VFs", str(adapter.existing_service_vfs)
        )
    if adapter.existing_mac_prefix:
        table.add_row("Existing MAC prefix", adapter.existing_mac_prefix)

    return table


# ---------------------------------------------------------------------------
# VF count prompt
# ---------------------------------------------------------------------------

def ask_vf_count(adapter: AdapterInfo) -> int | None:
    """
    Ask the user how many VFs to create for an adapter.

    If an existing service defines a VF count, pressing Enter returns None
    (meaning "skip this adapter — make no changes").

    If no existing service is found, pressing Enter returns DEFAULT_VF_COUNT.

    Args:
        adapter: Adapter information used to build the prompt text.

    Returns:
        Integer VF count chosen by the user, or None to skip.
    """
    max_vfs = min(adapter.max_vfs or MAX_VF_COUNT, MAX_VF_COUNT)
    has_existing = adapter.existing_service_vfs is not None
    prompt = _build_vf_prompt(adapter, max_vfs, has_existing)
    return _parse_vf_input(ask_text(prompt), max_vfs, has_existing, adapter)


def _build_vf_prompt(
    adapter: AdapterInfo,
    max_vfs: int,
    has_existing: bool,
) -> str:
    """
    Build the VF count prompt string based on the current adapter state.

    Args:
        adapter:      Adapter whose values are shown in the prompt.
        max_vfs:      Maximum VFs allowed.
        has_existing: Whether a service script already exists.

    Returns:
        Prompt string shown to the user.
    """
    iface = adapter.iface or adapter.pci
    parts = [
        f"max {max_vfs}",
        f"firmware: {adapter.num_of_vfs or 'unknown'}",
    ]
    if has_existing:
        parts.append(f"current service: {adapter.existing_service_vfs}")

    hint = ", ".join(parts)
    if has_existing:
        return f"VFs for {iface} ({hint}) [Enter = keep current]"
    return f"VFs for {iface} ({hint}) [Enter = default {DEFAULT_VF_COUNT}]"


def _parse_vf_input(
    raw: str,
    max_vfs: int,
    has_existing: bool,
    adapter: AdapterInfo,
) -> int | None:
    """
    Parse raw text from the VF count prompt.

    Returns None to skip, an integer on valid input.
    Re-prompts on invalid input.

    Args:
        raw:         Text the user typed.
        max_vfs:     Upper bound for VF count.
        has_existing: Whether an existing service was found.
        adapter:     Passed back to ask_vf_count on re-prompt.

    Returns:
        VF count integer, or None to skip.
    """
    if not raw:
        return None if has_existing else DEFAULT_VF_COUNT

    if not raw.isdigit():
        print_error(f"Invalid input '{raw}'. Must be a whole number.")
        return ask_vf_count(adapter)

    count = int(raw)
    if count > min(max_vfs, MAX_VF_COUNT):
        print_error(
            f"Value {count} exceeds maximum {min(max_vfs, MAX_VF_COUNT)}."
        )
        return ask_vf_count(adapter)

    return count


# ---------------------------------------------------------------------------
# Interface selection
# ---------------------------------------------------------------------------

def select_interface(adapter: AdapterInfo) -> str | None:
    """
    Ask the user to choose a netdev interface for the adapter.

    If only one interface exists it is returned automatically.
    If none exist the user can type a name manually or skip.

    Args:
        adapter: Adapter with .netdevs and .pci populated.

    Returns:
        Interface name string, or None if the user chose to skip.
    """
    if len(adapter.netdevs) == 1:
        # Only one interface found — use it without asking.
        print_info(f"Using interface: {adapter.iface}")
        return adapter.iface

    if len(adapter.netdevs) > 1:
        return select_from_list(
            f"Select interface for adapter {adapter.pci}:",
            adapter.netdevs,
        )

    print_warning(f"No netdev interfaces found for {adapter.pci}.")
    raw = ask_text(
        "Enter interface name manually (or leave empty to skip):"
    ).strip()
    return raw or None
