# PVE 9.3.1 read-only API observations

2026-11-28. Gateway SSH, existing PVE host. No configuration writes, discovery, connection or disconnection operations. Root `pvesh usage`, `pvesh ls` and six GET routes only. No real storage device identifiers or initiator identities retained here.

## Installed packages

- pve-manager: 9.3.1 (4cbab754a7da645d)
- libpve-storage-perl: 9.1.26
- proxmox-widget-toolkit: 5.2.23
- pve-cluster: 9.1.17
- Running kernel: 7.0.14-30-pve

## Verified GET route shape

| Route | Description | Observed result |
| --- | --- | --- |
| `/nodes/{node}/san/luns` | SAN LUNs, paths and cached usage | list, 0 rows |
| `/nodes/{node}/san/nvmeof/controller` | connected NVMe-oF controllers and states | list, 0 rows |
| `/nodes/{node}/san/nvmeof/status` | host identity and CLI availability | dict, keys `host-id`, `host-nqn`, `supported`; types str, str, int |
| `/nodes/{node}/san/iscsi/target` | targets, sessions and devices | list, 0 rows |
| `/nodes/{node}/san/iscsi/status` | initiator identity and availability | dict, keys `initiator-name`, `supported`; types str, int |
| `/cluster/multipath/wwid` | explicit per-LUN multipath entries | list, 0 rows |

Parent `/nodes/{node}/san/nvmeof`, `/nodes/{node}/san/iscsi`, and `/cluster/multipath` GET endpoints are directory indices, not inventory data. The adapter uses explicit child GET routes. `/cluster/multipath/overrides` returns raw configuration; intentionally excluded. `/nodes/{node}/scan/nvmeof` requires `portal` and performs TCP discovery; schema inspected only, never invoked. `/plugins/storage/plugin` exposes plugin metadata (schema inspected only).

## Limitations and next gates

Root schema verification does not prove non-root REST ACLs. Empty lists do not establish row field schemas, device availability, ownership, freshness or active-path health. `supported` is capability availability, not a workload readiness verdict. The CLI is an advisory local diagnostic prototype, not a web endpoint. Preserve partial failures; do not infer ownership or authorize mutation from a complete observation. Need fixtures with actual NVMe and iSCSI connections, precise ACL review and storage configuration correlation. No live provisioning qualification or device mutation performed.
