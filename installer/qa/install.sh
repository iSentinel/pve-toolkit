#!/bin/sh
# Private compatibility entry point. No package or host operations.
set -eu
if [ "$#" -eq 1 ] && { [ "$1" = --help ] || [ "$1" = -h ]; }; then
    printf '%s\n' 'Usage: ./install.sh --help' \
        'Optional QA installation and removal are disabled pending qualification.'
    exit 0
fi
printf '%s\n' 'Private development checkpoint: installation and removal disabled' >&2
exit 2
