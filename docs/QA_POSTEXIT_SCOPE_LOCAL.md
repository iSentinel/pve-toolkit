# Local synthetic post-exit scope composition — HOLD

`tools/qa_postexit_scope.py` composes the existing narrow direct-child
cleanup claim with two descriptor-relative observations of a synthetic
empty leaf. The caller must retain the original directory descriptor and
provide the original scope identity pin and a binding pin over the exact
reservation and scope identity. The named leaf and held descriptor must
still agree. The existing synthetic acquisition validates the bounded
regular-file inventory, exact controller values, empty `cgroup.procs`,
`populated 0`, `frozen 0`, `pids.current 0`, and absence of nested entries.
The journal, parent identity, scope identity and both inventories must
agree on readback. All returned authority and native verification flags
remain false. Positive diagnostics describe only matching synthetic claims.

The tests use temporary regular files, existing signed test reservations,
and narrow cleanup claims; no native cgroup writes or descendant fixtures.
They cover nonempty/conflicting controls, missing or uncertain cleanup,
wrong binding or descriptor, replaced scope, child directory, deadline,
receipt size/type and changes between samples. The five-second budget is
cooperative, not a hard watchdog. The caller-supplied binding is not
independent attestation. In particular the synthetic scope pin includes
metadata and is unsuitable as an authenticated native cgroup identity.
The two observations do not exclude transient population, scope escape,
rollback, external mutation or power-loss. A native empty cgroup alone
would not demonstrate that a task never escaped it. Do not use this
regular-file fixture observer as a native kernel pseudo-file parser.

## Native admission recheck (next stage)

The existing read-only native environment observer returned exit 2:
cgroup2 is read-only, visible root only; required controls are present,
but delegation and containment are not verified. No native lab selected.
Remaining critical path is a separately approved disposable PVE 9.3 /
Debian 13 lab, independently pinned scope/candidate/runner and writable
delegation, hard external watchdog, and actual descendant/pipe/limit
qualification. Follow the existing `QA_NATIVE_LAB_PLAN_DRAFT.md` matrix.
Before an execution approval, obtain a lab identity and explicit scope;
recheck no production resources, control ownership and initial emptiness.
No installation, removal, publication, native execution or scope mutation
is authorized by this checkpoint. Do not allocate a VM of another project.
