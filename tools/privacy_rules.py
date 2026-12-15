"""Privacy rules shared by the privacy audit tools.

This module reads ``tools/privacy_policy.json`` and searches text for private
data: links to private AI sessions, secret keys, personal e-mail addresses and
personal home directories.

A finding never contains the matched value. It only says which rule matched
and where (file and line, or commit), so reports and logs stay safe to share.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import datetime
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
from typing import Any

from loguru import logger

DEFAULT_POLICY = Path(__file__).with_name('privacy_policy.json')

# A simple e-mail shape. The domain is checked against the allowed list.
EMAIL = re.compile(rb'[A-Za-z0-9._%+-]+@((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})\b')

# Where a rule may apply: commit messages, file contents or file names.
TARGETS = {'message', 'content', 'name'}
SEVERITIES = {'block', 'warn'}


class AuditError(Exception):
    """The audit could not finish, so its result cannot be trusted."""


@dataclass(frozen=True)
class Finding:
    """One rule match, described without the matched value.

    ``where`` is a file path, an artifact member or ``commit:<sha>``.
    ``line`` is the line number inside that text, when known.
    """

    rule: str
    severity: str
    where: str
    line: int | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return the finding as a plain dictionary for JSON reports."""
        return asdict(self)


@dataclass(frozen=True)
class Rule:
    """One search pattern from the policy file."""

    id: str
    severity: str
    targets: frozenset[str]
    pattern: re.Pattern[bytes]


def line_of(data: bytes, offset: int) -> int:
    """Return the 1-based line number of a byte offset."""
    return data.count(b'\n', 0, offset) + 1


def read_bounded_gzip(data: bytes, limit: int) -> bytes:
    """Unpack gzip data, refusing results larger than ``limit`` bytes."""
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            plain = stream.read(limit + 1)
    except (OSError, EOFError) as error:
        raise AuditError('compressed data cannot be read') from error
    if len(plain) > limit:
        raise AuditError('compressed data is larger than the audit limit')
    return plain


class Policy:
    """Rules, allowed identities and reviewed exceptions from the policy file."""

    def __init__(self, data: dict[str, Any], today: datetime.date | None = None):
        """Check and compile the policy; raise ``AuditError`` if it is invalid."""
        if data.get('schema_version') != 1:
            raise AuditError('unsupported privacy policy version')
        try:
            self.rules = [self._rule(row) for row in data['rules']]
            self.email_domains = [d.lower() for d in data['allowed_email_domains']]
            identities = data['identities']
            self.approved = [re.compile(p) for p in identities['approved']]
            self.legacy = {email.lower() for email in identities['legacy']}
            self.legacy_baselines = list(identities['legacy_baselines'])
            self.limits = data['limits']
            self.gitleaks = data['gitleaks']
            self.exceptions = self._active_exceptions(
                data['exceptions'], today or datetime.date.today())
        except (KeyError, TypeError, ValueError, re.error) as error:
            raise AuditError('privacy policy is incomplete or invalid') from error

    @classmethod
    def load(cls, path: Path = DEFAULT_POLICY) -> 'Policy':
        """Read the policy from a JSON file."""
        try:
            return cls(json.loads(path.read_text(encoding='utf-8')))
        except (OSError, json.JSONDecodeError) as error:
            raise AuditError('privacy policy cannot be read') from error

    @staticmethod
    def _rule(row: dict[str, Any]) -> Rule:
        """Build one rule and check that its fields make sense."""
        targets = frozenset(row['targets'])
        if row['severity'] not in SEVERITIES or not targets <= TARGETS:
            raise ValueError(f"bad rule settings: {row['id']}")
        return Rule(row['id'], row['severity'], targets,
                    re.compile(row['pattern'].encode()))

    @staticmethod
    def _active_exceptions(rows: list[dict[str, Any]],
                           today: datetime.date) -> set[tuple[str, str]]:
        """Keep exceptions that are complete and not past their review date.

        An expired exception is dropped, so its finding comes back and the
        owner has to review it again.
        """
        active = set()
        for row in rows:
            required = ('rule', 'where', 'reason', 'owner', 'review_by')
            if not all(row.get(key) for key in required):
                raise ValueError('exception needs rule, where, reason, owner '
                                 'and review_by')
            if datetime.date.fromisoformat(row['review_by']) < today:
                logger.warning('Exception for {} at {} expired; review it',
                               row['rule'], row['where'])
                continue
            active.add((row['rule'], row['where']))
        return active

    def allowed(self, finding: Finding) -> bool:
        """Tell whether a reviewed exception covers this exact finding."""
        return (finding.rule, finding.where) in self.exceptions

    def scan_text(self, data: bytes, target: str, where: str) -> list[Finding]:
        """Search text with every rule that applies to ``target``.

        ``target`` is ``message``, ``content`` or ``name``. E-mail addresses
        are checked for every target. Matches covered by an exception are
        left out.
        """
        found = [Finding(rule, severity, where, line_of(data, offset))
                 for rule, severity, offset in self._matches(data, target)]
        return [item for item in found if not self.allowed(item)]

    def _matches(self, data: bytes, target: str) -> list[tuple[str, str, int]]:
        """Return ``(rule, severity, offset)`` for every match in ``data``."""
        found = [(rule.id, rule.severity, match.start())
                 for rule in self.rules if target in rule.targets
                 for match in rule.pattern.finditer(data)]
        for match in EMAIL.finditer(data):
            domain = match.group(1).decode('ascii', 'replace').lower()
            if not any(domain == ok or domain.endswith('.' + ok)
                       for ok in self.email_domains):
                found.append(('personal-email', 'block', match.start()))
        return found

    def safe_where(self, name: str) -> str:
        """Return ``name``, or a neutral id when the name holds private data.

        Reports and logs show the place of a finding. When the file name
        itself is private, printing it would leak it, so a short SHA-256
        based id is shown instead. The same name always gives the same id.
        """
        if self._matches(name.encode(), 'name'):
            return 'path-sha256:' + hashlib.sha256(name.encode()).hexdigest()[:16]
        return name

    def scan_file(self, name: str, data: bytes, suffix: str = '') -> list[Finding]:
        """Check a file name and its contents (``.gz`` files are unpacked).

        ``suffix`` is added to the place, for example ``@<commit>``.
        """
        where = self.safe_where(name) + suffix
        found = self.scan_text(name.encode(), 'name', where)
        if name.endswith('.gz'):
            data = read_bounded_gzip(data, self.limits['max_file_bytes'])
        return found + self.scan_text(data, 'content', where)

    def check_identity(self, email: str, where: str,
                       old_commit: bool = False) -> list[Finding]:
        """Check a commit author or committer e-mail address.

        Approved project identities pass. Old project identities give only a
        warning, and only on old commits (``old_commit``, see
        ``identities.legacy_baselines``). Anything else blocks, such as a
        personal address or an old identity on a new commit.
        """
        email = email.strip().lower()
        if any(pattern.fullmatch(email) for pattern in self.approved):
            return []
        if email in self.legacy and old_commit:
            finding = Finding('identity-legacy', 'warn', where)
        else:
            finding = Finding('identity-unknown', 'block', where)
        return [] if self.allowed(finding) else [finding]
