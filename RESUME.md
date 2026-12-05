# PVE Toolkit 0.1.0 — private Stage 96B-I3 local gate sequencing

Base `c0fef8512248f22530371cccb41b8741a2f2bc98`; archive and bundle SHA-256,
Git fsck and all 636 archived tracked file bytes agree. Private development-only
fixed-child sequence composes signed ready and challenge reservation, fresh
sample, exact record readback, expiry/deadline checks, single gate write and
separate acknowledgement/exit/EOF, with direct-child reap. A real fixed local
child completed using self-generated ephemeral signatures and local ledger.
Fault tests refuse replay, drift, expiry, uncertain reservation/delivery/ack
and cleanup. All authority remains false. See `docs/QA_GATE_SEQUENCE_LOCAL.md`.

Focused regression: 184 Python tests / 327 subtests across 17 files (13 new);
117 JavaScript tests. Full Python regression NOT_RUN; focused selection differs
from prior report. No runtime or package changes. See
`docs/STAGE96BI3_GATE_SEQUENCE_EVIDENCE.json`.

Next: durable phase record and crash reconciliation review started; the
reservation does not distinguish a crash before or after gate write. No
replay or completion inference from missing phase evidence. Local storage
rollbackable, hard deadline and containment unqualified, cgroup read-only.
Separate approved lab, independent trust, native dependency closure and rights
review remain required. Installation/publication HOLD. No remote changes.
