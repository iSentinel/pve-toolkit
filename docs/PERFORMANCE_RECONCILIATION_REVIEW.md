# Performance retained worker review — initial F1

Read-only source review at E3. `run_job_worker()` calls `claim_worker()`,
executes outside the state lock and then calls `write_state()` under a
new lock without comparing the current reservation to the claimed
worker. A changed or replaced state could therefore be overwritten by
an old worker. `_read_state_bytes()` checks type/ownership at open and
bounds length, but does not corroborate descriptor metadata and named
identity after reading. The cancellation marker is checked by pathname
and has separate durability handling. Review claim/terminal identity,
namespace replacement, cancellation races and retained observations
before further runtime changes. No measurement, process signal, live
qualification, retention release or production modification performed.
