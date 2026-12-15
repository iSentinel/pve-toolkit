#!/usr/bin/env python3
"""Check the repository, its Git history and built packages for private data.

Commands:
  message FILE   check one commit message (used by the commit-msg Git hook)
  scan           check commits, tracked files, secrets and optional packages

Exit codes:
  0  PASS   nothing blocking was found
  1  FAIL   at least one blocking finding
  2  ERROR  the check could not finish, so the result is unknown

Reports and logs never contain the matched values, only rule names and places.
See docs/PRIVACY_AUDIT.md for details.
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from loguru import logger

if __package__:
    from .privacy_artifacts import built_debs, scan_deb
    from .privacy_rules import (DEFAULT_POLICY, AuditError, Finding, Policy,
                                read_bounded_gzip)
else:
    from privacy_artifacts import built_debs, scan_deb
    from privacy_rules import (DEFAULT_POLICY, AuditError, Finding, Policy,
                               read_bounded_gzip)

EXIT_CODES = {'PASS': 0, 'FAIL': 1, 'ERROR': 2}
# Separators used in "git log" output: NUL between fields, RS between commits.
LOG_FORMAT = '--format=%H%x00%ae%x00%ce%x00%B%x1e'


def git(root: Path, *args: str) -> bytes:
    """Run a read-only Git command in ``root`` and return its output."""
    try:
        return subprocess.run(['git', '-C', str(root), *args], check=True,
                              capture_output=True, timeout=300).stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise AuditError(f'git {args[0]} failed') from error


def check_commits(root: Path, policy: Policy, revisions: list[str]) -> list[Finding]:
    """Check author, committer and message of every selected commit.

    A shallow clone is refused, because older commits would be skipped
    without anyone noticing.
    """
    if git(root, 'rev-parse', '--is-shallow-repository').strip() == b'true':
        raise AuditError('shallow clone: fetch the full history first')
    findings = []
    for record in git(root, 'log', LOG_FORMAT, *revisions).split(b'\x1e'):
        if not record.strip():
            continue
        sha, author, committer, message = record.strip().split(b'\x00', 3)
        where = 'commit:' + sha.decode()
        for email in {author.decode(), committer.decode()}:
            findings += policy.check_identity(email, where)
        findings += policy.scan_text(message, 'message', where)
    return findings


def check_file(root: Path, name: str, policy: Policy) -> list[Finding]:
    """Check the name and contents of one tracked file.

    Links are skipped because Git stores only their target text.
    Files larger than the limit stop the audit.
    """
    path = root / name
    findings = policy.scan_text(name.encode(), 'name', name)
    if path.is_symlink() or not path.is_file():
        return findings
    if path.stat().st_size > policy.limits['max_file_bytes']:
        raise AuditError(f'{name}: file is larger than the audit limit')
    data = path.read_bytes()
    if name.endswith('.gz'):
        data = read_bounded_gzip(data, policy.limits['max_file_bytes'])
    return findings + policy.scan_text(data, 'content', name)


def check_tree(root: Path, policy: Policy) -> list[Finding]:
    """Check every file that Git tracks in the working tree."""
    names = git(root, 'ls-files', '-z').decode('utf-8').split('\0')
    findings = []
    for name in filter(None, names):
        findings += check_file(root, name, policy)
    return findings


def find_gitleaks(choice: str | None) -> str | None:
    """Return the gitleaks program to use, or ``None`` if it is not wanted.

    ``auto`` means: use gitleaks from PATH when it is installed.
    """
    if choice == 'auto':
        return shutil.which('gitleaks')
    return choice


def gitleaks_version(binary: str, policy: Policy) -> str:
    """Make sure the installed gitleaks is exactly the pinned version."""
    try:
        version = subprocess.run([binary, 'version'], check=True, timeout=60,
                                 capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise AuditError('gitleaks cannot be started') from error
    if version.lstrip('v') != policy.gitleaks['version']:
        raise AuditError('gitleaks version differs from the pinned version')
    return version


def run_gitleaks(root: Path, binary: str, revisions: list[str]) -> list[Finding]:
    """Search the selected commits for secrets with gitleaks.

    ``--redact`` keeps secrets out of its report; we also drop the secret
    fields and keep only rule, file, commit and line.
    """
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / 'gitleaks.json'
        command = [binary, 'git', '--redact', '--no-banner', '--exit-code', '0',
                   '--log-level', 'error', '--report-format', 'json',
                   '--report-path', str(report),
                   '--config', str(root / '.gitleaks.toml'),
                   '--log-opts', ' '.join(revisions), str(root)]
        try:
            subprocess.run(command, check=True, timeout=900, capture_output=True)
            rows = json.loads(report.read_text(encoding='utf-8'))
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            raise AuditError('gitleaks scan failed') from error
    return [Finding('gitleaks:' + row['RuleID'], 'block',
                    f"{row['File']}@{row['Commit'][:12]}", row['StartLine'])
            for row in rows]


def check_artifacts(args: argparse.Namespace, policy: Policy,
                    report: dict[str, Any]) -> list[Finding]:
    """Check the DEB files given with ``--deb`` and, if asked, fresh builds."""
    findings = []
    debs = list(args.deb)
    building = built_debs(args.root) if args.build_debs else nullcontext([])
    with building as built:
        for deb in debs + built:
            record, found = scan_deb(deb, policy)
            report['artifacts'].append(record)
            findings += found
    if args.release and not report['artifacts']:
        raise AuditError('release check needs at least one package')
    return findings


def revisions_for(args: argparse.Namespace) -> list[str]:
    """Translate the command line choice into ``git log`` revisions."""
    if args.all_refs:
        return ['--all']
    return [args.range]


def new_report(args: argparse.Namespace, root: Path) -> dict[str, Any]:
    """Create an empty report with the common fields."""
    return {'schema_version': 1,
            'commit': git(root, 'rev-parse', 'HEAD').decode().strip(),
            'scope': 'release' if args.release else 'source',
            'range': ' '.join(revisions_for(args)),
            'status': 'ERROR', 'coverage_complete': False, 'checks': [],
            'findings': [], 'artifacts': [], 'limitations': [],
            'tools': {}}


def add_check(report: dict[str, Any], name: str, findings: list[Finding],
              status: str | None = None) -> None:
    """Record the result of one check in the report."""
    blocking = [item for item in findings if item.severity == 'block']
    if status is None:
        status = 'FAIL' if blocking else 'PASS'
    report['checks'].append({'id': name, 'status': status,
                             'findings': len(findings)})
    report['findings'].extend(item.to_dict() for item in findings)


def secret_check(args: argparse.Namespace, policy: Policy,
                 report: dict[str, Any]) -> None:
    """Run gitleaks when available; it is required for a release check."""
    binary = find_gitleaks(args.gitleaks)
    if not binary:
        if args.release or args.require_gitleaks:
            raise AuditError('gitleaks is required but not available')
        add_check(report, 'secret_scan', [], 'SKIPPED')
        report['limitations'].append('gitleaks was not run')
        return
    report['tools']['gitleaks'] = gitleaks_version(binary, policy)
    add_check(report, 'secret_scan',
              run_gitleaks(args.root, binary, revisions_for(args)))


def run_scan(args: argparse.Namespace) -> dict[str, Any]:
    """Run all selected checks and return the finished report."""
    policy = Policy.load(args.policy)
    report = new_report(args, args.root)
    try:
        add_check(report, 'git_metadata',
                  check_commits(args.root, policy, revisions_for(args)))
        add_check(report, 'tracked_files', check_tree(args.root, policy))
        secret_check(args, policy, report)
        if args.deb or args.build_debs or args.release:
            add_check(report, 'artifact_privacy',
                      check_artifacts(args, policy, report))
    except AuditError as error:
        report['limitations'].append(str(error))
        return report
    statuses = {check['status'] for check in report['checks']}
    report['status'] = 'FAIL' if 'FAIL' in statuses else 'PASS'
    report['coverage_complete'] = 'SKIPPED' not in statuses
    return report


def log_findings(findings: list[dict[str, Any]]) -> None:
    """Print each finding in a short, readable form (no matched values)."""
    for item in findings:
        place = item['where'] + (f":{item['line']}" if item['line'] else '')
        log = logger.error if item['severity'] == 'block' else logger.warning
        log('{}: {}', item['rule'], place)


def command_scan(args: argparse.Namespace) -> int:
    """Run ``scan``, write the JSON report and return the exit code."""
    args.root = args.root.resolve()
    try:
        report = run_scan(args)
    except AuditError as error:
        logger.error('Audit could not start: {}', error)
        return EXIT_CODES['ERROR']
    log_findings(report['findings'])
    for note in report['limitations']:
        logger.warning('Limitation: {}', note)
    text = json.dumps(report, indent=2, sort_keys=True) + '\n'
    if args.report:
        args.report.write_text(text, encoding='utf-8')
    else:
        sys.stdout.write(text)
    logger.info('Privacy audit result: {}', report['status'])
    return EXIT_CODES[report['status']]


def command_message(args: argparse.Namespace) -> int:
    """Check one commit message file; Git comment lines are ignored."""
    try:
        policy = Policy.load(args.policy)
        lines = args.file.read_bytes().splitlines(keepends=True)
    except (AuditError, OSError) as error:
        logger.error('Commit message check failed: {}', error)
        return EXIT_CODES['ERROR']
    text = b''.join(line for line in lines if not line.startswith(b'#'))
    findings = policy.scan_text(text, 'message', 'commit message')
    log_findings([item.to_dict() for item in findings])
    if any(item.severity == 'block' for item in findings):
        logger.error('Remove the private data listed above and commit again.')
        return EXIT_CODES['FAIL']
    return EXIT_CODES['PASS']


def build_parser() -> argparse.ArgumentParser:
    """Describe the command line options."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--policy', type=Path, default=DEFAULT_POLICY,
                        help='policy file (default: tools/privacy_policy.json)')
    commands = parser.add_subparsers(dest='command', required=True)
    message = commands.add_parser('message', help='check one commit message file')
    message.add_argument('file', type=Path)
    message.set_defaults(handler=command_message)
    scan = commands.add_parser('scan', help='check repository, history, packages')
    scan.add_argument('--root', type=Path, default=Path('.'),
                      help='repository folder (default: current folder)')
    which = scan.add_mutually_exclusive_group()
    which.add_argument('--range', default='HEAD',
                       help='commits to check, e.g. BASE..HEAD (default: HEAD)')
    which.add_argument('--all-refs', action='store_true',
                       help='check commits of all branches and refs')
    scan.add_argument('--gitleaks', metavar='PATH|auto',
                      help='gitleaks program; "auto" looks in PATH')
    scan.add_argument('--require-gitleaks', action='store_true',
                      help='fail with ERROR when gitleaks is not available')
    scan.add_argument('--deb', type=Path, action='append', default=[],
                      help='built package to check (can be repeated)')
    scan.add_argument('--build-debs', action='store_true',
                      help='build all project packages and check them')
    scan.add_argument('--release', action='store_true',
                      help='release check: gitleaks and packages are required')
    scan.add_argument('--report', type=Path, help='write the JSON report here')
    scan.set_defaults(handler=command_scan)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Program entry point."""
    logger.remove()
    logger.add(sys.stderr, format='{level}: {message}', level='INFO')
    args = build_parser().parse_args(argv)
    return args.handler(args)


if __name__ == '__main__':
    raise SystemExit(main())
