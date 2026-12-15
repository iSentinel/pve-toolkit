#!/usr/bin/env bash
# Check the SR-IOV part of the native PVE Toolkit API after installation.
set -euo pipefail
perl -T -c /usr/share/perl5/PVE/API2/PVEToolkit/SRIOV.pm >/dev/null
echo "pve-toolkit-sriov: native API module verified"
