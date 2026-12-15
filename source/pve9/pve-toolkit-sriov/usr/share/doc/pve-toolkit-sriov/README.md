# PVE Toolkit — README

Private development checkpoint, target 0.1.0. Historical product-specific instructions are retired and retained in the preceding private checkpoint only. Do not use them for installation, removal, recovery or qualification.

The current baseline is Proxmox VE 9.3. Use native SAN inventory, storage and task workflows for supported operations. Toolkit-specific extensions require independent compatibility, ownership and permission checks.

The five standard packages and optional QA package are not qualified for deployment. Installation, removal, publication and QA campaign admission remain on hold. See the development roadmap and resume record in the source checkpoint. Current operational instructions will be added after the corresponding functionality is qualified.

## How this package connects to Proxmox VE

The SR-IOV pages and `pvesh` use the native node API at
`/nodes/{node}/toolkit/sriov/...`. Proxmox VE checks the login, API token
and privileges and forwards the call to the right node. The
`pve-toolkit-sriovd` service then receives the call on a Unix socket in
`/run/pve-toolkit-sriovd/` that only root can open. The service opens no
network port. Run `pve-toolkit-sriovd --help` for its options.

## State folder

Jobs, backups and recovery markers are kept in `/var/lib/pve-toolkit-sriov`.
The package creates this folder (owner root, mode 0700) when it is missing.
An existing folder is never changed: the install stops with a message when
it is a link or a file, belongs to another user, or can be written by group
or others.

If the folder is deleted later, the SR-IOV services do not create it again,
and `pve-toolkit-sriov-restore` fails with "Job parent directory
unavailable". Check why it was deleted, then create it again and start the
restore once:

```sh
install -d -m 0700 -o root -g root /var/lib/pve-toolkit-sriov
systemctl reset-failed pve-toolkit-sriov-restore
systemctl restart pve-toolkit-sriov-restore
```

`apt-get install --reinstall pve-toolkit-sriov` creates it as well.
