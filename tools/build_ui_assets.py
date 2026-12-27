#!/usr/bin/env python3
"""Build the browser files that PVE Toolkit Core ships for the PVE web UI.

Some browser files are not edited by hand. They are put together from
smaller source files that live next to each module:

* ``pve-toolkit.js``: translations, the Core UI, the SR-IOV pages and the
  Virtual NVMe VM tab, loaded on every PVE page.
* ``pve-toolkit-pve-timesync.js``: the Time Sync pages, loaded on demand.
* ``pve-toolkit-ups.js``: the pages of the optional UPS package.

The Core UI (``ui/core``) and the UPS pages are joined in the order of the
numbers in their file names. To add a file there, give it a number.

The translation block (``i18n.js.in`` filled with ``i18n-ru.json`` and
``diagnostic-messages.json``) is also copied into the ``00-core.js`` file
of each module, so that every copy stays the same.

Usage::

    python3 tools/build_ui_assets.py          # rewrite the files
    python3 tools/build_ui_assets.py --check  # only report stale files

``--check`` exits with status 1 when a file is out of date, so it can run
in tests and before a commit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from loguru import logger

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ROOT / "source/pve9"
CORE_UI = PACKAGES / "pve-toolkit-core/usr/share/pve-toolkit/ui"
CORE_JS = PACKAGES / "pve-toolkit-core/usr/share/pve-manager/js"
SRIOV_SRC = (
    PACKAGES
    / "pve-toolkit-sriov/usr/lib/pve-toolkit-sriov/pve-integration/src"
)
TIMESYNC_SRC = (
    PACKAGES
    / "pve-toolkit-timesync/usr/lib/pve-toolkit-timesync/pve-integration/src"
)
VNVME_SRC = (
    PACKAGES
    / "pve-toolkit-vnvme/usr/lib/pve-toolkit-vnvme/pve-integration/src"
)
VNVME_CONTROL = PACKAGES / "pve-toolkit-vnvme/DEBIAN/control"
UPS_PACKAGE = ROOT / "addons/ups/pve-toolkit-ups/usr"
UPS_SRC = UPS_PACKAGE / "lib/pve-toolkit-ups/pve-integration/src"
UPS_JS = UPS_PACKAGE / "share/pve-manager/js/pve-toolkit-ups.js"

# Raise this number whenever the translation catalog changes. The browser
# keeps the copy with the highest number when several files carry one.
I18N_REVISION = 1000173

I18N_BLOCK = re.compile(
    r"/\* PVE_TOOLKIT I18N GENERATED BEGIN \*/.*?"
    r"/\* PVE_TOOLKIT I18N GENERATED END \*/\n",
    re.S,
)

# SR-IOV source files in load order. 90-register.js is left out: Core
# registers the SR-IOV pages itself (ui/sriov-register.js).
SRIOV_FILES = (
    "00-core.js",
    "10-api.js",
    "15-status.js",
    "20-overview.js",
    "25-cluster.js",
    "30-adapters.js",
    "31-restore.js",
    "32-cards.js",
    "35-vf-usage.js",
    "36-vm-sriov.js",
    "37-health.js",
    "40-preflight.js",
    "50-jobs.js",
    "52-logs.js",
    "55-backups.js",
    "60-support.js",
    "70-grouped.js",
)
# Time Sync source files in load order. The menu is registered by Core
# after the file is loaded, so 90-register.js is left out here as well.
TIMESYNC_FILES = (
    "00-core.js",
    "10-api.js",
    "15-missing.js",
    "20-overview.js",
    "30-host.js",
    "40-vms.js",
    "50-logs.js",
)
VNVME_FILES = (
    "00-core.js",
    "10-requests.js",
    "20-disk-windows.js",
    "30-move-windows.js",
    "40-vm-tab.js",
    "90-register.js",
)
VNVME_BEGIN = "/* PVE_TOOLKIT GENERATED VIRTUAL NVME BEGIN */\n"
VNVME_END = "/* PVE_TOOLKIT GENERATED VIRTUAL NVME END */\n"
TIMESYNC_HEADER = (
    "/* PVE Toolkit lazy Time Sync UI; generated from canonical sources. */\n"
)
# The UPS source files share one function, so they see each other's names.
UPS_HEADER = (
    "/* UPS history export view, read-only node tab and Datacenter page. */\n"
    "(function (root) {\n    'use strict';\n\n"
)
UPS_FOOTER = "}(window));\n"


def _read(path: Path) -> str:
    """Return the text of one source file."""
    return path.read_text(encoding="utf-8")


def _json(value) -> str:
    """Encode a value the way the translation block expects it."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def render_i18n() -> str:
    """Return the translation block filled from the catalog files."""
    catalog = json.loads(_read(CORE_UI / "i18n-ru.json"))
    messages = json.loads(_read(CORE_UI / "diagnostic-messages.json"))
    text = _read(CORE_UI / "i18n.js.in")
    text = text.replace("__REVISION__", str(I18N_REVISION))
    text = text.replace("__CATALOG__", _json(catalog))
    return text.replace("__DIAGNOSTIC_MESSAGES__", _json(messages["messages"]))


def strip_i18n(text: str) -> str:
    """Remove the translation block from one source file.

    The bundles carry the block once at the top, so the copies inside the
    module source files are dropped while joining them.
    """
    return I18N_BLOCK.sub("", text)


def _join(folder: Path, names: tuple[str, ...]) -> str:
    """Join module source files in order, without translation blocks."""
    return "".join(strip_i18n(_read(folder / name)) for name in names)


def _join_numbered(folder: Path) -> str:
    """Join all browser files of a folder in the order of their numbers."""
    return "".join(_read(path) for path in sorted(folder.glob("*.js")))


def _vnvme_versions() -> tuple[str, str]:
    """Return (package version, upstream version) of the VNVMe package."""
    match = re.search(r"^Version:\s*(\S+)$", _read(VNVME_CONTROL), re.M)
    if not match:
        raise RuntimeError(f"no Version field in {VNVME_CONTROL}")
    package_version = match.group(1)
    return package_version, package_version.split("-", 1)[0]


def build_vnvme_block() -> str:
    """Return the Virtual NVMe part of the Core bundle.

    The SHA-256 line is the hash of the joined VNVMe sources below it, so
    a reader can tell which VNVMe sources the bundle was built from.
    """
    body = _join(VNVME_SRC, VNVME_FILES)
    package_version, version = _vnvme_versions()
    digest = hashlib.sha256(body.encode()).hexdigest()
    target = "window.PVEToolkitVirtualNVMe"
    header = (
        VNVME_BEGIN
        + f"/* source SHA256: {digest} */\n"
        + f"{target} = {target} || {{}};\n"
        + f'{target}.packageVersion = "{package_version}";\n'
        + f'{target}.version = "{version}";\n'
    )
    return header + body + VNVME_END


def build_core_bundle(i18n: str) -> str:
    """Return pve-toolkit.js: translations, Core, SR-IOV, VNVMe, footer."""
    core = _join_numbered(CORE_UI / "core")
    attention = _read(CORE_UI / "suite-attention.js")
    sriov = _join(SRIOV_SRC, SRIOV_FILES)
    register = _read(CORE_UI / "sriov-register.js")
    # The footer file starts with an empty line that the bundle leaves out.
    footer = _read(CORE_UI / "suite-footer.js").removeprefix("\n")
    return (
        i18n
        + core
        + attention
        + sriov
        + "\n"
        + register
        + "\n"
        + build_vnvme_block()
        + footer
    )


def build_timesync_bundle(i18n: str) -> str:
    """Return pve-toolkit-pve-timesync.js: header, translations, pages."""
    return TIMESYNC_HEADER + i18n + _join(TIMESYNC_SRC, TIMESYNC_FILES)


def build_ups_bundle() -> str:
    """Return pve-toolkit-ups.js. Core brings the translations for it."""
    return UPS_HEADER + _join_numbered(UPS_SRC) + UPS_FOOTER


def _with_block(path: Path, i18n: str) -> str:
    """Return a module 00-core.js with its translation block refreshed."""
    text = _read(path)
    if not I18N_BLOCK.search(text):
        raise RuntimeError(f"no translation block in {path}")
    return I18N_BLOCK.sub(lambda _match: i18n, text, count=1)


def expected_files() -> dict[Path, str]:
    """Return every generated file with the content it should have."""
    i18n = render_i18n()
    files = {
        CORE_JS / "pve-toolkit.js": build_core_bundle(i18n),
        CORE_JS / "pve-toolkit-pve-timesync.js": build_timesync_bundle(i18n),
        UPS_JS: build_ups_bundle(),
    }
    for folder in (SRIOV_SRC, TIMESYNC_SRC, VNVME_SRC):
        files[folder / "00-core.js"] = _with_block(folder / "00-core.js", i18n)
    return files


def stale_files() -> list[Path]:
    """Return the generated files whose content is out of date."""
    return [
        path
        for path, text in expected_files().items()
        if not path.exists() or _read(path) != text
    ]


def write_files() -> list[Path]:
    """Rewrite every out-of-date generated file and return their paths."""
    changed = []
    for path, text in expected_files().items():
        if path.exists() and _read(path) == text:
            continue
        path.write_text(text, encoding="utf-8")
        changed.append(path)
    return changed


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser with help text."""
    parser = argparse.ArgumentParser(
        description="Build the PVE Toolkit browser files from their sources."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="only report out-of-date files; exit with status 1 if any",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the build or the check and return the exit status."""
    args = build_parser().parse_args(argv)
    logger.remove()
    logger.add(sys.stderr, format="{level}: {message}", level="INFO")
    if args.check:
        stale = stale_files()
        for path in stale:
            logger.error("out of date: {}", path.relative_to(ROOT))
        if stale:
            logger.info("run: python3 tools/build_ui_assets.py")
        return 1 if stale else 0
    changed = write_files()
    for path in changed:
        logger.info("updated: {}", path.relative_to(ROOT))
    if not changed:
        logger.info("all files are up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
