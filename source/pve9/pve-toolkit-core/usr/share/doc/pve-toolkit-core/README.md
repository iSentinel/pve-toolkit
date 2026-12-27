# PVE Toolkit — README

The current baseline is Proxmox VE 9.3. Use native SAN inventory, storage and task workflows for supported operations. Toolkit-specific extensions require independent compatibility, ownership and permission checks.

Before you restart a node or switch it off, open its page **Maintenance check**: operations/maintenance-check.md in this folder explains it.

The page **Disk health** of a node shows how its local disks change over time: operations/disk-health.md.

The source code is at https://github.com/iSentinel/pve-toolkit. How to find the source of an installed version: docs/SOURCE_AND_RIGHTS.md in that repository. The licence is AGPL-3.0-or-later; its text is in the file AGPL-3 in this folder.

PVE Toolkit 0.1.0 is the first public version. It is not qualified for production use: install it on lab nodes only. The QA package is internal and is not published. ROADMAP.md in the source repository says what was tested and what was not.
