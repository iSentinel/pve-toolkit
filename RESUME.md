# PVE Toolkit 0.1.0 — private Stage 96B-I3 independent provenance local slice

Base `a11afa852a7810463aa495fbc86d8aea97d5c274`; archive/bundle SHA-256,
Git fsck and 616 tracked archived file bytes matched. Added held signed
provenance composition for exact plan/preflight, supplied byte inventory,
independently supplied pins, and distinct operator/reviewer Ed25519 keys.
No actual runtime dependency closure, signer independence, trust provisioning,
challenge freshness/reuse or native permission verified. See
`docs/QA_NATIVE_PROVENANCE_COMPOSITION.md`.

Focused regression: 121 Python tests / 250 subtests in 12 files, 12 new tests
and 20 new subtests; JavaScript 117 tests. Full Python regression NOT_RUN;
last full run was acquisition (1066 / 1289). No runtime or package changes.
Structural source audit only. See `docs/STAGE96BI3_NATIVE_PROVENANCE_EVIDENCE.json`.

Next: challenge lifecycle / actual dependency closure initial review started.
Existing local publication and invocation claim contracts do not provide a
native challenge ledger. Independent trust, actual loaded dependency census,
durable consumption/readback, separately approved writable cgroup lab and
native containment remain required. Local cgroup read-only. Execution,
installation and publication HOLD. No remote changes.
