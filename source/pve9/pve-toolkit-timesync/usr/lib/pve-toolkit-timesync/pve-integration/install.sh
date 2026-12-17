#!/usr/bin/env bash
# Check the Time Sync part of the native PVE Toolkit API after installation.
set -euo pipefail
perl -T -c /usr/share/perl5/PVE/API2/PVEToolkit/TimeSync.pm >/dev/null
# Load the real Core API class; a syntax check alone misses load failures.
timeout 20 perl -T /usr/share/pve-toolkit/timesync-api-check.pl
echo "pve-toolkit-timesync: native API registration verified"
