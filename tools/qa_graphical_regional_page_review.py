"""Validate a held regional-page reference without issuing guest input."""
from tools.qa_graphical_eula_review import _parse, _require
from tools.qa_graphical_disk_options_review import HELD, GATES


def _parent(data: dict, parent: dict, pin: str) -> None:
    """Bind the draft to a completed, stopped Options observation."""
    _require(data['schema'] == 'pve-toolkit/held-graphical-regional-page-review/1'
             and data['status'] == 'DRAFT_NOT_EXECUTABLE'
             and data['parent_observation_sha256'] == pin
             and data['vmid'] == parent['vmid'] == 117, 'parent binding')
    _require(parent['schema'] == 'pve-toolkit/lab-graphical-options-observation/1'
             and parent['status'] == 'GRAPHICAL_OPTIONS_OBSERVED_HELD'
             and parent['exit_code'] == parent['readback_exit'] == 0
             and parent['vm_status'] == 'stopped' and not parent['errors'],
             'parent result')
    for key in ('approval_consumed', 'stop_verified', 'postconditions_verified',
                'options_dialog_observed', 'options_dialog_clear',
                'guest_eula_page_transition_verified', 'disk_page_clear'):
        _require(parent[key] is True, key)
    for key in ('next_requested', 'filesystem_change_requested',
                'options_dismissed', 'disk_install_requested',
                'credential_input_requested', 'final_partition_sizes_verified'):
        _require(parent[key] is False, key)
    for key in ('config_sha256', 'argv_sha256', 'eula_sha256'):
        _require(data[key] == parent[key], key)


def _frames(data: dict, parent: dict) -> None:
    """Require stable disk and Options references, with ext4 already selected."""
    _require(parent['frame_records_verified'] == 14
             and parent['unique_frame_hashes'] == 8, 'frame count')
    for key in ('page_frames', 'options_page_frames'):
        frames = parent[key]
        _require(len(frames) == 3, key)
        ref = frames[0]['sha256']
        for frame, offset in zip(frames, (2, 8, 20)):
            _require(frame['sha256'] == ref and frame['width'] == 1280
                     and frame['height'] == 800
                     and frame['elapsed_after_release_seconds'] >= offset, key)
    _require(data['reference_frame_sha256'] == parent['page_frames'][0]['sha256']
             and data['reference_width'] == 1280
             and data['reference_height'] == 800, 'disk reference')
    _require(parent['options_page_frames'][0]['sha256'] !=
             data['reference_frame_sha256'], 'distinct Options reference')
    _require(data['target_label'] == parent['observed_target'] ==
             '/dev/sda (32.00GiB, QEMU HARDDISK)', 'disk')
    _require(data['observed_filesystem'] == parent['observed_filesystem'] == 'ext4'
             and data['displayed_hdsize_gb'] == parent['displayed_hdsize_gb']
             == '32.0', 'filesystem defaults')
    _require(parent['displayed_optional_fields'] == dict.fromkeys(
        ('swapsize', 'maxroot', 'minfree', 'maxvz')), 'optional fields')


def _geometry(data: dict, parent: dict) -> None:
    """Require an interior proposal for Next, never Options or Abort."""
    _require(data['observed_next_bounds'] == parent['observed_next_bounds']
             == [1205, 756, 1269, 790], 'button bounds')
    point = data['proposed_hover_pixel']
    _require(type(point) is list and len(point) == 2 and
             all(type(value) is int for value in point), 'point')
    _require(1215 <= point[0] <= 1259 and 764 <= point[1] <= 782,
             'button interior')


def review(raw: bytes, pin: str, parent_raw: bytes, parent_pin: str) -> dict:
    """Return a held decision only; never authorize clicks or installation."""
    result = dict(status='GRAPHICAL_REGIONAL_PAGE_REJECTED_HELD',
                  **dict.fromkeys(HELD, False))
    try:
        data, parent = _parse(raw, pin), _parse(parent_raw, parent_pin)
        _parent(data, parent, parent_pin)
        _frames(data, parent)
        _geometry(data, parent)
        _require(all(data[key] is False for key in HELD), 'authority')
        _require(all(data[key] is True for key in GATES) and
                 data['require_new_owner_eula_acceptance'] is True, 'gates')
        _require(type(data['maximum_proposed_next_clicks']) is int and
                 data['maximum_proposed_next_clicks'] == 1, 'budget')
        result['status'] = 'GRAPHICAL_REGIONAL_PAGE_REFERENCE_MATCH_HELD'
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        pass
    return result
