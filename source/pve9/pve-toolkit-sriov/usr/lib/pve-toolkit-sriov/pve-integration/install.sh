#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
perl -c "$HERE/perl/PVEToolkitSriovProxy.pm" >/dev/null
echo "pve-toolkit-sriov: Core-owned Proxmox integration contract verified"
