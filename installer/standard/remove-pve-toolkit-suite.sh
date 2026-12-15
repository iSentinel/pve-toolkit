#!/bin/sh
# Old entry point. Packages are removed with APT; this script changes nothing.
set -eu
if [ "$#" -eq 1 ] && { [ "$1" = --help ] || [ "$1" = -h ]; }; then
    printf '%s\n' 'Usage: remove-pve-toolkit-suite.sh --help' \
        'This script does not remove anything. Remove the packages with APT:' \
        '  apt-get purge pve-toolkit-storage pve-toolkit-sriov pve-toolkit-timesync pve-toolkit-vnvme pve-toolkit-core'
    exit 0
fi
printf '%s\n' 'ERROR: use apt-get purge to remove PVE Toolkit packages; see --help.' >&2
exit 2
