# PVE Toolkit 0.1.0 — private Stage 96B-I3 local gate phase journal

Base `8f9e89cccba8ff551106fb7bc90ee8bf1d3847cc`; archive/bundle SHA-256,
Git fsck and all 640 archived tracked file bytes agree. The development-only
fixed-child sequence now requires create-only intent/write-returned/terminal
phase records bound to the exact reservation and prior record digests.
Private descriptor-relative exclusive creation, fsync and exact readback;
read-only prefix reconciliation, gaps/conflicts/uncertainty held. No replay
or authority. Real local fixed child and abrupt subprocess exit after intent
exercised; injected faults are not actual power-loss qualification. See
`docs/QA_GATE_PHASE_LOCAL.md`.

Focused regression: 192 Python tests / 311 subtests in 18 files (13 new),
117 JavaScript tests; full Python regression NOT_RUN, selection differs
from previous. No runtime or package changes. Evidence:
`docs/STAGE96BI3_GATE_PHASE_EVIDENCE.json`.

Next: durable cleanup evidence and lifetime reconciliation review started.
Terminal phase precedes direct-child reap; cleanup result exists only in
memory. Missing records cannot prove non-delivery; exact records cannot
prove persistence, execution or cleanup. Store rollbackable, claims not
authenticated, cooperative deadline and native containment unqualified.
Separate approved writable delegated lab, dependency closure, hard watchdog,
independent trust and rights review remain required. Installation and
publication HOLD. No remote changes.
