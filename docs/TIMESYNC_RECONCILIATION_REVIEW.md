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
