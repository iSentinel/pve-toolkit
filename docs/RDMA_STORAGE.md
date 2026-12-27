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
- **The kernel is told never to give up** (`--ctrl-loss-tmo=-1`). It still forgets a path when the storage system refuses it or the RDMA device disappears. pvestatd asks every storage about every ten seconds; missing paths are connected again then, a failed one after a minute.
- **No content types.** The volumes are used through LVM. PVE checks the use of a volume only for its own types `iscsi` and `nvmeof`, so guest disks directly on our volumes would miss these checks.
- **The package must be on all nodes.** A node that does not know a storage type drops its storages when it writes `storage.cfg`. Every node publishes `/etc/pve/nodes/<node>/pve-toolkit-storage.json`; adding a storage is refused while one is missing, and the package cannot be removed while a storage uses it. The file also lists the volumes a node sees, so the page can compare the nodes.
- **PVE updates.** Files in `PVE/Storage/Custom` belong to this package and stay as they are. The daily check "PVE update matrix" installs the package and fails when a new PVE version does not accept the types.
- A PVE type `nvmeof` or `iscsi` for the same storage system is refused when our storage is added. PVE does not check the other direction.

## Checks on 2026-12-27

Virtual machines with emulated CPUs, two separate networks and software RDMA (`rdma_rxe`): one storage system (Linux target) and one PVE 9.3.1 node with kernel 7.0.14-34-pve and libpve-storage-perl 9.1.26. No real adapter, no switch, no second PVE node. Rows marked "kernel" ran on a small Linux system with the same kernel, without PVE.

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
| Several nodes, a virtual machine on the volume during a loss, real adapters, InfiniBand, speed | NOT_RUN |

It is not known whether iSER or the software adapter causes the crash. iSER stays experimental until at least 20 losses in a row pass on a real adapter.
