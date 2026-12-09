"""Review the non-deployable VM117 profile against held host evidence."""
from __future__ import annotations

import hashlib
import ipaddress
import json

from qa_offline_install_admission import DISK_BYTES, MEDIA, review as review_host

HELD_FIELDS = ('profile_is_executable', 'credential_generated',
               'derived_iso_created', 'auto_boot_allowed',
               'installation_allowed', 'publication_allowed',
               'assistant_compatibility_verified')
PROFILE = dict(country='ua', keyboard='us', timezone='Europe/Kyiv',
               fqdn='pve-toolkit-qa.lab.invalid', mailto='qa@example.invalid',
               filesystem='ext4', target_guest_disk='sda', disk_bytes=DISK_BYTES,
               nic_mac='02:00:00:00:01:17', network_source='from-answer',
               cidr='192.0.2.117/24', dns='192.0.2.1', gateway='192.0.2.1',
               root_password_hash='NOT_GENERATED')


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _parse(raw: bytes, pin: str) -> dict:
    _require(type(raw) is bytes and 0 < len(raw) <= 128 * 1024 and
             hashlib.sha256(raw).hexdigest() == pin, 'exact input digest')
    data = json.loads(raw)
    _require(type(data) is dict, 'object')
    return data


def _validate_profile(data: dict, host: dict) -> None:
    _require(data['schema'] == 'pve-toolkit/qa-unattended-install-feasibility/1'
             and data['status'] == 'DESIGN_HELD' and
             all(data[k] is False for k in HELD_FIELDS), 'held profile')
    _require(data['source_iso_sha256'] == host['iso_sha256'] == MEDIA,
             'source identity')
    profile = data['candidate_profile']
    _require(profile == PROFILE and type(profile['disk_bytes']) is int,
             'exact provisional fields')
    _require(profile['disk_bytes'] == host['disk_bytes'], 'disk size')
    _require(review_host(host)['state'] == 'exact-admission-claims-match-held',
             'host observation')
    iface = ipaddress.IPv4Interface(profile['cidr'])
    _require(iface.network == ipaddress.IPv4Network('192.0.2.0/24') and
             all(ipaddress.IPv4Address(profile[key]) in iface.network
                 for key in ('dns', 'gateway')), 'documentation subnet')


def review(raw: bytes, pin: str, host_raw: bytes, host_pin: str) -> dict:
    """Check local design only; no TOML, secret, command or media is emitted."""
    result = dict(status='PROFILE_REJECTED_HELD', assistant_schema_verified=False,
                  credential_generated=False, execution_allowed=False,
                  image_creation_allowed=False, installation_allowed=False,
                  publication_allowed=False)
    try:
        _validate_profile(_parse(raw, pin), _parse(host_raw, host_pin))
        result['status'] = 'PROVISIONAL_PROFILE_MATCH_HELD'
    except (ValueError, TypeError, KeyError, IndexError, AttributeError,
            RecursionError):
        pass
    return result
