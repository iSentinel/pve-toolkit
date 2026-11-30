# Virtual NVMe command capture — private Stage 96B-A

The API wrappers now use `PVE::VirtualNVMe::Capture`, with raw dual-stream reads,
a combined 2 MiB limit and a monotonic 60-second deadline. The version probe
has a 4 KiB limit and five-second deadline. A direct child runs in its own
process group; cancellation, read failure, deadline and output overflow
attempt to signal the group and reap the direct child within one second.
No shell is invoked by the capture module. Native task output is bounded.

Nonzero or malformed mutation results and capture failures are unknown
outcomes, not permission to retry. Transfer rollback and recovery release
are refused when the in-memory transaction records an uncertain native
result. A failed attach or backing deletion does not prove the volume is
still unused or preserved. The read-only helper allowlist is the exact
three-argument layout/candidates/preflight/verify/repair-preview form.

## Remaining HOLD

The original process group is not a complete descendant containment boundary:
nested sessions, inherited descriptors, native worker signal handling,
cluster task cancellation and remote execution need isolated PVE qualification.
A successful direct child exit is not proof that descendants have exited.
Ordinary mutations lack a qualified durable cross-worker unknown-outcome
barrier. Transfer/migration and package lifecycle remain held. Do not deploy
or use this checkpoint as a live acceptance result.

## Executed offline evidence

- Virtual NVMe: 49 tests passed, including 10 new Perl capture tests.
- Payload and recorded host path comparison tests: 7 + 7 passed.
- JavaScript: 93 passed.
- Double build of all six private DEBs: matching hashes; payload verification
  found 287 files, three conffiles and zero file collisions.
- Full Python regression timed out, with one observed failure from the old
  payload count. That count and the separate recorded host comparison count
  were corrected; full regression remains unverified. No new dpkg refusal,
  live host collision scan or hardware/browser acceptance is claimed.
