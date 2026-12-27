# Storage over NVMe/RDMA and iSER

PVE 9.3.1 connects NVMe-oF over TCP only (`PVE::Storage::NVMeOFPlugin`), and its iSCSI type has no option for RDMA. The package pve-toolkit-storage adds two storage types through the plugin interface of PVE. No PVE file is patched. How to use them: README of the package.

## Parts

| File | Task |
| --- | --- |
| `PVE/Storage/Custom/PVEToolkitNVMeRDMA.pm` | Type `pvetk-nvme-rdma`, a subclass of the NVMe/TCP type of PVE |
| `PVE/Storage/Custom/PVEToolkitISER.pm` | Type `pvetk-iser`, experimental and off by default |
| `PVE/PVEToolkit/StoragePaths.pm` | Shared part: start of attempts, results, checks before a storage is added |
| `PVE/API2/PVEToolkit/StoragePaths.pm` | Read-only API `/nodes/{node}/toolkit/storage-paths` for the Storage inventory page |
| `pve-toolkit-storage-connect@.service` | One attempt for one storage |
| `pve-toolkit-storage-connect.service` | Connects all storages at boot, before `pve-ha-lrm` and `pve-guests`, for at most 90 seconds |
| `pve-toolkit-storage-iser` | Switches iSER on or off on a node |

## Decisions

- **An attempt runs in its own service.** An RDMA connection can hang in the kernel. In pvestatd or an API worker it would block the status of the whole node. A lock that the started command inherits prevents a second attempt while the first one still hangs.
- **An NVMe attempt ends after 10 seconds.** The kernel connects only one NVMe path of a node at a time, and an attempt on a dead path takes over a minute. Without the limit dead paths could use up the 90 seconds at boot before a working path is tried. Attempts of several storages wait for each other, so that the limit covers only the attempt itself. Trying the paths at the same time was tested and does not help.
- **The kernel is told never to give up** (`--ctrl-loss-tmo=-1`). It still forgets a path when the storage system refuses it or the RDMA device disappears. pvestatd asks every storage about every ten seconds; missing paths are connected again then, a failed one after a minute.
- **No content types.** The volumes are used through LVM. PVE checks the use of a volume only for its own types `iscsi` and `nvmeof`, so guest disks directly on our volumes would miss these checks.
- **The package must be on all nodes.** A node that does not know a storage type drops its storages when it writes `storage.cfg`. Every node publishes `/etc/pve/nodes/<node>/pve-toolkit-storage.json`; adding a storage is refused while one is missing, and the package cannot be removed while a storage uses it. The file also lists the volumes a node sees, so the page can compare the nodes.
- **PVE updates.** Files in `PVE/Storage/Custom` belong to this package and stay as they are. The daily check "PVE update matrix" installs the package and fails when a new PVE version does not accept the types.
- A PVE type `nvmeof` or `iscsi` for the same storage system is refused when our storage is added. PVE does not check the other direction.

## Checks on 2026-12-27

Virtual machines with emulated CPUs, two separate networks and software RDMA (`rdma_rxe`): one storage system (Linux target) and one PVE 9.3.1 node with kernel 7.0.14-34-pve and libpve-storage-perl 9.1.26. No real adapter, no switch, no second PVE node. The next section has the run on two nodes. Rows marked "kernel" ran on a small Linux system with the same kernel, without PVE.

| Check | Result |
| --- | --- |
| Add an NVMe/RDMA storage with two paths, volume group and shared LVM on it | PASS |
| One controller disconnected by hand | PASS, back in about 20 s |
| RDMA device of one path removed and added again | PASS, back within 70 s |
| Node restart | PASS, both paths and LVM ready before `pve-ha-lrm` and `pve-guests` |
| Node start without a storage network, network back after about 100 s | PASS, the start waited, then both paths were connected |
| Package removal refused while the storage is configured, and possible after it; reinstallation | PASS |
| Both types in the native Add dialog; paths and a loss on the Storage inventory page (Chromium, Russian) | PASS |
| Boot command while the storage never answers | PASS, it ended by itself with exit code 1 after 104 s on the slow emulated CPU (limit 90 s plus the last attempt) |
| iSER refused while switched off; two paths after switching it on; a closed session returns | PASS, the session returned in about 10 s |
| All NVMe/RDMA paths cut for 30 s (kernel) | PASS, no write error |
| All NVMe/RDMA paths cut for 10 min (kernel) | PASS, back within seconds; writes failed after about 130 s, as configured |
| Restart of the storage system with NVMe/RDMA (kernel) | PASS, both paths returned |
| All iSER paths cut for 30 s (kernel) | FAIL, kernel crash in 2 of 2 runs (`iscsi_verify_itt` called from `iser_task_rsp`) |
| One iSER path cut for 30 s (kernel) | FAIL, no crash, but the path gave errors for the 30 s observed after its return |
| The same cut with iSCSI over TCP (kernel) | PASS |
| Real adapters, InfiniBand, speed | NOT_RUN |

### Two lab nodes

Two PVE 9.3.1 nodes of a cluster and a separate storage system, all virtual machines with software RDMA. A test VM on a shared LVM wrote, read back and compared its blocks all the time. Losses were made by dropping the arriving traffic; unplugging a cable was not tried. The first four rows and the iSER row ran on commit 497093e, the others on 4300fe5.

| Check | Result |
| --- | --- |
| Adding refused while the second node has no package; with it, both paths up on both nodes | PASS, 2 s and 4 s |
| One path cut for 60 s | PASS, no write error, back in 3-4 s |
| Both paths cut for 30 s | PASS, no write error, back within 5 s |
| Both paths cut for 10 min and for 1 h | PASS, back within 6 s and 14 s; writes failed after about 129 s, as configured |
| iSER refused while switched off | PASS; iSER was not switched on |
| New package version installed while the storage is in use | PASS, no path loss, no pause in the VM |
| Restart of the storage system | PASS, back about 25 s after the command, writes paused 17-18 s |
| RDMA device removed for 60 s | PASS, back 4.5 s after its return |
| Node restart | PASS, paths ready before `pve-guests`, VM started by itself |
| Node start with the storage system off | PASS, waited 94 s; paths connected by themselves later. The VM has to be started by hand |
| Node start with one path cut | PASS, waited 93 s, then the VM started |
| Three live migrations and one offline | PASS |
| Page and dialog on both nodes; API answers 403 without rights | PASS |
| PVE packages installed again | PASS, `storage.cfg` unchanged, paths stayed connected |
| Package removal refused while the storage is configured and without quorum, possible after it | PASS |

In the first run of the storage system restart two blocks read as zeros. The probable cause is the test setup: a new preallocated file on the storage system and a VM that never flushed its writes. Two repeats on blocks written before had no bad block (7365 and 8925 blocks).

While all paths are lost, the storage status of the node takes about 15 s per request for the first two minutes, also for other storages, because the `vgs` command of PVE waits for the lost volume.

The run led to changes made after 4300fe5: a short limit for each attempt, a boot with a missing path no longer leaves the node "degraded", and the messages are clearer. A first version tried all paths at the same time (966c5df) and failed on the lab nodes: with the first path cut, the working path was not connected at boot and the VM did not start. The repeat of the affected cases on 7262b1c:

| Check | Result |
| --- | --- |
| Both paths cut for 30 s and for 3 min | PASS, back within 6 s; writes failed after about 128 s, as configured |
| Node restart with the first listed path cut | PASS, the working path connected after 13 s, the VM started by itself, the cut path returned by itself |
| Node restart with two dead portals listed before the working one | PASS, connected after 25 s, the VM started by itself |
| Node restart with a dead storage beside a working one | PASS, the working one had both paths after 25 s |
| Time of a normal connection attempt (limit 10 s) | about 50 ms |
| Package removal refused while the storage is configured, possible after it | PASS |

Two effects are intended: while any path is missing, the boot waits the full 90 seconds, also when another path works; and the service of a storage stays "failed", and with it the node "degraded", as long as one of its paths cannot be connected.

It is not known whether iSER or the software adapter causes the crash. iSER stays experimental until at least 20 losses in a row pass on a real adapter.
