# PVE Toolkit — README

Private development checkpoint, target 0.1.0. Historical product-specific instructions are retired and retained in the preceding private checkpoint only. Do not use them for installation, removal, recovery or qualification.

The current baseline is Proxmox VE 9.3. Use native SAN inventory, storage and task workflows for supported operations. Toolkit-specific extensions require independent compatibility, ownership and permission checks.

The five standard packages may be installed and removed on lab nodes; they are not qualified for production use. Publication, the optional QA package and QA campaign admission remain on hold. See the development roadmap and resume record in the source checkpoint. Current operational instructions will be added after the corresponding functionality is qualified.

## How this package connects to Proxmox VE

The SR-IOV pages and `pvesh` use the native node API at
`/nodes/{node}/toolkit/sriov/...`. Proxmox VE checks the login, API token
and privileges and forwards the call to the right node. The
`pve-toolkit-sriovd` service then receives the call on a Unix socket in
`/run/pve-toolkit-sriovd/` that only root can open. The service opens no
network port. Run `pve-toolkit-sriovd --help` for its options.

## Boot restore and guest start

At boot, `pve-toolkit-sriov-restore.service` runs
`pve-toolkit-sriovctl restore` once to bring back the saved Virtual
Functions. Proxmox VE starts guests only after this service has finished:
`pve-guests` (guests with "Start at boot") and `pve-ha-lrm` (HA-managed
guests) both wait for it. The wait is limited to 10 minutes. After that
the restore is stopped, the service is marked failed and the restore
record stays for review. If the restore is stuck inside the kernel and
cannot be stopped, systemd still gives up after about 3 more minutes
and lets guests start; the stuck process may remain until reboot.

This is start order only. When the restore fails or is stopped, guests
still start. A guest that uses a missing Virtual Function then fails to
start in Proxmox VE; other guests are not affected. Check the result with:

```sh
systemctl status pve-toolkit-sriov-restore
journalctl -b -u pve-toolkit-sriov-restore
```

Guests started by hand during boot, before the restore has finished, do
not wait.

## When the boot restore or a change fails

An adapter that is missing, or that cannot be changed because a running VM
uses it, is reported and skipped. The other adapters are still restored, and
later changes stay possible.

When a change was interrupted half way, for example by a power cut, its note
stays on the node. New changes are then refused with "SR-IOV publication
requires independent review". Look at the node first; this changes nothing:

```sh
pve-toolkit-sriovctl recovery
journalctl -b -u pve-toolkit-sriov-restore
```

Compare the adapters with their saved settings. Then, as root, allow changes
again and repeat the restore:

```sh
pve-toolkit-sriovctl recovery --release --confirm
systemctl restart pve-toolkit-sriov-restore
```

The command releases only notes of the boot restore and of
`pve-toolkit-sriovctl apply`. It refuses while a job of the web interface or
a backup restore has no confirmed result.

An adapter that was removed for good fails at every boot until its saved
settings are removed too. The command refuses when the adapter is present:

```sh
pve-toolkit-sriovctl forget 02:00.0 --confirm
```

Changes made with the command are recorded in the journal:

```sh
journalctl -t pve-toolkit-sriovctl
```

## State folder

Jobs, backups and recovery markers are kept in `/var/lib/pve-toolkit-sriov`.
The folder holds a file `state-id` with a random identifier. The same
identifier is kept in a marker file outside the folder,
`/etc/pve-toolkit/sriov-state.json`. Package removal, purge and SR-IOV
backup restore do not touch the marker.

The package creates the folder (owner root, mode 0700) and the marker only
on a clean first install: there is no folder (not even an empty one), no
marker and nothing in `/etc/pve-toolkit-sriov`. While it does this, it
keeps a record `/etc/pve-toolkit/sriov-state.pending` with the new
identifier and the kind of setup. A first install that was stopped half
way is finished by the next install with the same identifier. An
adoption that was stopped half way is finished only by running
`state --adopt --confirm` again. A damaged record is never replaced
automatically: check it and remove it by hand. In every other case the
install changes nothing.
The install stops with a message when the folder is a link or a file,
belongs to another user, or can be written by group or others. After you
fix the folder, finish the stopped install with
`apt-get install ./pve-toolkit-sriov_*.deb` or `dpkg --configure -a`;
`apt-get reinstall` fails on a half-configured package.

Restore, `apply` and new SR-IOV jobs run only when the folder and the
marker match. They refuse with "SR-IOV state folder needs review" when:

- the node was upgraded from a release that did not set up the folder,
  and earlier settings or data exist;
- the folder was deleted or replaced after it was set up;
- the folder exists without a marker, even when it is empty;
- the marker or `state-id` is missing, unreadable, not a plain file
  owned by root, writable by others, or does not hold a valid identifier.

Limit: the check proves that the folder is the one this package set up.
It does not notice when single files inside the folder (for example one
job receipt) were deleted.

This refusal is on purpose: retained jobs, backups and recovery markers
may be lost, and the outcome of earlier changes is unknown. Reinstalling
the package or rebooting does not clear it.

Check the state at any time; this changes nothing and always exits with
code 0, so read the `state` field (`initialized`, `clean`, `review` or
`unsafe`):

```sh
pve-toolkit-sriovctl state
```

To recover, first look at the node without changing anything:

```sh
journalctl -b -u pve-toolkit-sriov-restore
pve-toolkit-sriovctl status
pve-toolkit-sriovctl preflight
```

Find out why the folder was lost and bring back its contents from a backup
when there is one. Compare the VF state that `status` shows with the
expected configuration. Only after this review record your decision as
root:

```sh
pve-toolkit-sriovctl state --adopt --confirm
```

This creates a missing folder and writes a new identifier and marker. It
does not run a restore; decide separately whether a restore should run.
Guest start checks are separate and are not changed by this command.
