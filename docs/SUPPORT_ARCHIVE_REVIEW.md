# Support archive qualification — Stage 96B-H3 initial review

Base: the held Core support implementation in `suite_support.py`. Public support
collection and download entry points remain refused; do not invoke the dormant
collector on a host or read historical support archives during development.

## Observed source-level gaps

- `run_command()` and `_read_node_bundle()` buffer subprocess output before
  enforcing a size limit (the latter checks only after the entire read). Per-call
  timeouts do not prove a total collection deadline or descendant containment.
- `write_configs()` reads complete config files and uses general text redaction.
  This is not a proof that storage, initiator or other secrets are excluded.
  `tail_file()` bounds its read but opens pathname targets without independent
  stable regular-file identity or no-follow qualification.
- `publish_archive()` recursively adds a tree, then checks compressed size.
  It lacks a prior explicit member inventory, uncompressed aggregate budget,
  member-type policy and manifest-bound identity. `os.replace()` can replace an
  existing final name, and there is no qualified durable readback protocol.
- `_read_node_bundle()` accepts a readable nonempty gzip tar after buffering it;
  it does not verify a candidate-bound manifest, a unique allowlisted member
  scope, content digests, per-entry sizes or a decompressed byte budget.
- `prune_old_bundles()` selects by glob and age/size/count, without a current
  generation ownership receipt or stable file identity before unlinking.
  `latest_bundle()` similarly selects from retained names without provenance.
- The collected tree includes raw command/config/log-derived data. A broad
  regex redactor alone is insufficient for an independently reviewable export.

## Next offline slice

Define a deliberately narrow, versioned, explicit summary-only archive contract:
fixed permitted member names, canonical manifest, bounded compressed and decoded
bytes, unique regular entries and exact content hashes, no raw configs/logs,
no automatic archive discovery or deletion, no extraction, no transfer or
collection authority. Review actual collection, consent, per-source redaction,
node identity, ACL, retention and containment separately on an authorized lab.
The existing runtime support CLI stays HOLD. No host command, support archive
collection, historical-file deletion or live qualification was performed here.
