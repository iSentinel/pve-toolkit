"""Read commits and file versions from Git for the privacy audit.

Everything is read from Git objects, never from the working folder:

- commit authors, committers and messages of the selected commits;
- every file of the current commit (``HEAD``);
- every file version that the selected commits added or changed, also when a
  later commit removed it again.

Links are stored by Git as a small object that holds the link target text,
so that text is checked as well, without following the link.
"""
from __future__ import annotations

from dataclasses import dataclass
import subprocess
from pathlib import Path

if __package__:
    from .privacy_rules import AuditError, Finding, Policy
else:
    from privacy_rules import AuditError, Finding, Policy

# Separators used in "git log" output: NUL between fields, RS between commits.
LOG_FORMAT = '--format=%H%x00%ae%x00%ce%x00%B%x1e'
ZERO = '0' * 40
SUBMODULE = '160000'


@dataclass(frozen=True)
class Entry:
    """One file version: Git object id, path and the commit that added it.

    ``commit`` is empty for files of the current ``HEAD``.
    """

    blob: str
    path: str
    commit: str = ''


def git(root: Path, *args: str, data: bytes | None = None) -> bytes:
    """Run a read-only Git command in ``root`` and return its output."""
    try:
        return subprocess.run(['git', '-C', str(root), *args], check=True,
                              input=data, capture_output=True,
                              timeout=300).stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise AuditError(f'git {args[0]} failed') from error


def require_full_history(root: Path) -> None:
    """Refuse a shallow clone, because older commits would be skipped."""
    if git(root, 'rev-parse', '--is-shallow-repository').strip() == b'true':
        raise AuditError('shallow clone: fetch the full history first')


def legacy_commits(root: Path, policy: Policy) -> set[str]:
    """Return the commits that may still use old project identities.

    These are the commits up to the baseline commits named in the policy.
    A baseline that is missing from this clone allows nothing.
    """
    commits: set[str] = set()
    for baseline in policy.legacy_baselines:
        try:
            output = git(root, 'rev-list', baseline)
        except AuditError:
            continue
        commits.update(output.decode().split())
    return commits


def check_commits(root: Path, policy: Policy, revisions: list[str]) -> list[Finding]:
    """Check author, committer and message of every selected commit."""
    require_full_history(root)
    legacy = legacy_commits(root, policy)
    findings = []
    for record in git(root, 'log', LOG_FORMAT, *revisions).split(b'\x1e'):
        if not record.strip():
            continue
        sha, author, committer, message = record.strip().split(b'\x00', 3)
        where = 'commit:' + sha.decode()
        for email in {author.decode(), committer.decode()}:
            findings += policy.check_identity(email, where,
                                              sha.decode() in legacy)
        findings += policy.scan_text(message, 'message', where)
    return findings


def head_entries(root: Path) -> list[Entry]:
    """List every file of the current commit."""
    entries = []
    for row in filter(None, git(root, 'ls-tree', '-r', '-z', 'HEAD').split(b'\0')):
        info, path = row.split(b'\t', 1)
        mode, _, blob = info.decode().split()
        if mode != SUBMODULE:
            entries.append(Entry(blob, path.decode('utf-8', 'replace')))
    return entries


def history_entries(root: Path, revisions: list[str]) -> list[Entry]:
    """List file versions added or changed by the selected commits.

    Merge commits are compared with each parent, so changes made only
    inside a merge are included too.
    """
    commits = git(root, 'rev-list', *revisions)
    output = git(root, 'diff-tree', '--stdin', '-r', '-m', '--root', '-z',
                 '--no-renames', data=commits)
    entries, commit, tokens = [], '', output.split(b'\0')
    index = 0
    while index < len(tokens):
        token = tokens[index].decode('utf-8', 'replace')
        index += 1
        if token.startswith(':'):
            _, mode, _, blob, _ = token[1:].split()
            path = tokens[index].decode('utf-8', 'replace')
            index += 1
            if blob != ZERO and mode != SUBMODULE:
                entries.append(Entry(blob, path, commit))
        elif token:
            commit = token.strip()
    return entries


def read_blobs(root: Path, blobs: set[str], limit: int) -> dict[str, bytes]:
    """Read file versions from Git; versions above ``limit`` stop the audit."""
    if not blobs:
        return {}
    request = ''.join(blob + '\n' for blob in sorted(blobs)).encode()
    for line in git(root, 'cat-file', '--batch-check', data=request).splitlines():
        _, kind, size = line.decode().split()
        if kind != 'blob' or int(size) > limit:
            raise AuditError('a file version is missing or larger than the limit')
    output, contents, offset = git(root, 'cat-file', '--batch', data=request), {}, 0
    while offset < len(output):
        end = output.index(b'\n', offset)
        blob, _, size = output[offset:end].decode().split()
        start = end + 1
        contents[blob] = output[start:start + int(size)]
        offset = start + int(size) + 1
    return contents


def check_entries(root: Path, policy: Policy, entries: list[Entry]) -> list[Finding]:
    """Check the path and contents of each file version.

    Old versions are reported as ``path@commit``. A path that itself holds
    private data is replaced by a neutral id (see ``Policy.safe_where``).
    """
    contents = read_blobs(root, {entry.blob for entry in entries},
                          policy.limits['max_file_bytes'])
    findings = []
    for entry in entries:
        suffix = '@' + entry.commit[:12] if entry.commit else ''
        findings += policy.scan_file(entry.path, contents[entry.blob], suffix)
    return findings


def check_content(root: Path, policy: Policy,
                  revisions: list[str]) -> tuple[list[Finding], list[Finding]]:
    """Check current files, then older versions from the selected history.

    A version that ``HEAD`` still has under the same path is checked only
    once, as a current file. The same contents under an older name (for
    example before a rename) are reported for that old name.
    """
    current = head_entries(root)
    seen = {(entry.blob, entry.path) for entry in current}
    older = []
    for entry in history_entries(root, revisions):
        if (entry.blob, entry.path) not in seen:
            seen.add((entry.blob, entry.path))
            older.append(entry)
    return (check_entries(root, policy, current),
            check_entries(root, policy, older))
