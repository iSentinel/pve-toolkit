# PVE Toolkit 0.1.0 — private Stage 96B-G5

Base `239e31c`; archive and bundle SHA-256, Git fsck PASS. Restored from bundle.
G5: selected native device observation repeats local and SAN GETs inside one
45-second acceptance budget (15-second per-request cap). Exact selected
records and local child records are compared privately, not emitted. Reported
positive capacities are compared without claiming identity. Per-path evidence
classifies known path/checker/ANA states, rejects malformed/duplicate path
labels and list/count disagreement, and feeds adverse hints to advisory
preflight. No write authority or actual device access.

Full grouped regression: 736 Python tests across 93 files / 423 subtests,
99 JS; targeted expanded group 150 / 42 (included in totals). Initial seven
fixture failures required the new four-read contract; rerun PASS. Structural
source audit PASS. No changes in source/, addons/, installer/. Six DEB and
refusal results from G3/G4 are historical, not rerun here.

G6 initial read-only installed-source review: PVE 9.3.1 disks/list requires
Sys.Audit on / or /nodes/{node}; SAN luns allows node Sys.Audit or
Datastore.Allocate on /storage. SAN code redacts used-by-guest absent VM.Audit.
No non-root live calls or ACL changes, no actual inventory GET, no hardware
qualification. Next: test explicit incomplete/ACL-dependent evidence without
assuming absence is clearance. External rights audit, installation, production
mutation and publication remain HOLD.
