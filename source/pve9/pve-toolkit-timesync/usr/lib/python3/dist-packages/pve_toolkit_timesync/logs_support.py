"""Retired log and archive entry points; native diagnostics only."""

from __future__ import annotations


def get_logs(source: str, lines: int, priority: str, query: str, since: str) -> dict:
    """Refuse the old log reader; use the authenticated native PVE journal."""
    raise RuntimeError("Use native PVE journal or task logs.")


def build_support_bundle(include_vms: bool = True, *, vm_authorizer=None, guest_authorizer=None) -> dict:
    """Refuse legacy collection before accessing any archive directory."""
    raise RuntimeError("Support archive admission is held.")


def latest_support_bundle() -> dict | None:
    """Refuse unbound retained archive discovery."""
    raise RuntimeError("Support archive admission is held.")


def get_support_bundle(filename: str) -> dict:
    """Refuse unbound archive retrieval."""
    raise RuntimeError("Support archive admission is held.")
