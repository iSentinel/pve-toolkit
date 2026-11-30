"""Mellanox/NVIDIA firmware capabilities and physical-card inventory.

This module keeps read-only MFT probing in one place. Firmware configuration
uses a canonical PCI function per multi-function card, while runtime VF state
remains attached to each individual PF.
"""

from __future__ import annotations

import json
import re
import shutil
from collections import defaultdict
from dataclasses import asdict, dataclass, field

from loguru import logger

from .discovery import find_mellanox_pf_addresses, get_netdevs
from .system import run


@dataclass(frozen=True)
class MstConfigState:
    """Supported non-volatile settings reported by ``mstconfig query``."""

    pci: str
    available: bool
    attributes: dict[str, str] = field(default_factory=dict)
    error: str = ""

    @property
    def sriov_supported(self) -> bool:
        """Return True when both SR-IOV firmware controls are supported."""
        return "SRIOV_EN" in self.attributes and "NUM_OF_VFS" in self.attributes

    def to_dict(self) -> dict:
        """Return JSON-ready capability data."""
        data = asdict(self)
        data["sriov_supported"] = self.sriov_supported
        return data


@dataclass(frozen=True)
class CardIdentity:
    """Firmware and VPD identity for one physical adapter."""

    firmware_version: str = ""
    running_firmware_version: str = ""
    psid: str = ""
    part_number: str = ""
    serial_number: str = ""
    description: str = ""
    image_type: str = ""

    def to_dict(self) -> dict:
        """Return JSON-ready identity data."""
        return asdict(self)


def normalize_pci(value: str) -> str:
    """Normalize a PCI BDF to lower-case domainless form."""
    value = value.strip().lower()
    return value[5:] if value.startswith("0000:") else value


def card_id_for_pci(pci: str) -> str:
    """Return the multi-function PCI slot identifier for one function."""
    return normalize_pci(pci).rsplit(".", 1)[0]


def firmware_management_pci(pci: str) -> str:
    """Return the canonical PF used for card-wide firmware operations."""
    wanted = card_id_for_pci(pci)
    members = [normalize_pci(item) for item in find_mellanox_pf_addresses()
               if card_id_for_pci(item) == wanted]
    if not members:
        return normalize_pci(pci)
    function_zero = f"{wanted}.0"
    return function_zero if function_zero in members else sorted(members)[0]


def query_mstconfig(pci: str) -> MstConfigState:
    """Query supported firmware attributes without changing the device."""
    target = firmware_management_pci(pci)
    if not shutil.which("mstconfig"):
        return MstConfigState(target, False, error="mstconfig is not installed")
    result = run(["mstconfig", "-d", target, "query"], check=False)
    if result.returncode != 0:
        error = (result.stderr or result.stdout or "mstconfig query failed").strip()
        return MstConfigState(target, False, error=error[-4000:])
    return MstConfigState(target, True, parse_mstconfig_attributes(result.stdout))


def parse_mstconfig_attributes(output: str) -> dict[str, str]:
    """Parse simple key/value settings from ``mstconfig query`` output."""
    attributes = {}
    for line in output.splitlines():
        match = re.match(r"^\s*([A-Z][A-Z0-9_]+)\s+(\S+)", line)
        if match:
            attributes[match.group(1)] = match.group(2)
    return attributes


def query_card_identity(pci: str) -> CardIdentity:
    """Collect firmware identity using mstflint and VPD when available."""
    target = firmware_management_pci(pci)
    fields = _mstflint_fields(target)
    vpd = _vpd_fields(target)
    return CardIdentity(
        firmware_version=fields.get("FW Version", ""),
        running_firmware_version=fields.get("FW Version(Running)", ""),
        psid=fields.get("PSID", ""),
        part_number=vpd.get("PN", "") or fields.get("Part Number", ""),
        serial_number=vpd.get("SN", ""),
        description=vpd.get("ID", "") or fields.get("Description", ""),
        image_type=fields.get("Image type", ""),
    )


def _mstflint_fields(pci: str) -> dict[str, str]:
    """Return colon-separated fields from ``mstflint q full``."""
    if not shutil.which("mstflint"):
        return {}
    result = run(["mstflint", "-d", pci, "q", "full"], check=False, timeout=60)
    if result.returncode != 0:
        logger.debug("mstflint q full failed for {}", pci)
        return {}
    return _colon_fields(result.stdout)


def _vpd_fields(pci: str) -> dict[str, str]:
    """Return common VPD fields for one physical adapter."""
    if not shutil.which("mstvpd"):
        return {}
    result = run(["mstvpd", "-t", "5", pci], check=False, timeout=10)
    if result.returncode != 0:
        return {}
    return _vpd_parse(result.stdout)


def _colon_fields(output: str) -> dict[str, str]:
    """Parse ``Name: value`` lines into a dictionary."""
    fields = {}
    for line in output.splitlines():
        match = re.match(r"^\s*([^:]+?):\s*(.*?)\s*$", line)
        if match and match.group(2):
            fields[match.group(1).strip()] = match.group(2).strip()
    return fields


def _vpd_parse(output: str) -> dict[str, str]:
    """Parse the common ID/PN/EC/SN fields emitted by mstvpd."""
    fields = {}
    for line in output.splitlines():
        match = re.match(r"^\s*(ID|PN|EC|SN)\s*[:=]\s*(.*?)\s*$", line)
        if match:
            fields[match.group(1)] = match.group(2)
    return fields


def query_reset_capabilities(pci: str) -> dict:
    """Return read-only reset capabilities from ``mstfwreset query``."""
    target = firmware_management_pci(pci)
    if not shutil.which("mstfwreset"):
        return {"available": False, "levels": {}, "output": ""}
    result = run(["mstfwreset", "-d", target, "query"], check=False, timeout=60)
    output = "\n".join(filter(None, [result.stdout.strip(), result.stderr.strip()]))
    return {
        "available": result.returncode == 0,
        "levels": _reset_levels(output),
        "output": output[-6000:],
    }


def _reset_levels(output: str) -> dict[str, str]:
    """Extract documented reset levels when present in query output."""
    levels = {}
    for match in re.finditer(r"(?m)^\s*([0345])\s*:\s*(.+?)\s*$", output):
        levels[match.group(1)] = match.group(2).strip()
    return levels


def list_physical_cards(config_cache=None) -> list[dict]:
    """Return one firmware-oriented record per multi-function PCI adapter."""
    groups: dict[str, list[str]] = defaultdict(list)
    for pci in find_mellanox_pf_addresses():
        groups[card_id_for_pci(pci)].append(normalize_pci(pci))
    cache = config_cache if config_cache is not None else {}
    return [
        _card_record(card_id, pfs, cache)
        for card_id, pfs in sorted(groups.items())
    ]


def _card_record(card_id: str, pfs: list[str], cache: dict) -> dict:
    """Build one physical-card inventory record."""
    pfs = sorted(pfs)
    canonical = f"{card_id}.0" if f"{card_id}.0" in pfs else pfs[0]
    if canonical not in cache:
        cache[canonical] = query_mstconfig(canonical)
    config = cache[canonical]
    identity = query_card_identity(canonical)
    reset = query_reset_capabilities(canonical)
    return {
        "card_id": card_id,
        "firmware_pci": canonical,
        "pfs": [_pf_summary(pci) for pci in pfs],
        "identity": identity.to_dict(),
        "config": config.to_dict(),
        "reset": reset,
    }


def _pf_summary(pci: str) -> dict:
    """Return compact PF information for a physical-card record."""
    netdevs = get_netdevs(pci)
    return {"pci": pci, "iface": netdevs[0] if netdevs else None}


def card_diagnostics(card_id: str) -> dict:
    """Collect read-only MFT diagnostics for one physical card."""
    card = _find_card(card_id)
    canonical = card["firmware_pci"]
    return {
        "card": card,
        "tools": _tool_presence(),
        "mstflint": _command_text(["mstflint", "-d", canonical, "q", "full"]),
        "mstconfig": _command_text(["mstconfig", "-d", canonical, "query"]),
        "links": [_link_diagnostics(item["pci"]) for item in card["pfs"]],
    }


def support_card_diagnostics(cards: list[dict]) -> list[dict]:
    """Return bounded card diagnostics without repeating slow MFT queries."""
    tools = _tool_presence()
    return [
        {
            "card_id": card.get("card_id"),
            "firmware_pci": card.get("firmware_pci"),
            "tools": tools,
            "identity": card.get("identity", {}),
            "config": card.get("config", {}),
            "reset": card.get("reset", {}),
            "source": "shared-card-inventory",
        }
        for card in cards
    ]


def _find_card(card_id: str) -> dict:
    """Find one card by stable slot identifier or raise ValueError."""
    normalized = normalize_pci(card_id)
    for card in list_physical_cards():
        if card["card_id"] == normalized:
            return card
    raise ValueError(f"Mellanox card '{card_id}' was not found.")


def _tool_presence() -> dict[str, bool]:
    """Return MFT tool availability used by diagnostics."""
    names = ("mstconfig", "mstflint", "mstvpd", "mstfwreset", "mstlink", "mlxup")
    return {name: bool(shutil.which(name)) for name in names}


def _command_text(cmd: list[str]) -> dict:
    """Run a read-only diagnostic command and preserve output/error text."""
    if not shutil.which(cmd[0]):
        return {"available": False, "ok": False, "output": "not installed"}
    result = run(cmd, check=False, timeout=60)
    output = "\n".join(filter(None, [result.stdout.strip(), result.stderr.strip()]))
    return {"available": True, "ok": result.returncode == 0, "output": output[-12000:]}


def _link_diagnostics(pci: str) -> dict:
    """Return mstlink JSON when supported, otherwise preserve text output."""
    if not shutil.which("mstlink"):
        return {"pci": pci, "available": False, "ok": False, "data": None}
    result = run(["mstlink", "-d", pci, "--json"], check=False, timeout=60)
    return _link_result(pci, result.returncode, result.stdout, result.stderr)


def _link_result(pci: str, code: int, stdout: str, stderr: str) -> dict:
    """Normalize one mstlink invocation into JSON-ready data."""
    output = "\n".join(filter(None, [stdout.strip(), stderr.strip()]))
    try:
        data = json.loads(stdout) if stdout.strip() else None
    except json.JSONDecodeError:
        data = None
    return {
        "pci": pci, "available": True, "ok": code == 0,
        "data": data, "output": output[-12000:] if data is None else "",
    }
