#!/usr/bin/env python3
"""Advisory native-storage routing; never executes storage operations.

Inputs are normalized claims, not an authenticated inventory. Even a successful
plan is not permission to write a disk or create a storage configuration.
"""
import argparse
from dataclasses import asdict, dataclass, fields
from enum import Enum
import json
import re
import sys

NODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,62}\Z")
MAX_INPUT = 65536


class Workflow(str, Enum):
    """Native PVE workflow categories, not API routes or commands."""
    LOCAL_LVM = 'native_local_lvm'
    SHARED_LVM = 'native_shared_lvm'
    LOCAL_THIN = 'native_local_lvmthin'
    LOCAL_DIRECTORY = 'native_local_directory'
    REVIEW = 'review_required'
    BLOCKED = 'blocked'


@dataclass(frozen=True)
class DeviceEvidence:
    """Normalized device facts; None means unverified, never safe by default."""
    identity: str
    kind: str
    visible_nodes: tuple[str, ...]
    inventory_complete: bool
    identity_verified: bool
    in_use: bool | None
    has_signatures: bool | None
    exclusive_access_verified: bool | None
    native_workflow_available: bool
    owner: str


@dataclass(frozen=True)
class StorageRequest:
    """Requested native storage type and scope."""
    storage_type: str
    nodes: tuple[str, ...]
    shared: bool


@dataclass(frozen=True)
class Plan:
    """Advisory result; execution is deliberately never authorized."""
    workflow: Workflow
    reason: str
    apply_allowed: bool = False


def valid_nodes(nodes: tuple[str, ...]) -> bool:
    """Require a nonempty, unique set of node names."""
    return (isinstance(nodes, tuple) and bool(nodes)
            and len(nodes) <= 32
            and all(isinstance(node, str) and NODE.fullmatch(node) for node in nodes)
            and len(nodes) == len(set(nodes)))


def evidence_blocker(device: DeviceEvidence, request: StorageRequest) -> str:
    """Fail closed on incomplete, conflicting or unqualified evidence."""
    if not valid_nodes(request.nodes) or not valid_nodes(device.visible_nodes):
        return 'invalid_node_scope'
    if device.inventory_complete is not True or device.identity_verified is not True:
        return 'inventory_or_identity_unverified'
    if not isinstance(device.identity, str) or not device.identity.strip():
        return 'missing_device_identity'
    if not set(request.nodes).issubset(device.visible_nodes):
        return 'device_not_visible_on_requested_nodes'
    if device.in_use is not False or device.has_signatures is not False:
        return 'device_usage_or_signatures_not_clear'
    if device.native_workflow_available is not True:
        return 'native_workflow_unavailable'
    if not isinstance(device.owner, str) or device.owner not in {'none', 'native'}:
        return 'unknown_or_extension_ownership'
    return ''


def select_provisioning(device: DeviceEvidence, request: StorageRequest) -> Plan:
    """Recommend only native workflows with conservative scope constraints."""
    blocker = evidence_blocker(device, request)
    if blocker:
        return Plan(Workflow.BLOCKED, blocker)
    if (type(request.shared) is not bool or not isinstance(device.kind, str)
            or device.kind not in {'local', 'san'}
            or not isinstance(request.storage_type, str)):
        return Plan(Workflow.BLOCKED, 'invalid_scope_or_device_kind')
    if request.shared:
        if request.storage_type != 'lvm' or device.kind != 'san':
            return Plan(Workflow.BLOCKED, 'shared_requires_san_lvm')
        if len(request.nodes) < 2:
            return Plan(Workflow.BLOCKED, 'shared_scope_requires_multiple_nodes')
        return Plan(Workflow.SHARED_LVM, 'native_shared_lvm_review')
    if len(request.nodes) != 1:
        return Plan(Workflow.BLOCKED, 'single_node_scope_required')
    if device.kind == 'san' and device.exclusive_access_verified is not True:
        return Plan(Workflow.BLOCKED, 'exclusive_san_access_unverified')
    if device.kind == 'local' and len(device.visible_nodes) != 1:
        return Plan(Workflow.BLOCKED, 'local_device_scope_conflict')
    workflows = {'lvm': Workflow.LOCAL_LVM, 'lvmthin': Workflow.LOCAL_THIN,
                 'ext4': Workflow.LOCAL_DIRECTORY, 'xfs': Workflow.LOCAL_DIRECTORY}
    if request.storage_type not in workflows:
        return Plan(Workflow.REVIEW, 'storage_type_requires_qualification')
    if device.kind == 'san' and request.storage_type != 'lvm':
        return Plan(Workflow.REVIEW, 'exclusive_san_backend_requires_qualification')
    return Plan(workflows[request.storage_type], 'native_single_node_review')


def unique_object(pairs: list[tuple]) -> dict:
    """Reject ambiguous JSON objects instead of accepting the last value."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate field')
        result[key] = value
    return result


def validate_object(value: object, schema: type) -> dict:
    """Require exact fields and explicit types, including unknown evidence."""
    if not isinstance(value, dict) or set(value) != {f.name for f in fields(schema)}:
        raise ValueError('invalid object fields')
    data = value.copy()
    text = ('identity', 'kind', 'owner') if schema is DeviceEvidence else ('storage_type',)
    flags = ('inventory_complete', 'identity_verified', 'native_workflow_available')
    uncertain = ('in_use', 'has_signatures', 'exclusive_access_verified')
    for key in text:
        if not isinstance(data[key], str) or not 0 < len(data[key]) <= 256:
            raise ValueError('invalid text field')
    for key in flags if schema is DeviceEvidence else ('shared',):
        if type(data[key]) is not bool:
            raise ValueError('invalid boolean')
    if schema is DeviceEvidence:
        for key in uncertain:
            if data[key] is not None and type(data[key]) is not bool:
                raise ValueError('invalid optional boolean')
    key = 'visible_nodes' if schema is DeviceEvidence else 'nodes'
    if not isinstance(data[key], list) or not valid_nodes(tuple(data[key])):
        raise ValueError('invalid node scope')
    data[key] = tuple(data[key])
    return data


def parse_request(raw: bytes) -> tuple[DeviceEvidence, StorageRequest]:
    """Accept only a bounded, explicit, untrusted planning request."""
    if not raw or len(raw) > MAX_INPUT:
        raise ValueError('invalid input size')
    document = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object)
    if not isinstance(document, dict) or set(document) != {'device', 'request'}:
        raise ValueError('invalid request fields')
    return (DeviceEvidence(**validate_object(document['device'], DeviceEvidence)),
            StorageRequest(**validate_object(document['request'], StorageRequest)))


def advisory_report(raw: bytes) -> dict:
    """Produce non-authoritative output without echoing user-supplied data."""
    try:
        device, request = parse_request(raw)
        plan = select_provisioning(device, request)
    except (ValueError, TypeError, RecursionError):
        plan = Plan(Workflow.BLOCKED, 'invalid_input')
    return {**asdict(plan), 'evidence_authenticated': False,
            'live_preflight_verified': False}


def main() -> int:
    """Read an advisory JSON request on stdin; never perform host operations."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    report = advisory_report(sys.stdin.buffer.read(MAX_INPUT + 1))
    print(json.dumps(report, indent=2))
    return 2 if report['workflow'] in (Workflow.BLOCKED, Workflow.REVIEW) else 0


if __name__ == '__main__':
    raise SystemExit(main())
