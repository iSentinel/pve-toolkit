# Native storage plugin inventory

Target: PVE 9.3+, explicitly qualified releases only. A storage plugin is a registered PVE backend, not a filesystem driver or a raw block device. Keep the product vendor-neutral; no third-party plugin ships with or is required by the standard distribution. The package pve-toolkit-storage has two storage types of its own, for NVMe/RDMA and iSER (docs/RDMA_STORAGE.md). The administrator installs and maintains compatible external plugins independently.

## Verified PVE 9.3.1 API contracts

On 2026-11-28 root pvesh GET and usage checks confirmed the following routes. No writes were issued.

| Route | Purpose | Observation |
| --- | --- | --- |
| `/plugins/storage/plugin` | Registered plugin metadata, filter `origin` (`builtin` or `custom`) | list, 15 built-in types; `type`, `origin`, `schema`, `content` observed; no custom types |
| `/storage` | Cluster storage configuration index | list, 2 entries; `storage`, `type` and configuration keys |
| `/nodes/{node}/storage` | Node storage status | list, 2 entries; `storage`, `type`, `active`, `enabled`, usage and capacity keys |

Reference: upstream applied custom-storage UI changes: https://lore.proxmox.com/all/179479559569.3545356.12588016086029581343.b4-ty%40b4/ . The native UI derives forms from plugin schema. Actual custom plugin behavior still requires qualification.

## Implementation

The existing ExtJS SAN observation grid uses Proxmox.Utils.API2Request, GET only, and adds the three independent sections. It renders registered type and origin, configured storage ID/type, and node status. It does not copy the raw schema/configuration or credential fields into its store or log them. PVE controls what the API returns to the authenticated browser; this is not a claim that responses contain no sensitive fields. Use native ACL. Missing or malformed responses remain unavailable; an empty list is an observed empty list, not proof of absence or compatibility. All plugin and storage labels are HTML-encoded by existing column renderers.

Use Datacenter > Storage for native Add/Edit/Remove and the native storage resource view for content operations. No generic formatting, custom plugin package installation, direct plugin function invocation, or arbitrary schema-driven mutation in Toolkit. A plugin must be compatible with the installed PVE version and register successfully on the relevant nodes. Cluster registry alone is not proof of node availability or data safety. Physical block provisioning remains separately qualified.

## Qualification gates

Offline fixture: arbitrary custom type with no manufacturer mapping; no schema/credential retention; config/status independence; malformed/duplicate identities; partial failure and stale callback handling. Need live custom plugin fixture, node-to-node version and registration evidence, least-privilege ACL and browser workflow validation. No direct native write workflow was exercised or introduced in this stage.

## Native lifecycle navigation

Installed PVE 9.3.1 `PVE.dc.StorageView` (`pveStorageView`) loads custom metadata from the native registry and handles native Add/Edit/Remove and SAN setup. Toolkit's node inventory toolbar offers **Open native Storage**, following the upstream `dctab` state and `pveStdWorkspace.selectById('root')` navigation pattern. It requires the same GUI capability predicate (`Datastore.Allocate` or `Sys.Audit`) as the Datacenter storage page. Navigation is not authorization; native PVE performs its own permission checks. No second editor or write API is introduced. Offline stub coverage only; actual navigation and external plugin lifecycle must be qualified in a browser.

## Cross-node status observation

`python3 tools/storage_node_observation.py --storage <storage-id>` is a standalone operator prototype. It obtains the configured type and node census through native PVE GET APIs and reads each online node's native storage status, with bounded concurrency and deadlines. It emits only the requested storage ID, configured type, per-node status and completeness. Offline or unknown nodes are not contacted. Missing entries, API failure, malformed flags and type mismatch remain explicit. Complete observation does not mean all nodes are active, or that a third-party backend is installed, compatible or safe to operate. `compatibility_verified` and `apply_allowed` are always false. Exit 0 means a complete observation, exit 2 means invalid arguments or incomplete observation. This root `pvesh` prototype is not a browser ACL mechanism; use native user-authenticated APIs for future UI integration. Node-local registry and version evidence require independent collection, not inferred from the local registry. No live cluster-wide execution was performed.
