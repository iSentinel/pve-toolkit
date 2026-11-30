# Native Journal delegation

Baseline: PVE 9.3.1, verified by read-only pvesh usage, API source inspection and root GET queries with `unit=pveproxy|pvedaemon`, `lastentries=3|5`, `structured=1`. The endpoint requires `Sys.Syslog` on `/nodes/{node}`. Actual structured results contained `ty=cursor`, `ty=host`, and entries with `t`, `p`, `id`, `msg`, `pid`. The installed widget converts `t` from microseconds to milliseconds. No actual log messages are included in this evidence.

The diagnostic panel requests at most 1000 entries using the browser's native authenticated API; no custom privileged journalctl subprocess remains in the Core logs route. Native priorities determine severity rather than message-text heuristics. The adapter rejects malformed data and over-limit entry counts; an empty valid result is not an API failure. The limits apply after browser receipt, not to transport bytes. Module logs remain on the existing Toolkit endpoint with its existing ACL. The retired Storage initiator log is no longer an option. The previous dedicated retention report is retired; native PVE Tasks remains the operational history.

This is offline behavioral coverage and root API observation only. Non-root access, actual browser behavior, Perl runtime and native hook deployment require isolated PVE qualification. No write, package installation or release is authorized.
