# PVE Toolkit — README

The current baseline is Proxmox VE 9.3. Use native SAN inventory, storage and task workflows for supported operations. Toolkit-specific extensions require independent compatibility, ownership and permission checks.

Before you restart a node or switch it off, open its page **Maintenance check**: operations/maintenance-check.md in this folder explains it.

The page **Disk health** of a node shows how its local disks change over time: operations/disk-health.md.

The source code is at https://github.com/iSentinel/pve-toolkit. How to find the source of an installed version: docs/SOURCE_AND_RIGHTS.md in that repository. The licence is AGPL-3.0-or-later; its text is in the file AGPL-3 in this folder.

PVE Toolkit 0.1.0 is the first public version. It is not qualified for production use: install it on lab nodes only. The QA package is internal and is not published. ROADMAP.md in the source repository says what was tested and what was not.

## VM Manager

Select a QEMU VM or template in the PVE tree and open **VM Manager**.
The entry needs VM.Audit. It reads this one guest directly, even if the
Storage inventory's optional guest scan did not include it. No VM
configuration, storage or device is changed.

- **Current** uses the current configuration. **After pending changes**
  shows the normal PVE configuration for changed slots. A dash can mean
  no proposed value. The details distinguish a deletion, a forced deletion
  and a pending edit. Unlisted settings count toward the pending total.
- Runtime and the running machine and QEMU versions come from the status
  endpoint. Configuration alone cannot show which options are active.
  Memory is in MiB. PCI mappings and direct host devices are distinct.
  A host PCI assignment alone cannot identify a virtual function.
- Disk rows show only storage IDs visible in both storage reads.
  Hidden IDs, local paths and ambiguous references stay unverified.
  Two values may look identical if only the volume or options changed.
  The view omits paths, guest names, command lines and credentials.
- Package versions use installed versions from the node, which require
  Sys.Audit. VM permissions are reported for this VM. A local grant with
  propagation disabled still applies. Neither permissions nor package
  versions establish feature compatibility or authorize an operation.
- **Virtual NVMe** and **SR-IOV** open the existing VM pages when their
  menu entries are present. Their guards and permissions still apply.
  Custom QEMU arguments are never treated as proof of an NVMe device.

Refresh starts a new observation. Up to four requests run together with
an eight-second request timeout and a 45-second batch deadline. A change
of VM revision or conflicting projected settings discards the observation.
A failed storage recheck hides the storage IDs. Expired results are cleared.
To evaluate a different host, use the destination preview below. To plan a new guest,
open the node-level planner. Creation remains separate work.

### Inspect devices

Click **Inspect devices** for a fresh inventory with two extra GETs to
the Virtual NVMe layout and the VM's SR-IOV page. Opening VM Manager
and using **Refresh** skip these provider requests.

- A normal disk shows the visible storage type and any explicit LVM
  connection. SAN storage alone says nothing about the guest controller.
- Virtual NVMe shows each reported namespace, logical and physical block
  sizes when available, and warnings for an unlinked namespace, a missing
  path or an operation lock. Its current unused slot must name the exact
  volume from the layout on visible storage. A match does not test I/O.
- SR-IOV counts reported and assigned VFs. The PF number is the position
  in this response. The VF index comes from the adapter. Only VFs reported
  for the selected VM have detail rows. A single direct hostpci address
  can match or disagree. Mappings and groups stay unverified. Conflicting
  ownership is flagged without displaying the other owners. Other PCI
  devices remain unclassified, including possible physical controllers.

Each provider is checked against the selected VM and observed run state.
Missing, denied, malformed or inconsistent answers leave that section
unverified or unavailable. Device details describe current observations.
Check pending edits before drawing conclusions. The view never changes a
VF assignment, edits QEMU arguments or releases a recovery lock.

### Preview CPU and memory

In **VM Manager**, choose **Preview CPU and memory**. Enter sockets,
cores per socket or memory in MiB and click **Preview**. Leave other
fields blank. The form accepts positive whole numbers, with at least
16 MiB for memory. These are input checks only. The installed schema,
host limits and available resources still need verification.

The grid compares current PVE settings, pending edits and the local
proposal. A dash means no explicit value in that column. For a CPU
change it also compares sockets times cores. A missing factor defaults
to one, while a legacy smp setting makes the calculation unverified.
The proposal contains numbers only and stays in this browser. Nested
memory options and unrecognized properties are never rewritten.

- Pending changes anywhere on the VM, including a disk change, block the
  plan. The preview keeps the pending value visible even if it differs
  from the proposal. Resolve pending changes in PVE and preview again.
- A lock, template, vcpus above the proposed capacity or a balloon target
  above the proposed RAM also blocks the plan. Review NUMA bindings, huge
  pages, permissions and custom arguments when indicated.
- For a running VM, budget a shutdown for CPU topology changes or memory
  reduction. This is planning advice. Hotplug, migration, snapshots,
  cloning, backup and restore compatibility remain unverified. All
  existing Virtual NVMe guards stay in effect.
- The preview samples HA and replication configuration twice, as in
  Storage inventory. These are guest-wide dependencies. A job does not
  confirm disk coverage or a successful sync.

Preview uses 14 GET requests in the normal case, with the same concurrency
limit and deadline as inventory. A change of guest revision, runtime state
or runtime lock invalidates the result. Refresh, expiry and switching to
device inspection remove the proposal. There is no Apply action.

### Check a destination

In **Preview CPU and memory**, optionally enter the exact name of a
different cluster node. For a check with the existing settings, leave all
numeric fields blank. If memory has a pending value, the comparison uses
that value unless a proposal supplies a different size. Pending edits
continue to block the plan. The native check always concerns the existing VM.

- Only a visible online destination is contacted. A second node list
  checks its state and membership before display. The view compares
  virtual CPU capacity with host threads and requested memory with total
  minus used memory. A current shortfall can change. A request larger than
  physical RAM blocks this plan. CPU model, overcommit and actual CPU
  placement require separate checks.
- The native GET of migration preconditions requires VM.Migrate. Look for
  storage, mapping, identity and HA restrictions. A listed node still
  requires checks for local resources, disk copying and device support.
  A denied request leaves this result unverified.
- Visible current and pending disk references are checked against target
  placement, plugin registration and reported storage availability. For
  a SAN store or explicit LVM base, both nodes supply fresh path and
  volume observations. A different WWID set, NSID or LUN mapping, geometry
  or loss of all observed paths blocks the plan. A match concerns a
  target's volumes collectively. It cannot establish the physical extent
  of a VM disk. Open **Storage inventory > Multipath** on each node for
  details. Older workers may lack per-volume evidence.
- The check adds up to seven GETs to the normal preview. It cannot approve
  migration, reserve capacity, change configuration or run a migration.

### Read the destination NUMA budget

The destination preview uses GET `/nodes/{node}/toolkit/numa-memory`
with Sys.Audit on that node. The request contains no guest or proposal
data. The response reports up to 128 host NUMA nodes, supported page
sizes, stable total and free page counts, and observed PCI virtual
functions by node. It omits PCI addresses. Missing permission, an older
worker or a response from the wrong node leaves the result unverified.
An unplaced VF or a changed PCI inventory invalidates the VF counts.
They cannot identify the VM's device, ownership or assignment eligibility.

For static huge pages, the preview splits memory evenly across sockets
by default. With explicit `numaN` entries it requires a single host node
per guest domain and compares their memory sum with the preview. The
`any` mode selects 1 GiB pages for each aligned guest chunk if the host
supports them. Other chunks use 2 MiB pages when supported. Demands of
the same size on the same host node are added before comparison. Memory
hotplug and complex bindings require separate sizing.

For example, a 6 GiB demand on NUMA 1 with three free 1 GiB pages shows
a 3,072 MiB shortfall even if NUMA 0 has room. Review the binding, host
or page size. Free counters can include reservations, and PVE may allocate
pages at start. No pages are reserved and a shortfall alone does not
block the preview. A missing required node, unsupported page size or
inconsistent static memory layout blocks the proposal.

## Plan a new VM on one node

Select a node, then **PVE Toolkit → VM creation planner → Plan a new VM**.
No existing guest is needed. Pick General Linux, Windows 11, Storage QA
or Low latency and click **Load suggestions**. Edit the suggested hardware
and enter the exact storage ID, optional resource pool and network bridge.
Leave VMID empty to ask PVE for a suggestion. A blank bridge means that
no NIC is planned. A VLAN tag requires a bridge.

Choose **Preview** to see the proposed platform, CPU, memory, NUMA,
huge pages, VirtIO SCSI controller and first disk. The Windows 11 preset
checks its own conservative minimums of two vCPUs, 4 GiB RAM, a 64 GiB
disk, OVMF, Secure Boot and TPM 2.0. Check machine version, CPU flags,
drivers and enrolled keys separately. A conflicting profile is marked
**Blocked**. **Review** always requires further checks.

- The native next-ID GET checks the candidate again before display. No
  ID is reserved. A collision or rejection blocks this plan. A failed
  read cannot confirm that the ID is free.
- The planner checks the selected node twice and hides storage evidence
  on a changed or denied storage inventory. It checks visible pool,
  bridge and permission records. VM.Allocate and Datastore.AllocateSpace
  alone cannot authorize a complete VM configuration.
- Disk sizing compares the new disk with reported free space on that
  node. It excludes EFI and TPM space, thin metadata and reservations.
  A visible explicit LVM base adds a passive SAN path check.
- The browser uses at most four concurrent GETs and a 45-second
  deadline. VMID and ACL paths are queried by identifier. No proposed
  hardware settings, device assignments, credentials or MACs are sent.
  **Refresh** repeats the checks. **Clear plan**, expiry after five
  minutes or closing the page discards the in-memory proposal.

This first stage covers one node. It does not select installation media,
resolve PCI mappings, define boot order or send a create request. Use
native PVE for actual operations.
