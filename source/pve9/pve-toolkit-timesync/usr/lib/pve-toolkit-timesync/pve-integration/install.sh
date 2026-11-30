#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
perl -T -c "$HERE/perl/PVEToolkitTimeSyncProxy.pm" >/dev/null
# Verify the actual Core Scan bootstrap; syntax alone misses optional load failures.
timeout 20 perl -T /usr/share/pve-toolkit/timesync-api-check.pl
echo "pve-toolkit-timesync: Core-owned Proxmox integration contract verified"
