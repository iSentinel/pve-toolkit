"""Shared conservative support redaction with bounded structured JSON handling."""
from __future__ import annotations
import json
import bisect
import re
from typing import Any

MARKER = "***REDACTED***"
SECRET = re.compile(r"(?i)(password|passwd|token|secret|cookie|authorization|credential|keyring|private[_ -]?key|chap|ticket|api[_-]?key|tls[_ -]?key)")
URL_CREDENTIALS = re.compile(r"(?i)([a-z][a-z0-9+.-]*://)[^/\s@]+@")
FIELD_NAMES = {'password','passwd','token','access_token','refresh_token','secret','cookie','authorization',
               'credential','credentials','private_key','private-key','chap','dhchap-secret','dhchap-ctrl-secret',
               'ticket','api_key','api-key','keyring','key','tls-key','tls_key','tls-key-identity'}
SENSITIVE_OPTIONS = {'dhchap-secret','dhchap-ctrl-secret','keyring','tls-key','tls-key-identity'}
MAX_TEXT = 2 * 1024 * 1024


def _capability_record(value: dict) -> bool:
    """Recognize typed option metadata, never authentication values."""
    options = value.get('connect_options')
    supports = value.get('supports')
    return (type(value.get('ok')) is bool and isinstance(value.get('version'), str)
            and isinstance(options, list) and len(options) <= 256
            and all(isinstance(x, str) and re.fullmatch(r'[a-z][a-z0-9-]{0,63}', x) for x in options)
            and isinstance(supports, dict) and len(supports) <= 256
            and all(isinstance(k, str) and re.fullmatch(r'[a-z][a-z0-9-]{0,63}', k)
                    and type(v) is bool for k, v in supports.items()))


def redact_record(value: Any) -> Any:
    """Preserve non-secret fields; credential fields and free text remain conservative."""
    budget = [20000]
    def walk(item, depth=0):
        budget[0] -= 1
        if depth > 40 or budget[0] < 0:
            raise ValueError('structured record exceeds redaction bounds')
        if isinstance(item, dict):
            capabilities = _capability_record(item)
            result = {}
            for key, val in item.items():
                name = str(key)
                safe_name = URL_CREDENTIALS.sub(r'\1<redacted>@', name)
                sensitive = bool(SECRET.search(name)) or name.lower() in FIELD_NAMES
                if sensitive and name.lower() not in FIELD_NAMES:
                    safe_name = '<redacted-key>'
                if sensitive:
                    result[safe_name] = MARKER
                elif capabilities and name == 'connect_options':
                    result[name] = [x if x in SENSITIVE_OPTIONS or not SECRET.search(x) else MARKER for x in val]
                elif capabilities and name == 'supports':
                    result[name] = {x if x in SENSITIVE_OPTIONS or not SECRET.search(x) else '<redacted-key>': y for x, y in val.items()}
                else:
                    result[safe_name] = walk(val, depth + 1)
            return result
        if isinstance(item, (list, tuple)):
            return [walk(x, depth + 1) for x in item]
        if isinstance(item, str):
            return MARKER if SECRET.search(item) else URL_CREDENTIALS.sub(r'\1<redacted>@', item)
        return item
    try:
        return walk(value)
    except (ValueError, RecursionError):
        return MARKER


def _looks_structured(line: str) -> bool:
    """Отличить начало JSON от обычной строки журнала вида [INFO]."""
    text = line.lstrip()
    if text.startswith("{"):
        return True
    if not text.startswith("["):
        return False
    rest = text[1:].lstrip()
    if not rest or rest[0] in '"{[':
        return True
    return bool(
        re.match(
            r"^(?:true|false|null|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?"
            r"(?:[eE][+-]?[0-9]+)?)(?=\s*(?:,|\]|$))",
            rest,
        )
    )


def redact_line(line: str) -> str:
    """Скрыть секреты записи; не выдавать содержимое повреждённого JSON."""
    if len(line) > MAX_TEXT:
        return "<redacted-oversize-record>"
    if line.lstrip().startswith(("{", "[")):
        try:
            data = json.loads(line)
            if isinstance(data, (dict, list)):
                return json.dumps(
                    redact_record(data), ensure_ascii=False, sort_keys=True
                )
        except (ValueError, RecursionError):
            # Повреждённый JSON может скрывать имя секретного поля через \u.
            if _looks_structured(line):
                return "<redacted-malformed-json-record>"
    if SECRET.search(line):
        return "<redacted-secret-line>"
    return URL_CREDENTIALS.sub(r"\1<redacted>@", line)


def redact_text(text: str) -> str:
    """Parse bounded JSON blocks after command headers; malformed blocks are omitted."""
    if len(text) > MAX_TEXT:
        return '<redacted-oversize-document>\n'
    output = []; private = False; lines = text.splitlines(); index = 0
    decoder = json.JSONDecoder()
    document = '\n'.join(lines)
    offsets = []; cursor = 0
    for part in lines:
        offsets.append(cursor); cursor += len(part) + 1
    while index < len(lines):
        line = lines[index]; index += 1
        if '-----BEGIN' in line and 'PRIVATE KEY' in line:
            private = True; output.append('<redacted-private-key>'); continue
        if private:
            if '-----END' in line and 'PRIVATE KEY' in line:
                private = False
            continue
        stripped = line.lstrip()
        structured = (stripped.startswith('{') or stripped == '['
                      or re.match(r'^\[\s*(?:["{\[]|(?:true|false|null|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)(?=\s*(?:,|\]|$)))', stripped))
        if structured:
            start = offsets[index - 1] + len(line) - len(stripped)
            try:
                data, end = decoder.raw_decode(document, start)
                # Do not splice a partial record with trailing unparsed secret text.
                line_end = document.find('\n', end)
                tail = document[end:line_end if line_end >= 0 else len(document)]
                if tail.strip():
                    raise ValueError('trailing record data')
                index = bisect.bisect_right(offsets, end)
                output.append(json.dumps(redact_record(data), ensure_ascii=False, sort_keys=True))
                continue
            except (ValueError, RecursionError):
                output.append('<redacted-malformed-json-remainder>')
                break
        output.append(redact_line(line))
    return '\n'.join(output) + '\n'
