# PVE Toolkit 0.1.0 — private Stage 96B-I3 local runtime dependencies

Base `de53cf78e59b709dee5b28e3ad719bacc7347a7a`; archive/bundle SHA-256,
Git fsck and all 624 archived tracked file bytes match. Added development-only
self dependency observation with bounded module-origin and mapped-file census,
regular opened file hashes and device/inode corroboration, repeated metadata
and observation checks, exact supplied digest pin, and fixed held diagnostics.
Local isolated no-site import-only smoke matched 79 locators against a
self-generated pin; site-enabled smoke held on unknown origin. No proof of
loaded bytes, complete dependency closure or independent trust. See
`docs/QA_RUNTIME_DEPENDENCIES_LOCAL.md`.

Focused regression: 149 Python tests / 307 subtests across 14 files, 12 new
Python tests; JavaScript 117 tests. Focused selection differs from previous
checkpoint; full Python regression NOT_RUN. No runtime/DEB changes. See
`docs/STAGE96BI3_RUNTIME_DEPENDENCIES_EVIDENCE.json`.

Next: child runtime identity and ready barrier review started. Existing gate
checks PID/start ticks but not actual child executable or dependency identity,
nor readiness after interpreter startup. Need bounded corroboration and fail-
closed release, independent trust, durable challenge authority, separate
approved writable delegated lab and native containment. Local cgroup read-only.
Execution, installation/publication HOLD. No remote changes.
