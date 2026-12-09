"""Validate held evidence for the two observed empty Country caret phases."""
from tools.qa_graphical_eula_review import _parse, _require

OFF = '2a405e105222b9ed726c836b7136ee28e8fcb19f80df7f328044d63bd2b1259b'
ON = '922a9f4284cb2515658f832e3987994c6ec2ffce14b1ce90c326012a47f492a0'
SIZES = {OFF: 131615, ON: 131636}
HELD = (
    'execution_allowed', 'country_input_allowed', 'country_selection_allowed',
    'timezone_change_allowed', 'keyboard_change_allowed', 'next_allowed',
    'credential_input_allowed', 'disk_install_allowed', 'publication_allowed',
)


def regional_frames_match(frames: list[dict]) -> bool:
    """Recognize only three raw known-phase frames at the expected offsets."""
    try:
        return len(frames) == 3 and all(
            f['sha256'] in SIZES and f['bytes'] == SIZES[f['sha256']]
            and (f['width'], f['height']) == (1280, 800)
            and type(f['elapsed_after_release_seconds']) in (int, float)
            and offset <= f['elapsed_after_release_seconds'] <= offset + 5
            for f, offset in zip(frames, (2, 8, 20)))
    except (KeyError, TypeError, AttributeError):
        return False


def _observation(parent: dict) -> None:
    """Check consumed attempt and independent pixel comparison metadata."""
    _require(parent['schema'] == 'pve-toolkit/lab-country-caret-observation/1'
             and parent['status'] == 'RECONCILIATION_HOLD'
             and parent['vmid'] == 117 and parent['exit_code'] == 2
             and parent['readback_exit'] == parent['pixel_diff_exit'] == 0,
             'observation status')
    _require(parent['approval_consumed'] is True
             and parent['stop_verified'] is True
             and parent['postconditions_verified'] is True
             and parent['vm_status'] == 'stopped', 'stopped VM')
    _require(parent['country_keys_attempted'] == []
             and parent['country_keys_returned'] == []
             and parent['country_intent_created'] is False, 'unexpected input')
    _require(parent['errors'] == [
        'OBSERVATION RuntimeError: no stable changed regional page'],
             'failure reason')
    frames = parent['regional_page_frames']
    _require(regional_frames_match(frames) and [f['sha256'] for f in frames]
             == [OFF, OFF, ON], 'observed phases')
    _require(parent['pixel_diff'] == dict(width=1280, height=800, channels=3,
             count=17, bbox=[595, 621, 595, 637], first=OFF, last=ON,
             points=[[595, y, 'ffffff', '2e3436'] for y in range(621, 638)]),
             'exact independently observed caret delta')


def review(raw: bytes, pin: str, parent_raw: bytes, parent_pin: str) -> dict:
    """Return a held review only; never grant guest input authority."""
    result = dict(status='COUNTRY_CARET_REJECTED_HELD',
                  **dict.fromkeys(HELD, False))
    try:
        data, parent = _parse(raw, pin), _parse(parent_raw, parent_pin)
        _observation(parent)
        _require(data['schema'] == 'pve-toolkit/held-country-caret-review/1'
                 and data['status'] == 'DRAFT_NOT_EXECUTABLE'
                 and data['parent_observation_sha256'] == parent_pin
                 and data['vmid'] == parent['vmid'], 'binding')
        _require(data['allowed_empty_field_frames'] == SIZES
                 and data['arbitrary_masking_allowed'] is False,
                 'raw frame policy')
        _require(all(data[key] is False for key in HELD), 'authority')
        gates = ('require_new_owner_approval',
                 'require_new_owner_eula_acceptance',
                 'require_independent_focus_review',
                 'require_exact_fresh_reviewed_frame', 'require_durable_intent')
        _require(all(data[key] is True for key in gates), 'gates')
        _require(data['later_prefix_variants_verified'] is False
                 and data['autocomplete_verified'] is False,
                 'unobserved behavior')
        result['status'] = 'COUNTRY_CARET_VARIANTS_MATCH_HELD'
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        pass
    return result
