"""Validate held Options review metadata without sending any guest input."""
from tools.qa_graphical_eula_review import _parse, _require

HELD = ('execution_allowed', 'click_allowed', 'eula_acceptance_allowed',
        'next_allowed', 'disk_selection_allowed', 'filesystem_change_allowed',
        'credential_input_allowed', 'disk_install_allowed', 'publication_allowed')
GATES = ('require_fresh_frame', 'require_independent_hover_review',
         'require_durable_intent', 'require_new_owner_approval')


def _parent(data: dict, parent: dict, pin: str) -> None:
    """Require a completed, independently reviewed, stopped V2 attempt."""
    _require(data['schema'] == 'pve-toolkit/held-graphical-disk-options-review/1'
             and data['status'] == 'DRAFT_NOT_EXECUTABLE'
             and data['parent_observation_sha256'] == pin
             and data['vmid'] == parent['vmid'] == 117, 'parent binding')
    _require(parent['schema'] ==
             'pve-toolkit/lab-graphical-eula-split-click-observation/2'
             and parent['status'] == 'GRAPHICAL_DISK_PAGE_OBSERVED_HELD'
             and parent['exit_code'] == parent['readback_exit'] == 0
             and parent['vm_status'] == 'stopped' and not parent['errors'],
             'parent result')
    for key in ('approval_consumed', 'guest_eula_page_transition_verified',
                'disk_page_observed', 'disk_page_clear', 'stop_verified',
                'postconditions_verified', 'press_returned', 'release_returned'):
        _require(parent[key] is True, key)
    for key in ('options_opened', 'next_pressed', 'credential_input_requested',
                'disk_install_requested', 'filesystem_verified'):
        _require(parent[key] is False, key)
    for key in ('config_sha256', 'argv_sha256', 'eula_sha256'):
        _require(data[key] == parent[key], key)


def _frame(data: dict, parent: dict) -> None:
    """Bind the proposed pointer to the reviewed Options button only."""
    frames = parent['page_frames']
    _require(len(frames) == 3 and parent['frame_records_verified'] == 10,
             'frame count')
    for frame, elapsed in zip(frames, (2, 8, 20)):
        _require(frame['sha256'] == data['reference_frame_sha256']
                 and frame['width'] == data['reference_width'] == 1280
                 and frame['height'] == data['reference_height'] == 800
                 and elapsed <= frame['elapsed_after_release_seconds'], 'frame')
    _require(data['target_label'] == parent['observed_target'] ==
             '/dev/sda (32.00GiB, QEMU HARDDISK)', 'target')
    _require(data['observed_options_bounds'] == parent['observed_options_bounds']
             == [803, 701, 887, 735], 'options bounds')
    _require(data['observed_next_bounds'] == parent['observed_next_bounds']
             == [1205, 756, 1269, 790], 'next bounds')
    point = data['proposed_hover_pixel']
    _require(type(point) is list and len(point) == 2 and
             all(type(value) is int for value in point), 'point')
    _require(813 <= point[0] <= 877 and 709 <= point[1] <= 727, 'interior')


def review(raw: bytes, pin: str, parent_raw: bytes, parent_pin: str) -> dict:
    """Return a held review result; a valid review never grants authority."""
    result = dict(status='GRAPHICAL_DISK_OPTIONS_REJECTED_HELD',
                  **dict.fromkeys(HELD, False))
    try:
        data, parent = _parse(raw, pin), _parse(parent_raw, parent_pin)
        _parent(data, parent, parent_pin)
        _frame(data, parent)
        _require(all(data[key] is False for key in HELD), 'authority')
        _require(all(data[key] is True for key in GATES), 'required gates')
        _require(type(data['maximum_proposed_options_clicks']) is int and
                 data['maximum_proposed_options_clicks'] == 1, 'click budget')
        result['status'] = 'GRAPHICAL_DISK_OPTIONS_REFERENCE_MATCH_HELD'
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        pass
    return result
