#!/bin/sh
# Private compatibility entry point. No host access, even if copied elsewhere.
set -eu
if [ "$#" -eq 1 ] && { [ "$1" = --help ] || [ "$1" = -h ]; }; then
    printf '%s\n' 'Usage: remove-pve-toolkit-suite.sh --help' \
        'Removal is disabled pending lifecycle qualification. No state is modified.'
    exit 0
fi
printf '%s\n' 'ERROR: private development checkpoint; removal is not qualified.' >&2
exit 2
