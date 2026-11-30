# Time Sync reconciliation — Stage 96B-E1

Native task status already compared the exact UPID and task fields, but
did not corroborate the separate reported owner. Match the full owner
from UPID when no tokenid is present, or the exact user and tokenid pair
when native PVE splits token identities. Missing token identity, another
token, another user or contradictory representation returns unavailable.
This is an additional consistency check, not evidence of a demonstrated
authorization exploit. Existing ACL and record checks remain in place.
If native PVE filters tokenid and reports only the base user, results are
withheld until live token status delivery is qualified. No task replay or
retention authority granted.

Next E2: review peer transport total deadline, strict JSON, membership
read consistency and certificate rotation. The current HTTPS connection
uses a socket timeout and the response parser accepts JSON objects but
does not reject duplicate fields or nonfinite numbers. Neither change is
implemented at this checkpoint. Live non-root/token, peer TLS, retention
and external-writer qualification remain pending.

## E2 — peer transport offline qualification

Use a single 45-second monotonic budget, split the remaining connect
budget conservatively between numeric-IP TCP and TLS setup, and interrupt
established socket I/O at the deadline. Disable implicit reconnection.
Check selected membership IP and exact leaf before credentials and after
response; keep CA validation. Membership reads are bounded at 1 MiB. JSON
responses are bounded at 8 MiB and 64 nesting levels, reject duplicate
keys, nonfinite numbers, invalid UTF-8 and ambiguous HTTP framing. Reject
truncated declared-length responses and non-identity content encodings.

Local socketpair and ephemeral TLS tests exercise slow headers/body and
the HTTP connection-close case. This is a network deadline, not a hard
wall-clock guarantee for a stalled filesystem, DNS/system scheduling or
JSON processing. Repeated selected identity checks do not prove an atomic
membership snapshot, quorum, absence of an intervening change, CA rotation
or live peer authentication. Custom peer certificates remain held. No
peer request to production or live certificate rotation was performed.

## E3 — initial retention and result stability review

`reserve()` currently checks names/count under a cooperating directory
lock, then calls `write_record()` which uses `os.replace`. This is not
create-only against a noncooperating writer. `_read_record_bytes()` checks
file ownership and type at open, not stable metadata at end of read.
`get_result()` releases the directory lock before native status and does
not re-read the retained envelope after reconciliation. Assess bounded
readback, stable identity and create-only publication separately, including
namespace replacement, external writers, crash recovery and capacity.
No deletion, automatic replay or retention authority is granted.


## E3 — offline reservation and result stability

Initial publication uses a synced temporary file and create-only hard
link, then removes the temporary name, syncs the directory and checks
readback. Existing targets are preserved. The worker retains a byte and
metadata snapshot of its reservation, including directory identity. A
changed snapshot refuses terminal publication. Delivery repeats the
record and ACL checks after native status. Access time is deliberately
excluded from the fingerprint. Inventory charges the requested budget
on stability failure. The 16 MiB logical admission budget reserves the
full 1 MiB maximum for each pending task and the prospective task;
terminal entries charge actual bytes. Invalid/unrecognized entries and
scan deadline exhaustion refuse new work without pruning.

Limitations: hard-link support and fsync behavior are tested on the
local disposable filesystem only. The final terminal replace is not a
compare-and-swap against noncooperating writers; directory and identity
checks are observations, not fencing. A replacement between publication
and readback with identical bytes is not excluded. Transient temporary
files and filesystem overhead are outside the logical budget. The
namespace is under /run and does not establish power-loss persistence.
The two-second scan budget is cooperative, not a guarantee against a
stalled filesystem. The status/ACL checks do not establish atomic native
state. No automatic deletion or replay is authorized.
