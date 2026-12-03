# QA disposable-resource admission — initial source review

The optional QA add-on remains held. Do not invoke campaign, reset, fault,
resource allocation or removal paths to test this review.

- `qa_admission.retained()` checks the format and campaign token but does not
  establish a strict bounded receipt schema for round, nodes, provenance,
  per-node job identities, reset state or automation options. The underlying
  pathname read is not a qualified retained observation.
- `inspect()` checks online/configured membership and quorum before its
  per-node status requests; it does not corroborate membership or quorum at
  return. `start()` does recheck them before reservation, but that does not
  bind prior node replies to a stable census or authenticate lab resources.
- `start()` writes round history and current reservation separately, calls a
  local reservation helper, and records acceptance after launch. Recovery
  needs exact receipts and qualified create-only publication, not automatic
  replay on unknown outcome. Native cfs lock and crash behavior remain open.
- `reset()` assumes the retained record and local observations are sufficient
  to call reset; partial cleanup requires exact resource and generation
  evidence. Neither old receipts nor absent jobs confer deletion authority.
- `qa_readiness.inspect_local()` labels non-template VMs as disposable test
  candidates. Its own reason states that inventory does not prove suitability.
  Counts and template flags must not be treated as explicit resource ownership,
  allocation, isolation or owner approval. SR-IOV readiness likewise does not
  qualify an adapter as disposable. Raw SAN inventory remains unqualified.
- `qa_readiness.probe()` and other subprocess probes buffer output before
  validation; per-call timeouts do not establish bounded descendant cleanup.

Next offline slice: model explicitly pinned lab/campaign/round/candidate
scope, exact disposable VM/storage/device identities and independent owner
approval claims; separate inventory from admission and refuse ambiguous,
foreign or stale observations. Define bounded retained receipt and topology
reconciliation separately. No actual resource observation, authorization,
allocation, campaign execution, or cleanup in this stage. No runtime changes.

## I1A/I1B — offline scope and receipt review

`tools/qa_disposable_contract.py` validates a bounded canonical scope pinned
by digest and explicit lab, campaign, round, candidate and node identities.
It requires exact typed VM, storage, LUN, PF and VF locators and identity
hashes, rejects aliases (including cross-node VM/storage/LUN and PF/VF BDF
collisions), and compares a separately pinned approval claim with a supplied
time interval (maximum 24 hours). Two exact resource claims must agree on
isolation, disposability, exclusivity and inactivity. No resource discovery,
owner authentication, signature verification, trusted clock or actual
physical identity validation is performed. The conservative cross-node
storage/LUN alias rule may reject legitimate shared resources. Approval is
scope-only, not a grant of any operation.

`tools/qa_receipt_contract.py` binds an exact new-format receipt to scope,
generation and separately pinned digest. It rejects duplicate node/job
identities, noncanonical records, drift, and partial/unknown job evidence in
reset claims. It compares two explicit configured/online/mounted/quorate
censuses, without inferring continuous availability. A matching terminal or
retired claim is still held; missing per-node jobs cannot prove reset.
The model does not read actual pmxcfs records, establish file identity or
verify individual native job results. It is not a migration of old receipts.
Both contracts are development-only, with all operation flags false.

## I1C — per-node job and provenance (initial source review)

- `qa_support.read_job()` uses unbounded pathname `read_text()` and accepts
  only job ID and a broad status set; it does not bind file identity, exact
  candidate, node, round, generation, kind, or worker incarnation.
- `qa_support.reserve_start()` writes a pessimistic `error` / `prewrite-refused`
  receipt before worker launch. `qa_admission.terminal()` and removal guard
  use broad terminal states; terminal alone does not corroborate execution,
  cleanup, outcome, or resource release.
- `validate_provenance()` string-coerces fields and compares caller-supplied
  reference values. It is not independent candidate authentication.
- `reset_campaign()` renames the workspace and then rewrites individual job
  records. Partial failure requires retained ownership and exact recovery
  evidence; no automatic reset replay or resource release is justified.

Next: model exact per-node job/provenance/worker claims bound to I1A/I1B,
including prewrite refusal versus genuine terminal evidence and repeat
observations. Keep all execution, reset, removal and publication held.

## I1C/I1D — held job and first reset evidence

`tools/qa_job_evidence_contract.py` corroborates a terminal I1B receipt with
separately pinned canonical provenance and exact per-node job bytes. The
scope, generation, candidate and provenance digest must agree, as must the
job/node pair and a typed worker incarnation for genuine terminal claims.
A prewrite refusal is distinguished from terminal worker claims; adverse or
unknown outcomes and incomplete cleanup claims are not successful evidence.
All records are synthetic observations. The 4 KiB job limit, repeated bytes
and external digest comparisons do not authenticate native jobs, workers,
files, packages or resource release. Nonterminal receipts remain held before
individual job review.

`tools/qa_reset_evidence_contract.py` models only a first single-node reset
step after matching successful terminal claims. Both receipts must match the
same scope, generation and jobs, with exactly one revision increment and one
reset node. Two observations of separately pinned workspace/archive digest
claims and explicit source absence, archive presence, worker absence and job
marker must agree. Later reset steps, adverse/unknown jobs, missing workspace,
partial writes and crash recovery remain unqualified. This is intentionally
conservative; no filesystem or native authority is established. No reset,
replay, release or deletion is allowed.

## I2 — bounded native probe and runner result (initial source review)

- `qa_readiness.probe()` limits stdout/stderr only after `subprocess.run()`
  buffers both streams; text length is not a byte budget. It also propagates
  arbitrary native error text. The existing deadline is cooperative.
- `qa_support.run_json()` likewise buffers unbounded output, accepts broad
  JSON and passes raw stderr. `runner_result()` reads the full output and
  report; mtime alone does not bind the report to the current invocation.
- `run_runner()` writes unbounded temporary output and uses process groups;
  detached descendants and report replacement remain unqualified.

Next: review a bounded read-only probe and exact runner result contract tied
to candidate, invocation, worker and retained output, with strict schema and
redacted diagnostics. Keep native campaign execution and cleanup held.

## I2A/I2B — bounded checklist capture and held runner claims

I2A changes the installed QA readiness JSON probe only. Five fixed read-only
operations are allowlisted. Stdout is read with a 4 MiB byte cap (one extra
byte detects overflow), a maximum eight-second per-call budget within the
checklist deadline, 4096 top-level rows, strict UTF-8/JSON, duplicate-key and
nonfinite-number rejection. Stderr is discarded and probe errors are generic.
Synthetic direct children demonstrate overflow, timeout and nonzero refusal.
Failure cleanup signals an unreaped direct child's session group and attempts
bounded reap; detached descendants, trusted binaries, native replies and
actual containment are not qualified. This is not an end-to-end hard deadline.
The remaining checklist fields may still expose arbitrary native values.

I2B adds a development-only runner result review. A separately pinned canonical
invocation names the exact I1C terminal job, candidate, provenance, worker and
runner incarnation. A pinned summary report and repeated exit claims must
match supplied bounded stdout/stderr bytes (4 MiB each), exact digests, lengths,
exit code and explicit capture completeness. The report and exit records are
limited to 4 KiB. Contradictions, incomplete capture, drift and adverse results
remain held. No live process, file, time, signature or output provenance is
authenticated; the old runner is unchanged and all authority flags remain false.

## I2C — remaining native metadata and runner acquisition (initial review)

`qa_readiness.inspect_local()` still uses a separate `dpkg-query` text subprocess
with post-buffer parsing and unconstrained output. Its package matrix derives
names from the manifest; output records are not checked for duplicate package
names or malformed rows. Non-template VMs are still marked Ready without
establishing disposable ownership. `qa_support.run_json()` and `run_runner()`
retain unbounded stream/file acquisition, and `runner_result()` still accepts
mtime and a stdout fallback rather than a pinned invocation. Address metadata
capture and readiness labels first; actual runner acquisition requires a
qualified containment and durable file-identity design. No campaign execution.


## I2C/I2D — bounded package and visible topology metadata

The installed readiness checklist now accepts exactly the six PVE Toolkit
package names from its embedded manifest and rejects duplicate/malformed
package declarations. A fixed dpkg-query invocation uses the existing bounded
capture with a 16 KiB limit and five-second subdeadline. Exact complete rows
are required; nonzero exit or missing records are unknown rather than partial
success. Only install/hold, ok, installed with exact version is Ready; pending
triggers are not ready. Package status does not establish package authenticity.

VM inventory is counted only after validating unique numeric VM IDs and binary
template flags. `non_template_vms` is a visible count; `vm_candidates` is null
and `disposable_vms_verified` is false. No guest ownership or suitability is
inferred. Consumers of the old candidate count must adapt to the null value.

Node inventory now uses explicit `status`, consistent with the existing
qa_support consumer, rejects duplicate identities and conflicting optional
`online` flags, and repeats the census after other checklist observations.
A stable visible census reports `visible_nodes` and `online_nodes` but never
asserts full membership (`configured_nodes` null, visibility false). Even all
visible nodes online do not establish readiness; a stable offline observation
blocks. Missing, invalid or changed census is Unknown. Tests use synthetic
rows and disposable direct children, not native PVE calls. Repeated observations
cannot establish continuous stability, ACL completeness or quorum. The existing
cooperative deadline does not establish containment of detached descendants.

## I2E — native acquisition and runner boundary (initial review)

`qa_support.run_json()` is shared by read-only `pvesh_json()` and the `bundle`
and `cluster-bundle` support mutations. Separate exact read-only route admission
from held mutation dispatch before replacing that generic subprocess capture.
Review `/cluster/resources`, `/cluster/status` and `/nodes/{node}/scan/{endpoint}`
independently. `run_runner()` still writes unrestricted temporary streams;
`runner_result()` still reads the report using mtime and stdout fallback.
`sync_runner_progress()` and compatibility metadata acquisition need independent
bounded identity checks. No runner acquisition or support mutation was executed.


## I2E/I2F — bounded native acquisition and explicit legacy refusal

The shared arbitrary command dispatcher in qa_support/qa_admission is removed.
Four exact GET paths accept fixed parameter shapes, an absolute pvesh executable,
a maximum eight-second subdeadline, a four MiB stdout budget, and strict JSON.
Errors are generic. Node inventory uses the same strict visible census parser
as readiness. The internal configured key in cluster_node_state is retained
for compatibility but is not proof of full membership. Archive readiness never
claims admission and exposes configured_nodes as null. Native mutation bridge,
legacy support bundle and consolidated archive creation refuse before I/O.
Direct legacy worker/runner and archive-worker entry points refuse rather than
replaying jobs. Legacy report/progress acquisition refuses without reading,
waiting, deleting or persisting. The replaced implementation remains in Git
history. Existing callers must handle refusal; this deliberately does not
provide a functional replacement runner. The native Perl bridge itself and
other legacy maintenance helpers have not been qualified or rewritten.
Synthetic responses and existing direct-child tests only; no live API, remote
ACL, full membership, quorum, detached descendant containment or authenticity
claim. The timeout is a cooperative capture budget, not a hard end-to-end bound.

## I2G — retained metadata (initial review)

`read_job()` uses pathname is_file/read_text without bounds or stable file
identity. `active_kind()` and `latest()` independently decode unbounded files;
malformed records can be skipped, masking unknown state. `job_rows()` scans and
sorts the entire directory using path-based stat. `prune_jobs()` and stale
repair can mutate or remove historical job/progress records on weak evidence.
Next: bounded directory and file acquisition, strict identity/schema, repeat
observations, fail closed for missing/invalid records, and independent review
of explicit generation-bound retention authority. No historical cleanup or
live job acquisition was executed in this stage.

## I2G/I2H — retained metadata and historical mutation refusal

The installed QA support reader now opens the private state and jobs directory
using directory descriptors and no-follow final components. Files must be
private owner-owned regular files with a single link. Reads are limited to
1 MiB per record; scans are limited to 128 entries, 16 MiB of record bytes
and a cooperative two-second budget. The reader checks device, inode, mode,
owner, group, link count, size, mtime and ctime before/after acquisition and
rechecks directory entries after scanning. Strict JSON rejects duplicate keys,
nonfinite numbers and malformed identity/status/kind/process fields. Other
legacy fields remain unqualified. A stable private root with no jobs directory
or no matching name can report absence; a missing root or malformed, foreign,
unavailable or changing record cannot. Unknown filenames block enumeration.
No partial scan can prove absence of an active job. Read-only observations no
longer interpret a missing PID as permission to repair or release a job;
`lifecycle_verified` is false. Legacy records still carry their original
unverified fields and must not be treated as authenticated evidence.

I2H refuses legacy persistence, stale repair, cancellation, terminal publication
and campaign reset before file/process I/O. Pruning is a no-op; maintenance
validates metadata without signalling, overwriting or deleting historical
records. This intentionally disables unqualified mutation rather than providing
a replacement cancellation or recovery path. The directory checks do not
establish an atomic CAS against external writers, continuous stability,
trusted ancestors above the private root, or a hard filesystem deadline.
Historical files exceeding the new limits or private-mode rules fail closed.
Tests used disposable directories only; no live jobs were acquired or altered.

## I2I — aggregate status / removal guard (initial review)

`status()` performs three independent retained scans, so its active/archive/latest
fields can come from different observations. `removal_check()` also takes a
legacy writable lock and opens/creates a workspace lock, and the cluster
`removal_guard()` accepts terminal claims without independently binding worker,
receipt and reset evidence. Review a single coherent status projection and a
strict refusal boundary for unqualified removal. The package lifecycle HOLD
remains in force; no actual removal, upgrade, purge or workspace cleanup was
executed. Legacy direct launch and helper paths remain separately unqualified.

## I2I/I2J — aggregate observation and direct mutation refusal

The installed QA status now projects active qualification, active archive and
latest qualification from one validated, ordered local retained scan. It keeps
legacy representative fields but also exposes record count, per-kind active
claim counts and a multiple-active-claims indicator; all lifecycle claims are
unverified and removal remains held even for an empty or terminal census.
Compatibility and shared admission are separate observations, not an atomic
cluster snapshot. A malformed local scan still fails the entire request.

Both local removal-check and cluster removal_guard refuse unconditionally before
reading shared receipts, probing the network, creating locks or accessing a
workspace. This agrees with the pre-existing package lifecycle HOLD. No package
upgrade/removal is qualified by this change.

I2J replaces the remaining direct QA support launch/reservation/registration,
archive admission, runner binding, process signalling, writable lock, generic
publication, cluster summary publication and legacy log write/rotation bodies
with explicit refusal before I/O. Direct shared admission start/reset also
refuse before probes or writes, independently of compatibility and the held
native bridge. These are intentionally disabled legacy helpers, not functional
replacements. Existing logs and retained state are not modified. Other tools
and native adapters are not certified by this slice. Tests used mocked I/O and
existing disposable retained-state fixtures; no native or production jobs ran.

## I2K — shared receipt and compatibility acquisition (initial review)

The shared receipt reader uses a bounded but path-based maintenance-state read,
with no stable file identity or strict duplicate-key rejection. Its existing
format/campaign checks are not a complete receipt schema. pmxcfs permission and
inode semantics need their own qualification; do not copy local 0700/0600 rules
without verifying the native filesystem contract. Archive request polling also
reads a separate legacy receipt without a unified stable observation. The
compatibility path still uses unbounded package/manager command capture,
manifest reads and payload traversal/hashing. Automation capabilities performs
independent active scans. Review these as separate bounded observation contracts;
no provenance, receipt authenticity, quorum, lifecycle or cleanup authority is
established here.


## I2K — bounded shared and compatibility observations

The installed QA reader now performs bounded regular-file acquisition through
an opened parent directory, compares two byte reads and metadata, and rechecks
the receipt after schema projection. The projection uses legacy format-1 fields
from the historical writer; it drops unknown fields and automation details
other than the policy ID. Invalid scopes, phases, hashes, duplicate JSON keys,
and contradictory reset claims fail closed. Missing parent/leaf is only an
observed absence, not admission authority. pmxcfs inode, ownership, read and
permission behavior is not qualified; no native filesystem was accessed.
The helper does not pin every ancestor or provide atomic comparison against
external writers. Local archive receipt/job evidence is corroborated against
request and membership-digest claims with retained identity checks; replay
and lifecycle authority remain held. The membership digest is not independent
proof of the requested resources.

Compatibility uses fixed bounded manager/package commands (16 KiB, five
seconds), strict installed state and versions, bounded strict manifest reads,
and a bounded tree measurement (512 entries, 16 MiB, two-second cooperative
budget). The digest format remains names plus NUL plus bytes; bytecode is
excluded. Nonregular, empty, changed or excessive files can cause conservative
refusal. The tree observation is not an atomic snapshot or authenticated
package provenance. Manifest decoded claims are rechecked against hashed bytes.
Automation capabilities uses one status observation, with separate topology
and quorum observations, and explicitly holds readiness and execution.

The new helper increases package payload files from 287 to 288; collision and
historical namespace comparison test expectations were updated. No fresh
host namespace observation was made. Native ACL, live upstream provenance,
containment and lifecycle HOLD remain open.

## I2L — standalone recovery helper boundary (initial review)

`qualification/tools/qa_recover_reservation.py` can directly create a terminal
legacy job record after one unbounded shared receipt read and a path-based,
unbounded /proc scan. Its `--inside-lock` path does not prove lock ownership;
the Perl wrapper calls the native lock and launches it. Neither tool inherits
the new runtime lifecycle refusals. Review explicit refusal before I/O in
both entry points, and separately inventory remaining independent tools.
No recovery, lock acquisition, process inventory or production mutation was
performed in this stage.


## I2L/I2M — standalone recovery and publication refusal

The packaged Python recovery function and CLI now refuse without reading
receipts, scanning processes or writing records. The Perl wrapper has no
PVE imports, native locking or child launch. Both preserve help; the Python
CLI preserves legacy arguments, including the hidden inside-lock flag, but
that flag conveys no authority. The GitLab upload function and CLI also
refuse before reading artifacts or CI credentials or accessing the network.
This additional slice closes a direct publication bypass; it does not
qualify any replacement recovery or release workflow. Tests used local
CLI processes and mocked I/O. No historical records or live systems changed.

## I2N — qualification dispatcher and authority (initial review)

The direct execute_internal_action helper trusts an executable basename,
not the exact executable and argument scope. It performs baseline-history
writes and unbounded subprocess capture. The separate require_authority
helper uses unbounded captured stdout/stderr and native authority claims;
its Perl adapter is not qualified for live ACL. The higher-level GitLab
publication wrapper still reads CI environment and trusts a supplied ready
manifest, although the underlying uploader now refuses. Review direct
refusal and separate bounded observation contracts before any activation.
No native authority, action dispatch or publication was executed.

## I2N — direct qualification dispatcher and authority refusal

The direct dispatcher refuses before action parsing, baseline history access,
subprocess dispatch or mutation. Automatic baseline classification is false.
The direct qualification runner, release-only runner and seal/promotion
entry points refuse before policy or workspace acquisition. The publication
manifest is an explicitly held empty projection, not an artifact identity;
the wrapper refuses before CI credentials or artifact access, even for an
empty supplied ready manifest. Previously it could report published with no
uploads. Python native authority and the Perl CLI refuse before native scope
parsing and RPC; help remains available. Selected policy context may now fail
closed rather than report verified authority. No replacement ACL or runner
has been qualified. Tests exercised local Perl and mocked direct helper I/O.

## I2O — independent evidence workspace paths (initial review)

The standalone fragment reader in `live_rc_evidence_fragment.py` performs
unbounded tar member enumeration and decompression, accepts old PVE8 scope,
and does not prove uniqueness of payload names or reject every unexpected
member. Export hashes files and rereads them without stable identity checks.
Import may write an earlier file before a later conflict and follows parent
paths without an authenticated directory scope. Standalone campaign prepare,
seal, evidence archive building and promotion are independent of the held
final dispatcher. Promotion still attempts both PVE8 and PVE9 manifests;
its metadata reader has unbounded tar acquisition. These are source-review
findings, not executed native acceptance. Review the public entry points,
separate passive inspection from writes, require bounded canonical records,
exact candidate and generation, safe destination identity and no partial
publication; retain historical archives without replay. Do not extend the
old format or authorize mutation. Reuse the H3 archive and I1/I2 evidence
contracts where applicable rather than inventing additional release gates.

## I2O — bounded supplied fragment and held historical workspace

The installed fragment helper now offers `review_fragment(raw, expected_sha256)`
for supplied bytes only, with a pinned digest, 4 MiB compressed and 8 MiB
inflated limits, a 256 KiB member limit and at most 128 payload records.
It follows the H3 bounded single-stream and exact regular-header pattern
without accepting tar extensions, extra members or nonzero padding. The
restricted legacy layout is PVE9/0.1.0 only, with a first manifest, unique
ordered relative JSON paths and exact payload digests. Strict JSON rejects
duplicate fields, nonfinite values and non-object records. It is not a
canonical JSON evidence schema or a source-authentication mechanism. The
report exposes a count and held integrity result, not raw payloads.
Long legacy PAX paths and archives outside the conservative limits may be
refused. The caller must separately acquire bytes; there is no qualified
filesystem acquisition, candidate binding, ownership or freshness proof.

Direct fragment read/import/export, campaign prepare/status/doctor/seal,
bundle construction and sidecar creation, and promotion entry points refuse
before workspace or destination access. The campaign, fragment, bundle and
promotion CLIs preserve help and return a nonzero refusal. No replacement
workspace or evidence publication workflow is provided. Historical evidence
remains untouched. Tests used synthetic archives and isolated CLI processes.

## I2P — remaining independent workspace configuration and fault campaign

Initial review: the workspace CLI already refuses, but direct
`configure_sriov()` and `configure_modules()` can read and rewrite
`workspace.json` without admission. `load_sriov_probe()` accepts an
unbounded JSON record; `configure_sriov()` also reconstructs a retired
platform entry from a legacy flat config. `live_rc_fault_campaign.run_json()`
accepts arbitrary argv and unbounded captured output; `ensure_matrix()`
creates directories; `capability_baseline()` writes a retained baseline;
`next_action()` invokes that writer and can invoke session reconciliation.
A nominal planning operation can therefore alter workspace state. Audit
standalone fault/module/qualification matrix/session entry points and
separate pure case planning from native observation and writes. Review the
remaining low-level legacy path and digest helpers as part of this boundary.
No native commands, configuration changes or historical cleanup were
performed in this review.

## I2P — pure fault inventory and held workspace configuration

The legacy direct workspace configuration, layout creation, raw manifest and
probe acquisition, host discovery and evidence-action helpers now refuse
before state or native command I/O. The standalone fault planner no longer
runs a matrix status command before checking SAN availability. Legacy matrix
initialization, baseline persistence, session lookup/reconciliation, operator
commands and capability-based eligibility refuse or return held status. The
new `inventory` command lists 72 fixed PVE9 case definitions with explicit
false execution, capability and evidence flags; this is a catalogue, not
admission or qualification. Legacy module campaign entry points refuse and
return a nonzero CLI status. Compatibility argument shapes remain; unused
historical pure helpers are not an authorization contract. No production
host or historical record was changed.

## I2Q — standalone preflight and lifecycle (initial review)

`live_rc_preflight.run()` and `command_text()` still accept general commands
and buffer their output. Native package and node parsing may silently accept
incomplete observations. `atomic_write()` accepts a caller-selected path and
creates parent directories. `live_rc_lifecycle.save_state()` modifies and
publishes a state record; `capture_step()` can write evidence before updating
state. `load_state()` checks a self-contained digest rather than externally
pinned provenance, and `evidence_issues()` reads caller-influenced relative
paths without bounded acquisition. `verify()` can accept a self-consistent
incomplete or forged state. Reuse bounded QA readiness and observation
helpers, bind independent generation and provenance, retain historical state,
and qualify publication and recovery independently. No I2Q helper was
executed on a native host; the above is source review only.

## I2Q — held standalone preflight and lifecycle phase review

Legacy native preflight commands, caller-directed report publication, lifecycle
state acquisition and persistence, capture, retry, repair, verification and
batch session status now refuse before host or workspace I/O. The preflight
CLI returns an explicit held report; lifecycle CLI preserves its command
shapes and refuses historical sessions. The lifecycle start platform is PVE9
only and batch platform enumeration no longer includes PVE8. The shared
legacy preflight writer also refuses direct calls from other qualification
helpers; this does not qualify those helpers' earlier acquisition steps.

`review_sequence()` reviews only supplied phase claim bytes. It requires an
externally supplied session ID, candidate digest, exact profile, an ordered
complete tuple of phase records and matching separately supplied SHA-256
values. Every record is canonical ASCII JSON (at most 4 KiB), with exact
fields, phase/index/expectation, PVE9 scope and an observation digest claim.
The result distinguishes invalid, adverse/unknown and matching claims. It
never asserts native verification, lifecycle verification or publication
permission. This is not proof that the supplied pins are authentic, that
observation bytes exist, that node/package identity is correct or that a
reboot, upgrade or uninstall took place. No historical session was read,
rewritten, replayed or removed; no replacement preflight collector was run.
Existing bounded readiness remains independent of this legacy interface.

## I2R — independent module qualification (initial review)

`live_sriov_qualification.run_status()` buffers native status and exposes
unredacted errors; its baseline reader checks only a self-contained digest.
`live_timesync_qualification.run_inspection()` launches Python inspection
and systemctl with unbounded capture, while guest rows can overwrite
previous entries keyed by VMID. Its baseline also trusts a self-digest.
`live_virtual_nvme_acceptance.read_records()` enumerates and reads arbitrary
JSON records without bounded stable acquisition; `verify()` compares
self-digests and baseline claims without independently pinned device and
candidate identity. The preflight writer now refuses, but these independent
collectors can still acquire data before reaching the writer. Review direct
and CLI paths and reuse existing SR-IOV, Time Sync and Virtual NVMe runtime
observation and evidence contracts; do not duplicate or claim hardware
qualification. No I2R helper was executed, and no host or guest was changed.

## I2R — standalone module boundary and scoped byte reconciliation

The three standalone SR-IOV, Time Sync and Virtual NVMe legacy collectors,
readers and verifiers refuse direct and CLI entry points before native
commands or historical file access. CLI argument compatibility and help
remain; no report destination is opened. Historical pure projections and
self-digest helpers are retained for compatibility, not authority.
`tools/qa_module_evidence.py` is an offline library, not installed in the
DEB. It reuses the I1A strict canonical disposable scope reader and binds a
single appropriately typed resource identity, candidate, scope digest,
PVE9 profile and complete ordered phase claim digests to supplied exact
observation bytes. Claims are bounded at 4 KiB and observations at 256 KiB;
identical observation bytes across different phases are conservatively
held. Results expose no identifiers or raw observation content. Byte
agreement does not establish observation semantics, signature, independence,
actual hardware state, VM/device continuity, node migration, ownership or
approval. The existing module-native observation contracts are not replaced.
No native commands, historical reads, or production changes were performed.

## I2S — aggregate acceptance and frozen field summary (initial review)

`live_rc_acceptance.manifest_versions()` reads a caller-selected manifest
without a bound or independent provenance. `matrix_result()` can accept
reported totals without per-case evidence; `sealed_pair_result()` can
accept self-digest baseline and after-reboot records without matching
scoped observation bytes. `virtual_nvme_result()` scans directories before
calling the held verifier. `acceptance()` still resolves and reads the
legacy workspace before its overall held result; the CLI has legacy output
paths. `freeze_native_storage_acceptance.sanitize()` and
`platform_summary()` can project unverified positive booleans and retain
PVE8 scope even though its CLI refuses. Separate pure held reporting from
acquisition, reuse I1A/I2R, the lifecycle phase and native SAN contracts,
and require independently pinned case coverage and provenance before
considering acceptance. Source review only; no I2S execution or edits.

## I2S — aggregate held projection and exact fault case coverage

The legacy aggregate acceptance helpers return fixed held section reports
without resolving or reading the supplied workspace. The CLI refuses output
publication and the Markdown projection cannot render caller-supplied PASS.
The frozen field projection only reports PVE9 and never echoes claimed host
counts, identities, digests or positive native/browser flags. The standalone
manifest diagnostic reuses `qa_observation.stable_read()` with a 64 KiB
limit, duplicate-key/nonfinite rejection and the exact five standard package
filename claims for the current 0.1.0 PVE9 candidate. It is intentionally
version-specific; a new candidate must update the contract. Neither path
acquisition nor the manifest establishes package provenance or ancestor
containment against hostile writers.

`live_rc_fault_campaign.review_cases()` reuses the existing 72-case inventory
and requires a complete ordered tuple of canonical records, independently
provided candidate/campaign and record digest pins, and matching supplied
observation bytes. Each claim is bounded at 4 KiB and each observation at
64 KiB. Invalid, reordered, incomplete, foreign, altered or duplicate
observations are held; adverse or unknown outcomes remain distinct from
matching claims. Exact coverage does not establish the truth of the claimed
outcome, topology, ownership, independence, freshness or test execution.
The reviewer is not composed into a positive release verdict. No historical
workspace, native storage or fault scenario was accessed or executed.

## I2T — signed browser/prepared evidence acquisition (initial review)

`qa_browser_evidence.verify_signed()` already checks Ed25519 signatures,
policy digest, candidate provenance claims, cohort, assertion keys and a
validity interval, but an unexpected `kind` falls through to the prepared
key/assertion branch without the exact prepared-only fields. The report
reader `secure_json()` checks leaf metadata and reads a bounded byte count
but does not corroborate a stable directory or file identity after reading;
its read-size limit is not explicitly rechecked. It also opens before
rejecting non-regular files, without O_NONBLOCK. Artifact acquisition uses
path-based symlink and stat checks followed by unbounded `read_bytes()`,
then reads PNG files a second time. A race may bypass the pre-read aggregate
size budget or substitute a different artifact for header checking. Caller
policy, trust keys and optional admitted_at/now need independently qualified
provenance and strict validation. Reuse bounded descriptor-based acquisition
and verify a single captured byte representation against the signature and
artifact digest; preserve held execution and publication. This is initial
source review, not a claim of exploitability or completed native admission.

## I2T — signed evidence byte acquisition and scope

`qa_automation_contract.secure_bytes()` opens each directory component using
no-follow descriptors, bounds regular-file reads, requires effective-user
ownership and a single link, rejects group/world write permissions, and
corroborates bytes, leaf metadata and parent identity. Strict JSON rejects
non-finite constants and numeric overflow. `verify_signed()` now requires
an exact browser/prepared kind, exact scope strings, a structurally valid
supplied policy and bounded finite verification/admission time, including
policy issuance and expiry. Prepared action identity is required. A report
is checked against its body digest and Ed25519 signature; artifacts are
bounded by the remaining 64 MiB aggregate budget, and digest/PNG header
checks use the same captured bytes. The report is re-read and artifact
identities rechecked. Synthetic signed fixtures and local replacement,
symlink, hardlink, FIFO, permission, malformed policy and time tests passed.
PNG header recognition is not image decoding or evidence of a browser visit.
The `verified` compatibility field means signature and bytes match the
supplied policy, not an independently authenticated policy or true native
observations. Explicit authority, native verification, execution and
publication flags remain false. This is not an atomic directory snapshot,
and filesystem operations have no hard end-to-end deadline. Native pmxcfs
semantics and historical policy compatibility remain unqualified.

## I2U — direct automation controller and diagnostic context (initial review)

The automation CLI refuses before policy acquisition, but standalone
`Controller.initialize()`, `write()`, `tick()` and `cancel()` can still
create or change retained state; `save()` and `lock()` operate directly on
paths. `Backend.call()` can dispatch writes and buffer output without a
byte limit. `HTTPBackend` reads a caller-selected CA file without a bound,
accepts arbitrary route parameters, and uses default redirect handling.
Its direct constructor and calls are not gated by the held CLI. Context
catalogs are entry-count bounded but do not qualify directory identity or
completeness; `selected_evidence()` sets a positive evidence flag from a
caller-policy signature check. `inspect()` calls the held authority helper
before projecting the selected context. Next: keep direct execution and
state publication held, separate signature/byte match from actual authority
in API/UI, and qualify diagnostic catalog acquisition independently. No
controller, host, or network calls made during this review.

## I2U — held direct automation and bounded context

All standalone `Controller` entry points, `Backend.call`, `HTTPBackend`
construction/call, and legacy private-directory, save and lock helpers now
refuse before any effect. The CLI continues to refuse with exit 2 and help
is preserved. Historical state is not rewritten. This intentionally does
not provide a replacement orchestration implementation.

`qa_context` uses the existing no-follow directory chain, bounded entry
census (64 entries, counting irrelevant names as well), a cooperative
five-second catalog budget, directory metadata and repeated names.
Malformed or foreign policies/references may be skipped; a directory
limit or detected replacement fails the whole preview, not a partial
positive report. Native pmxcfs semantics, policy authority and complete
membership remain unverified. The selected policy is restricted by supplied
actor and measured local build metadata; this is not authenticated policy
provenance. `inspect_context` uses diagnostic compatibility metadata rather
than requiring a qualified runtime. Resource IDs and claimed operations
are no longer returned by this context. A signed byte match is separately
projected as `signature_bytes_match`; `evidence_verified`,
`authority_verified`, `catalog_complete_verified`, `launch_authorized` and
`publication_allowed` remain false. Local catalog corroboration does not
protect against all concurrent changes or blocked I/O.

## I2V — first Web UI boundary slice and remaining review

The QA UI rejects a context claiming native authority or positive evidence
verification, labels signature agreement under the supplied policy only,
and keeps the execution/continue/reset/cancel/download controls disabled.
Direct UI start, reset, cancel, finishCluster, pollArchive and downloadLast
methods no longer dispatch requests or download. Retained status and
prerequisite observation paths remain. Two isolated ExtJS mock tests
exercise signature projection and direct held effect methods; these are
not browser/native ACL tests.

Remaining source review: `renderJobs` still interprets historical
qualification statuses, next actions and fault counters as useful claims,
including positive labels. `restoreCampaign` and `applyRecoveredCampaign`
compose separate native GET observations, and `refreshLatest` still reads
legacy archive metadata. Their completeness, identity, freshness and
presentation as unverified claims need qualification. No live API calls or
browser actions were made in this stage.

## I2V follow-up — held retained-status projection

The former renderer interpreted unverified counters as qualification PASS,
rendered raw numeric claims into HTML and displayed historical standalone
commands. Recovery could overwrite selected campaign and policy inputs,
combine unrelated per-node receipts, auto-poll and query legacy archives.
The replacement restricts visible inventory to 32 unique named nodes,
requires the held local status envelope, projects only bounded IDs,
allowlisted job and qualification statuses and finite percentage claims,
and always displays held admission. No raw instruction, fault counter,
archive filename, automatic selection, continuation or polling is used.
Unknown and duplicate observations do not authorize any action. Generation
checks invalidate old callbacks; the collection timer is 45 seconds, each
node GET requests an eight-second timeout, and the display expires after
60 seconds. These are browser controls, not a hard network deadline or
proof of server-side freshness. The snapshot is not an atomic cluster
census. Legacy records outside the new schema are shown as unknown.

## I2W — diagnostic context preview

The prior context GET passed an extra boolean in the timeout position,
and stale callbacks could clear a newer request's loading indicator.
The replacement uses the actual API argument order and a 60-second
requested timeout. Input changes and status refresh invalidate the
context. The response must match the requested node and held API flags;
policy and evidence reference lists are limited to 64 each, with unique
exact hexadecimal IDs and explicitly unverified entries. A signature
match must be consistent with the requested selected policy/reference
and the supplied lists; it remains a claim under the supplied policy,
not authenticated native authority. Raw catalog metadata is not displayed.
Mock tests cover context response validation, stale callbacks, retained
job projection, census conflicts, refresh and display expiry. No native
ExtJS browser or PVE API test was performed.

## I2X — initial prerequisite preview review

`QAPrerequisites.reload()` currently passes the visible node array to the
shared scheduler without an explicit count or uniqueness bound. It only
checks that `checks` is an array and the returned node matches, then
copies arbitrary row fields and displays compatibility errors and action
strings. Timestamp validation and a whole-observation completion budget
are absent. The existing freshness task can change the summary while a
late response subsequently replaces it. Next: reuse the bounded node
and context projection patterns, validate the actual `qa_readiness`
check schema, separate diagnostic readiness from verified authority,
and invalidate stale results. Initial review only; no native calls or
changes to prerequisite runtime in this stage.


## I2X — bounded prerequisite preview

The prerequisite window shares the visible-node validator, accepts at most
32 named nodes and 32 known checklist rows per node, checks base checklist
coverage and reported aggregate consistency, and uses a calendar-valid UTC
reported timestamp. Ready is projected as an unverified reported claim.
Server free-form reason, action and compatibility errors are not rendered.
A 55-second requested per-node timeout, 60-second cooperative collection
budget and 60-second display expiry clear stale rows/details. Generation
checks prevent old responses from updating a new view. The timestamp is
not a proof of freshness and browser timers cannot guarantee transport
termination. The strict schema may reject future/legacy reports. Four
new isolated ExtJS mock tests cover these boundaries; no native browser.

## I2Y — strict SR-IOV prerequisite projection

The existing CLI producer emits `adapters` and `preflight` together.
Validate at most 256 unique lower-case PCI BDFs and non-boolean integer
current/max VF counts (0..65535, current <= max). Null counts are unknown,
not zero. Check the three missing-requirement lists and boot reboot flag,
including contradictions between the ready flag and missing requirements.
Report only observed counts and preflight claims, with `qualifiable` and
`disposable_verified` false. No raw errors or PF identity emitted by the
projection. Reboot or missing prerequisites remain adverse; positive counts
and preflight do not prove native readiness. Old expected/minimum count
fields are replaced by observed counts. Three new unit tests exercise
synthetic reports, no hardware operations.

## I2Z — initial compatibility / shared census review

`inspect_prerequisites()` reads the manifest and calls `compatibility()`
before `inspect_local()` starts its 45-second deadline. Compatibility
performs package queries, version comparisons and multiple filesystem
observations separately, and its raw metadata is returned with the
checklist. The core shared JS `setClusterNodeStates()` filters rows and
coerces status values into online/offline, so downstream bounded previews
cannot prove the completeness or fidelity of the original census. Review
a shared deadline and manifest identity, passive redacted compatibility
projection and explicit unknown census semantics, with regression across
other consumers. Initial review only; no I2Z runtime modifications.

## I2Z — shared compatibility budget and node census

The prerequisite CLI now starts a single 45-second cooperative monotonic
budget before compatibility acquisition. The PVE9 manifest is decoded from
bounded bytes, validated against the exact six-package matrix and retained
with file and parent metadata. Two exact six-package observations surround
bounded payload measurement; the runner bytes and metadata are corroborated
around the tree census. The final manifest observation must match the first
including identity, not just its parsed content. The checklist consumes that
same package view instead of issuing a third query. A missing, changed or
unavailable component withholds the aggregate, including package details,
rather than mixing observations. Exact Debian version strings and installed
or held-installed states are required for a matching package claim; this is
intentionally conservative. The compatibility preview exposes only held
flags and fixed diagnostic messages. Direct checklist calls cannot elevate
unverified compatibility to runtime ready. Late checklist results are refused.
The previously long checklist function is divided into small typed helpers.

The Core shared JavaScript census now distinguishes a reported unknown status
from offline, retains unknown nodes with online=false, uses a null-prototype
map, rejects invalid, contradictory or duplicate node rows, and invalidates
cached positive state on an invalid response or API error. The dedicated node
query refuses foreign resource types; a full mixed resource view continues to
skip non-node resource rows. Limits are 256 visible nodes and 16,384 input
resource rows for shared Core, while the existing QA projection keeps its
32-node limit. Coalesced waiters receive one matching state/row pair; deferred
cache delivery rechecks the two-second TTL and observation identity. Missing
node state is not positive. The generated Core asset contains the exact
updated source. No live membership, ACL, quorum, or atomic cluster snapshot
is established. The mixed-resource view is not a complete census; concurrent
writers and future native resource shapes remain unqualified. Large clusters
and legacy manifests may be refused by the new conservative limits. All
filesystem and browser budgets are cooperative, not hard deadlines. Native
manager major is observed but its exact build is not pinned; package and
payload authenticity are not proven. A partial package installation or an
unavailable payload may now withhold otherwise useful package diagnostics.

Ten new Python tests cover exact budget reuse, matching and changed package
observations, same-byte manifest/runner replacement, expired and late calls,
no third query, and redacted preview. Six new isolated JavaScript tests cover
unknown and invalid census, limits, mixed versus dedicated queries, failed
waiters, coherent delivery and expired/invalidated cache. No native PVE
browser or workload was exercised.

## I3A — replacement QA runner qualification: initial environment gate

The existing I2B runner result contract binds pinned job bytes, candidate,
provenance and runner incarnation to bounded stream/report/exit claims, but
it does not acquire or authenticate the real process. The installed worker,
runner and historical publication paths remain explicitly held. Reuse the
existing contracts rather than add another parallel acceptance model.

Executed the existing read-only `tools/cgroup_containment_observation.py`
against the disposable local development container. The cgroup v2 mount is
read-only, visible membership is root, and cgroup.procs/events/kill files are
visible. The tool returned exit 2 with delegation_verified=false,
containment_verified=false, measurement_allowed=false and release_allowed=false.
This is a blocker, not evidence of native containment. No cgroup, VM, network,
process tree or PVE resource was created or changed during this observation.

Next qualification sequence, on a separately authorized isolated PVE9.3 /
Debian13 lab and exact candidate only:

1. Pin a disposable lab scope, candidate artifact digests, campaign, explicit
   owner approval and known native process/ACL identities. Confirm writable
   delegated child scope without touching the host root scope.
2. Exercise a fixed synthetic executable before any real QA command. Establish
   create-only invocation identity and bind worker/runner PID, boot ID and
   start ticks. Start contained, capture both streams with independent 4 MiB
   limits and an explicit monotonic deadline; retain no raw output in status.
3. Verify normal exit, nonzero exit, overflow, timeout and cancellation. Include
   a detached descendant and an inherited pipe holder. Check no escape or
   lingering descendant, direct-child reap and final scope emptiness using
   native evidence. Failure or unavailable observation stays unknown/held;
   never use process-group success as proof of cgroup containment.
4. Reconcile bounded report and progress bytes against the exact invocation and
   terminal job, corroborate retained readback and cancellation observations.
   Test partial publication and lost worker; do not infer cleanup or replay.
5. Only after the synthetic lab gate passes, independently authorize bounded
   native read-only probes and then individually admitted disposable resources.
   Reconcile pmxcfs/quorum, ACL, candidate provenance and hardware observation
   before any real QA scenario or lifecycle test.

I3A is started but not qualified. The current local environment cannot satisfy
step 1. A replacement executable, native delegation and all live workload
operations remain HOLD; no remote host was accessed for this checkpoint.

## I3A/B — local synthetic runner capture and direct-child identity

The previous environment gate was repeated: cgroup2 mount is read-only,
visible membership is root, controls are visible, exit 2. Delegation,
containment, measurement and release are not verified. No cgroup mutation.
The development-only `tools/qa_synthetic_runner.py` exercises eight constant
non-forking Python fixtures with no arbitrary argv, native PVE command,
network, device access or workspace persistence. It is not installed in DEB.
Both pipes are multiplexed, read in bounded chunks, and hashed incrementally.
Each stream accepts at most 4 MiB (one excess byte detects overflow). The
fixed known fixture expectations are checked independently against sizes,
digests and exit status. Raw output is never returned. Incomplete capture
reports null digests, not a digest of the partial stream. Timeout after both
EOFs is distinguished from pipe timeout. Cancellation is a deterministic
fixture trigger on the first received bytes, not a durable user request.
The direct child is killed if needed and reaped with a separate two-second
wait; unreaped state cannot pass. Repeated CLI observations covered normal,
nonzero, exact dual limit, stdout overflow, stderr overflow, pipe timeout,
exit timeout and synthetic cancellation, all eight passed.

The fixed interpreter waits on stdin before fixture code. Bounded proc stat
and boot ID records corroborate worker and direct-child PID/start ticks and
parent relationship twice before the release byte. A changed identity,
malformed record or unavailable process refuses release. These local reads
are not atomic and do not authenticate the executable, interpreter startup,
process namespace, candidate or any external worker. The cooperative 0.5/5s
fixture deadline and separate reap timeout are not hard end-to-end bounds;
process creation and kernel I/O may block. This harness deliberately never
creates descendants, so detached descendants and inherited pipe holders are
not tested. Do not enable real QA commands with this mechanism.

## I3C — initial result composition

The real fixed normal fixture output lengths and digests match the existing
I2B `_output` contract. A test combines those measured stream claims with
synthetic retained job/invocation/exit records and `live_pass=false`; I2B
returns `runner-adverse-held` with native and resource-release flags false.
This is an initial compatibility test, not real invocation provenance or
publication. Native lab gate, signed candidate, scoped durable job, report
readback and cancellation remain outstanding. No installed runner is changed.

The next native slice requires an independently authorized disposable lab
with writable delegated cgroup v2, bounded resource scope, exact candidate
pin, a fixed synthetic executable and a verified clean starting scope. Test
normal exit, overflow, timeout, cancellation, detached descendant and pipe
inheritance, then verify scope emptiness and cleanup before considering any
native QA probes. Do not use a production root cgroup or a lab allocated to a
different project. No remote host was accessed in this checkpoint.

## I3C — local invocation publication claim composition

Development-only `tools/qa_invocation_publication.py` composes the held I2B
runner result with a separately pinned canonical publication observation
(maximum 4096 bytes). The exact retained receipt, generation, node job,
invocation, declared runner executable digest from the provenance record
and report digest must agree. A second observation must match byte-for-byte.
A purported create with an already existing digest is contradictory; an
existing identical report is only a historical claim. A missing readback,
unknown create outcome, conflicting digest or unresolved cancellation stays
held. A matching publication claim retains the underlying adverse or held
runner result classification and cannot authorize execution, replay, cleanup,
resource release or publication. The executable hash is a supplied claim,
not a measurement of the executable, and absence of a prior digest is not
proof of absence. Cancellation status is not an authenticated user request.
This model performs no filesystem I/O, signals or native operations; it does
not prove create-only atomicity, durability, retained readback or containment.

The grouped local regression reproduced a race in the two prior synthetic
overflow fixtures: a fixed child could finish with exit 0 before the parent
could stop it. The fixture now explicitly flushes and waits after writing
its excess byte; the bounded capture still rejects overflow, discards partial
digests and requires direct-child reap with the expected SIGKILL. Ten repeated
overflow probes exercise that exact behavior. This only corrects the synthetic
test fixture; it is not a change to a native runner or its termination policy.

I3C native admission was rechecked using the read-only cgroup observation.
The local mount remains read-only; controls are visible but delegation and
containment are unverified. Next native stage is blocked pending an explicitly
authorized disposable PVE 9.3/Debian 13 lab and exact candidate. Do not use a
production cgroup, infer authorization from a matching claim, or reuse an
unrelated project's lab. No installation, publication or remote operation.

## I3C — local fixed publication and cancellation readback

`tools/qa_synthetic_publication.py` is development-only. The public exercise
uses a fresh mode-0700 temporary directory, a fixed payload and fixed names.
It syncs an exclusively created staging inode, links it without replacement,
unlinks the staging name, syncs the directory, then checks a bounded regular
single-link file against the fixed bytes and observed identity. It does not
write retained job evidence. Pre-existing bytes are not overwritten. Failed
sync, an injected error after successful link, and racing creation retain a
held outcome. Tests cover links, FIFO, stale staging, conflict and changed
readback. This is not a crash/power-loss test or proof against a hostile
same-UID actor; no native persistence, cancellation or publication qualified.

`tools/qa_cancellation_readback.py` reviews bounded canonical claims pinned
independently before and after. Request ID, acknowledgement and exact
invocation/publication digest must agree. A changing or contradictory record
stays held. Even a matching acknowledgement is only a claim; underlying
publication conflict and adverse runner classification remain visible. No
signals, authenticated user requests, actual retained markers or replay.

Next native gate (not an execution authorization): select a separate disposable
PVE 9.3/Debian 13 lab, pin the exact candidate and test plan, obtain owner
approval, verify no production resources, verify writable delegated cgroup
and clean initial scope, then qualify resource bounds, detached descendants,
inherited pipes, cancellation and final scope emptiness with native evidence.
Do not reuse another project's VM or run against a production cgroup. Local
read-only cgroup observation remains exit 2. Installation/publication HOLD.

## I3 native synthetic lab plan preparation (draft)

A fixed development-only plan review now rejects foreign pins, ambiguous
case inventories, scope changes, limit changes and retry policy changes.
The proposed fixed caps and 11-case matrix are in
`docs/QA_NATIVE_LAB_PLAN_DRAFT.md`; they are unmeasured and unapproved.
The previous source archive was verified byte-for-byte, but that is not
native executable provenance. Matching canonical plan bytes give only a
held claim. No lab, real fixture or executable selected; native fixture
for descendant, inherited pipe and resource-limit cases and a hard outer
watchdog still require design and separate qualification. The local read-only
cgroup observation remains exit 2. No native execution or publication.
