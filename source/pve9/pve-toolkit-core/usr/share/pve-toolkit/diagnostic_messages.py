"""Display-only diagnostic metadata. Original strings and control fields stay unchanged."""
from functools import lru_cache
import json
from pathlib import Path
import re

REGISTRY = Path(__file__).with_name('ui') / 'diagnostic-messages.json'


def validate_registry(data):
    if not isinstance(data, dict) or data.get('schema') != 1 or not isinstance(data.get('messages'), list):
        raise ValueError('Invalid diagnostic message registry')
    codes, sources = set(), set()
    for entry in data['messages']:
        if not isinstance(entry, dict) or set(entry) not in ({'code', 'source'}, {'code', 'source', 'prefix', 'suffix'}):
            raise ValueError('Invalid diagnostic template fields')
        code, source = entry.get('code'), entry.get('source')
        if not isinstance(code, str) or not re.fullmatch(r'[a-z][a-z0-9.-]{0,79}', code) or code in codes:
            raise ValueError('Invalid or duplicated diagnostic code')
        if not isinstance(source, str) or not source or len(source) > 1024 or source in sources:
            raise ValueError('Invalid or duplicated diagnostic source')
        if 'prefix' in entry:
            prefix, suffix = entry['prefix'], entry['suffix']
            if not isinstance(prefix, str) or not prefix or not isinstance(suffix, str) or source != prefix + '{0}' + suffix or re.findall(r'\{\d+\}', source) != ['{0}']:
                raise ValueError('Invalid diagnostic argument template')
        elif re.search(r'\{\d+\}', source):
            raise ValueError('Static diagnostic source contains arguments')
        codes.add(code)
        sources.add(source)
    return data['messages']


@lru_cache(maxsize=1)
def registry():
    return validate_registry(json.loads(REGISTRY.read_text()))


def describe(message):
    """Classify only exact registered strings or one bounded opaque argument."""
    detail = {'message': message}
    if not isinstance(message, str) or len(message) > 4096:
        return detail
    try:
        entries = registry()
    except (OSError, ValueError, TypeError):
        return detail  # Optional display metadata must never change an operation result.
    for entry in entries:
        args = []
        if 'prefix' in entry:
            prefix, suffix = entry['prefix'], entry['suffix']
            if not message.startswith(prefix) or not message.endswith(suffix):
                continue
            value = message[len(prefix):len(message)-len(suffix) if suffix else len(message)]
            if not value or len(value) > 1024 or any(c in value for c in '\r\n\x00'):
                continue
            args = [value]
        elif message != entry['source']:
            continue
        detail.update(message_code=entry['code'], message_args=args)
        break
    return detail


def public_diagnostics(data):
    """Copy public result metadata only; never decorate a plan or retained raw evidence."""
    if isinstance(data, list):
        return [public_diagnostics(row) for row in data]
    if not isinstance(data, dict):
        return data
    result = dict(data)
    for key in ['reasons', 'wipe_reasons']:
        if isinstance(data.get(key), list) and all(isinstance(v, str) for v in data[key]):
            result[key + '_details'] = [describe(v) for v in data[key]]
    for key in ['message', 'error', 'reason', 'guidance', 'state']:
        if isinstance(data.get(key), str):
            result[key + '_detail'] = describe(data[key])
    for key in ['rows', 'peers']:
        if isinstance(data.get(key), list):
            result[key] = [public_diagnostics(row) for row in data[key]]
    return result
