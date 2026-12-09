"""Validate a pinned Options transport as data only; never execute its text."""
import base64
import hashlib
import json
import zlib

TRANSPORT_PIN = '82cd4c999c76394bceaac7121bb26328dd77947721cd3d27bc2f32ddb5669641'
PLAN_PIN = '2d71f6b4f6fa441e89a463573b950ebe25e42fd154155aa0b26c20e4a18c3714'
SCOPE = 'ONE_PVETK_VM117_GRAPHICAL_DISK_OPTIONS_OBSERVATION_ONLY'
MAX_ENCODED = 65536
MAX_PLAIN = 128 * 1024
FIELDS = {
    'src': 'runner_template_sha256',
    'test': 'runner_validation_source_sha256',
    'obs': 'parent_observation_sha256',
    'sig': 'iso_signature_result_sha256',
    'eula_obs': 'latest_eula_observation_sha256',
    'graph_obs': 'graphical_observation_sha256',
    'held_review': 'held_review_sha256',
    'click_obs': 'failed_v1_observation_sha256',
    'split_obs': 'v2_observation_sha256',
    'options_review': 'options_review_sha256',
}


def require(condition: bool, message: str) -> None:
    """Reject invalid data even when Python assertions are disabled."""
    if not condition:
        raise ValueError(message)


def digest(raw: bytes) -> str:
    """Compute a SHA-256 digest of exact bytes."""
    return hashlib.sha256(raw).hexdigest()


def unique_pairs(pairs: list) -> dict:
    """Reject duplicate keys rather than silently taking the last value."""
    output = {}
    for key, value in pairs:
        require(key not in output, 'duplicate JSON key')
        output[key] = value
    return output


def decode(raw: bytes, transport_pin: str) -> dict:
    """Check the envelope and bound inflation before parsing JSON."""
    require(type(raw) is bytes and 0 < len(raw) <= MAX_ENCODED, 'size')
    require(digest(raw) == transport_pin, 'transport hash')
    require(raw.endswith(b'\n'), 'canonical newline')
    compressed = base64.b64decode(raw[:-1], validate=True)
    require(base64.b64encode(compressed) + b'\n' == raw, 'canonical base64')
    inflater = zlib.decompressobj(31)
    plain = inflater.decompress(compressed, MAX_PLAIN + 1)
    require(len(plain) <= MAX_PLAIN and inflater.eof and
            not inflater.unused_data and not inflater.unconsumed_tail,
            'gzip bounds or trailing data')
    data = json.loads(plain.decode('utf-8'), object_pairs_hook=unique_pairs)
    require(type(data) is dict and set(data) == {'raw', *FIELDS}, 'fields')
    require(all(type(value) is str for value in data.values()), 'field type')
    return {key: value.encode('utf-8') for key, value in data.items()}


def verify(raw: bytes, transport_pin: str = TRANSPORT_PIN) -> dict:
    """Check all eleven inputs against the immutable held plan; no authority."""
    data = decode(raw, transport_pin)
    require(digest(data['raw']) == PLAN_PIN, 'plan hash')
    plan = json.loads(data['raw'], object_pairs_hook=unique_pairs)
    require(plan['scope'] == SCOPE and plan['vmid'] == 117 and
            plan['revision'] == 1 and plan['maximum_attempts'] == 1 and
            plan['approval_status'] == 'PENDING_OWNER_APPROVAL' and
            plan['execution_enabled'] is False and
            plan['disk_install_allowed'] is False and
            plan['owner_eula_acceptance_required'] is True, 'held plan')
    for key, field in FIELDS.items():
        require(digest(data[key]) == plan[field], f'{key} hash')
    require(len(data['src']) == plan['runner_template_bytes'], 'runner size')
    return {'status': 'OPTIONS_TRANSPORT_VERIFIED_HELD',
            'transport_sha256': digest(raw), 'plan_sha256': PLAN_PIN,
            'input_count': len(data), 'execution_allowed': False,
            'runner_executed': False, 'approval_consumed': False}
