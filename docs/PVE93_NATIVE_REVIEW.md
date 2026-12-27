# PVE 9.3 native-first review — 2026-11-28

## Evidence and scope

The 25 November 2026 official release announcement and applied upstream
NVMe-oF patch describe the native SAN inventory, shared LVM wizard, cluster
multipath, and TCP-only initial NVMe-oF backend. This is upstream evidence,
not an observation of an installed lab. The official roadmap URL returned
HTTP 403 in the research session. Detailed API response schemas and ACLs
must be verified against installed packages before UI or mutation work.

References:
- https://proxmox.com/en/about/company-details/press-releases/proxmox-virtual-environment-9-3
- https://www.proxmox.com/en/services/training-courses/videos/proxmox-virtual-environment/whats-new-in-proxmox-ve-9-3
- https://lore.proxmox.com/pve-devel/20261123133412.3710030-8-t.lamprecht@proxmox.com/T/
- https://lore.proxmox.com/pve-devel/20261118065302.3033937-27-t.lamprecht@proxmox.com/
- https://github.com/proxmox/pve-docs/blob/master/pvesm.adoc
- https://proxmox-api.virtbase.com/reference/api-changelog/pve-9.3 (secondary API index; verify installed schema)

## Responsibility matrix

| Function | Decision |
|---|---|
| Cluster SAN inventory and path state | Native Datacenter / Node SAN views; consume only where a Toolkit workflow needs context |
| SCSI multipath configuration and expected paths | Native PVE; never write competing generated configuration |
| Shared LVM on iSCSI, FC and NVMe/TCP | Native guided setup; no replacement backend |
| NVMe/TCP ordinary discovery, portals and reconnect | Native nvmeof; no parallel session manager |
| NVMe/RDMA and iSER | Not in PVE 9.3.1; own storage types through the plugin interface of PVE, see docs/RDMA_STORAGE.md |
| Other advanced transport options | Investigate gaps and preserve existing useful behavior; do not claim native support |
| NVMe authentication and TLS | Initial native plugin lacks them; no security downgrade or silent fallback |
| iSCSI CHAP, digest and per-interface binding | Verify installed schemas; keep only demonstrably absent features |
| Wipe unused SAN LUN | Native guarded operation; no second destructive workflow |
| Local LVM, LVM-thin, Directory, ZFS | Native creation dialogs and API; remote exclusive-device cases require qualification |
| Thick LVM snapshot chains | Native option; do not create a new snapshot backend |
| Storage plugin editor | Native schema-driven UI; no vendor-specific editor |
| Cluster HA maintenance | Native UI and API; no custom HA manager |
| Package history and system/API logs | Native APT and log panels; supplement only module-specific evidence |
| Notifications | Native notification targets and matchers; do not duplicate delivery |
| Jobs and status | Native worker/UPID and task viewer where supported |
| SR-IOV, PTP-KVM, Virtual NVMe | Audit against installed PVE; retain unique capabilities only |

## Ownership and operation policy

No second controller may own a PVE-managed session. Unknown or incomplete
inventory blocks routing. PVE API failure must not trigger a legacy write.
Extension-review is advisory, not authorization. Existing ownership changes
require a separately qualified adoption workflow. A missing native feature
is not proof that a replacement is safe.

For SCSI multipath, PVE cluster configuration and generated local files are
owned by PVE. Enabling multipath on an existing configuration is not proof
that live guests switched to the map; a controlled maintenance workflow is
required. For NVMe, retain kernel native multipath, not dm-multipath stacking.
Do not enable automatic reconnect/disconnect by two independent services.

## Advisory implementation

`tools/native_san.py`: local administrative read-only prototype, fixed GET
routes `/nodes/{node}/san/luns` and `/nodes/{node}/san/nvmeof`, validated node,
bounded deadline and separate error state. Response shape validation is
preliminary; raw successful responses are local diagnostics only and are not
approved for web publication or support-bundle use. No route registration.
`tools/storage_ownership.py`: pure advisory routing decisions, deliberately
not an execution engine. Advanced iSCSI settings are deferred for schema
review; no claim that these are unsupported in 9.3.

Remaining: capture installed 9.3 versions, route/ACL/schema evidence and
real SAN fixtures; add redaction and typed normalization before exposing data
in UI; wire native delegation and prevent legacy background reconcilers from
acting on native-owned sessions. Installation and execution admission remain held.
