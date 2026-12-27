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

A path that could not be connected is tried again after a minute. The page **PVE Toolkit > Storage inventory** shows every path and the reason of the last failure. It also warns when nodes see different volumes behind the same storage. The attempts are in the system log: `journalctl -u 'pve-toolkit-storage-connect*'`.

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
