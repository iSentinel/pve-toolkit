# PVE Toolkit 0.1.0 — private Stage 96B-G6A

Base `cf006ec`; archive and bundle SHA-256, Git fsck PASS; working tree retained.
G6A offline: explicit initial/final native endpoint visibility, absence and ACL
never verified; keep redacted projections from both observations and preserve
positive usage, partition, path and size risk evidence across both reads.
`device_observed` and `overlap` describe either observed snapshot. `complete`
means corroborated endpoint observations, not full inventory visibility.
No raw guest IDs, storage IDs or process strings are emitted. No live ACL GET,
principal provisioning, hardware access or host mutations.

Full grouped regression: 741 Python tests across 93 files / 427 subtests,
99 JS; 142 SAN/Storage tests / 40 subtests included in totals. Structural
source audit and git diff --check PASS. No changes in source/, addons/,
installer/. Six package build/refusal results from G3/G4 are historical.

G6 live non-root/token and partial visibility qualification remains open.
H1 initial source review: dormant Core integration `_restore()` trusts the
manifest path and copy name without verifying bytes or current anchor identity;
marker stripping is not ownership proof. See docs/INTEGRATION_ROLLBACK_REVIEW.md.
Direct integration CLI remains HOLD. Next offline work: exact manifest and
rollback compare-before-write model; no actual host integration. Hardware,
containment, native fencing, rights audit, installation and publication remain HOLD.
