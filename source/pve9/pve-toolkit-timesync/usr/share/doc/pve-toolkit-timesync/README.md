# PVE Toolkit — README

Private development checkpoint, target 0.1.0. Historical product-specific instructions are retired and retained in the preceding private checkpoint only. Do not use them for installation, removal, recovery or qualification.

The current baseline is Proxmox VE 9.3. Use native SAN inventory, storage and task workflows for supported operations. Toolkit-specific extensions require independent compatibility, ownership and permission checks.

The five standard packages may be installed and removed on lab nodes; they are not qualified for production use. Publication, the optional QA package and QA campaign admission remain on hold. See the development roadmap and resume record in the source checkpoint. Current operational instructions will be added after the corresponding functionality is qualified.

## How this package connects to Proxmox VE

The Time Sync pages and `pvesh` use the native node API at
`/nodes/{node}/toolkit/timesync/...`. Proxmox VE checks the login, API token
and privileges and forwards the call to the right node. The
`pve-toolkit-timesyncd` service then receives the call on a Unix socket in
`/run/pve-toolkit-timesyncd/` that only root can open. The service opens no
network port. Run `pve-toolkit-timesyncd --help` for its options.
