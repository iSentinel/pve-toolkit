# Native synthetic containment round — draft, HOLD

This is a review checklist, **not Owner Approval or a runnable plan**. The
source checkpoint verified for this review is
`31252314963c906d3fc5ec221dc1a4ade3ce9c50` (595 tracked files); the archive
SHA-256 is `ad9d946a5a04884b9947d07488c3b14e913e9d0ce8538a0accd69599ad003645`.
The source archive is not the authenticated native runner candidate.

## Required independent inputs

Before requesting an approval, identify a separate disposable PVE 9.3 /
Debian 13 lab, exact lab and campaign tokens, exact scope inventory, the
candidate artifact, fixed fixture and runner executable, and the preflight
receipt. Pin their SHA-256 values independently. Observe boot/process
identity, namespace, exclusive ownership, actual empty child cgroup,
delegated controls and lack of production resources. Do not use another
project's VM or the root cgroup. No actual lab or executable is selected.

Proposed conservative limits for a single synthetic round (not measured or
approved): 4 MiB per stream, 16 tasks, 128 MiB memory, 50 ms CPU per 100 ms,
10 s per case, 5 s cleanup and 180 s total. The outer watchdog must cover
startup, all I/O, cleanup and reconciliation; no automatic retries. Confirm
actual limits, swap policy and controller delegation before proceeding.
Unknown or changed observations stop the round and preserve evidence.

## Fixed ordered matrix

| Case | Required independent terminal observation |
| --- | --- |
| normal | Exact expected bytes/digests and zero exit |
| nonzero | Expected nonzero exit; no positive job result |
| dual-limit | Both streams at exactly 4 MiB, correct digests |
| stdout-overflow | Refusal, no partial digest |
| stderr-overflow | Refusal, no partial digest |
| timeout | Bounded failure, no live task after qualified cleanup |
| closed-pipes-timeout | EOF does not replace exit evidence |
| cancel | Authenticated request and terminal readback, not just signal |
| detached-descendant | No escape; independent membership and empty-scope evidence |
| inherited-pipe-holder | Bounded capture and no lingering holder |
| resource-limit | Observed cap enforcement without affecting other scopes |

All cases require an independently verified clean initial scope, exact
invocation and fixture identity, direct-child reap, final empty scope and
bounded readback. Verify no task escaped the lab; an empty cgroup alone does
not prove no escape. On unexpected state, do not issue an unverified cleanup
command. Preserve observations and obtain separate recovery admission.

`tools/qa_native_lab_plan.py` only validates canonical supplied plan bytes and
independent pins. A matching plan returns held, not approval. No actual
fixture for the three new native cases, hard outer watchdog, authenticated
owner approval or native preflight is implemented or verified by this slice.
Actual lab allocation and any workload execution remain HOLD. The installed
QA runner, installation/removal and publication remain disabled.
