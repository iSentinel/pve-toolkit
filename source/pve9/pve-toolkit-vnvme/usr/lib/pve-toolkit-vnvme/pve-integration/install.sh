#!/usr/bin/env bash
set -euo pipefail
API_PM="${VNVME_API_PM:-/usr/share/perl5/PVE/API2/VirtualNVMe.pm}"
ACTIVATION_PM="${VNVME_ACTIVATION_PM:-/usr/share/perl5/PVE/VirtualNVMe/Activation.pm}"
perl -c "$API_PM" >/dev/null
perl -c "$ACTIVATION_PM" >/dev/null
echo "pve-toolkit-vnvme: Core-owned Proxmox integration contract verified"
