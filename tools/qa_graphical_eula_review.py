"""Validate held graphical interaction metadata, never issue QMP commands."""
import hashlib
import json

HELD = ('execution_allowed', 'click_allowed', 'eula_acceptance_allowed',
        'disk_install_allowed', 'credential_input_allowed', 'publication_allowed')
REQUIRED = ('require_current_absolute_mouse', 'require_exact_initial_frame',
            'require_independent_hover_visual_review', 'require_fresh_hover_frame',
            'require_durable_intent', 'require_new_owner_eula_acceptance')


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _parse(raw: bytes, pin: str) -> dict:
    _require(type(raw) is bytes and 0 < len(raw) <= 65536 and
             hashlib.sha256(raw).hexdigest() == pin, 'evidence pin')
    data = json.loads(raw)
    _require(type(data) is dict, 'object')
    return data


def _reference(data: dict, parent: dict, parent_pin: str) -> None:
    _require(data['schema'] == 'pve-toolkit/held-graphical-eula-interaction-review/1'
             and data['status'] == 'DRAFT_NOT_EXECUTABLE' and
             data['parent_observation_sha256'] == parent_pin and
             data['vmid'] == parent['vmid'] == 117, 'held reference')
    for key in ('config_sha256', 'argv_sha256', 'eula_sha256'):
        _require(data[key] == parent[key], 'binding ' + key)
    _require(parent['graphical_eula_observed'] is True and
             parent['eula_screen_clear'] is True and
             parent['stop_verified'] is True and parent['vm_status'] == 'stopped'
             and parent['postconditions_verified'] is True and
             parent['readback_exit'] == 0, 'parent result')
    _require(all(parent[key] is False for key in
                 ('eula_enter_attempted', 'mouse_input_requested',
                  'disk_install_requested', 'absolute_input_runtime_verified')),
             'parent input state')
    frame = parent['post_entry_frames'][-1]
    _require(data['reference_frame_sha256'] == frame['sha256'] and
             data['reference_width'] == frame['width'] == 1280 and
             data['reference_height'] == frame['height'] == 800, 'frame')
    _require(parent['input_device_argv'] == [
        'piix3-usb-uhci,id=uhci,bus=pci.0,addr=0x1.0x2',
        'usb-tablet,id=tablet,bus=uhci.0,port=1'], 'tablet observation')


def _geometry(data: dict) -> None:
    bounds, point = data['observed_button_bounds'], data['proposed_hover_pixel']
    _require(type(bounds) is list and len(bounds) == 4 and
             all(type(x) is int for x in bounds) and
             bounds == [1191, 756, 1269, 790], 'reference bounds')
    _require(type(point) is list and len(point) == 2 and
             all(type(x) is int for x in point), 'pixel')
    x1, y1, x2, y2 = bounds
    x, y = point
    _require(x1 + 10 <= x <= x2 - 10 and y1 + 8 <= y <= y2 - 8,
             'interior proposal')
    _require(all(data[k] is True for k in REQUIRED) and
             all(data[k] is False for k in HELD), 'authority')
    for key in ('maximum_proposed_hover_actions', 'maximum_proposed_click_actions'):
        _require(type(data[key]) is int and data[key] == 1, 'action budget')


def review(raw: bytes, pin: str, parent_raw: bytes, parent_pin: str) -> dict:
    """Return only held review status; even valid evidence cannot authorize input."""
    result = dict(status='GRAPHICAL_EULA_REJECTED_HELD',
                  absolute_input_runtime_verified=False, **dict.fromkeys(HELD, False))
    try:
        data, parent = _parse(raw, pin), _parse(parent_raw, parent_pin)
        _reference(data, parent, parent_pin)
        _geometry(data)
        result['status'] = 'GRAPHICAL_EULA_REFERENCE_MATCH_HELD'
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        pass
    return result
