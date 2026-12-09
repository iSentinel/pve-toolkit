# PVE Toolkit 0.1.0 — private Stage 96B-I3 authenticated builder dependencies

Restored `7696c277d6229fb804ef50bb9c0f6d75013d6aba`, complete 10-file
manifest, Git fsck and 718/718 tracked archive bytes. Existing signed ISO
on Proxmox `/var/lib/vz/template/iso/proxmox-ve_9.3-1.iso`, 1808074752
bytes. Last confirmed VM117 stopped, config SHA-256
`db673f7fba37d9fd4ec103f7ac93f1731cb35ffce055910cd546e7efc955d62f`.

Signed Debian indices (stable, updates, security), 16 selected DEBs and
static ELF trees from pinned package bytes verified through Gateway. 17
unique ELF objects; assistant tree 8 and xorriso tree 12 including the
executables. No vendor execution or system package installation. Exact
local summary and held validator/tests added. Related regression 63
Python / 105 subtests, 117 JS, full Python NOT_RUN.

Next resource containment: read-only cgroup v2/systemd capability
observation passed; intended transient resource/deadline smoke dispatch
blocked before Gateway job ID, NOT_RUN. Do not retry or circumvent.
Aggregate enforcement, dynamic dependency closure, complete isolation,
independent hard watchdog, assistant CLI/schema, ISO output and guest
installation HOLD. Continue permitted offline/read-only review; separately
qualify an acceptable execution environment before any vendor run.
See `docs/QA_AUTHENTICATED_BUILDER_DEPENDENCIES_V1.md`.
