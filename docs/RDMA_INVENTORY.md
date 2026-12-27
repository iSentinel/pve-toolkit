# RDMA read-only inventory

`python3 tools/rdma_inventory.py` reads Linux sysfs (`/sys/class/infiniband` and `/sys/class/nvme`) with Python standard library only. It does not load modules, invoke external commands, discover targets, connect or disconnect, or write configuration. `--help` is supported; exit 0 means observation complete, exit 2 means one or more observations are unavailable or partial. Neither is a connectivity or hardware qualification verdict.

Report RDMA device port state and link layer; report NVMe controllers only when the transport attribute is explicitly `rdma`. Other transports are excluded. Missing attributes/classes are partial/unavailable rather than fabricated zeros. A local empty list is not cluster ownership proof. All results explicitly set `connectivity_verified`, `ownership_verified` and `apply_allowed` to false.

Live reference: on 2026-11-28 the PVE 9.3.1 host had no `/sys/class/infiniband` directory; `/sys/class/nvme` contained one PCIe controller. This is a read-only environment observation, not an RDMA acceptance test. Offline synthetic fixtures cover active/down/missing ports, explicit RDMA vs PCIe/TCP, missing transport, empty classes and bounded reads. Actual hardware tests, native ACL/REST integration, stable identity/ANA correlation and package dependency retirement remain necessary. Do not use this report to authorize a destructive or connection lifecycle operation.

## Run on Soft-RoCE, 2026-12-26

Checked in a disposable PVE 9.3.1 virtual machine with software RDMA (`rdma_rxe`) on an emulated Intel network card, its physical and its virtual functions. The NVMe target used a memory disk on the same node.

- PASS: without the class `infiniband` the report says "unavailable" and exits with 2; with modules but no devices the list is empty and the exit code is 0; the port states "4: ACTIVE" and "1: DOWN" and the NVMe controller states `live` and `connecting` are right.
- PASS: the RDMA table of the Performance page shows device, port, GID and driver, changes to DOWN when the link is cut and is empty after the devices are removed. Storage Inventory shows the connected NVMe over RDMA disk and, during the break, the failed path.
- Found and repaired: the reason "Link state is down or has not been verified" had no Russian translation.
- Seen in the kernel, not in the Toolkit: after the link of the physical function was cut and restored, the NVMe controller did not connect again within 30 seconds, and a new connection to the same port failed. A connection through another port worked. Cause, found on 2026-12-27: the software adapter (`rdma_rxe`) does not recover after its network port was switched off and on; its internal queue for new connections stays in an error state. Only cutting the cable does not cause this. It is a fault of the software adapter; a real adapter was not tested.
- NOT_RUN: a real RDMA adapter, InfiniBand, RDMA between two nodes, throughput of real hardware, and an RDMA measurement started from the page, because measurements between nodes are switched off.
