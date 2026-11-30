#!/usr/bin/python3
"""Read-only checks of declared dependencies and module runtime before configure."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
sys.dont_write_bytecode = True

POLICIES = Path('/usr/share/pve-toolkit/runtime')
DEPENDENCY = re.compile(r'([a-z0-9][a-z0-9+.-]*)(?::(?:any|native))?\s*(?:\((>=|<=|=|>>|<<)\s*([^\s)]+)\))?')
CORE_DIR = Path(__file__).resolve().parent
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))
from platform_compat import load_platform


def usable(status):
    """Return whether the package status is usable."""
    fields = status.split()
    return len(fields) == 3 and fields[0] in {'install', 'hold'} and fields[1] == 'ok' and fields[2] in {'installed', 'triggers-pending', 'triggers-awaited'}


def run(command):
    """Run the requested command and return its result."""
    return subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)


def installed(package):
    """Return the installed version for a package when available."""
    result = run(['dpkg-query', '-W', '-f=${Status}\t${Version}', package])
    status, sep, version = result.stdout.strip().partition('\t')
    return version if not result.returncode and sep and usable(status) else None


def dependency_ok(expression):
    """Return whether a required package dependency is satisfied."""
    match = DEPENDENCY.fullmatch(expression.strip())
    if not match:
        raise ValueError(f'Unsupported dependency expression: {expression}')
    package, op, required = match.groups()
    version = installed(package)
    return bool(version and (not op or run(['dpkg', '--compare-versions', version, op, required]).returncode == 0))


def _dependency_errors(policy):
    """Return dependency errors from the Debian-style policy expression."""
    errors = []
    for group in policy['depends'].split(','):
        if not any(dependency_ok(part) for part in group.split('|')):
            errors.append('Dependency is missing, unconfigured or too old: ' + group.strip())
    return errors


def _command_errors(policy):
    """Return missing command errors from the runtime policy."""
    return [
        'Required command is missing: ' + command
        for command in policy.get('commands', [])
        if not shutil.which(command)
    ]


def _language_errors(policy):
    """Return Python and Perl module import errors."""
    errors = []
    python_modules = policy.get('python', [])
    if python_modules:
        code = 'import importlib,sys; [importlib.import_module(m) for m in sys.argv[1:]]'
        result = run(['/usr/bin/python3', '-B', '-c', code, *python_modules])
        if result.returncode:
            errors.append('Python module check failed: ' + result.stderr.strip())
    perl_modules = policy.get('perl', [])
    if perl_modules:
        result = run(['/usr/bin/perl', *['-M' + module for module in perl_modules], '-e', '1'])
        if result.returncode:
            errors.append('Perl module check failed: ' + result.stderr.strip())
    return errors




def check(policy):
    """Validate one runtime policy and return readable errors."""
    errors = _dependency_errors(policy)
    pve = installed('pve-manager')
    if pve:
        platform = load_platform()
        lower = str(platform.get('pve_min') or '')
        upper = str(platform.get('pve_max_exclusive') or '')
        if lower and run(['dpkg', '--compare-versions', pve, 'ge', lower]).returncode:
            errors.append(f'pve-manager {pve} is older than supported {lower}')
        if upper and run(['dpkg', '--compare-versions', pve, 'lt', upper]).returncode:
            errors.append(f'pve-manager {pve} is outside this {platform.get("flavor", "unknown")} build (< {upper})')
    errors.extend(_command_errors(policy))
    errors.extend(_language_errors(policy))
    return errors


def main():
    """Run the command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', required=True)
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9][a-z0-9+.-]*', args.package):
        parser.error('Invalid package name')
    try:
        policy = json.loads((POLICIES / (args.package + '.json')).read_text())
        errors = check(policy)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        errors = [str(exc)]
    if errors:
        print(args.package + ': runtime checks failed:\n  ' + '\n  '.join(errors), file=sys.stderr)
        return 1
    print(args.package + ': declared dependencies and runtime checks passed')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
