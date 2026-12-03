# Native fixture and outer watchdog draft — HOLD

Development-only source candidates in `tools/qa_native_fixture_draft.py`
cover detached descendants, inherited pipe holders and a bounded fork-cap
observation. Exact source bytes are inventoried by SHA-256. They were parsed
and compiled, not executed. The fork-cap marker does not establish cgroup
attribution, memory or CPU enforcement. The candidates have no dispatch
entrypoint and are not an approved executable or an authenticated lab fixture.

`tools/qa_outer_watchdog.py` models a monotonic absolute round budget of
180 seconds, a 10-second case cap and a reserved 5-second cleanup budget.
Local tests use only fixed non-forking Python children with discarded I/O;
normal completion, nonzero exit, timeout, late observation, invalid inputs,
spawn failure and uncertain cleanup are tested. The local exercise uses
one second for completion and one second for direct-child cleanup. This
is not a hard outer watchdog: Popen, kernel waits, and kill/reap may fail or
block; descendant containment, durable cancellation and independent process
identity are not established. No local result grants execution authority.

## Next admission review (started)

The existing cgroup observer is read-only and has no authority to create,
move or clean up tasks. It returned exit 2 with a read-only mount. The
next independent step is an exact lab preflight claim contract: bind the
lab/campaign, boot identity, delegated scope identity, ownership, controller
values, initial emptiness and fixture/runner digests to an independent
receipt. Separate actual acquisition and authenticated owner approval from
claim consistency. Native execution requires an independently qualified
writable delegated lab, external watchdog, bounded stream capture, actual
resource enforcement and final cleanup evidence; unknown state must HOLD.
No native scope allocation, execution, cleanup, installation or publication
is admitted by this checkpoint.
