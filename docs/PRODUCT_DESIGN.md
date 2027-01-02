# PVE Toolkit — observation workspace

## Direction

PVE Toolkit is a native-first extension of the native PVE 9.3
workflows. Its UI is organized around observed capabilities, storage inventory,
performance, and diagnostics, not a parallel
management system. Historical operational records are not imported. Existing
server records must not be deleted as part of product development. Mandatory
origin, copyright and license information must be retained and reviewed before
any distribution; the product identity does not establish distribution rights.

## Workspace overview

- Overview header on a neutral surface; only its left edge and the headline take
  the colour of the state. It shows the number of problems, the nodes observed
  and CPU, memory and storage. If a node is silent, a value covers the rest and
  says how many nodes or storages it stands for. Version, scope and the age of
  the data are in the last line.
- Native theme tokens for light/dark mode, compact spacing and readable typography.
- The first tab, Requires attention, lists problems with the node, the next step
  and a jump to the native page, grouped by node, with a search field and
  buttons for the severity. A warning can be hidden for 1, 7 or 30 days with a
  reason; a critical problem cannot. Hidden lines are a setting of the user in
  this browser (`ui/core/78-problems.js`) and are always counted. Nodes, Capabilities and Storage visibility follow.
  The page refreshes itself every 30 seconds while it is visible.
- The same list shows problems inside the modules: UPS, SR-IOV and Time Sync.
  `ui/suite-attention.js` holds these checks. A check must use an answer that a
  node gives quickly, because it is repeated with every refresh.
- Capabilities replaces a previous overview tab label;
  Storage inventory and Diagnostics replace older navigation labels. Internal
  component identifiers remain unchanged where required for existing contracts.
- Missing or invalid metrics remain Unknown; values are HTML-encoded. The existing
  refresh and stale-response mechanisms remain. The coverage label is observational,
  not a certification of completeness or health.
- Native Storage and Journal delegation preserved; standard PVE tasks provide
  operational history. No new write operation or data migration.

## Remaining work

Independently redesign module workspaces (Storage, Performance, SR-IOV, Time Sync,
Virtual NVMe and optional QA). Remove unused inherited styles, visible strings,
legacy routes and obsolete manuals by evidence-based review. Define a versioned
fresh-state contract for future support bundles and module state; do not adopt
old records by default. Preserve safety and task invariants. QA resource admission
remains blocked pending an independent disposable-VM policy. Qualify browser
layouts, keyboard navigation, both native themes, ACL, real hardware, and package
lifecycle in an isolated lab. The current design is code-tested, not browser-tested.

## Storage inventory workspace

Group native observations by plugin registry, visible storage configuration,
selected-node status and SAN connectivity. Keep source summaries and individual
records adjacent by deterministic ordering. Show supported/configured content
as descriptive metadata only; do not infer operation permission or plugin
compatibility. Optional malformed metadata is unknown; excessive row counts and
duplicate callbacks cannot pollute the displayed results. Encode all data columns,
keep native management navigation and no custom editor. This is an offline UI
slice; the ExtJS grouping layout and native ACL behavior require browser tests.

The SAN rows also count connections by the state that PVE reports, for example
`2 · Connected: 1, Reconnecting: 1`. A problem changes the status to Warning or
Failed and colours the row with the classes PVE uses in its own lists. An iSCSI
session or NVMe-oF controller that is connected but offers no volume is a
warning. A target that is known but not connected is not a problem by itself.
Names of targets, volumes and addresses are still never copied into the page.
A node that does not answer is a warning; a refused request is not.
The page shows the state at the time of the last refresh.

## Performance workspace

Separate passive resource/network observations from explicitly initiated host,
filesystem, TCP and RDMA measurements. Default to observations; keep both tab
groups lazily rendered. Keep existing node permission checks, cancellation and
benchmark parameters. No benchmark starts during workspace configuration.
Remove inherited backup/bundle/integration-temp cleanup UI, two API registrations,
capability flags, CLI commands and related retention/cleanup algorithms. Generic
filesystem analysis remains; it can report ordinary file names within the selected
path but does not interpret them as old product history or deletion candidates.
Existing job/state retention and native hook qualification remain separate open
work. Browser layout, hardware execution and non-root ACL are unqualified.

## SR-IOV observation workspace

Use the shared responsive metric layout for observed adapter counts, readiness,
restore state, drift and recovery indicators. Missing metrics remain Unknown;
zero is retained. Load child view factories only on activation/render, once per
view; preserve existing menu IDs and critical recovery warnings. Reject wrong-node
responses and stale requests. Manual recovery acknowledgement is unavailable
without consistent recovery fields; refresh invalidates the earlier dialog's
admission. This does not replace server-side validation or qualify a mutation.
Synchronize generated Core asset with the tested SR-IOV source fragments. The
adapter, VF assignment, firmware and change-management workflows still require
independent redesign and state/operation review.

## SR-IOV inventory and reported jobs

Distinguish no reported VF owner from free capacity; reject duplicate PCI
identities and contradictory owner counts. Encode rendered fields, retain
unknown/zero semantics and clear stale observations during refresh. Require
explicit configuration via the toolbar, with the existing inspect/plan/apply
admission unchanged. Report job observation failures rather than retaining old
rows. This does not redesign backend job retention or qualify any operation.
Firmware, backup/rollback, ACL and browser/hardware qualification remain open.

## Time Sync clock observations

Replace the flat overview with the common workspace metric grid for Chrony,
synchronization, reference, offset, VMClock and PHC count. Distinguish a reported
zero PHC count from an incomplete observation; validate matching count and list,
unique device identity and bounded network metadata. Show version mismatch and
hardware PHC guidance. Explicit refresh clears older results; stale and wrong-node
responses do not update the view. Existing host and guest configuration workflows
are unchanged and still require redesign and qualification. No live time changes
or guest commands. Browser and theme qualification remain open.

## Time Sync host and VM observations

Host Clock uses the shared metric grid and expandable command diagnostics.
Require the selected node in host responses, valid unique source names and an
explicit preference choice. Confirmation includes the selected sources and
preference; the draft and permission freshness are rechecked. Reported source
counts do not establish Chrony command success. VM inventory opens and refreshes
without guest inspection; inspecting visible guests is a separate explicit
operation. Passive runtime placeholders remain unknown. Clear previous rows on
refresh and bound the inventory. Existing backend permissions, native task
handling and execution restrictions remain required. No browser or live guest
acceptance claimed.

## Virtual NVMe observation workspace

Use the common header and metric grid for VM state, reported namespace count
and recovery barrier. An invalid or unavailable layout is unknown, not an empty
VM. Require matching VM identity, bounded unique namespace indices, and a
separate fresh recovery report before enabling disk-changing controls. Clear
stale rows and invalidate older requests; encode table values. Unparseable
namespace indices fail closed; diagnostic/repair UX for malformed layouts still
needs qualification. Preserve the existing unused-volume backup warning and
native snapshot/clone/migration limitations. Existing backend authorizations
remain necessary. This is a first observation slice, not an authorization or
full dialog redesign. No live backing volume, VM or browser acceptance.

## Status format

The functions are in `ui/core/35-status.js` of the Core package. A status has
three separate parts:

| Part | Values | Function |
| --- | --- | --- |
| Severity: the worst problem found | `ok`, `warning`, `critical` | `S.overallState` |
| Coverage: how much could be read | `complete`, `partial`, `none` | `S.overallState` |
| Age of the data | fresh or stale | `S.isFresh`, `S.staleTimer` |

- "Healthy" needs severity `ok`, complete coverage and fresh data.
- Missing data never hides a critical problem. "Unavailable" means that no
  node answered; it has the same colour as "Degraded".
- Pages without automatic refresh mark their data as stale after five minutes.

`S.failure` gives the reason of a failed request and the text for the user:

| Reason | HTTP status | Shown as |
| --- | --- | --- |
| `forbidden` | 401, 403 | information, the user cannot repair it |
| `timeout` | 504, 596 or a timeout in the browser | warning |
| `unreachable` | 595 | warning |
| `failed` | all others | error with the message of the API |

Used by the overview, Diagnostics (alerts, doctor, logs), Time Sync overview,
Storage inventory, the UPS pages, Performance, Network / RDMA, Virtual
NVMe and SR-IOV. Storage inventory and the UPS pages keep their own colours. Performance
and Virtual NVMe data, which decides if an action is offered, is old after 15
seconds.

In SR-IOV a line above the view (`S.readNote` in `15-status.js`) tells why the
data is missing or that it is old. A table without data shows "no records"
only after a successful read. A late answer of an older request changes
nothing. In the cluster table a node is "Available" only when it reported all
values, "Partial" when some are missing, and "Unavailable" without a valid
answer; the line above the table counts the nodes that are not "Available".

## Diagnostics visible log observations

Filters only apply to a successful current log observation. Pending/unavailable
responses retain their status and cannot become apparent zero counts. Ignore
settled or older callbacks; clear rows on refresh, and export only nonempty
visible records from the current result. Label records separately from live
health; retain native journal scope and existing ACL. No old product history
adoption or cleanup. Support bundle collection, retained bundle selection and
fresh-state policy remain separate open work. No browser acceptance claimed.

## scoped Diagnostics reports

Retire broad Core collection and historical archive download pending independent
ACL and fresh-state qualification. Keep explicit visible log export and offer a
separate metadata-only observation report. A zero-count successful observation
is distinct from denied or unavailable data. The report is not a support bundle
or current health verdict. See SUPPORT_SCOPE.md and FRESH_STATE_REVIEW.md.
