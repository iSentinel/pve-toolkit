"""Validate the held initial-focus proposal after Country V2 timed out."""
from tools.qa_graphical_country_caret_review import HELD, OFF, ON, SIZES
from tools.qa_graphical_country_caret_review import regional_frames_match
from tools.qa_graphical_eula_review import _parse, _require


def known_empty(frame: dict) -> bool:
    """Recognize only a previously reviewed raw empty Country frame."""
    try:
        return (frame['sha256'] in SIZES
                and type(frame['bytes']) is int
                and frame['bytes'] == SIZES[frame['sha256']]
                and (frame['width'], frame['height']) == (1280, 800))
    except (KeyError, TypeError, AttributeError):
        return False


def _observation(parent: dict) -> None:
    """Bind the stopped, consumed V2 observation without guest input."""
    _require(parent['schema'] == 'pve-toolkit/lab-country-focus-timeout-observation/1'
             and parent['status'] == 'RECONCILIATION_HOLD'
             and parent['vmid'] == 117 and parent['exit_code'] == 2
             and parent['readback_exit'] == 0, 'observation status')
    _require(all(parent[k] is True for k in ('approval_consumed',
             'stop_verified', 'postconditions_verified',
             'country_before_visually_reviewed'))
             and parent['vm_status'] == 'stopped', 'stopped VM')
    _require(parent['country_keys_attempted'] == []
             and parent['country_keys_returned'] == []
             and parent['country_intent_created'] is False, 'input')
    _require(parent['errors'] == [
        'OBSERVATION RuntimeError: no country focus review']
        and parent['focus_review_status'] == 'timed_out'
        and parent['focus_review_delivered'] is False, 'review failure')
    frames = parent['regional_page_frames']
    _require(regional_frames_match(frames)
             and [f['sha256'] for f in frames] == [OFF, ON, ON]
             and known_empty(parent['country_before']), 'known frames')
    _require(parent['observed_values'] == dict(country='',
             timezone='Europe/Vienna', keyboard='U.S. English'), 'values')


def review(raw: bytes, pin: str, parent_raw: bytes, parent_pin: str) -> dict:
    """Check a held draft; never authorize a key or a live attempt."""
    result = dict(status='COUNTRY_INITIAL_FOCUS_REJECTED_HELD',
                  **dict.fromkeys(HELD, False))
    try:
        data, parent = _parse(raw, pin), _parse(parent_raw, parent_pin)
        _observation(parent)
        _require(data['schema'] == 'pve-toolkit/held-country-initial-focus-review/1'
                 and data['status'] == 'DRAFT_NOT_EXECUTABLE'
                 and data['parent_observation_sha256'] == parent_pin
                 and data['vmid'] == 117, 'binding')
        _require(data['allowed_empty_field_frames'] == SIZES
                 and data['proposed_initial_key'] == 'u'
                 and data['proposed_initial_review'] ==
                 'EXACT_PRIOR_VISUAL_REFERENCE', 'initial policy')
        _require(all(data[k] is False for k in HELD + (
                 'arbitrary_masking_allowed', 'autocomplete_verified',
                 'later_prefix_variants_verified')), 'authority')
        gates = ('require_new_owner_approval',
                 'require_new_owner_eula_acceptance',
                 'require_fresh_known_empty_frame_before_intent',
                 'require_fresh_known_empty_frame_after_intent',
                 'require_durable_intent',
                 'require_independent_later_prefix_review',
                 'require_exact_later_fresh_frame')
        _require(all(data[k] is True for k in gates), 'gates')
        result['status'] = 'COUNTRY_INITIAL_FOCUS_REFERENCE_MATCH_HELD'
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        pass
    return result
