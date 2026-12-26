# Stage 96B-G1 — native SAN observation stability (initial review)

## Lab run with two paths, 2026-12-26

Two PVE 9.3.1 lab nodes, the same two target VMs, and every volume offered over
two separate networks. PVE itself managed the paths: iSCSI storages with
`managed-multipath`, NVMe-oF storages with two portals. Toolkit packages were
built from e6cda01 or a later commit of `stage96bb3`. A path was cut with a
firewall rule on the node, once also by switching its network link off.

| Case | Observed | Verdict |
| --- | --- | --- |
| Both paths up, all four volumes, both nodes | data written on one node reads the same on the other; PVE says optimal, 2 of 2 | PASS |
| One path lost | no I/O error. If the used path is cut, I/O waits 9 to 15 s; if the other one is cut, not at all | PASS |
| Both paths lost for 30 s | kernel iSCSI target and both NVMe volumes: I/O waits 32 to 41 s, no error | PASS |
| The same, SPDK iSCSI target | I/O errors after 15.5 s, because multipath does not queue for this volume by default; it recovers by itself | REVIEW, a setting of multipath |
| Reboot of each target VM | both paths return by themselves. The SPDK iSCSI volume has I/O errors during the reboot, as above | PASS |
| NVMe path set to non-optimized, then inaccessible (kernel target) | optimal 2 of 2, then degraded 1 of 2 | PASS |
| Running test VM with its disk on LVM over multipath (kernel iSCSI target) | no I/O error in any case | PASS |
| Non-root users and a token with fewer rights | no extra access; the guest that uses a volume is hidden without `VM.Audit` | PASS |
| Storage inventory page, `tools/native_san.py`, other SAN tools | match `multipath` and `nvme` in every state, "No answer" is marked | PASS |
| `tools/native_san.py`: volume used by a running VM | said `usage: unused`, as PVE does, and left out that PVE names the VM | fixed: new field `use-reported` |
| Overview, "Requires attention" | lost paths were not listed; healthy iSCSI and NVMe-oF storages gave a warning, because PVE reports the size 0 for them | FAIL, fixed, repeat PASS, see below |
| `pve-toolkit-doctor` | says OK with lost paths: it has no such check. PVE sends its own notification | not changed |
| `pve-toolkit-storage-observe` with both paths lost, two of the storages | stopped after 45 s, its own limit | NOT_RUN |

PVE reports one lost path after 8 to 28 s and both after 23 to 33 s; until then
it says optimal. After one path returns it says optimal again after 15 to 20 s,
after the loss of both up to 49 s. `use-reported: false` only means that PVE
named no user. It is not proof that a volume is free.

Repeat with the repaired overview in a browser (8685863 and 894088e): all paths
up, one path lost on one node and on both, both paths lost for 8 minutes, a
volume missing on one node, multipathd stopped, users with fewer rights,
Russian at a width of 1280: PASS. Lines appeared 21 to 59 s after the fault and
were gone 6 to 64 s after the repair. The first repeat listed storages twice
after five minutes without paths, because PVE then marks them as unknown; fixed
in 894088e. A guest disk directly on an NVMe-oF volume gives `use-reported:
true`. Without any path, multipath queues for a limited time only: the test VM
on LVM got disk errors after 76 s, but no wrong data.

After these runs the overview got stricter with incomplete answers about the
paths (missing reports make it "Partial"). Offline tests; lab NOT_RUN.

Not proved by this lab: speed, controllers and failover of a real storage
system, unequal iSCSI paths (ALUA), Fibre Channel and RDMA.

## Lab run with real targets, 2026-12-24

First run with a nonempty SAN inventory: two PVE 9.3.1 lab nodes and two target
VMs, one with the Linux kernel targets (LIO and nvmet), one with SPDK. Each
offers one volume over iSCSI and one over NVMe/TCP.

| Case | Observed | Verdict |
| --- | --- | --- |
| Connect, wrong initiator refused, data written on one node and read on the other | both protocols, both targets, both nodes; all checksums equal | PASS |
| Restart of the target service and reboot of each target VM | sessions return by themselves in 2 to 24 s | PASS, one exception below |
| NVMe/TCP volume of the kernel target after a reboot of its VM | the controller was live but had no volume, because the target made new identifiers at every start; fixed in the lab target, then PASS | fault of the lab setup |
| Native SAN routes, `tools/native_san.py`, storage observation | values match the real sessions, faults are reported | PASS |
| Storage inventory page | right counts, but a lost connection was not visible; read from the code and the API answers, not in a browser | REVIEW, changed, see below |
| `pve-toolkit-fault-evidence` | the SAN part is still held | BLOCKED |

Not run on this day: multipath, guest disks and LVM on these volumes (see the
run with two paths above), RDMA.

### Storage inventory with connection states, in a browser

One node, a real login, the connections blocked on the node by a temporary
firewall rule. The page was compared with `pvesh` at the same moment.

| Case | Observed | Verdict |
| --- | --- | --- |
| No connections; all four up | no coloured row, no console error, SAN group first | PASS |
| iSCSI or NVMe/TCP lost, then restored | Reconnecting with Warning, Failed after the iSCSI timeout, normal after the return | PASS |
| Both lost at once | first run: some rows only said Unavailable without a colour; after the fix every SAN row matches PVE or says "No answer" as a warning | PASS after the fix |
| NVMe volume switched off on the target; enabled storage not active | "No volumes: 1"; Inactive; both Warning | PASS |
| User with only `Sys.Audit` on the node | page works, the multipath row is Unavailable without a colour | PASS |
| Names, NQN, IQN, addresses, WWID in the page | none | PASS |
| Russian at a width of 1280 | values wrap; the status word was cut, the column is wider now | not repeated in the lab after this last change |

With both connections lost, the page needs up to 15 seconds. The delay comes
from PVE: its status service runs `vgs`, which waits for the lost NVMe volume
and holds the LVM status lock of PVE until the connection returns.

Reviewed development-only `tools/san_identity_observation.py`,
`native_device_observation.py` and `native_san.py` after F2C. No PVE GET calls,
reservation, storage access or runtime changes performed for this stage.

`san_identity_observation.observe()` reads cluster membership and a reference
LUN before a threaded fan-out. It does not compare membership again after the
scan or re-read the original selected path/WWID/size. A membership transition
or changed reference path can therefore produce a matching-report label for
an earlier observation. That label does not confer identity or apply authority.
Each native capture has a timeout and bounded response, but the fan-out has
no overall observation deadline; queued work on a larger cluster can extend
its age. Check cluster node limits and bounded scheduling before editing.

Next offline slice: corroborate membership and the original reference after
fan-out, distinguish inconsistent/unavailable observations, bound aggregate
work, preserve redaction, and test membership/reference replacement. Keep
`identity_verified`, `ownership_verified`, `exclusive_access_verified` and
`apply_allowed` false. Real multi-node/native ACL/path qualification remains
separate. Do not introduce a competing SAN session controller or storage writes.

## G1 offline implementation and results

The common 45-second monotonic observation acceptance budget includes initial
census/reference, fan-out and final census/reference. Each GET receives at most
15 seconds and the remaining budget; queued work does not dispatch after budget
expiry. At most 32 nodes and four concurrent workers are admitted. Late results
cannot produce a complete report. Subprocess termination/reap and scheduler
latency may extend wall time; this is not a hard execution deadline or proof of
containment. Final census comparison is order-independent. The selected path,
WWID, capacity and exact reported by-id link must agree across initial/final
observations. Reference node fan-out also checks the selected path. Membership
or reference changes withhold completeness; failed rechecks and deadline expiry
remain distinct. No raw identifier or native command error is published.
Endpoint agreement does not prove uninterrupted stability or device ownership.
All identity, ownership, exclusive access and apply flags remain false.

Nine added offline tests cover membership transition, reorder, missing census,
reference change/absence, ambiguous reference, changed intermediate path,
remaining time and queued work. Targeted regression: 72 tests / 13 subtests.
Grouped full regression: 710 tests / 395 subtests; 97 JS. One group initially
failed because the installed storage observation CLI mirrors the shared
`storage_node_observation.py`; synchronized the exact file and reran the group
successfully. All six packages reproducible; only Storage digest changed.
No live GET, storage access or production operation was performed.

## G2 initial source review — configured storage observations

The installed `pve-toolkit-storage-observe` uses `observe(storage)` from the
mirrored storage node tool. It reads `/storage` and `/nodes` once before querying
per-node `/storage`. A changed selected storage definition (including a change
that preserves its type), disappearance, ACL-dependent partial response, or
membership transition is not corroborated afterward. The independent GET
budgets do not bound the age of a complete report. Existing completeness is
advisory, but stale data can still mislead diagnostics. Next slice: compare
selected configuration and census without disclosing raw fields, preserve
unavailable versus inconsistent results, apply common remaining-budget dispatch,
update mirrored CLI and test the installed payload. Native ACL, schema and
actual backend/path qualification remain open. No G2 runtime change yet.

## G2 offline implementation

The installed configured-storage CLI now mirrors the source exactly. Initial
and final selected configuration are compared privately as sorted JSON with
exact value types; no raw configuration, hashes or native errors are emitted.
The census is compared order-independently after the fan-out. Changed membership
or configuration withholds completeness; missing selected configuration and
unavailable responses remain partial rather than proving absence. Common
45-second acceptance budget, at most 15 seconds per GET, 32 nodes and four
workers; no new GET after deadline. Late responses are refused. Endpoint
agreement does not establish uninterrupted stability, hidden ACL-filtered
fields, backend identity or write authority. Subprocess cleanup can extend
wall time. Nine new tests; targeted 68 tests / 19 subtests; full grouped
719 tests / 401 subtests and 97 JS. All six DEBs reproducible; only Storage
changed. No native GET, production change or live qualification.

## G3 initial review — raw native SAN inventory

`tools/native_san.py` currently returns full native data for six sections,
including host NQN, initiator name and potentially backend identifiers or
additional response fields. List sections validate only the top-level shape.
Six sequential 15-second requests lack a shared observation budget. Review
actual native schemas and ACL in an authorized read-only environment before
choosing field allowlists; preserve useful diagnostics while preventing
accidental disclosure. Add aggregate deadline and explicit advisory flags,
with malformed/unknown fields handled conservatively. No G3 implementation
or fresh native verification in this checkpoint.

## G3 installed-source review and offline implementation

Gateway read-only inspection on the existing PVE 9.3.1 host confirmed
libpve-storage-perl 9.1.26 and declarations in PVE/API2/SAN/Node.pm,
NVMeOF.pm, ISCSI.pm and Multipath.pm. Native SAN read checks node Sys.Audit
or Datastore.Allocate on /storage; multipath WWID index requires Sys.Audit
on /. Native host/initiator identity fields are optional; the NVMe status
may include an error string. No actual inventory GET or non-root test was
executed in this slice.

The administrative CLI now emits `pve-toolkit/native-san-summary/2` instead
of raw responses. List shape, required text fields, selected bounded integer
metrics, known enums, nested device/path shape and selected duplicate keys
are checked. Free-form transport/controller states become unknown if not
allowlisted. Identifiers, portals, nested raw fields and native errors are
not output. Optional unprojected fields are discarded rather than claiming
full validation of all native schema properties. Status reports capability
only; this is not a host identity readiness check. Existing raw CLI consumers
must adapt to the explicit summary schema. Common 45-second acceptance budget
and 15-second per-GET cap refuse new requests and late completion; cleanup
may extend wall time. No atomic cluster snapshot or write authority.

## G4 Storage UI offline slice

Native Storage inventory now validates minimum required SAN row fields,
selected enums, controller/device counts and duplicate LUN path/controller/
WWID identities before displaying counts. Optional host identity fields no
longer prevent displaying supported status. The UI remains a count-oriented
projection, not a full native schema validator. It does not implement the CLI
aggregate deadline; parallel GETs retain individual 15-second timeouts and
generation checks. Existing native navigation remains unchanged. Seven new
Python tests and two new JS tests; grouped 726 tests / 418 subtests and 99 JS.
All six DEBs reproducible; only Storage changed.

## G5 initial source review — selected device/path qualification

`native_device_observation.py` independently obtains local disks and SAN rows;
`find_row` validates exact paths and duplicates, but matching path labels do
not establish backing-device identity or stability between observations.
`san_path_consistency` only compares reported counts, not individual path
identity or live ANA/checker state. Positive cached usage hints remain
advisory, and absence can be ACL-dependent. Review corroboration of selected
identity and membership/path state before making stronger diagnostics. Preserve
all non-authority flags and use synthetic fixtures before isolated live tests.
No G5 implementation or live qualification yet.


## G5 offline selected-device corroboration

The selected-device diagnostic now performs initial and final local/SAN GETs
within a common 45-second monotonic acceptance budget. Each GET receives at
most 15 seconds; process cleanup may extend wall time. Compare the selected
row and sorted local child records using canonical JSON privately. Changes,
missing/invalid observations and positive reported size disagreement prevent
`complete`. Selected SAN path-list members are bounded, require distinct
valid labels, and project counts of known active/adverse/unknown path states,
including explicit checker and ANA state. Duplicate/malformed path labels,
list length disagreement and contradictory aggregate counts withhold
completeness. Preflight reports adverse path-list evidence and size mismatch.
No path labels, raw API strings or private identity fields enter the report.

This is conservative endpoint corroboration, not an atomic snapshot. The
selected record may include volatile fields; list ordering changes may also
withhold completeness. An absent optional path list stays unknown; a complete
observation can contain adverse health, unknown identity or partial optional
metadata. The report describes the first observations, with final stability
flags; it is not a comprehensive union of every intervening adverse event.
Equal sizes and stable labels do not prove backing identity. No device is
opened, and all ownership/signature/access/apply flags remain false.

## G6 initial native ACL source review

Read-only Gateway inspection of PVE Manager 9.3.1 (`PVE/API2/Disks.pm`,
`PVE/API2/SAN/Node.pm`) confirmed local disks/list accepts Sys.Audit on / or
/nodes/{node}, while SAN luns accepts node Sys.Audit or Datastore.Allocate on
/storage. SAN luns explicitly removes used-by-guest without VM.Audit on that
guest. Absence of consumer fields is therefore not clearance. The bounded CLI
currently treats unavailable/invalid commands generically, and a successful
GET does not establish authorization scope or completeness of visibility.
Next qualification: characterize permitted/denied and partially redacted
responses with dedicated non-root/token identities on an authorized isolated
lab. No real inventory GET, user/token creation, ACL edits or hardware actions
were executed. Preserve native ACL ownership and all HOLD gates.


## G6A offline partial visibility and adverse-evidence retention

Expose initial and final endpoint states separately. `not_observed` means only
that a selected label did not occur in a structurally accepted response;
`unavailable` does not distinguish ACL refusal, execution failure or timeout.
All absence, ACL and full inventory visibility claims remain false. The guest
usage visibility flag is ACL-dependent and unverified even when a guest hint
is present. A successful native GET does not prove entitlement or completeness.

The initial and final selected local/SAN projections remain redacted. Preserve
adverse usage, partition and path indicators from either sample; compare
reported capacities at both samples. The aggregate device-observed and overlap
flags now reflect either sample, and the advisory kind is unknown if both
sources reported the label at any observation. No negative usage evidence is
converted to clearance. Endpoint corroboration remains non-atomic, and an
intervening event can still go unobserved. No live non-root or token testing.
Five new offline tests, four new subtests; grouped 741 tests / 427 subtests,
99 JS. No runtime package changes; previous build/refusal evidence not rerun.
