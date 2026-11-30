# Native storage provisioning — advisory design

The development baseline is Proxmox VE 9.3. The pure planning module
`tools/storage_provisioning.py` selects a native workflow category; it contains
no host commands, HTTP operations or disk writes. Its inputs are normalized,
untrusted claims and are not populated by a qualified live inventory adapter.
Even successful plans always have `apply_allowed: false`.

| Device and requested scope | Advisory decision |
| --- | --- |
| Local disk, single node, LVM / LVM-thin / ext4 / XFS | Native workflow review |
| SAN LUN, multiple nodes, shared LVM | Native shared LVM review |
| SAN LUN, one node, verified exclusive access, LVM | Native single-node review |
| Exclusive SAN LVM-thin or filesystem, ZFS or other types | Qualification review |
| Shared non-LVM, unknown identity/owner, used or signed device | Block |

Before native UI delegation, prove real cross-node device identity, usage,
signatures, attachment ownership, access scope and PVE ACL; re-read them before
any mutating action. Live SAN observation completeness is not ownership proof.
Reuse stock PVE dialogs and UPID task monitoring where supported. Never create a
second independent mutating path or fall back to an unqualified Linux command.
No live provisioning or destructive operation has been tested or authorized.

## strict advisory developer CLI

The planner accepts a single JSON object on standard input with exactly
`device` and `request` objects, matching the existing dataclass fields.
`python3 tools/storage_provisioning.py --help` describes the interface.
Input is limited to 64 KiB and 32 node names; duplicate keys, extra or missing
fields, invalid types and unsafe node identifiers are rejected. Unknown usage
and signature evidence is never converted into a negative observation.

Exit 0 means a native workflow recommendation was produced; exit 2 means
blocked, review required, or invalid input. Output always contains
`apply_allowed: false`, `evidence_authenticated: false`, and
`live_preflight_verified: false`. The CLI is an offline development tool, not a
DEB payload or an authenticated live preflight. No raw request data is echoed.
Native API evidence binding and browser/ACL qualification remain required.

## native device observation

`python3 tools/native_device_observation.py --node pve01 --device /dev/nvme0n1`
collects an exact device-path label from native `disks/list` and `san/luns`
GET responses. The local request includes partitions and skips SMART checks.
The output projects usage, GPT/mount observations, child partition count and
cached SAN path health. It never opens the device, echoes raw hardware IDs or
runs mutation commands. Missing, invalid, duplicate, partial and overlapping
observations remain distinct. An exact matching path is not a stable identity.

Installed PVE 9.3.1 schema was inspected: disks/list requires Sys.Audit on
root or node; san/luns requires node Sys.Audit or storage Datastore.Allocate.
Root pvesh reads confirmed one local disk and three partitions, with the disk
reported as partitioned and GPT set. SAN was empty in prior observations;
nonempty SAN and real non-root ACL remain unqualified. The observer itself
was tested offline, not deployed or executed against live devices.

Even an observed unused disk/LUN is not proof of absent signatures,
exclusive access, stable identity, or ownership. All verification and apply
flags remain false. Do not feed these observations into the advisory planner
as authenticated safety evidence. Exit 0 means the selected label was found
and both API responses were valid, not that a disk is eligible for creation.

## native observation to advisory preflight

`python3 tools/storage_preflight.py --node pve01 --device /dev/nvme0n1 --storage-type lvm`
combines the native device observation with the existing pure planner. This
single-node development CLI supports lvm, lvmthin, ext4, xfs and zfs requests;
it is not a custom storage editor or a shared-LUN identity matcher. The two
GET calls use the selected node and exact device label; no disk is opened.

Only adverse reported indicators are projected: reported usage, GPT/partition
presence, overlapping labels, incomplete or missing observations, and SAN path
health that is not optimal or is unknown. An apparently unused device is not
translated into verified absence of usage or signatures. Stable identity,
complete inventory, ownership, exclusivity, native workflow and ACL remain
unqualified. The existing planner receives conservative unknown evidence and
returns blocked. The output is explicitly unauthenticated; `apply_allowed` and
`live_preflight_verified` remain false. CLI exits 2 even when both native GET
calls succeed. No mutation route or DEB payload was added.

Eight offline cases use synthetic native responses and verify that the planner
is actually called with conservative inputs. The CLI has not been deployed or
run on live SAN hardware. Native observer response-size validation currently
occurs after subprocess capture; bounded streaming and strict duplicate-key
rejection remain future hardening tasks. Shared storage requires independent
stable identity evidence per node; never correlate device names across nodes.

### Bounded native response capture
All three Python observation clients use the same standard-library capture helper. Stdout is read in chunks with an 8 MiB limit and a monotonic 15-second command deadline; stderr is not collected. Failed commands are terminated in their isolated process group. Strict JSON rejects duplicate keys, invalid UTF-8 and non-finite numbers; top-level lists are limited to 4096 rows. Limits apply per request, not an entire cluster census. The storage CLI uses the packaged byte-identical helper. This is a resource/validation boundary, not an ACL or evidence authentication mechanism. Live behavior still requires qualification.

### Cross-node SAN identity observation
`python3 tools/san_identity_observation.py --node pve01 --device /dev/sda` reads only the native node list and SAN LUN inventory. On PVE 9.3.1 the installed schema and SAN implementation expose `wwid`, `size`, and a locally verified `by-id` link. The prototype requires all three, compares exact WWID and size (never the transient Linux device path), and accepts only the native `scsi-`, `nvme-`, or `dm-uuid-mpath-` link prefixes with the exact reported WWID. Invalid or duplicate labels/keys, missing LUNs, offline nodes and size mismatch remain non-matching observations. A single node is explicitly not a cluster match. The report omits raw identifiers and retains all admission and verification flags false. There is no guarantee against WWID collisions, stale data, cloned devices, or changes between requests; node scope is the observed cluster census, not verified storage membership. Not a package CLI or live hardware qualification.

### Positive usage and path-count evidence
The native SAN observer projects `used-by-storage`, `used-by-process`, and `used-by-guest` into reported/unknown/invalid flags only; identifiers are not emitted. A reported use is an adverse indicator even if cached usage reports unused. In particular, the guest field depends on VM.Audit, so its absence cannot prove absence of usage. The observer also classifies counts as inconsistent, below expected, not all active, no active paths, unknown, or counts matching. Matching counts never establish path health, identity, ownership, or exclusive access. All apply flags remain false. Actual least-privilege and multi-node testing is pending.
