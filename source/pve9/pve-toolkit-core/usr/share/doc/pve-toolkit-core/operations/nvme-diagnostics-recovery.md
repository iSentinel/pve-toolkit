# NVMe diagnostics and Virtual NVMe recovery

Private PVE Toolkit 0.1.0 development checkpoint. Use native PVE SAN inventory and native task logs for read-only diagnostics. This document does not authorize storage, VM, or cluster configuration changes.

Virtual NVMe Recovery status observes the selected VM's persistent marker under `/etc/pve/priv/pve-toolkit/virtual-nvme-operations/`. The GET recovery-status endpoint requires VM.Audit. An absent marker is only an observation; it is not proof of a completed operation. An invalid or retained marker blocks cooperating operations. Inspect the native task, VM configuration and pending changes, and registered backing volumes on the relevant nodes without modifying them.

## Record of an operation

Virtual NVMe writes are switched off, so no new records appear yet. Once they are switched on, every change works like this:

1. The task writes `<VM ID>.json` into the folder above before it changes anything. pmxcfs lets only one node create the file. While it exists, the VM cannot be started or changed by the toolkit.
2. The task makes the change, checks the VM and removes the file.
3. If the task, the node or the quorum fails, or the result is uncertain, the file stays.

`recovery-status` then shows the `outcome` of a read-only check:

| Outcome | Meaning | What to do |
| --- | --- | --- |
| `none` | No record. | Nothing. |
| `blocked` | The VM cannot be checked now: it runs or is locked, or a task or process of the operation is still active, or the record is not readable or belongs to another node. | Wait for the task, stop the VM, or open the page on the node of the operation. |
| `unchanged` | The VM configuration is the same as before the operation. | Release the record. |
| `consistent` | The configuration changed and every Virtual NVMe disk is complete. | Release the record. |
| `inconsistent` | A Virtual NVMe disk is incomplete. | Repair the VM configuration, then check again. |

`recovery-clear` (VM.Config.Options and VM.Config.Disk) releases exactly the record named by `record_sha256`. It repeats the check and refuses every outcome except `unchanged` and `consistent`. After an interrupted move or migration it accepts only `unchanged`. A volume may be left over; `qm disk rescan --vmid <VM ID>` lists it as an unused disk. A record that is empty or damaged is never released automatically.

## What is switched off

Move-storage, migrate-node, and recovery-clear are held until cluster transaction publication, completion evidence, task identity and recovery authorization are independently qualified. Neither a stopped native task nor matching backing paths authorize release. The toolkit does not remove existing markers or authorize manual removal. Do not retry a failed transfer on the basis of this report.

Refresh layout and recovery status before inspecting a VM. Stale, invalid and unavailable observations disable change controls. The browser observation is not a lock. Root-local and native external writers require separate qualification. Installation and publication remain on hold.
