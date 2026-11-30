"""Cluster discovery helpers for the Proxmox SR-IOV dashboard."""

import json
import socket
from pathlib import Path

MEMBERS_FILE = Path('/etc/pve/.members')


def local_node() -> str:
    """Return the local short host name."""
    return socket.gethostname().split('.')[0]


def cluster_nodes() -> list[dict]:
    """Return known PVE cluster nodes without requiring SSH."""
    current = local_node()
    nodes = _read_members()
    if not nodes:
        return [{"node": current, "ip": "", "local": True}]
    result = []
    for name, data in sorted(nodes.items()):
        result.append({
            "node": name,
            "ip": str(data.get("ip") or ""),
            "local": name == current,
        })
    return result


def _read_members() -> dict:
    """Read the PVE membership file defensively."""
    try:
        payload = json.loads(MEMBERS_FILE.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return {}
    nodes = payload.get('nodelist')
    return nodes if isinstance(nodes, dict) else {}


def node_address(name: str) -> str:
    """Return the cluster membership IP for a node, falling back to its name."""
    data = _read_members().get(name, {})
    return str(data.get("ip") or name)
