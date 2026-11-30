# NVMe diagnostics and Virtual NVMe recovery

Private PVE Toolkit 0.1.0 development checkpoint. Use native PVE SAN inventory and native task logs for read-only diagnostics. This document does not authorize storage, VM, or cluster configuration changes.

Virtual NVMe Recovery status observes the selected VM's persistent marker under `/etc/pve/priv/pve-toolkit/virtual-nvme-operations/`. The GET recovery-status endpoint requires VM.Audit. An absent marker is only an observation; it is not proof of a completed operation. An invalid or retained marker blocks cooperating operations. Inspect the native task, VM configuration and pending changes, and registered backing volumes on the relevant nodes without modifying them.

Move-storage, migrate-node, and recovery-clear are held until cluster transaction publication, completion evidence, task identity and recovery authorization are independently qualified. Neither a stopped native task nor matching backing paths authorize release. The toolkit does not remove existing markers or authorize manual removal. Do not retry a failed transfer on the basis of this report.

Refresh layout and recovery status before inspecting a VM. Stale, invalid and unavailable observations disable change controls. The browser observation is not a lock. Root-local and native external writers require separate qualification. Installation and publication remain on hold.
