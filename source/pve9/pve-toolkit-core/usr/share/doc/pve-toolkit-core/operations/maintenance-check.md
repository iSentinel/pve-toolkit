# PVE Toolkit 0.1.0 — Maintenance check of a node

Open **node → PVE Toolkit → Maintenance check** before you restart a node or switch it off. The page collects in one table what can go wrong. It only reads: it moves no guest, changes no setting and restarts nothing.

The line above the table gives the result:

| Result | Meaning |
| --- | --- |
| Do not start the maintenance yet | At least one critical line |
| Look at the warnings before the maintenance | At least one warning |
| Nothing was found that stands in the way, but some checks have no result | No warning, but data is missing |
| Nothing was found that stands in the way | Every check has a result, without a warning |
| The checks have no result | No data could be read |

Missing data is never shown as a good result. A line with the status **Unknown** says which check has no result and why. The line above the table also counts these checks.

The arrow at the end of a line, or the button **Go to**, opens the page of Proxmox VE where you can act. **View details** lists all guests of a line; the table shows the first eight. The page does not refresh itself. Press **Check again** after a change. After five minutes the result is marked as old.

## What is checked

| Area | Source | Warning or critical |
| --- | --- | --- |
| Quorum | Votes of the online nodes and of a QDevice, the current quorum from the HA status | The cluster has no quorum now: critical. Other nodes are offline already. The QDevice does not answer. The remaining votes are not enough: critical if HA guards resources, because nodes without quorum then restart themselves, otherwise a warning |
| High availability | HA status and the shutdown policy of the Datacenter | Active HA resources that are not moved before the node goes down, HA is disarmed, resources in an error state |
| Running guests | The answer of Proxmox VE that the window Migrate uses, for each running guest | The guest uses a device or a CD of the node, such as a virtual function, or no other online node can take it |
| Memory of the other nodes | Configured memory of the running guests, free memory of the other online nodes | All guests together, or the largest one, do not fit |
| Tasks | Running tasks and locks of guests | A task runs, or a guest is locked. Open consoles do not count |
| Backups | Backup storages of the node | No backup, the newest one is older than 7 days, or its verification has failed |
| SAN paths | The list of Proxmox VE for this node and all other online nodes. For NVMe/RDMA and iSER storages of package pve-toolkit-storage, the path report of each of these nodes | Lost paths. Guests move to the other nodes, so their paths matter too. A storage without any working path is critical |
| SR-IOV | Package pve-toolkit-sriov | The state differs from the saved settings, or virtual functions are not saved and are gone after a restart |
| Power Management | Package pve-toolkit-ups | The same problems as in the overview, for example a UPS on battery |

SR-IOV and Power Management are not checked if their package is not installed on the node. The line says so.

If Proxmox VE does not know the state of a guest, the line names it as Unknown, because the guest may run. If one of several requests of a check fails, the page still shows what the others found.

The SAN check knows only the paths of volumes that Proxmox VE manages. If a node has other volumes with several paths, the status is Unknown.

Proxmox VE does not list the paths of NVMe/RDMA and iSER storages, so each node that uses such a storage is asked for them. The line names the storage, the node and the working paths, for example `rdma (pve2): 1 / 2`. If a node does not answer or refuses, or its report does not name a storage that is set up for it, the status is Unknown; a problem that another node has reported stays. If you may not see all storages, every online node is asked.

## Permissions

The page appears with `Sys.Audit` on a node. Every request runs with your own rights, and Proxmox VE decides what you may read. For a complete result you need:

- `Sys.Audit` on `/` for quorum, HA and SAN paths, and on the node for tasks. The paths of NVMe/RDMA and iSER storages need `Sys.Audit` on each online node and `Datastore.Audit` on `/storage`;
- `VM.Audit`, `VM.Migrate` and `VM.Backup` on `/vms`;
- `Datastore.AllocateSpace` on `/storage` for the backups.

Without one of them the check says that some data may be missing. An exception that hides a single guest from you cannot be noticed.

## Limits

- The memory check is an estimate. HA rules, memory shared between guests and other limits are not part of it.
- A backup in the list proves only that it exists. Test a restore to be sure. A storage that is used by several clusters can hold a backup of another guest with the same ID.
- If a storage of a running VM is missing on the other nodes, the status is Unknown: Proxmox VE can copy the disks to another storage, but the check does not know whether one fits. Free space for copied disks is not checked either.
- Proxmox VE does not say whether the volumes of a container exist on the other nodes. The window Migrate or the task shows it.
- Virtual NVMe disks of a VM are not checked. Move or stop such a VM by hand.
- The quorum check uses the votes in the configuration. Special corosync settings, such as `last_man_standing`, are not part of it.
- Ceph, storage replication and an iSCSI connection without multipath are not checked.

PVE Toolkit 0.1.0 is not qualified for production use.
