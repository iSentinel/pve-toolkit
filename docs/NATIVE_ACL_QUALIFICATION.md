# Native storage ACL qualification — PVE 9.3.1

Status: source review PASS; live non-root and multi-node acceptance PENDING.
Read-only Gateway inspection on 2026-11-28 confirmed the declarations and filtering below. No users, roles, API tokens, storage or configuration were created or changed.

| GET route | Installed source finding |
|---|---|
| /plugins/storage/plugin | Authenticated users (`user => all`); registry belongs to the serving API process; metadata may be skipped on errors. |
| /storage | Filter each storage by Datastore.Audit or Datastore.AllocateSpace on its storage path. |
| /nodes/{node}/storage | Same per-storage privilege filter; node-proxied status. |
| /nodes/{node}/disks/list | Sys.Audit on / or /nodes/{node}. |
| /nodes/{node}/san/luns | Sys.Audit on node or Datastore.Allocate on /storage. |
| /nodes/{node}/san/iscsi/{status,target} | Same SAN read permission. |
| /nodes/{node}/san/nvmeof/{status,controller} | Same SAN read permission. |
| SAN used-by-guest | VM.Audit on the specific VM; guest ID removed otherwise, process evidence may remain. |
| /cluster/multipath/wwid | Sys.Audit on /. |

Source files: PVE/API2/SAN/Node.pm, Disks.pm, Plugins/Storage/Plugin.pm, Storage/Config.pm, Storage/Status.pm, ISCSI.pm and NVMeOF.pm under /usr/share/perl5. Stage 96B-G3 read-only installed-source inspection additionally confirmed the multipath WWID index declaration in PVE/API2/Multipath.pm. Non-root live acceptance remains pending.

## Isolated lab acceptance matrix (not executed)

Use a disposable PVE 9.3 test cluster with two nodes, two configured storages, one supported external plugin and a disposable SAN namespace. Use dedicated accounts and explicitly scoped roles. Never grant production permissions for this test.

| Case | Expected observation |
|---|---|
| Authenticated identity with no storage privilege | Registry may be visible; storage lists may be empty, not proof of absence. |
| Datastore.Audit on one storage only | Only that permitted storage in filtered lists. |
| Sys.Audit on node A only | Node A disks/SAN readable; node B access independently checked, no root fallback. |
| Datastore.Allocate on /storage | SAN read allowed by declared ACL; native dialogs enforce mutation ACL separately. |
| SAN LUN in use by a VM, without VM.Audit | Guest ID omitted; positive process evidence may remain. |
| Same identity with VM.Audit | Guest ID may be visible; toolkit report must not reproduce it. |
| API returns denied, malformed, empty or partial | Independent unavailable/observed status; no false absence, compatibility or apply authorization. |
| Plugin registered on one node only | No cluster-wide compatibility claim. |
| Native UI Add/Edit/Remove | Only native PVE workflow; permissions and cancellation verified in browser. |

Record exact versions, role/path, route, HTTP status, sanitized field presence and expected/actual outcome. Never record tickets, tokens, passwords, raw storage configs or guest IDs. CLI pvesh observations are administrative observations, not tests of end-user HTTP ACL. Do not substitute them for the above matrix. Actual non-root and hardware acceptance remain pending.
