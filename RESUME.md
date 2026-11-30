# PVE Toolkit 0.1.0 — private Stage 96B-B3

Base: Stage 96B-B1 (`79573ca`) plus recovered uncommitted Stage 96B-B2 Core SSH worker and deferred refresh changes. Stage 96B-B3 closes the public Virtual NVMe write admission gap; no durable publication or automatic recovery release is implemented. REST writes, worker submission/dispatch, CLI mutation commands (including dry-run) and UI writes refuse; read-only inspection and repair preview remain. Native activation hooks and internal engine helpers are not newly qualified by these gates.

Executed: 560 Python tests across 79 files, 139 subtests; 95 JavaScript tests. Initial grouped run timed out in one group, individual reruns passed including installer admission. Six reproducible private DEBs, 287 unique payload files, three conffiles, zero collisions and six disposable dpkg refusal probes. Build/payload/refusal digests agree. Source scope audit passed without an external identity policy; no license or provenance approval implied.

Next: isolated pmxcfs quorum, durable pre-mutation intent and cross-node concurrency contract; delegated cgroup v2 containment and cancellation, native task observation/ACL tests. See docs/VNVME_DURABLE_RECOVERY.md. Local cgroup mount remains read-only; no live qualification, no host or VM changes, no installation or publication. Stage 97G external historical materials remain open.
