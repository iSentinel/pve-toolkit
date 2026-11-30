# Health observation boundary

The former Core alert API persisted a browser-derived snapshot on panel refresh, auto-resolved absent observations, and expired historical records. Its GET path also opened an exclusive lock and could create a directory. Neither is a read-only observation. An ACL-filtered or partially unavailable view must not be treated as authoritative cluster evidence.

Current scope excludes the alert GET, sync POST and action POST registrations and the associated database helpers. The UI retains current observations and severity/search filtering, reports incomplete and unavailable data explicitly, and rejects obsolete callbacks. It no longer presents acknowledgement, resolve, reopen, or clear controls. No previous alerts.json or lock file is modified or deleted; existing records remain untouched. No migration of stored data or live deployment is performed.

Native Proxmox notification delivery remains a separate future integration review; delivery and notification matching are not equivalent to a current health observation. The UI does not claim an empty observation establishes healthy cluster state. Offline JavaScript tests stub the snapshot callback and verify no persistence calls; they do not establish real browser or non-root ACL behavior. The installed PVE runtime and complete lifecycle remain unqualified.
