"""Pure routing policy for proposed storage connection workflows.

This is advisory, not permission to connect, disconnect or change storage.
All inputs must be independently observed before a future apply operation.
"""
from dataclasses import dataclass
from enum import Enum


class Decision(str, Enum):
    """Supported planning outcomes."""
    NATIVE = 'native_workflow'
    EXTENSION = 'extension_review'
    BLOCKED = 'blocked'


@dataclass(frozen=True)
class Connection:
    """Normalized observed ownership and requested connection properties."""
    protocol: str
    transport: str
    owner: str
    inventory_complete: bool
    native_api_available: bool
    authenticated: bool = False
    tls: bool = False
    source_binding: bool = False


def select_workflow(connection: Connection) -> Decision:
    """Prefer native; never transfer ownership or silently downgrade security."""
    if not connection.inventory_complete:
        return Decision.BLOCKED
    if connection.owner not in {'none', 'native', 'toolkit'}:
        return Decision.BLOCKED
    if connection.protocol == 'nvmeof':
        if connection.transport not in {'tcp', 'rdma'}:
            return Decision.BLOCKED
        gap = (connection.transport == 'rdma' or connection.authenticated
               or connection.tls or connection.source_binding)
    elif connection.protocol == 'iscsi' and connection.transport == 'tcp':
        # Advanced iSCSI settings require schema-specific validation.
        gap = (connection.authenticated or connection.source_binding
               or connection.tls)
    else:
        return Decision.BLOCKED
    if gap or connection.owner == 'toolkit':
        # Native-owned sessions must never become extension-owned implicitly.
        if connection.owner == 'native':
            return Decision.BLOCKED
        return Decision.EXTENSION
    if not connection.native_api_available:
        return Decision.BLOCKED
    return Decision.NATIVE
