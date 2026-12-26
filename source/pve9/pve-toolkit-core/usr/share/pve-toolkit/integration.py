#!/usr/bin/python3
"""Transactional single-owner integration with versioned PVE anchor adapters."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

from loguru import logger

VERSION = "0.1.0"
UI = Path("/usr/share/pve-manager/index.html.tpl")
OPTIONAL_UI_DIR = Path("/usr/share/pve-manager/js")
NODES = Path("/usr/share/perl5/PVE/API2/Nodes.pm")
# Files patched by older releases. They are only cleaned on install/remove.
SCAN = Path("/usr/share/perl5/PVE/API2/Storage/Scan.pm")
HTTP = Path("/usr/share/perl5/PVE/APIServer/AnyEvent.pm")
QEMU = Path("/usr/share/perl5/PVE/API2/Qemu.pm")
# vzdump reads the VM config here before it backs up a VM.
VZDUMP = Path("/usr/share/perl5/PVE/VZDump/QemuServer.pm")
PLATFORM = Path("/usr/share/pve-toolkit/platform.json")
# dpkg keeps the checksums of every installed package file here.
DPKG_INFO = Path("/var/lib/dpkg/info")
BACKUP_ROOT = Path("/var/lib/pve-toolkit/integration-backups")
MAX_BACKUP_BYTES = 512 * 1024 * 1024
MAX_BACKUP_AGE = 30 * 24 * 60 * 60
MIN_SNAPSHOT_FREE = 512 * 1024 * 1024
MAX_WRITE_GROWTH = 1024 * 1024
MAX_ANCHOR_INDENT = 64
REPAIRED_ANCHOR_INDENT = "    "
MAX_ORPHAN_TEMP_BYTES = 512 * 1024 * 1024
INTEGRATION_LOCK = Path("/run/lock/pve-toolkit-integration.lock")
LOCK_TIMEOUT = 60
ANCHOR_LIMITS = {
    UI: 8 * 1024 * 1024,
    NODES: 8 * 1024 * 1024,
    SCAN: 8 * 1024 * 1024,
    HTTP: 16 * 1024 * 1024,
    QEMU: 32 * 1024 * 1024,
    VZDUMP: 8 * 1024 * 1024,
}
UI_BEGIN, UI_END = "<!-- PVE-TOOLKIT BEGIN -->", "<!-- PVE-TOOLKIT END -->"
NODES_BEGIN = "# >>> PVE-TOOLKIT node API"
NODES_END = "# <<< PVE-TOOLKIT node API"
# Marker blocks written by older releases into Scan.pm and AnyEvent.pm.
SCAN_BEGIN, SCAN_END = "# PVE-TOOLKIT BEGIN", "# PVE-TOOLKIT END"
HTTP_BEGIN = "# >>> PVE-TOOLKIT request dispatcher"
HTTP_END = "# <<< PVE-TOOLKIT request dispatcher"
QEMU_BEGIN = "# >>> PVE-TOOLKIT VM pre-start hook"
QEMU_END = "# <<< PVE-TOOLKIT VM pre-start hook"
VZDUMP_BEGIN = "# >>> PVE-TOOLKIT backup guard"
VZDUMP_END = "# <<< PVE-TOOLKIT backup guard"
NATIVE_GUARDS = ("migrate_vm", "snapshot", "clone_vm", "rollback", "delsnapshot", "move_vm_disk", "remote_migrate_vm", "update_vm", "template")


def _native_guard_markers(action):
    return ("# >>> PVE-TOOLKIT native guard " + action,
            "# <<< PVE-TOOLKIT native guard " + action)


def _strip_native_guards(text):
    # Also remove future/unknown guards retained after downgrade, never arbitrary Perl code.
    while True:
        marker = re.search(r"# >>> PVE-TOOLKIT native guard ([A-Za-z0-9_]+)", text)
        if not marker:
            return text
        action = marker.group(1)
        begin, finish = _native_guard_markers(action)
        left = text.rfind("\n", 0, marker.start()) + 1
        entry = text[:left]
        legacy_entry = re.search(r"my\s*\(\$param(?:,\s*\$sync)?\)\s*=\s*@_;\n$", entry)
        text = strip_block(text, begin, finish)
        if legacy_entry:
            # Canonical upstream entries have one blank line; avoid adding trailing LF on reinstall.
            text = text[:left] + re.sub(r"^\n{2,}", "\n", text[left:])


def native_guard_entry(text, action):
    if action == "update_vm":
        pattern = r"my\s+\$update_vm_api\s*=\s*sub\s*\{\s*my\s*\(\$param,\s*\$sync\)\s*=\s*@_;"
        entry = re.search(pattern, text)
        if not entry or 'code => $update_vm_api' not in text or not re.search(r'[&]\$update_vm_api\(\$param,\s*1\)', text):
            raise RuntimeError("PVE Qemu.pm shared update adapter missing")
        return entry.end()
    anchor = re.search(r"name\s*=>\s*['\"]" + action + r"['\"]", text)
    if not anchor:
        raise RuntimeError("PVE Qemu.pm native operation anchor missing: " + action)
    next_method = text.find("__PACKAGE__->register_method", anchor.end())
    end = next_method if next_method >= 0 else len(text)
    entry = re.search(r"code\s*=>\s*sub\s*\{\s*my\s*\(\$param\)\s*=\s*@_;", text[anchor.end():end])
    if not entry:
        raise RuntimeError("PVE Qemu.pm native code adapter missing: " + action)
    return anchor.end() + entry.end()


def native_guard_valid(text, action):
    begin, finish = _native_guard_markers(action)
    if text.count(begin) != 1 or text.count(finish) != 1:
        return False
    try:
        entry = native_guard_entry(text, action)
    except RuntimeError:
        return False
    start, end = text.index(begin), text.index(finish)
    return bool(entry < start < end and not text[entry:start].strip()
                and "guard_native('" + action + "'" in text[start:end])


def pre_start_valid(text):
    if text.count(QEMU_BEGIN) != 1 or text.count(QEMU_END) != 1:
        return False
    try:
        match = re.search(_adapter()["qemu"], text, re.M)
    except RuntimeError:
        return False
    start, end = text.index(QEMU_BEGIN), text.index(QEMU_END) + len(QEMU_END)
    return bool(match and start < end <= match.start() and not text[end:match.start()].strip()
                and "QemuHook::before_start" in text[start:end])


def _install_native_guards(text):
    for action in NATIVE_GUARDS:
        position = native_guard_entry(text, action)
        begin, finish = _native_guard_markers(action)
        block = ("\n        " + begin + "\n        if (-f '/usr/share/perl5/PVE/PVEToolkit/QemuHook.pm' "
                 + "|| -f '/usr/share/perl5/PVE/VirtualNVMe/Activation.pm') { "
                 + "eval { require PVE::PVEToolkit::QemuHook; "
                 + "PVE::PVEToolkit::QemuHook::guard_native('" + action + "', $param); 1; } "
                 + "or die \"PVE Toolkit native operation guard failed: $@\"; }\n        " + finish)
        text = text[:position] + block + text[position:]
    return text
ADAPTERS = {
    "pve9": {"ui": "pvemanagerlib.js",
             "nodes": r"^package PVE::API2::Nodes::Nodeinfo;\n",
             "qemu": r"^(?P<indent>[ \t]*)(?P<anchor>PVE::QemuServer::vm_start\([^\n]*\);)",
             # First line of prepare() that reads the VM config.
             "vzdump": (r"^(?P<indent>[ \t]*)(?P<anchor>my \$conf = "
                        r"\$self->\{vmlist\}->\{\$vmid\} = "
                        r"PVE::QemuConfig->load_config\(\$vmid\);)")},
}
# A Perl "package" line; it ends the package that came before it.
NEXT_PACKAGE = re.compile(r"^package [\w:]+;", re.M)
# Start and end of prepare() in PVE/VZDump/QemuServer.pm. A Perl sub
# written at the start of a line ends with "}" at the start of a line.
PREPARE_START = re.compile(r"^sub prepare \{\n", re.M)
SUB_END = re.compile(r"^\}", re.M)
# A child API registration written at the start of its own line.
NODES_REGISTRATION = re.compile(r"^__PACKAGE__->register_method\(", re.M)


def strip_block(text: str, begin: str, end: str) -> str:
    """Remove complete marker blocks without retaining their line indentation."""
    while begin in text:
        start = text.index(begin)
        finish = text.find(end, start + len(begin))
        if finish < 0:
            raise RuntimeError(f"unterminated integration marker: {begin}")
        left = text.rfind("\n", 0, start) + 1
        if text[left:start].strip():
            left = start
        right = finish + len(end)
        newline = text.find("\n", right)
        if newline >= 0 and not text[right:newline].strip():
            right = newline + 1
        text = text[:left] + text[right:]
    return text


def _validate_anchor(path: Path) -> None:
    """Reject a missing or abnormally large Proxmox integration anchor."""
    limit = ANCHOR_LIMITS.get(path)
    size = path.stat().st_size
    if limit and size > limit:
        raise RuntimeError(
            f"refusing integration refresh: {path} is {size} bytes; "
            f"expected <= {limit} bytes. Repair the Proxmox-owned file first")


def _read_anchor(path: Path) -> str:
    """Read one validated PVE anchor without following a growth cascade."""
    _validate_anchor(path)
    with path.open(encoding="utf-8", newline="") as source:
        return source.read()


def _validate_replacement(path: Path, text: str) -> None:
    """Reject unexpectedly large generated PVE integration output."""
    current = path.stat().st_size
    encoded = len(text.encode("utf-8"))
    limit = ANCHOR_LIMITS.get(path, current + MAX_WRITE_GROWTH)
    if encoded > limit or encoded > current + MAX_WRITE_GROWTH:
        raise RuntimeError(f"refusing abnormal integration growth for {path}: {current} -> {encoded} bytes")


def _fsync_directory(path: Path) -> None:
    """Flush one directory entry update after an atomic replacement."""
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_atomic(path: Path, text: str) -> None:
    """Replace a PVE-owned file atomically and remove failed temp files."""
    _validate_anchor(path)
    _validate_replacement(path, text)
    info = path.stat()
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent,
            prefix="." + path.name + ".", delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        shutil.copystat(path, temporary, follow_symlinks=False)
        try:
            os.chown(temporary, info.st_uid, info.st_gid)
        except PermissionError:
            pass
        os.replace(temporary, path)
        temporary = None
        _fsync_directory(path.parent)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _platform_flavor() -> str:
    """Return the installed PVE adapter flavor."""
    try:
        return str(json.loads(PLATFORM.read_text()).get("flavor") or "pve9")
    except (OSError, ValueError, TypeError):
        return "pve9"


def _adapter() -> dict[str, str]:
    """Return integration anchors for the installed PVE major."""
    flavor = _platform_flavor()
    if flavor not in ADAPTERS:
        raise RuntimeError(f"unsupported integration adapter: {flavor}")
    return ADAPTERS[flavor]


def _normalize_anchor_indent(text: str, pattern: str, label: str):
    """Repair pathological generated indentation and return a fresh regex match."""
    match = re.search(pattern, text, re.M)
    if not match:
        return text, None
    indent = match.group("indent")
    if len(indent) <= MAX_ANCHOR_INDENT:
        return text, match
    start, finish = match.span("indent")
    text = text[:start] + REPAIRED_ANCHOR_INDENT + text[finish:]
    match = re.search(pattern, text, re.M)
    if not match:
        raise RuntimeError(f"failed to repair {label} integration indentation")
    return text, match




def _ui_block() -> str:
    """Return synchronous Core and optional native-storage browser assets."""
    lines = [
        UI_BEGIN,
        f'    <script type="text/javascript" src="/pve2/js/pve-toolkit.js?ver={VERSION}"></script>',
    ]
    for asset in sorted(OPTIONAL_UI_DIR.glob("pve-toolkit-pve-optional-*.js")):
        lines.append(
            f'    <script type="text/javascript" src="/pve2/js/{asset.name}?ver={VERSION}"></script>'
        )
    if (OPTIONAL_UI_DIR.parent/'css/pve-toolkit-storage.css').is_file():
        lines.append(f'    <link rel="stylesheet" href="/pve2/css/pve-toolkit-storage.css?ver={VERSION}" />')
    lines.append(UI_END)
    return "\n".join(lines)


def install_ui(path: Path) -> None:
    """Install browser assets required before native PVE menus are built."""
    text = strip_block(_read_anchor(path), UI_BEGIN, UI_END)
    marker = _adapter()["ui"]
    anchors = [line for line in text.splitlines(keepends=True)
               if marker in line]
    if len(anchors) != 1 or not anchors[0].endswith("\n"):
        raise RuntimeError("expected one complete PVE UI bootstrap line")
    anchor = anchors[0]
    write_atomic(path, text.replace(anchor, anchor + _ui_block() + "\n", 1))


def _nodes_block() -> str:
    """Return the node API registration block for Nodes.pm.

    The block adds one child path, /nodes/{node}/toolkit, the same way
    PVE registers its own children such as "hardware" or "disks". A broken
    or missing toolkit module only prints a warning, so pvedaemon still
    starts and the rest of the PVE API keeps working.
    """
    lines = [
        NODES_BEGIN,
        "if (eval { require PVE::API2::PVEToolkit; 1 }) {",
        "    __PACKAGE__->register_method({",
        "        subclass => 'PVE::API2::PVEToolkit',",
        "        path => 'toolkit',",
        "    });",
        "} else {",
        "    warn \"PVE Toolkit node API unavailable: $@\";",
        "}",
        NODES_END,
    ]
    # One trailing newline only: strip_block() removes exactly that much,
    # so a later reinstall or removal never leaves extra empty lines.
    return "\n".join(lines) + "\n"


def _nodes_anchor(text: str) -> int:
    """Return where the node API block goes inside Nodes.pm.

    The block must sit in the PVE::API2::Nodes::Nodeinfo package, right
    before its first child registration, so it shares that package.
    The search stops at the next "package" line: a registration found
    after it belongs to another package and would put /toolkit at the
    wrong level of the API. Only a line that starts with the
    registration call counts, so comments and strings are ignored.
    Without such a line nothing is written and the file stays as it is.
    """
    package = re.search(_adapter()["nodes"], text, re.M)
    if not package:
        raise RuntimeError("PVE Nodes.pm Nodeinfo package anchor not found")
    # The Nodeinfo package ends where the next package starts.
    following = NEXT_PACKAGE.search(text, package.end())
    limit = following.start() if following else len(text)
    first = NODES_REGISTRATION.search(text, package.end(), limit)
    if not first:
        raise RuntimeError(
            "PVE Nodes.pm Nodeinfo has no register_method line; "
            "the file was left unchanged")
    return first.start()


def install_nodes(path: Path) -> None:
    """Install the single /nodes/{node}/toolkit API registration."""
    text = strip_block(_read_anchor(path), NODES_BEGIN, NODES_END)
    position = _nodes_anchor(text)
    write_atomic(path, text[:position] + _nodes_block() + text[position:])


def _legacy_blocks() -> tuple:
    """Return the blocks that old releases wrote into PVE files.

    Each item is (file, begin marker, end marker, package that ships
    the file). The package name tells where dpkg keeps the checksum of
    the original file.
    """
    return ((SCAN, SCAN_BEGIN, SCAN_END, "libpve-storage-perl"),
            (HTTP, HTTP_BEGIN, HTTP_END, "libpve-http-server-perl"))


def _patched_files() -> tuple:
    """Return every PVE-owned file touched by install or remove.

    The order is the snapshot order used by rollback.
    """
    return (UI, NODES, QEMU, SCAN, HTTP, VZDUMP)


def _dpkg_md5(path: Path, owner: str) -> str | None:
    """Return the checksum dpkg recorded for one PVE file, or None.

    dpkg writes one "<md5>  <path>" line per file of a package into
    /var/lib/dpkg/info/<package>.md5sums. The path has no leading "/".
    """
    try:
        lines = (DPKG_INFO / f"{owner}.md5sums").read_text().splitlines()
    except OSError:
        return None
    wanted = str(path).lstrip("/")
    for line in lines:
        digest, _, name = line.partition("  ")
        if name == wanted:
            return digest
    return None


def _confirmed_stock(path: Path, text: str, owner: str) -> str | None:
    """Return the text as PVE shipped it, or None if that is not certain.

    Old releases put an empty line before their Scan.pm block on every
    install, and strip_block() keeps those lines. Each shorter version
    of the text (one trailing newline less each time) is compared with
    the checksum dpkg recorded for the original file. Lines are never
    dropped without that match, so nothing that belongs to PVE is lost.
    """
    stock = _dpkg_md5(path, owner)
    if stock is None:
        return None
    candidate = text
    while True:
        data = candidate.encode("utf-8")
        if hashlib.md5(data, usedforsecurity=False).hexdigest() == stock:
            return candidate
        if not candidate.endswith("\n\n"):
            return None
        candidate = candidate[:-1]


def _remove_legacy_block(path: Path, begin: str, end: str, owner: str) -> None:
    """Remove one old block and bring the file back to its original bytes.

    The file is written only when something changes. When the original
    bytes cannot be confirmed with the dpkg checksum, only the block is
    removed and a warning tells the administrator to check the file.
    """
    if not path.exists():
        return
    current = _read_anchor(path)
    text = strip_block(current, begin, end)
    stock = _confirmed_stock(path, text, owner)
    if stock is not None:
        text = stock
    elif text != current:
        logger.warning(
            "Removed the old PVE Toolkit block from {}, but could not "
            "confirm the file matches the one shipped by {}. Empty lines "
            "at its end were kept; 'dpkg --verify {}' shows if it differs.",
            path, owner, owner)
    if text != current:
        write_atomic(path, text)


def remove_legacy_hooks() -> None:
    """Remove Scan.pm and AnyEvent.pm blocks left by older releases."""
    for path, begin, end, owner in _legacy_blocks():
        _remove_legacy_block(path, begin, end, owner)


def _qemu_block(indent: str) -> str:
    """Return a minimal call into the package-owned pre-start adapter."""
    line = ("eval { require PVE::PVEToolkit::QemuHook; PVE::PVEToolkit::QemuHook::before_start($vmid, $migratedfrom); 1; } "
            "or die \"PVE Toolkit pre-start hook failed for VM $vmid: $@\";")
    return f"{indent}{QEMU_BEGIN}\n{indent}{line}\n{indent}{QEMU_END}\n"


def install_qemu(path: Path) -> None:
    """Install one minimal VM pre-start hook before native vm_start."""
    text = _strip_native_guards(strip_block(_read_anchor(path), QEMU_BEGIN, QEMU_END))
    text, match = _normalize_anchor_indent(text, _adapter()["qemu"], "Qemu.pm")
    if not match:
        raise RuntimeError("PVE Qemu.pm vm_start adapter anchor not found")
    write_atomic(path, _install_native_guards(text[:match.start()] + _qemu_block(match.group("indent")) + text[match.start():]))


def _vzdump_block(indent: str) -> str:
    """Return the call that refuses backups of VMs with Virtual NVMe disks.

    vzdump only saves the disks listed in the VM config. The data of a
    Virtual NVMe disk would be missing from the backup while the job
    still reports success, so such a backup is refused instead.
    """
    line = ("eval { require PVE::PVEToolkit::QemuHook; "
            "PVE::PVEToolkit::QemuHook::guard_backup($vmid); 1; } "
            "or die $@;")
    return f"{indent}{VZDUMP_BEGIN}\n{indent}{line}\n{indent}{VZDUMP_END}\n"


def _vzdump_anchor(text: str):
    """Return the config-read line inside prepare() of QemuServer.pm.

    Only the body of "sub prepare" is searched: it starts at its
    "sub prepare {" line and ends at the first "}" at the start of a
    line. The anchor must appear exactly once there. In any other layout
    None is returned, so nothing is written and doctor reports a problem.
    """
    starts = list(PREPARE_START.finditer(text))
    if len(starts) != 1:
        return None
    end = SUB_END.search(text, starts[0].end())
    if not end:
        return None
    pattern = re.compile(_adapter()["vzdump"], re.M)
    found = list(pattern.finditer(text, starts[0].end(), end.start()))
    return found[0] if len(found) == 1 else None


def install_vzdump(path: Path) -> None:
    """Install the backup guard at the start of vzdump's VM preparation."""
    text = strip_block(_read_anchor(path), VZDUMP_BEGIN, VZDUMP_END)
    match = _vzdump_anchor(text)
    if not match:
        raise RuntimeError("PVE VZDump/QemuServer.pm prepare() anchor not "
                           "found once; the file was left unchanged")
    block = _vzdump_block(match.group("indent"))
    write_atomic(path, text[:match.start()] + block + text[match.start():])


def vzdump_guard_valid(text: str) -> bool:
    """Return True when one backup guard sits right before the anchor."""
    if text.count(VZDUMP_BEGIN) != 1:
        return False
    match = _vzdump_anchor(text)
    if not match:
        return False
    block = _vzdump_block(match.group("indent"))
    return text[match.start() - len(block):match.start()] == block


def remove(path: Path, begin: str, end: str) -> None:
    """Remove only one explicitly marked Core block."""
    if not path.exists():
        return
    text = strip_block(_read_anchor(path), begin, end)
    write_atomic(path, text)


def _digest(path: Path) -> str:
    """Return one file SHA-256 digest."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _anchor_temp_files(path: Path) -> list[Path]:
    """Return regular atomic-write siblings belonging to one PVE anchor."""
    prefix = f".{path.name}."
    rows = []
    for candidate in path.parent.glob(prefix + "*"):
        suffix = candidate.name[len(prefix):]
        if not re.fullmatch(r"[A-Za-z0-9_-]{6,32}", suffix):
            continue
        if candidate.is_symlink() or not candidate.is_file():
            continue
        rows.append(candidate)
    return rows


def _guard_orphan_temps(paths: tuple[Path, ...]) -> None:
    """Block refresh before a large orphan atomic-write file grows again."""
    offenders = []
    for anchor in paths:
        for candidate in _anchor_temp_files(anchor):
            try:
                size = candidate.stat().st_size
            except OSError:
                continue
            if size >= MAX_ORPHAN_TEMP_BYTES:
                offenders.append(f"{candidate} ({size} bytes)")
    if offenders:
        joined = "; ".join(offenders)
        raise RuntimeError(
            "refusing integration refresh: oversized orphan atomic-write "
            f"temporary file(s): {joined}. Use Performance > Disk usage safe cleanup")


@contextmanager
def _integration_lock():
    """Serialize mutating integration operations with a bounded wait."""
    INTEGRATION_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with INTEGRATION_LOCK.open("a+") as handle:
        deadline = time.monotonic() + LOCK_TIMEOUT
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("another PVE Toolkit PVE integration refresh is still running") from None
                time.sleep(0.25)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _ensure_snapshot_space(paths: tuple[Path, ...]) -> None:
    """Require bounded anchor sizes and enough free space for rollback data."""
    for path in paths:
        _validate_anchor(path)
    required = sum(path.stat().st_size for path in paths) + MIN_SNAPSHOT_FREE
    free = shutil.disk_usage(BACKUP_ROOT.parent).free
    if free < required:
        raise RuntimeError(f"insufficient free space for integration rollback: need {required}, have {free} bytes")


def _snapshot(paths: tuple[Path, ...]) -> Path:
    """Create a bounded rollback snapshot before mutating PVE-owned files."""
    _ensure_snapshot_space(paths)
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = BACKUP_ROOT / f"{int(time.time())}-{os.getpid()}"
    target.mkdir(mode=0o700)
    rows = []
    try:
        for index, path in enumerate(paths):
            copy = target / f"{index}.bak"
            shutil.copy2(path, copy)
            # Hash the copy, so the manifest describes the saved bytes even
            # when something else changes the PVE file at the same moment.
            rows.append({"path": str(path), "copy": copy.name, "sha256": _digest(copy)})
        payload = {"version": VERSION, "files": rows}
        (target / "manifest.json").write_text(json.dumps(payload, indent=2) + "\n")
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise
    return target


def _regular_file(path: Path) -> bool:
    """Tell whether path is a plain file and not a link to one."""
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except OSError:
        return False


def _snapshot_row(snapshot: Path, row: dict, allowed: set) -> tuple:
    """Check one manifest row and return (saved copy, PVE file, digest)."""
    target, name = Path(str(row["path"])), str(row["copy"])
    copy = snapshot / name
    if (target not in allowed or not re.fullmatch(r"[0-9]{1,3}\.bak", name)
            or not _regular_file(copy)):
        raise RuntimeError(f"unexpected entry in the snapshot {snapshot}")
    if _digest(copy) != row["sha256"]:
        raise RuntimeError(f"the saved copy of {target} in {snapshot} "
                           "does not match its recorded digest")
    return copy, target, str(row["sha256"])


def _snapshot_rows(snapshot: Path) -> list[tuple]:
    """Read one snapshot and return (saved copy, PVE file, digest) rows.

    The manifest is not trusted blindly. It must be a plain file with at
    least one row. Every row must name one of the patched PVE files and
    a plain numbered copy inside the snapshot whose bytes match the
    digest written at snapshot time. No PVE file and no copy may appear
    twice. A snapshot of an earlier build may hold fewer files than the
    current one, so a part of the patched files is accepted.
    """
    manifest = snapshot / "manifest.json"
    if not _regular_file(manifest):
        raise RuntimeError(f"the snapshot {snapshot} has no plain manifest")
    files = json.loads(manifest.read_text())["files"]
    allowed = set(_patched_files())
    rows = [_snapshot_row(snapshot, row, allowed) for row in files]
    targets, copies = {row[1] for row in rows}, {row[0] for row in rows}
    if not rows or len(targets) != len(rows) or len(copies) != len(rows):
        raise RuntimeError(f"empty or repeated entries in the snapshot {snapshot}")
    return rows


def _stage_copy(copy: Path, target: Path, digest: str) -> Path:
    """Write the saved bytes to a new file next to the PVE file.

    The file is created under a name that did not exist, so nothing that
    was placed there before is followed or overwritten. The bytes are
    compared with the recorded digest once more, because the copy could
    have changed since the snapshot was checked.
    """
    data = copy.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise RuntimeError(f"the saved copy of {target} changed during restore")
    info = target.stat()
    descriptor, name = tempfile.mkstemp(dir=target.parent,
                                        prefix=f".{target.name}.")
    staged = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        shutil.copystat(copy, staged, follow_symlinks=False)
        os.chown(staged, info.st_uid, info.st_gid)
    except Exception:
        staged.unlink(missing_ok=True)
        raise
    return staged


def _restore(snapshot: Path) -> None:
    """Restore every file captured in one rollback snapshot.

    All rows are checked and all files are staged before the first PVE
    file is replaced, so a damaged snapshot changes nothing. Each file is
    then replaced in one step. The replacements together are not one
    step: a crash between two of them leaves some files restored and
    the snapshot in place for a second run.
    """
    staged: list[tuple[Path, Path]] = []
    try:
        for copy, target, digest in _snapshot_rows(snapshot):
            staged.append((_stage_copy(copy, target, digest), target))
        for source, target in staged:
            os.replace(source, target)
            _fsync_directory(target.parent)
    finally:
        for source, _ in staged:
            source.unlink(missing_ok=True)


def _perl_check(path: Path) -> None:
    """Fail on Perl syntax errors while preserving unexpected warnings."""
    result = subprocess.run(["perl", "-T", "-I/usr/share/perl5", "-c", str(path)], text=True, capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"Perl validation failed: {path}")
    warnings = [line for line in result.stderr.splitlines() if " syntax OK" not in line]
    if path == QEMU:
        expected = re.compile(r"^Subroutine assert_scsi_feature_compatibility redefined at .*/PVE/API2/Qemu\.pm line \d+\.$")
        warnings = [line for line in warnings if not expected.match(line)]
    for line in warnings:
        print(line)
    print(f"{path} syntax OK")


def verify_installed() -> None:
    """Verify marker count, adapter placement, and Perl syntax."""
    checks = ((UI, UI_BEGIN), (NODES, NODES_BEGIN), (QEMU, QEMU_BEGIN))
    for path, marker in checks:
        if _read_anchor(path).count(marker) != 1:
            raise RuntimeError(f"integration marker drift: {path}")
    for path, marker, _end, _owner in _legacy_blocks():
        if path.exists() and marker in _read_anchor(path):
            raise RuntimeError(f"legacy integration block still present: {path}")
    qemu = _read_anchor(QEMU)
    for action in NATIVE_GUARDS:
        begin, finish = _native_guard_markers(action)
        if not native_guard_valid(qemu, action):
            raise RuntimeError("native operation guard drift: " + action)
    if not pre_start_valid(qemu):
        raise RuntimeError("VM pre-start hook placement drift")
    if not vzdump_guard_valid(_read_anchor(VZDUMP)):
        raise RuntimeError("backup guard placement drift: " + str(VZDUMP))
    for path in (NODES, QEMU, VZDUMP):
        _perl_check(path)
    _perl_check(Path("/usr/share/perl5/PVE/API2/PVEToolkit.pm"))
    _perl_check(Path("/usr/share/perl5/PVE/PVEToolkit/QemuHook.pm"))


def _tree_bytes(path: Path) -> int:
    """Return allocated payload bytes for a small package-owned backup tree."""
    total = 0
    for item in path.rglob("*"):
        try:
            total += item.stat().st_size if item.is_file() else 0
        except OSError:
            continue
    return total


def _prune_backups(keep: int = 5) -> None:
    """Bound rollback snapshots by count, age, and total payload bytes."""
    if not BACKUP_ROOT.exists():
        return
    now = time.time()
    rows = sorted(
        (p for p in BACKUP_ROOT.iterdir() if p.is_dir()),
        key=lambda p: p.name, reverse=True)
    kept_bytes = 0
    for index, path in enumerate(rows):
        size = _tree_bytes(path)
        too_old = now - path.stat().st_mtime > MAX_BACKUP_AGE
        overflow = kept_bytes + size > MAX_BACKUP_BYTES
        if index >= keep or too_old or overflow:
            shutil.rmtree(path, ignore_errors=True)
        else:
            kept_bytes += size


def _restore_or_keep(snapshot: Path) -> None:
    """Put the saved PVE files back after a failed change.

    The snapshot folder is deleted only when every file was restored. If
    restoring fails too, the folder stays, so the files can be copied back
    by hand, and the error names the folder.
    """
    try:
        _restore(snapshot)
    except Exception as exc:
        raise RuntimeError(f"restoring the PVE files failed ({exc}); "
                           f"the saved copies are kept in {snapshot}") from exc
    shutil.rmtree(snapshot, ignore_errors=True)


def install_all() -> None:
    """Install all hooks transactionally and roll back on validation failure."""
    paths = _patched_files()
    _guard_orphan_temps(paths)
    snapshot = _snapshot(paths)
    try:
        install_ui(UI)
        install_nodes(NODES)
        install_qemu(QEMU)
        install_vzdump(VZDUMP)
        remove_legacy_hooks()
        verify_installed()
    except Exception:
        _restore_or_keep(snapshot)
        raise
    _prune_backups()


def remove_all() -> None:
    """Remove only Core-owned markers; package-owned modules stay untouched."""
    paths = _patched_files()
    _guard_orphan_temps(paths)
    snapshot = _snapshot(paths)
    try:
        remove(UI, UI_BEGIN, UI_END)
        remove(NODES, NODES_BEGIN, NODES_END)
        remove_legacy_hooks()
        remove(QEMU, QEMU_BEGIN, QEMU_END)
        write_atomic(QEMU, _strip_native_guards(_read_anchor(QEMU)))
        remove(VZDUMP, VZDUMP_BEGIN, VZDUMP_END)
    except Exception:
        _restore_or_keep(snapshot)
        raise
    shutil.rmtree(snapshot, ignore_errors=True)


def rollback_latest() -> None:
    """Restore the newest recorded integration snapshot."""
    rows = sorted((p for p in BACKUP_ROOT.glob("*") if p.is_dir()), key=lambda p: p.name)
    if not rows:
        raise RuntimeError("no integration rollback snapshot is available")
    _restore(rows[-1])


def record_integration_status(ok: bool, error: str | None = None) -> None:
    """Create or replace diagnostics independently of existing PVE anchors."""
    path = BACKUP_ROOT.parent / "integration-status.json"
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if path.parent.is_symlink():
            raise OSError("integration state directory is a symlink")
        data = dict(ok=ok, version=VERSION, updated_at=time.time())
        if error is not None:
            data["error"] = error
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=".integration-status-", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(json.dumps(data) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    except OSError as exc:
        print(f"PVE Toolkit: cannot record integration status: {exc}", file=sys.stderr)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


# What each command-line action does. "verify" changes nothing.
ACTIONS = {
    "install": install_all,
    "verify": verify_installed,
    "remove": remove_all,
    "rollback": rollback_latest,
}


def main() -> int:
    """Run one integration action and return 0 on success, 1 on failure.

    The lock makes sure that two refreshes (for example from two dpkg
    triggers) never change the PVE files at the same time. The result of
    "install" is saved for ``pve-toolkit-pve-refresh --status``.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=tuple(ACTIONS),
                        help="install or remove the PVE patches, check them "
                             "(verify), or restore the last saved copy (rollback)")
    action = parser.parse_args().action
    try:
        with _integration_lock():
            ACTIONS[action]()
    except Exception as exc:  # report every failure to dpkg with a clear text
        logger.error("PVE Toolkit integration {} failed: {}", action, exc)
        if action == "install":
            record_integration_status(False, str(exc))
        return 1
    if action == "install":
        record_integration_status(True)
    logger.info("PVE Toolkit integration {}: OK", action)
    if action == "rollback":
        # The running PVE services still hold the files from before.
        logger.info("Now load the restored files: "
                    "systemctl reload-or-restart pvedaemon pveproxy")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
