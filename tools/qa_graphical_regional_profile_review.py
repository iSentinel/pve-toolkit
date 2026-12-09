"""Review a regional configuration proposal without sending guest input."""
from tools.qa_graphical_eula_review import _parse, _require

HELD = ('execution_allowed', 'regional_edits_allowed', 'country_input_allowed',
        'timezone_change_allowed', 'keyboard_change_allowed', 'next_allowed',
        'credential_input_allowed', 'disk_install_allowed', 'publication_allowed')
GATES = ('require_new_owner_approval', 'require_new_owner_eula_acceptance',
         'require_fresh_frame', 'require_independent_field_review',
         'require_durable_intent', 'require_post_edit_visual_review')
OBSERVED = dict(country='', timezone='Europe/Vienna', keyboard='U.S. English')
PROPOSED = dict(country='Ukraine', timezone='Europe/Kyiv', keyboard='U.S. English')


def _parent(data: dict, parent: dict, pin: str) -> None:
    """Require a stopped, verified regional-page observation."""
    _require(data['schema'] == 'pve-toolkit/held-graphical-regional-profile-review/1'
             and data['status'] == 'DRAFT_NOT_EXECUTABLE'
             and data['parent_observation_sha256'] == pin
             and data['vmid'] == parent['vmid'] == 117, 'parent binding')
    _require(parent['schema'] == 'pve-toolkit/lab-graphical-regional-page-observation/1'
             and parent['status'] == 'GRAPHICAL_REGIONAL_PAGE_OBSERVED_HELD'
             and parent['exit_code'] == parent['readback_exit'] == 0
             and parent['vm_status'] == 'stopped' and not parent['errors'], 'result')
    for key in ('approval_consumed', 'regional_page_observed', 'regional_page_clear',
                'stop_verified', 'postconditions_verified', 'country_focused',
                'next_requested'):
        _require(parent[key] is True, key)
    for key in ('regional_edits_requested', 'options_opened',
                'filesystem_change_requested', 'disk_install_requested',
                'credential_input_requested', 'publication_allowed'):
        _require(parent[key] is False, key)
    for key in ('config_sha256', 'argv_sha256', 'eula_sha256'):
        _require(data[key] == parent[key], key)


def _reference(data: dict, parent: dict) -> None:
    """Bind the proposal to stable actual frames and observed controls."""
    frames = parent['regional_page_frames']
    _require(len(frames) == 3 and parent['frame_records_verified'] == 14
             and parent['unique_frame_hashes'] == 8, 'frame count')
    for frame, offset in zip(frames, (2, 8, 20)):
        _require(frame['sha256'] == data['reference_frame_sha256']
                 and frame['width'] == data['reference_width'] == 1280
                 and frame['height'] == data['reference_height'] == 800
                 and frame['elapsed_after_release_seconds'] >= offset, 'frame')
    _require(data['reference_frame_sha256'] != parent['page_frames'][0]['sha256'],
             'distinct page')
    _require(parent['regional_page_title'] == 'Location and Time Zone selection'
             and data['observed_values'] == parent['observed_values'] == OBSERVED,
             'observed values')
    for key, expected in (('country', [586, 613, 854, 647]),
                          ('timezone', [586, 657, 854, 691]),
                          ('keyboard', [586, 701, 854, 735])):
        field = 'observed_' + key + '_bounds'
        _require(data[field] == parent[field] == expected, field)


def review(raw: bytes, pin: str, parent_raw: bytes, parent_pin: str) -> dict:
    """Check a non-executable proposal; never authorize regional edits."""
    result = dict(status='GRAPHICAL_REGIONAL_PROFILE_REJECTED_HELD',
                  **dict.fromkeys(HELD, False))
    try:
        data, parent = _parse(raw, pin), _parse(parent_raw, parent_pin)
        _parent(data, parent, parent_pin)
        _reference(data, parent)
        _require(data['proposed_values'] == PROPOSED, 'proposed values')
        _require(all(data[key] is False for key in HELD), 'authority')
        _require(all(data[key] is True for key in GATES), 'gates')
        _require(data['autocomplete_behavior_verified'] is False and
                 data['timezone_choice_verified'] is False, 'unobserved behavior')
        result['status'] = 'GRAPHICAL_REGIONAL_PROFILE_MATCH_HELD'
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        pass
    return result
