# PVE Toolkit — README

The current baseline is Proxmox VE 9.3. Use native SAN inventory, storage and task workflows for supported operations. Toolkit-specific extensions require independent compatibility, ownership and permission checks.

PVE Toolkit 0.1.0 is the first public version. It is not qualified for production use: install it on lab nodes only. The QA package is internal and is not published. ROADMAP.md in the source repository says what was tested and what was not.

## Storage inventory: connection states

The page **PVE Toolkit > Storage inventory** of a node only reads. Next to the number of volumes, NVMe-oF controllers and iSCSI targets it shows how many are in each state, as PVE reports it:

| Shown | Meaning | Status |
| --- | --- | --- |
| Connected, OK | The connection or volume works. | Observed |
| Not connected | The iSCSI target is known to the node, but there is no session. | Observed |
| State not reported | PVE lists the volume without a state, so it may or may not work. | Observed |
| Connecting, Reconnecting, Disconnecting | The connection is being set up, restored or closed. | Warning |
| No volumes | The target is connected but offers no volume. Check the export on the target. | Warning |
| Degraded | Some paths to the volume do not work. | Warning |
| Unknown | PVE reported a state that this version does not know. | Warning |
| No answer | The node did not answer in time or reported an internal error, so the state is not known. A lost connection can be the reason, because storage commands of the node wait for it. | Unavailable, coloured |
| — | PVE refused the request, for example because the user has no permission. | Unavailable |
| Failed | The connection or volume does not work. | Failed |

An enabled storage that is not active on the node is a warning too. The page does not refresh by itself: press **Refresh** to see the current state. It does not name the target with the problem; use the native SAN views of PVE for that.

## Compare storage across nodes

In **Storage inventory**, click **All nodes**. The table groups visible nodes
by storage ID and type. **Refresh** returns to the single-node inventory.
This action only reads data. It does not discover targets, activate storage,
start services or write to the cluster file system.

- **Plugin** reports registration on the node. It does not test a connection
  or run the storage plugin. A node that cannot report a type, including a
  node with an older Toolkit, cannot establish that the plugin is absent.
- For ordinary pools, the source is the cluster resource report.
  Availability, capacity and usage are the values PVE last reported per node.
  Shared values are shown separately, never added together. Missing or
  filtered entries are **Not seen**. This view does not test I/O.
- For native NVMe/TCP and Toolkit NVMe/RDMA, the denominator counts configured
  addresses and ports. For native iSCSI the table counts logged-in sessions
  among the observed software TCP sessions for the target. It does not count
  the discovery address as a session. For iSER the denominator counts observed
  and saved iSER portals. iSER stays experimental and disabled by default.
  A fully disconnected target cannot contribute a volume identity.
- **WWID · OK** means at least two assigned nodes reported the same nonempty
  set of world wide identifiers for this storage and target, and all assigned
  nodes supplied usable evidence. A path can still be degraded. When sets
  differ, each row names the peers with a different set. No majority is
  assumed to be correct. **Not verified** means the comparison is incomplete.
  Check the status of every node before investigating the storage system.
- **Namespace / LUN**, **Size** and **Block / Format** are compared separately
  for identical WWID sets. Each namespace ID or LUN number, size in sectors
  and pair of logical/physical block sizes stays associated with its WWID.
  For example, `LUN 0 · 4.0 MiB · 512/4096 B` has 512-byte logical blocks
  and 4096-byte physical blocks. The preview shows up to four volumes.
  Up to 256 volumes are compared for layout. Larger sets can still be checked
  for WWID equality up to 4096 entries. A missing layout field cannot prove
  agreement. Multiple sessions reaching the same LUN do not add capacity.

The explicit `compare=1` request on `storage-paths` requires the existing
node permission and filters storage by `Datastore.Audit`. It sends a
target-bound fingerprint instead of the individual WWIDs. The page ignores
the saved peer lists from the ordinary inventory. Missing permissions,
older packages, empty volume lists, mixed NVMe transports on the same NQN
and path changes during enumeration can prevent verification.

The browser checks storage revisions and node membership again before
displaying results. A changed scope invalidates the comparison. Read limits
are 64 nodes, 4096 storage and node combinations, four concurrent requests
and 45 seconds overall. This is an observation across separate reads.
It does not qualify an array or authorize maintenance. Hardware iSCSI offload,
userspace iSCSI and Fibre Channel require separate evidence.

## Multipath on one node

Choose **Multipath** in **Storage inventory** for a fresh, passive check
of enabled SAN connections assigned to that node. The page confirms the
visible configuration and node state again before displaying the rows.

- NVMe/TCP and NVMe/RDMA show live, waiting and missing connections
  against configured paths. Each namespace uses its NSID and WWID to
  match hidden controller disks. The kernel ANA state distinguishes
  optimized, non-optimized, changing and inaccessible paths.
- iSCSI and iSER show observed paths. The number of sessions does not
  establish the expected path count. ALUA details require a single DM
  multipath holder with exactly the attributed SCSI devices as slaves.
  A different holder, additional legs, a missing handler or unreadable
  access state cannot confirm optimized access.
- **DM members / expected** compares the number of verified map legs
  with the explicit PVE path count for that LUN on this node. A shortfall
  is a warning even when all visible paths are optimized. The configured
  `no_path_retry` value is a retry count, `queue` or `fail`. It does not
  establish the policy currently applied by multipathd. Both settings
  require Sys.Audit on / as well as visibility of the storage. The worker
  checks up to 4,096 explicit entries twice and discards changed policy.
- **SCSI command timeout** shows the minimum and maximum in seconds
  across the verified DM legs and the number of usable readings. These
  kernel timers differ from the session recovery timeout. Unstable
  timers do not invalidate independent ALUA evidence.
- An NVMe namespace shows the kernel I/O policy when its subsystem NQN
  matches. The timeout rows summarize controller loss, fast I/O fail and
  reconnect delay for live controllers. For iSCSI and iSER the recovery
  timer covers live sessions of the matching target and transport.
  Samples are anonymous and independent of the portal display order.
- Durations are in seconds. **Off** is distinct from zero or an unreadable
  setting. The worker samples up to 64 controllers or sessions twice.
  Unstable samples are discarded. The view shows verification counts,
  flags differing values and displays up to four distinct values per
  timer. A timing difference alone does not invalidate a volume identity.
- **Active** counts only optimized and non-optimized paths in the
  per-volume sample. Standby, unavailable, changing and unknown paths
  are separate. A pair of connected sessions or controllers cannot
  establish redundancy. Check independent NICs, routes and switches.
- The worker compares two samples. Changing evidence is discarded.
  Limits per storage are 256 volumes, 2,048 candidate path associations
  and 64 legs per volume. Larger or older reports can lack path details.
  The page displays at most 4,096 rows. Names of kernel devices, DM
  identifiers, portals and WWIDs are omitted from this view.

No scan, device activation, multipath daemon command, I/O test or tuning
is performed. A state reported by the kernel cannot prove I/O success.
DM checker, selector, effective queueing, failback and shared physical
failure domains still need independent checks.

## Configuration advisor

Choose **Configuration advisor** in Storage inventory for a fresh read
with the same permissions, limits and final revision check as **All nodes**.
The first row counts affected storage and node pairs. Critical findings
come first. Each row shows the observed values and a suggested check.
Use **Open native Storage** to inspect the configuration in Datacenter.

- Compare active assignments on the same node for identical directory,
  Btrfs, volume group, thin pool, ZFS pool, NFS, CIFS and PBS settings.
  Matching iSCSI targets across TCP and iSER or matching NVMe subsystem
  names across TCP and RDMA also merit review. A match is a possible alias.
  It cannot establish that two IDs own the same data. Only a visible
  peer ID is shown. The check never resolves paths, hostnames or exports.
- Check assigned node availability, plugin registration, reported space
  (warning at 85%, critical at 95%), path loss, a single live path,
  missing volumes and differences in identity, addressing or block format.
  Two live connections alone cannot establish independent failure domains.
- Coverage is always **Partial**, including a zero count. Disabled and
  unassigned pairs are excluded. Missing reports and restricted reads can
  hide problems. Pool utilization cannot establish thin metadata health.
  Backup readiness, snapshots, MTU and active consumers require other checks.

## Inspect storage references of VMs and containers

Select a node, open **PVE Toolkit > Storage inventory** and click **Inspect visible guests**.
The **Guests** group appears above the SAN observations. It shows each visible storage
ID alongside the guest type, numeric ID, last reported state and disk slots. For
example, a stopped VM can reference the same storage through both `scsi0` and
`efidisk0`. An `unused0` entry still references a volume. A row shows a
configuration reference and says nothing about active I/O.

The check reads current QEMU and LXC configurations with the signed-in user's
permissions. It includes stopped guests and templates on the selected node.
It matches standard VM disks, ISO media, EFI, TPM, saved state, CT root disks,
storage-backed mount points and unused slots. The table omits guest names,
volume paths, raw configuration values and storage IDs outside the visible list.

- Opening the page and pressing **Refresh** only load storage observations.
  **Refresh** also clears guest results and stops scheduling guest reads.
- The optional check reads up to 128 visible guests in ascending ID order,
  at most four at a time. The guest phase has a 45-second deadline. A timeout
  discards the batch. Individual read failures are counted without naming the
  affected guests.
- The page checks guest visibility and node placement again before showing
  results. It drops guests that disappeared, moved or changed type. If the
  final list cannot be read, it discards the results.

**Partial** applies even when every listed configuration was readable.
The list can be filtered by permissions and the reads are not an atomic snapshot.
Other nodes, pending changes, snapshots, arbitrary QEMU arguments, host paths
and indirect dependencies are outside this check. An empty result cannot
establish that a storage is safe to disconnect or remove.

## Disk dependencies of one guest

In **Storage inventory**, choose **Disk dependencies** and enter the ID of
a visible VM or container on this node. Running and stopped guests use the
same read-only procedure. **Refresh** returns to the node overview.

- Current slots, pending references and removals are separate. Storage IDs
  come from the visible configuration. For LVM the arrow follows an explicit
  base volume on a visible connection. Host paths and hidden references stay
  unverified. A shared VG name alone cannot identify a transport.
- The snapshot counter shows how many configurations were read out of the
  total listed. Only the newest 16 are considered. Busy or unreadable entries
  leave gaps. The detail groups use an ordinal and UTC time. Snapshot names,
  volume IDs and host paths are omitted. An unavailable list is unverified.
- At most four GETs run together. Each has an eight-second timeout and the
  whole observation has 45 seconds. The page checks guest placement, guest
  revision and visible storage again before showing data. A changed scope,
  denial of required guest or storage data, or expiry clears the result.

### Guest services

The trace checks the selected guest twice in the HA service list and
the replication configuration. It matches the exact VM or CT service
and counts enabled, disabled and removal-pending jobs separately. A job
being removed is counted only once. The HA service may report another
node or a recovery state. Other guests, comments and targets are omitted.
A permission failure, malformed response or changed dependency makes
only that optional service unverified. No visible entry is not proof
that a guest has no dependencies.

The two sources are GET /cluster/ha/status/current and GET /cluster/replication.
The second lists visible configuration. The node replication status handler
can reconcile placement, so this check avoids it. It does not check the
last sync, destination capacity or which volumes a job replicated. Explicit
replication and backup exclusions on visible disk references are shown.
A missing exclusion does not establish that a disk was copied.

Coverage is always partial. These references do not establish a complete
path to a physical LUN or namespace, account for all host consumers and
jobs, or establish that a disk is safe to remove.

## Connect storage over RDMA

PVE itself connects NVMe over TCP and iSCSI over TCP. This package adds two storage types that use an RDMA network, for example RoCE (RDMA over Ethernet):

| Type in **Datacenter > Storage > Add** | What it connects | State |
| --- | --- | --- |
| NVMe/RDMA (PVE Toolkit) | An NVMe subsystem over one or more RDMA networks | Tested with software RDMA in virtual machines; no real adapter tested |
| iSER, experimental (PVE Toolkit) | An iSCSI target over RDMA | Experimental, switched off by default: **the node can crash when the storage network is lost** |

### Before you start

1. Install this package on **every** node of the cluster, also on nodes that do not use the storage. A node without it does not know the storage type and drops the storage from the cluster configuration at its next change. Adding a storage is refused while a node lacks the package. Install the package on a new node before you create or change a storage there.
2. Every node needs an RDMA adapter with its driver and an address in the storage network. `pve-toolkit-rdma-inventory` shows the RDMA devices of a node.
3. Allow the host NQN (`/etc/nvme/hostnqn`) or the initiator name (`/etc/iscsi/initiatorname.iscsi`) of every node on the storage system.
4. The packages `nvme-cli` and `open-iscsi` must be installed. For iSER with more than one path also set up multipath in PVE.

### Add an NVMe/RDMA storage

Use **Datacenter > Storage > Add**, or the command line. List every path in `--portals`:

```
pvesm add pvetk-nvme-rdma san1 --subsysnqn nqn.2026-01.invalid.example:san1 \
    --portals 192.0.2.10,198.51.100.10
```

The storage only connects the volumes and holds no files or disks itself. Put a shared LVM on the volume once, on one node, and add it for the whole cluster. **`vgcreate` deletes the data on the volume.** Check the name first:

```
nvme list-subsys
vgcreate vg_san1 /dev/disk/by-id/nvme-uuid.<volume id>
pvesm add lvm san1-lvm --vgname vg_san1 --shared 1 --content images,rootdir
```

### What happens when the connection is lost

| Event | What happens |
| --- | --- |
| One path is lost | The other path goes on. The lost path comes back by itself. |
| All paths are lost for a short time | Reads and writes wait and go on when a path is back. |
| All paths are lost for longer than **Fail I/O After** (120 seconds by default) | Reads and writes fail, and virtual machines see disk errors. The connection itself still comes back by itself after any time. A longer value or -1 makes virtual machines wait instead. |
| The storage system restarts, or the RDMA adapter disappears and returns | The paths are connected again by the status check of PVE, within about a minute. |
| The node restarts | All paths are connected before virtual machines start. The node waits at most 90 seconds for them; then it starts the virtual machines in any case and keeps trying. A virtual machine whose disk was still missing has to be started by hand later. |

A path that could not be connected is tried again after a minute. The page **PVE Toolkit > Storage inventory** shows every path and the reason of the last failure. Its peer warnings use last-published data that can be stale. Use **All nodes** for a fresh comparison. The attempts are in the system log: `journalctl -u 'pve-toolkit-storage-connect*'`.

### iSER

In tests the kernel of the node crashed after all iSER paths were lost for 30 seconds, twice out of two attempts. With one lost path the node kept running, but that path gave errors although it was reported as connected. The tests used software RDMA; a real adapter was not tested. Use NVMe/RDMA when the storage system offers it.

To try iSER anyway, switch it on for each node that uses it:

```
pve-toolkit-storage-iser enable --confirm
pvesm add pvetk-iser san2 --target iqn.2026-01.invalid.example:san2 --portal 192.0.2.10
```

The other portals of the target are found automatically. `pve-toolkit-storage-iser disable` stops new connections; existing ones stay until the node restarts.

### Remove a storage or the package

Remove the LVM storage first and then the RDMA storage in **Datacenter > Storage**. The data stays on the volume. Like the types of PVE, the paths stay connected until the node restarts or you disconnect them. The package cannot be removed while a storage of these types is configured, or while the cluster configuration cannot be read or changed (no quorum, or `pve-cluster` does not run). Version 0.1.0 does not know these types either: remove the storages before you go back to it.

Not included: NVMe passwords and encryption, and starting a node from such a volume.
