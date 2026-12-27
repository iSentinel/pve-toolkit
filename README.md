<h1 align="center">PVE Toolkit</h1>
<p align="center"><strong>Storage, SR-IOV, time sync and UPS pages inside the Proxmox VE web interface.</strong></p>
<p align="center">Native pages and API · PVE permissions and tasks · No extra network ports · English and Russian</p>

<p align="center">
  <img src="https://img.shields.io/badge/Proxmox%20VE-9.3-E57000?style=for-the-badge&logo=proxmox&logoColor=white" alt="Proxmox VE 9.3">
  <img src="https://img.shields.io/badge/Version-0.1.0%20in%20preparation-F59E0B?style=for-the-badge" alt="Version 0.1.0, in preparation">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0--or--later-22C55E?style=for-the-badge" alt="License: AGPL-3.0-or-later"></a>
</p>
<p align="center">
  <a href="https://github.com/iSentinel/pve-toolkit/actions/workflows/product-tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/iSentinel/pve-toolkit/product-tests.yml?branch=stage96bb3&style=flat-square&label=Product%20tests" alt="Product tests"></a>
  <a href="https://github.com/iSentinel/pve-toolkit/actions/workflows/pve-update-matrix.yml"><img src="https://img.shields.io/github/actions/workflow/status/iSentinel/pve-toolkit/pve-update-matrix.yml?branch=stage96bb3&style=flat-square&label=PVE%20update%20matrix" alt="PVE update matrix"></a>
  <a href="https://github.com/iSentinel/pve-toolkit/actions/workflows/ui-layout.yml"><img src="https://img.shields.io/github/actions/workflow/status/iSentinel/pve-toolkit/ui-layout.yml?branch=stage96bb3&style=flat-square&label=Page%20layout" alt="Page layout"></a>
  <a href="https://github.com/iSentinel/pve-toolkit/actions/workflows/privacy-audit.yml"><img src="https://img.shields.io/github/actions/workflow/status/iSentinel/pve-toolkit/privacy-audit.yml?branch=stage96bb3&style=flat-square&label=Privacy%20audit" alt="Privacy audit"></a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/overview-dark.png">
    <img src="docs/images/overview-light.png" width="900" alt="PVE Toolkit overview: problems of the cluster with the next step for each">
  </picture>
</p>
<p align="center"><sub>The overview lists each problem with the next step. All pictures show the real PVE 9.3.1 interface with made-up data.</sub></p>

> [!WARNING]
> **Version 0.1.0 is the first version, and its release is still being
> prepared.** Development continues after it. Use it on lab nodes, not on nodes
> with production workloads. See [what is checked and what is not](#what-is-checked).

## What it adds

| Package | What you get | State |
| --- | --- | --- |
| `pve-toolkit-core` | Overview of the cluster, check of a node before maintenance, network and disk measurements, diagnostics, the link to the PVE interface and API | Tested on lab nodes |
| `pve-toolkit-storage` | Inventory of iSCSI, NVMe-oF, multipath, RDMA and storage plugins | Tested on lab nodes, read-only |
| `pve-toolkit-sriov` | SR-IOV for Mellanox/NVIDIA ConnectX: inspect, plan, apply, and restore after a reboot | Tested on lab nodes, no real adapter tested |
| `pve-toolkit-timesync` | Host clock and time sources of VMs: VMClock, KVM PTP, hardware PTP clock, NTP | Tested on lab nodes |
| `pve-toolkit-vnvme` | Virtual NVMe disks of a VM | Tested on lab nodes, changes switched off |
| `pve-toolkit-ups` (optional) | UPS state, history, power cuts, notifications and a shutdown check through NUT | Tested on lab nodes, read-only, no real UPS tested |

The folder `addons/qa` holds an internal tool that tests the Toolkit itself. It is
not part of the product.

## Pages

<table>
<tr>
<td width="50%" valign="top">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/storage-dark.png">
    <img src="docs/images/storage-light.png" width="100%" alt="Storage inventory with a failed iSCSI target">
  </picture>
  <br><b>Storage inventory</b><br>iSCSI, NVMe-oF, multipath and storage plugins of a node, read-only.
</td>
<td width="50%" valign="top">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/sriov-dark.png">
    <img src="docs/images/sriov-light.png" width="100%" alt="SR-IOV page of a node">
  </picture>
  <br><b>SR-IOV</b><br>Adapters, virtual functions, drift from the saved settings and pending reboots.
</td>
</tr>
<tr>
<td width="50%" valign="top">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/timesync-dark.png">
    <img src="docs/images/timesync-light.png" width="100%" alt="Time Sync page of a node">
  </picture>
  <br><b>Time Sync</b><br>Host clock, Chrony, PTP devices and VMClock for guests.
</td>
<td width="50%" valign="top">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/virtual-nvme-dark.png">
    <img src="docs/images/virtual-nvme-light.png" width="100%" alt="Virtual NVMe page of a VM">
  </picture>
  <br><b>Virtual NVMe</b><br>NVMe disks of a VM and their backing volumes. Changes are switched off.
</td>
</tr>
</table>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/power-dark.png">
    <img src="docs/images/power-light.png" width="900" alt="Power Management page with all UPS devices of the cluster">
  </picture>
</p>
<p align="center"><sub><b>Power Management</b> (optional): all UPS devices of the cluster and the nodes they power.</sub></p>

## How it works

```mermaid
flowchart LR
    B[Browser or API token] --> P[pveproxy and pvedaemon<br>sign-in and permissions]
    P --> T["/nodes/NODE/toolkit"]
    T --> R[Data that PVE already has]
    T -->|Unix socket, root only| S[SR-IOV and Time Sync services]
```

- **PVE does the security work.** It checks sign-in, tokens and permissions
  before a request reaches the Toolkit. The services open no network ports.
- **Few changes to PVE.** Four PVE files get small marked blocks. Removing the
  packages gives back the original files, byte for byte.
- **PVE updates keep working.** After an update of a patched PVE package, dpkg
  applies the blocks again. A daily check tests this with the public PVE
  packages.

Details and known risks: [native API integration](docs/NATIVE_API_INTEGRATION.md).

## Try it on a lab node

You need Proxmox VE 9.3 or a later 9.x (only 9.3 was tested) on Debian 13. Build the packages on a
Debian machine from a clone of this repository:

```sh
python3 tools/private_build_check.py --root . --installer /tmp/pve-toolkit-installer
```

Copy the new folder to the lab node and run there as root:

```sh
./install.sh --all --dry-run   # show what would change
./install.sh --all --yes       # install the five standard packages
```

The [installation guide](source/pve9/pve-toolkit-core/usr/share/doc/pve-toolkit-core/INSTALLER.md)
covers updates, checks and removal. The UPS package has
[its own guide](docs/ups/README.md).

## What is checked

| Area | Checked | Not checked yet |
| --- | --- | --- |
| Installation | Install, update, PVE package update and removal on two lab nodes | Production clusters |
| Permissions | All API routes that existed on 2026-12-23, with users and API tokens | Routes added later |
| Storage | iSCSI and NVMe/TCP with test VMs as targets | Real storage systems, Fibre Channel |
| SR-IOV and RDMA | Emulated adapter | Real adapters and their firmware |
| UPS | Simulated devices | A real UPS |
| Virtual NVMe | Reading on lab nodes; every attempt to change something was refused | Changes, and recovery after a fault |
| Cluster faults | The UPS page while one node was shut down | Loss of quorum and sudden power loss |

The [roadmap](ROADMAP.md) lists every result and the open work.

## Documentation

- [Installation, update and removal](source/pve9/pve-toolkit-core/usr/share/doc/pve-toolkit-core/INSTALLER.md)
- [Integration with the PVE interface and API](docs/NATIVE_API_INTEGRATION.md)
- [UPS monitoring](docs/ups/README.md)
- [Page design](docs/PRODUCT_DESIGN.md)
- [Offline tests](tests/README.md) and [developer tools](tools/README.md)
- [Privacy checks](docs/PRIVACY_AUDIT.md)
- [Engineering rules](ENGINEERING_RULES.md) and [current state](RESUME.md)

## License

[AGPL-3.0-or-later](LICENSE). PVE Toolkit is an independent project and is not
affiliated with Proxmox Server Solutions GmbH. Proxmox is a registered
trademark of Proxmox Server Solutions GmbH.

The pictures in `docs/images` come from the page layout check, which runs the
real PVE interface with invented nodes and values; see
[ui_layout_check.js](tools/README.md#ui_layout_checkjs).
