# Native task identity — initial source review

The next qualification stage remains open. Source inspection found:

- Virtual NVMe `_logged_fork_worker` supplies type, VM ID and requesting user
  to the PVE worker; the callback does not yet prove that the native UPID
  decodes to the exact expected owner, node, worker type and VM ID, nor
  revalidate VM permissions and current node placement at execution.
- `Activation::operation_report` validates decoded VM ID, worker type and
  node syntax but does not validate owner or actual task identity. The report
  is observation only and cannot clear or authorize a retained marker.
- Core directed SSH checks and repair have submission ACL checks, but worker
  identity and revalidation need qualification. Their internal worker-type
  identifiers also require neutral naming review with native task UI.
- Next: inspect installed PVE native UPID decoder and fork_worker callback
  contracts; test exact owner including API token suffix, node, worker type,
  VM ID, malformed UPID, stale task, denied VM access, and permission changes
  at worker start. Verify no mutation runs on identity mismatch.

This is a source review, not native PVE acceptance. No server changes made.
