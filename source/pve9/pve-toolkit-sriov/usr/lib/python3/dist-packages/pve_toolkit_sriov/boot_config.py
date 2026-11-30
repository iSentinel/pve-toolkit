"""Safe inspection and editing of Proxmox kernel command-line settings."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from .writer_lock import mutating, guard_write

import re
import shutil

from .constants import GRUB_CONFIG_FILE, IOMMU_PARAMS
from .system import atomic_write, run
from .reboot_state import mark_reboot_required

PROXMOX_CMDLINE_FILE = "/etc/kernel/cmdline"
PROXMOX_BOOT_UUIDS = "/etc/kernel/proxmox-boot-uuids"
GRUB_SNIPPET_DIR = "/etc/default/grub.d"


@dataclass(frozen=True)
class BootConfigState:
    """Current boot-loader and IOMMU command-line state."""

    supported: bool
    bootloader: str
    config_file: str
    configured_cmdline: str
    active_cmdline: str
    recommended_params: list[str]
    missing_configured_params: list[str]
    missing_active_params: list[str]
    reboot_required: bool
    effective_configured_cmdline: str = ""
    config_sources: list[dict] = field(default_factory=list)
    duplicate_configured_params: list[str] = field(default_factory=list)
    duplicate_active_params: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    safe_fix_available: bool = False
    safe_fix_params: list[str] = field(default_factory=list)
    safe_fix_summary: str = ""

    def to_dict(self) -> dict:
        """Return JSON-ready state."""
        return asdict(self)


@dataclass(frozen=True)
class BootPlan:
    """Reviewed command-line change for one boot-loader configuration."""

    bootloader: str
    config_file: str
    before_cmdline: str
    after_cmdline: str
    added: list[str]
    removed: list[str]
    recommended_params: list[str]
    refresh_command: list[str]
    reboot_required: bool

    def to_dict(self) -> dict:
        """Return JSON-ready plan."""
        return asdict(self)


def inspect_boot_config(vendor: str) -> BootConfigState:
    """Inspect editable, effective, and running kernel command lines."""
    bootloader, path, refresh = _detect_bootloader()
    active = _read_active_cmdline()
    recommended = list(IOMMU_PARAMS.get(vendor, []))
    if not path:
        return _unsupported_state(active, recommended)
    configured = _read_configured_cmdline(bootloader, path)
    sources, effective, source_warnings = _configured_sources(
        bootloader, path, configured
    )
    missing_configured = _missing(effective, recommended)
    missing_active = _missing(active, recommended)
    reboot_required = _configured_not_active(effective, active)
    reboot_required = reboot_required or _recommended_count_differs(
        effective, active, recommended
    )
    dup_configured = _duplicates(effective)
    dup_active = _duplicates(active)
    warnings = _duplicate_warnings(dup_configured, dup_active)
    warnings.extend(source_warnings)
    safe_params = _safe_fixable_duplicate_params(
        bootloader, configured, recommended, dup_configured, sources
    )
    return BootConfigState(
        supported=bool(refresh), bootloader=bootloader,
        config_file=str(path), configured_cmdline=configured,
        active_cmdline=active, recommended_params=recommended,
        missing_configured_params=missing_configured,
        missing_active_params=missing_active,
        reboot_required=reboot_required,
        effective_configured_cmdline=effective,
        config_sources=sources,
        duplicate_configured_params=dup_configured,
        duplicate_active_params=dup_active,
        warnings=warnings,
        safe_fix_available=bool(safe_params),
        safe_fix_params=safe_params,
        safe_fix_summary=_safe_fix_summary(safe_params),
    )


def build_boot_plan(vendor: str, desired_cmdline: str) -> BootPlan:
    """Create a validated plan without changing the host."""
    state = inspect_boot_config(vendor)
    if not state.supported:
        raise ValueError("Supported Proxmox boot configuration was not detected.")
    desired = normalize_cmdline(desired_cmdline)
    if not desired:
        raise ValueError("Kernel command line must not be empty.")
    before = normalize_cmdline(state.configured_cmdline)
    before_tokens = _tokens(before)
    after_tokens = _tokens(desired)
    _validate_critical_tokens(state.bootloader, before_tokens, after_tokens)
    return BootPlan(
        bootloader=state.bootloader, config_file=state.config_file,
        before_cmdline=before, after_cmdline=desired,
        added=[item for item in after_tokens if item not in before_tokens],
        removed=[item for item in before_tokens if item not in after_tokens],
        recommended_params=state.recommended_params,
        refresh_command=_refresh_command(state.bootloader),
        reboot_required=before_tokens != after_tokens,
    )


@mutating
def apply_boot_plan(plan: BootPlan) -> dict:
    """Apply an unchanged reviewed plan, back up config, and refresh boot files."""
    path = Path(plan.config_file)
    current = _read_configured_cmdline(plan.bootloader, path)
    if normalize_cmdline(current) != plan.before_cmdline:
        raise RuntimeError("Boot configuration changed after the plan was reviewed.")
    if not plan.reboot_required:
        return {"changed": False, "reboot_required": False}
    backup = _backup_path(path)
    original = path.read_text(encoding="utf-8")
    atomic_write(backup, original)
    guard_write()
    _write_cmdline(plan, path, original)
    guard_write()
    run(plan.refresh_command)
    mark_reboot_required(
        "Boot configuration changed and is not active yet.", "boot-config"
    )
    return {"changed": True, "backup": str(backup), "reboot_required": True}


def apply_recommended_iommu(vendor: str) -> dict:
    """Add vendor IOMMU parameters only when absent from effective GRUB state."""
    state = inspect_boot_config(vendor)
    if not state.supported:
        raise ValueError("Supported Proxmox boot configuration was not detected.")
    missing = _missing(state.effective_configured_cmdline, state.recommended_params)
    if not missing:
        return {"changed": False, "reboot_required": bool(state.missing_active_params)}
    values = _tokens(state.configured_cmdline)
    values.extend(item for item in missing if item not in values)
    return apply_boot_plan(build_boot_plan(vendor, " ".join(values)))



@mutating
def apply_safe_boot_fixes(vendor: str) -> dict:
    """Remove safely repairable duplicate IOMMU tokens and refresh boot files."""
    state = inspect_boot_config(vendor)
    targets = list(state.safe_fix_params)
    if not targets:
        return _safe_fix_result(False, False, [], [])
    if state.bootloader == "proxmox-boot-tool":
        desired = _dedupe_selected(_tokens(state.configured_cmdline), targets)
        result = apply_boot_plan(build_boot_plan(vendor, " ".join(desired)))
        return _merge_safe_fix_result(result, targets, [])
    if state.bootloader != "grub":
        return _safe_fix_result(False, False, [], targets)
    desired, fixed, unresolved = _grub_safe_fix_tokens(
        state.configured_cmdline, targets
    )
    if not fixed:
        return _safe_fix_result(False, False, [], unresolved)
    result = apply_boot_plan(build_boot_plan(vendor, desired))
    return _merge_safe_fix_result(result, fixed, unresolved)

def normalize_cmdline(value: str) -> str:
    """Validate and normalize a single kernel command line."""
    if not isinstance(value, str) or "\x00" in value or "\n" in value or "\r" in value:
        raise ValueError("Kernel command line must be one text line.")
    if '"' in value or "'" in value:
        raise ValueError("Quoted kernel parameters are not supported in this editor.")
    return " ".join(value.strip().split())


def _detect_bootloader() -> tuple[str, Path | None, list[str]]:
    """Detect Proxmox-managed cmdline first, then traditional GRUB."""
    proxmox = Path(PROXMOX_CMDLINE_FILE)
    if proxmox.exists() and _proxmox_boot_active():
        return "proxmox-boot-tool", proxmox, ["proxmox-boot-tool", "refresh"]
    grub = Path(GRUB_CONFIG_FILE)
    if grub.exists() and shutil.which("update-grub"):
        return "grub", grub, ["update-grub"]
    return "unsupported", None, []


def _proxmox_boot_active() -> bool:
    """Return whether the host uses the Proxmox ESP synchronization workflow."""
    if Path(PROXMOX_BOOT_UUIDS).exists() and shutil.which("proxmox-boot-tool"):
        return True
    tool = shutil.which("proxmox-boot-tool")
    if not tool:
        return False
    result = run([tool, "status"], check=False)
    return result.returncode == 0


def _read_configured_cmdline(bootloader: str, path: Path) -> str:
    """Read only the editable kernel command line from its owning config."""
    content = path.read_text(encoding="utf-8")
    if bootloader == "proxmox-boot-tool":
        return normalize_cmdline(content.strip())
    return _read_grub_cmdline(content)


def _read_grub_cmdline(content: str) -> str:
    """Read GRUB_CMDLINE_LINUX_DEFAULT without failing on a missing key."""
    raw = _grub_assignment(content)
    if raw is None:
        return ""
    value, resolved = _resolve_grub_assignment(raw, "")
    return value if resolved else ""


def _configured_sources(
    bootloader: str,
    path: Path,
    configured: str,
) -> tuple[list[dict], str, list[str]]:
    """Return configuration sources and a safe effective command-line model."""
    if bootloader != "grub":
        source = [{"path": str(path), "cmdline": configured, "resolved": True}]
        return source, configured, []
    return _grub_effective_sources(path)


def _grub_effective_sources(path: Path) -> tuple[list[dict], str, list[str]]:
    """Model GRUB defaults plus snippets without executing shell code."""
    sources = []
    warnings = []
    effective = ""
    for source in [path, *_grub_snippet_paths()]:
        record, effective, warning = _grub_source_record(source, effective)
        if record:
            sources.append(record)
        if warning:
            warnings.append(warning)
    return sources, effective, warnings


def _grub_source_record(
    path: Path,
    previous: str,
) -> tuple[dict | None, str, str]:
    """Parse one GRUB source file and preserve unresolved shell expressions."""
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        return None, previous, f"Could not read {path}: {exc}"
    raw = _grub_assignment(content)
    if raw is None:
        return {"path": str(path), "cmdline": "", "resolved": True}, previous, ""
    value, resolved = _resolve_grub_assignment(raw, previous)
    record = {"path": str(path), "cmdline": value, "resolved": resolved}
    if resolved:
        return record, value, ""
    warning = f"Could not safely evaluate GRUB_CMDLINE_LINUX_DEFAULT in {path}."
    return record, previous, warning


def _grub_snippet_paths() -> list[Path]:
    """Return GRUB default snippets in deterministic shell-source order."""
    directory = Path(GRUB_SNIPPET_DIR)
    return sorted(directory.glob("*.cfg")) if directory.is_dir() else []


def _grub_assignment(content: str) -> str | None:
    """Return raw right-hand side of the first default-cmdline assignment."""
    pattern = re.compile(
        r'^\s*(?:export\s+)?GRUB_CMDLINE_LINUX_DEFAULT\s*=\s*(.*)$',
        re.MULTILINE,
    )
    matches = pattern.findall(content)
    return matches[-1].strip() if matches else None


def _resolve_grub_assignment(raw: str, previous: str) -> tuple[str, bool]:
    """Resolve simple quoted/unquoted assignments without executing shell."""
    value = raw.strip()
    quote = value[0] if len(value) >= 2 and value[0] == value[-1] else ""
    if quote in {'"', "'"}:
        value = value[1:-1]
    if quote != "'":
        value = value.replace("${GRUB_CMDLINE_LINUX_DEFAULT}", previous)
        value = value.replace("$GRUB_CMDLINE_LINUX_DEFAULT", previous)
    if _unsafe_shell_expression(value):
        return value, False
    try:
        return normalize_cmdline(value), True
    except ValueError:
        return value, False


def _unsafe_shell_expression(value: str) -> bool:
    """Reject shell constructs that require execution to evaluate correctly."""
    return any(token in value for token in ("$", "`", "$(", ";", "&&", "||"))


def _write_cmdline(plan: BootPlan, path: Path, original: str) -> None:
    """Write the reviewed command line using the detected boot-loader format."""
    if plan.bootloader == "proxmox-boot-tool":
        atomic_write(path, plan.after_cmdline + "\n")
        return
    updated = _replace_grub_cmdline(original, plan.after_cmdline)
    atomic_write(path, updated)


def _replace_grub_cmdline(content: str, cmdline: str) -> str:
    """Replace or add GRUB_CMDLINE_LINUX_DEFAULT, preserving other settings."""
    pattern = re.compile(
        r'^\s*(?:export\s+)?GRUB_CMDLINE_LINUX_DEFAULT\s*=.*$',
        re.MULTILINE,
    )
    replacement = f'GRUB_CMDLINE_LINUX_DEFAULT="{cmdline}"'
    if pattern.search(content):
        return pattern.sub(replacement, content, count=1)
    separator = "" if not content or content.endswith("\n") else "\n"
    return f"{content}{separator}{replacement}\n"


def _refresh_command(bootloader: str) -> list[str]:
    """Return the command that commits the selected boot-loader configuration."""
    if bootloader == "proxmox-boot-tool":
        return ["proxmox-boot-tool", "refresh"]
    if bootloader == "grub":
        return ["update-grub"]
    return []


def _read_active_cmdline() -> str:
    """Read the command line used by the running kernel."""
    path = Path("/proc/cmdline")
    if not path.exists():
        return ""
    return normalize_cmdline(path.read_text(encoding="utf-8").strip())


def _missing(cmdline: str, required: list[str]) -> list[str]:
    """Return recommended parameters absent from a command line."""
    values = _tokens(cmdline)
    return [item for item in required if item not in values]


def _tokens(cmdline: str) -> list[str]:
    """Return normalized command-line tokens."""
    return cmdline.split() if cmdline else []


def _configured_not_active(configured: str, active: str) -> bool:
    """Return whether a configured token is missing from the running kernel."""
    active_tokens = _tokens(active)
    return any(item not in active_tokens for item in _tokens(configured))



def _recommended_count_differs(
    configured: str, active: str, recommended: list[str],
) -> bool:
    """Return whether recommended-token multiplicity differs from this boot."""
    configured_tokens = _tokens(configured)
    active_tokens = _tokens(active)
    return any(
        configured_tokens.count(item) != active_tokens.count(item)
        for item in recommended
    )

def _duplicates(cmdline: str) -> list[str]:
    """Return exact duplicate command-line tokens in stable order."""
    seen = set()
    duplicates = []
    for token in _tokens(cmdline):
        if token in seen and token not in duplicates:
            duplicates.append(token)
        seen.add(token)
    return duplicates



def _safe_fixable_duplicate_params(
    bootloader: str, configured: str, recommended: list[str],
    duplicates: list[str], sources: list[dict],
) -> list[str]:
    """Return duplicate recommended tokens that can be repaired safely."""
    targets = [item for item in duplicates if item in recommended]
    if not targets:
        return []
    if bootloader == "proxmox-boot-tool":
        return targets
    if bootloader != "grub" or any(not item.get("resolved") for item in sources):
        return []
    _, fixed, _ = _grub_safe_fix_tokens(configured, targets)
    return fixed


def _grub_safe_fix_tokens(
    configured: str, targets: list[str],
) -> tuple[str, list[str], list[str]]:
    """Build a primary GRUB cmdline that leaves one effective copy per target."""
    tokens = _tokens(configured)
    fixed = []
    unresolved = []
    for target in targets:
        candidate = _dedupe_one(tokens, target)
        if _effective_count(candidate, target) == 1:
            tokens = candidate
            fixed.append(target)
            continue
        candidate = [item for item in tokens if item != target]
        if _effective_count(candidate, target) == 1:
            tokens = candidate
            fixed.append(target)
        else:
            unresolved.append(target)
    return " ".join(tokens), fixed, unresolved


def _effective_count(primary_tokens: list[str], target: str) -> int:
    """Return target count after all simple GRUB snippets are applied."""
    effective = " ".join(primary_tokens)
    for path in _grub_snippet_paths():
        record, effective, warning = _grub_source_record(path, effective)
        if warning or not record or not record.get("resolved"):
            return -1
    return _tokens(effective).count(target)


def _dedupe_one(tokens: list[str], target: str) -> list[str]:
    """Keep only the first occurrence of one selected token."""
    seen = False
    result = []
    for token in tokens:
        if token == target:
            if seen:
                continue
            seen = True
        result.append(token)
    return result


def _dedupe_selected(tokens: list[str], targets: list[str]) -> list[str]:
    """Keep only the first occurrence of each selected token."""
    result = list(tokens)
    for target in targets:
        result = _dedupe_one(result, target)
    return result


def _safe_fix_summary(params: list[str]) -> str:
    """Describe the non-destructive duplicate cleanup offered to the operator."""
    if not params:
        return ""
    return "Remove duplicate IOMMU parameters: " + ", ".join(params)


def _safe_fix_result(
    changed: bool, reboot_required: bool, fixed: list[str], unresolved: list[str],
) -> dict:
    """Build a stable result for safe boot cleanup."""
    return {
        "changed": changed, "reboot_required": reboot_required,
        "fixed_params": fixed, "unresolved_params": unresolved,
    }


def _merge_safe_fix_result(
    result: dict, fixed: list[str], unresolved: list[str],
) -> dict:
    """Attach duplicate-cleanup details to a boot apply result."""
    return {
        **result, "fixed_params": fixed, "unresolved_params": unresolved,
    }

def _duplicate_warnings(configured: list[str], active: list[str]) -> list[str]:
    """Build non-destructive duplicate parameter warnings."""
    warnings = []
    if configured:
        warnings.append("Duplicate configured parameters: " + ", ".join(configured))
    if active:
        warnings.append("Duplicate active kernel parameters: " + ", ".join(active))
    return warnings


def _validate_critical_tokens(
    bootloader: str,
    before: list[str],
    after: list[str],
) -> None:
    """Protect root/boot selectors required by proxmox-boot-tool hosts."""
    if bootloader != "proxmox-boot-tool":
        return
    protected = [item for item in before if item.startswith(("root=", "boot="))]
    removed = [item for item in protected if item not in after]
    if removed:
        values = ", ".join(removed)
        raise ValueError(f"Refusing to remove required boot parameter(s): {values}")


def _backup_path(path: Path) -> Path:
    """Return a timestamped backup path next to the edited file."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return path.with_name(f"{path.name}.pve-toolkit-sriov.{stamp}.bak")


def _unsupported_state(active: str, recommended: list[str]) -> BootConfigState:
    """Build a useful read-only state when no supported boot config is found."""
    return BootConfigState(
        supported=False, bootloader="unsupported", config_file="",
        configured_cmdline="", active_cmdline=active,
        recommended_params=recommended,
        missing_configured_params=recommended,
        missing_active_params=_missing(active, recommended),
        reboot_required=False, effective_configured_cmdline="",
        duplicate_active_params=_duplicates(active),
        warnings=_duplicate_warnings([], _duplicates(active)),
    )
