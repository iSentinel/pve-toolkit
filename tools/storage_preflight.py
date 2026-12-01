#!/usr/bin/env python3
"""Single-node native device observation and advisory storage preflight."""
import argparse
from dataclasses import asdict
import json

if __package__:
    from . import native_device_observation as native
    from . import storage_provisioning as planner
else:
    import native_device_observation as native
    import storage_provisioning as planner

STORAGE_TYPES = ('lvm', 'lvmthin', 'ext4', 'xfs', 'zfs')


def endpoint_indicators(local: dict, san: dict) -> list[str]:
    """Project adverse evidence from one observation, never infer clearance."""
    reasons = []
    hints = san.get('usage_hints', {})
    if (local.get('usage') == 'in_use_reported' or local.get('mounted') is True
            or san.get('cached_usage') in ('lvm', 'other')
            or 'reported' in hints.values()):
        reasons.append('usage_reported')
    if (local.get('gpt') is True or local.get('partition') is True
            or (local.get('child_partitions') or 0) > 0):
        reasons.append('partition_or_gpt_reported')
    if san['state'] == 'observed' and san.get('path_health') != 'optimal':
        reasons.append('san_path_health_not_optimal_or_unknown')
    if 'invalid' in hints.values():
        reasons.append('invalid_native_usage_hint')
    if san['state'] == 'observed' and san.get('path_count_state') in (
            'inconsistent', 'below_expected', 'not_all_active', 'no_active_paths'):
        reasons.append('san_path_count_adverse')
    paths = san.get('path_observation', {})
    if paths.get('state') in ('invalid_response', 'count_mismatch') or paths.get('adverse', 0):
        reasons.append('san_path_list_adverse')
    return reasons


def indicators(observation: dict) -> list[str]:
    """Preserve adverse evidence from either endpoint observation."""
    local, san = observation['local'], observation['san']
    final_local = observation.get('final_local', local)
    final_san = observation.get('final_san', san)
    reasons = []
    if not observation['complete']:
        reasons.append('native_observation_incomplete')
    if not observation['device_observed'] and not any(
            row['state'] == 'observed' for row in (final_local, final_san)):
        reasons.append('device_label_not_observed')
    if observation['overlap'] or final_local['state'] == final_san['state'] == 'observed':
        reasons.append('overlapping_device_labels')
    reasons.extend(endpoint_indicators(local, san))
    reasons.extend(endpoint_indicators(final_local, final_san))
    if 'mismatch' in (observation.get('reported_size_agreement'),
                      observation.get('final_reported_size_agreement')):
        reasons.append('reported_device_size_mismatch')
    return list(dict.fromkeys(reasons))


def advisory_evidence(node: str, path: str, observation: dict) -> planner.DeviceEvidence:
    """Convert only adverse indicators; absence never becomes clear evidence."""
    reasons = indicators(observation)
    local = any(row['state'] == 'observed' for row in (
        observation['local'], observation.get('final_local', observation['local'])))
    san = any(row['state'] == 'observed' for row in (
        observation['san'], observation.get('final_san', observation['san'])))
    kind = 'local' if local and not san else 'san' if san and not local else 'unknown'
    return planner.DeviceEvidence(
        identity=path, kind=kind, visible_nodes=(node,) if local or san else (),
        inventory_complete=False, identity_verified=False,
        in_use=True if 'usage_reported' in reasons else None,
        has_signatures=True if 'partition_or_gpt_reported' in reasons else None,
        exclusive_access_verified=None, native_workflow_available=False, owner='unknown')


def preflight(node: str, path: str, storage_type: str) -> dict:
    """Run native GET observations then call the non-authoritative planner."""
    if (not isinstance(node, str) or not native.NODE.fullmatch(node)
            or not native.valid_device(path) or storage_type not in STORAGE_TYPES):
        raise ValueError('invalid node, device label or storage type')
    observation = native.observe(node, path)
    evidence = advisory_evidence(node, path, observation)
    request = planner.StorageRequest(storage_type, (node,), False)
    plan = planner.select_provisioning(evidence, request)
    return {'schema': 'pve-toolkit/storage-preflight/1', 'scope': 'single_node',
            'observation': observation, 'advisory': asdict(plan),
            'reported_risk_indicators': indicators(observation),
            'unverified': ['stable_identity', 'fresh_signatures', 'ownership',
                           'exclusive_access', 'native_workflow', 'acl_qualification'],
            'evidence_authenticated': False, 'live_preflight_verified': False,
            'apply_allowed': False}


def main() -> int:
    """Print one advisory report; exit 2 because provisioning is not qualified."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', required=True)
    parser.add_argument('--device', required=True, help='Exact native device label')
    parser.add_argument('--storage-type', required=True, choices=STORAGE_TYPES)
    args = parser.parse_args()
    try:
        report = preflight(args.node, args.device, args.storage_type)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
